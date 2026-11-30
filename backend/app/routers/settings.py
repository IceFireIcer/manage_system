"""系统参数：设置页读取，超级管理员修改并写审计。"""

from __future__ import annotations

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agent import service as agent_service
from app.config import get_settings
from app.database import Base, get_db
from app.deps import require_permission, require_super_admin
from app.login_throttle import login_throttle
from app.models import Class, ClassTerm, User
from app.operation_log import record_operation
from app.permissions import ensure_catalog_seeded
from app.roles import ensure_grants
from app.security import hash_password
from app.setup_service import get_setting, record_initial_setup, set_setting

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])

logger = logging.getLogger(__name__)

ASSISTANT_RETENTION_KEY = "assistant_retention_days"
RETENTION_MIN = 0
RETENTION_MAX = 3650


class SystemSettingsOut(BaseModel):
    assistant_retention_days: int


class SystemSettingsIn(BaseModel):
    assistant_retention_days: int = Field(ge=RETENTION_MIN, le=RETENTION_MAX)


class SystemResetIn(BaseModel):
    admin_account: str = Field(min_length=1, max_length=64)
    admin_name: str = Field(min_length=1, max_length=64)
    admin_password: str = Field(min_length=8, max_length=64)
    confirm_text: str


class SystemResetOut(BaseModel):
    reset: bool
    admin_account: str
    admin_name: str
    setup_required: bool


RESET_CONFIRM_TEXT = "重置系统"
RESET_PRESERVED_TABLES = {"alembic_version"}
DEFAULT_CLASS_ID = 1
DEFAULT_CLASS_NAME = "默认班级"
DEFAULT_TERM_NAME = "默认学期"


def _clear_all_tables(db: Session) -> None:
    dialect = db.get_bind().dialect.name
    if dialect == "mysql":
        db.execute(text("SET FOREIGN_KEY_CHECKS=0"))
    try:
        for table in reversed(Base.metadata.sorted_tables):
            if table.name in RESET_PRESERVED_TABLES:
                continue
            db.execute(table.delete())
    finally:
        if dialect == "mysql":
            db.execute(text("SET FOREIGN_KEY_CHECKS=1"))


def _current_retention(db: Session) -> int:
    raw = get_setting(db, ASSISTANT_RETENTION_KEY)
    if raw is not None:
        try:
            return max(RETENTION_MIN, int(raw))
        except (TypeError, ValueError):
            pass
    return max(RETENTION_MIN, get_settings().assistant_retention_days)


def _snapshot(days: int) -> str:
    return json.dumps({"assistant_retention_days": days}, ensure_ascii=False)


@router.get("/system")
def read_system_settings(
    db: Annotated[Session, Depends(get_db)],
    _viewer: Annotated[User, Depends(require_permission("settings.manage"))],
) -> SystemSettingsOut:
    return SystemSettingsOut(assistant_retention_days=_current_retention(db))


@router.put("/system")
def update_system_settings(
    payload: SystemSettingsIn,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_super_admin)],
) -> SystemSettingsOut:
    before = _current_retention(db)
    days = payload.assistant_retention_days
    set_setting(
        db,
        key=ASSISTANT_RETENTION_KEY,
        value=str(days),
        updated_by=current_user.account,
    )
    record_operation(
        db,
        action="system_setting_update",
        operator=current_user,
        target_type="system",
        target_label=ASSISTANT_RETENTION_KEY,
        before_value=_snapshot(before),
        after_value=_snapshot(days),
        remark="更新聊天留存天数",
    )
    db.commit()
    return SystemSettingsOut(assistant_retention_days=days)

@router.post("/system/reset")
def reset_system(
    payload: SystemResetIn,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_super_admin)],
) -> SystemResetOut:
    if payload.confirm_text.strip() != RESET_CONFIRM_TEXT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"请输入「{RESET_CONFIRM_TEXT}」确认重置",
        )
    account = payload.admin_account.strip()
    name = payload.admin_name.strip()
    if not account or not name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请填写新的管理员账号和姓名",
        )

    previous_session_version = current_user.session_version
    password_hash = hash_password(payload.admin_password)

    _clear_all_tables(db)
    ensure_catalog_seeded(db)

    default_class = Class(
        id=DEFAULT_CLASS_ID,
        name=DEFAULT_CLASS_NAME,
        code="",
        status="enabled",
    )
    db.add(default_class)
    db.flush()
    db.add(
        ClassTerm(
            class_id=DEFAULT_CLASS_ID,
            name=DEFAULT_TERM_NAME,
            status="active",
        )
    )

    admin = User(
        account=account,
        password_hash=password_hash,
        name=name,
        role="super_admin",
        class_id=DEFAULT_CLASS_ID,
        status="enabled",
        must_change_password=True,
        session_version=previous_session_version + 1,
    )
    db.add(admin)
    db.flush()
    ensure_grants(db, admin, roles=("super_admin",))
    record_initial_setup(db, admin_account=admin.account)
    db.commit()
    login_throttle.reset()
    try:
        agent_service.clear_cache()
    except Exception:
        logger.warning("系统重置后清理智能体缓存失败", exc_info=True)
    return SystemResetOut(
        reset=True,
        admin_account=admin.account,
        admin_name=admin.name,
        setup_required=True,
    )
