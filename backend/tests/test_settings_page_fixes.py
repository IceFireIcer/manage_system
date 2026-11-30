from datetime import date

from app import business_time
from app.models import Class, ClassTerm, OperationLog, RolePermission, User, UserRole
from app.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import select


def _login(client: TestClient, account: str, password: str) -> None:
    response = client.post(
        "/api/v1/auth/login", json={"account": account, "password": password}
    )
    assert response.status_code == 200, response.text


def _create_super_admin(db_session) -> None:
    user = User(
        account="rootsettings",
        password_hash=hash_password("Root@123"),
        name="超级管理员",
        role="super_admin",
        status="enabled",
        must_change_password=False,
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(UserRole(user_id=user.id, role="super_admin"))
    db_session.commit()


def test_class_committee_manages_students_only(admin_client: TestClient) -> None:
    created = admin_client.post(
        "/api/v1/accounts",
        json={
            "account": "newstudent",
            "name": "新学生",
            "password": "Student@123",
            "role": "student",
        },
    )
    assert created.status_code == 201, created.text
    student_id = created.json()["id"]

    disabled = admin_client.patch(
        f"/api/v1/accounts/{student_id}/status", json={"status": "disabled"}
    )
    assert disabled.status_code == 200, disabled.text

    roles = admin_client.put(
        f"/api/v1/accounts/{student_id}/roles", json={"roles": ["student"]}
    )
    assert roles.status_code == 403

    teacher = admin_client.post(
        "/api/v1/accounts",
        json={
            "account": "newteacher",
            "name": "新教师",
            "password": "Teacher@123",
            "role": "teacher",
        },
    )
    assert teacher.status_code == 403


def test_classes_writes_require_settings_manage(
    client: TestClient, db_session
) -> None:
    db_session.add(Class(id=1, name="测试班级", code="T01", status="enabled"))
    db_session.commit()

    _login(client, "student01", "Student@123")
    denied = client.post(
        "/api/v1/classes",
        json={"name": "越权班级", "code": "X01", "status": "enabled"},
    )
    assert denied.status_code == 403
    client.post("/api/v1/auth/logout")

    _login(client, "teacher01", "Teacher@123")
    updated = client.patch("/api/v1/classes/1", json={"name": "更新班级"})
    assert updated.status_code == 200, updated.text


def test_term_dates_can_be_cleared(teacher_client: TestClient, db_session) -> None:
    db_session.add(Class(id=1, name="测试班级", code="T01", status="enabled"))
    term = ClassTerm(
        class_id=1,
        name="第一学期",
        start_date=date(2026, 9, 1),
        end_date=date(2027, 1, 10),
        status="active",
    )
    db_session.add(term)
    db_session.commit()

    response = teacher_client.patch(
        f"/api/v1/classes/1/terms/{term.id}",
        json={"start_date": None, "end_date": None},
    )

    assert response.status_code == 200, response.text
    db_session.expire_all()
    updated = db_session.get(ClassTerm, term.id)
    assert updated is not None
    assert updated.start_date is None
    assert updated.end_date is None


def test_locked_permission_cannot_be_disabled(
    client: TestClient, db_session
) -> None:
    _create_super_admin(db_session)
    _login(client, "rootsettings", "Root@123")

    response = client.put(
        "/api/v1/permissions/roles",
        json={
            "role": "teacher",
            "permission_key": "dashboard.view",
            "allowed": False,
            "default_enabled": False,
            "toggleable_by_teacher": False,
            "locked": True,
        },
    )

    assert response.status_code == 200, response.text
    row = db_session.scalars(
        select(RolePermission).where(
            RolePermission.role == "teacher",
            RolePermission.permission_key == "dashboard.view",
        )
    ).first()
    assert row is not None
    assert row.allowed is True


def test_login_failure_is_audited_as_failure(
    client: TestClient, db_session
) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"account": "teacher01", "password": "Wrong@123"},
    )
    assert response.status_code == 401

    db_session.expire_all()
    log = db_session.scalars(
        select(OperationLog)
        .where(OperationLog.action == "login")
        .order_by(OperationLog.id.desc())
    ).first()
    assert log is not None
    assert log.result == "failure"
    assert "密码错误" in (log.remark or "")


def test_audit_action_filter_is_exact(client: TestClient, db_session) -> None:
    _create_super_admin(db_session)
    _login(client, "rootsettings", "Root@123")
    now = business_time.now()
    db_session.add_all(
        [
            OperationLog(action="restock", result="success", created_at=now),
            OperationLog(action="restock_correction", result="success", created_at=now),
        ]
    )
    db_session.commit()

    response = client.get(
        "/api/v1/settings/audit",
        params={"action": "restock", "page": 1, "page_size": 50},
    )

    assert response.status_code == 200, response.text
    assert [item["action"] for item in response.json()["items"]] == ["restock"]
