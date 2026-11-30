from app.models import Class, ClassTerm, Permission, SystemSetting, User
from app.security import hash_password
from sqlalchemy import func, select

RESET_URL = "/api/v1/settings/system/reset"
SUPER_ACCOUNT = "rootadmin"
SUPER_PASSWORD = "RootAdmin@123"
NEW_ACCOUNT = "newadmin"
NEW_PASSWORD = "NewAdmin@123"


def _seed_super_admin(db_session) -> None:
    db_session.add(
        User(
            account=SUPER_ACCOUNT,
            password_hash=hash_password(SUPER_PASSWORD),
            name="超级管理员",
            role="super_admin",
            status="enabled",
            must_change_password=False,
        )
    )
    db_session.commit()


def _login(client, account: str, password: str) -> None:
    response = client.post("/api/v1/auth/login", json={"account": account, "password": password})
    assert response.status_code == 200, response.text


def _payload(**overrides) -> dict:
    data = {
        "admin_account": NEW_ACCOUNT,
        "admin_name": "新管理员",
        "admin_password": NEW_PASSWORD,
        "confirm_text": "重置系统",
    }
    data.update(overrides)
    return data


def test_reset_requires_super_admin(teacher_client) -> None:
    response = teacher_client.post(RESET_URL, json=_payload())

    assert response.status_code == 403


def test_reset_requires_exact_confirmation(client, db_session) -> None:
    _seed_super_admin(db_session)
    _login(client, SUPER_ACCOUNT, SUPER_PASSWORD)

    response = client.post(RESET_URL, json=_payload(confirm_text="确认"))

    assert response.status_code == 400
    assert "重置系统" in response.json()["detail"]
    assert db_session.scalar(select(func.count()).select_from(User)) >= 1


def test_reset_clears_data_and_forces_setup(client, db_session) -> None:
    _seed_super_admin(db_session)
    db_session.add(SystemSetting(key="legacy_key", value="legacy_value"))
    db_session.commit()
    _login(client, SUPER_ACCOUNT, SUPER_PASSWORD)

    response = client.post(RESET_URL, json=_payload())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reset"] is True
    assert body["admin_account"] == NEW_ACCOUNT
    assert body["setup_required"] is True

    assert client.get("/api/v1/auth/session").status_code == 401
    setup_status = client.get("/api/v1/setup/status").json()
    assert setup_status["needs_setup"] is True
    assert setup_status["has_enabled_teacher"] is False

    _login(client, NEW_ACCOUNT, NEW_PASSWORD)
    assert client.get("/api/v1/setup/status").json()["needs_setup"] is True

    db_session.expire_all()
    users = db_session.scalars(select(User)).all()
    assert [user.account for user in users] == [NEW_ACCOUNT]
    assert users[0].class_id == 1
    default_class = db_session.get(Class, 1)
    assert default_class is not None
    assert default_class.name == "默认班级"
    assert db_session.scalar(select(func.count()).select_from(ClassTerm)) == 1
    assert db_session.get(SystemSetting, "legacy_key") is None
    assert db_session.get(SystemSetting, "setup_completed").value == "0"
    assert db_session.scalar(select(func.count()).select_from(Permission)) > 0
