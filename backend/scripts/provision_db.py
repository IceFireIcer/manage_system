from __future__ import annotations

import argparse
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import pymysql

IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")
DEFAULT_DATABASE = "manage_system"
DEFAULT_APP_USER = "appuser"
DEFAULT_MIGRATE_USER = "labstock_migrator"
DEFAULT_BACKUP_USER = "labstock_backup"
REVOKE_MISSING_GRANT_CODE = 1141


@dataclass(frozen=True)
class Account:
    label: str
    user: str
    password: str
    privileges: tuple[str, ...]
    global_privileges: tuple[str, ...] = ()


def info(message: str) -> None:
    print(f"[db-init] {message}")


def fail(message: str) -> None:
    print(f"[db-init] 错误：{message}", file=sys.stderr)
    raise SystemExit(1)


def read_secret(name: str) -> str:
    file_path = os.getenv(f"{name}_FILE", "").strip()
    if file_path:
        try:
            return Path(file_path).read_text(encoding="utf-8").strip()
        except OSError as exc:
            fail(f"无法读取 {file_path}：{exc}")
    return os.getenv(name, "").strip()


def validate_identifier(label: str, value: str) -> str:
    if not value or not IDENTIFIER_PATTERN.fullmatch(value):
        fail(f"{label}只允许字母、数字与下划线：{value!r}")
    return value


def escape_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def resolve_database() -> str:
    value = os.getenv("MYSQL_DATABASE", "").strip()
    if not value:
        url = os.getenv("DATABASE_URL", "").strip()
        if url:
            value = urlsplit(url).path.lstrip("/")
    return validate_identifier("数据库名", value or DEFAULT_DATABASE)


def resolve_host_port() -> tuple[str, int]:
    host = os.getenv("MYSQL_HOST", "").strip()
    port_text = os.getenv("MYSQL_PORT", "").strip()
    if not host or not port_text:
        url = os.getenv("DATABASE_URL", "").strip()
        if url:
            parts = urlsplit(url)
            host = host or (parts.hostname or "")
            port_text = port_text or str(parts.port or "")
    try:
        port = int(port_text or 3306)
    except ValueError:
        fail(f"MYSQL_PORT 不是有效端口：{port_text!r}")
    return host or "127.0.0.1", port


def build_accounts() -> list[Account]:
    return [
        Account(
            label="应用账号",
            user=validate_identifier(
                "应用账号", os.getenv("MYSQL_APP_USER", "").strip() or DEFAULT_APP_USER
            ),
            password=read_secret("MYSQL_APP_PASSWORD"),
            privileges=("SELECT", "INSERT", "UPDATE", "DELETE"),
        ),
        Account(
            label="迁移账号",
            user=validate_identifier(
                "迁移账号",
                os.getenv("MYSQL_MIGRATE_USER", "").strip() or DEFAULT_MIGRATE_USER,
            ),
            password=read_secret("MYSQL_MIGRATE_PASSWORD"),
            privileges=(
                "SELECT",
                "INSERT",
                "UPDATE",
                "DELETE",
                "CREATE",
                "ALTER",
                "DROP",
                "INDEX",
                "REFERENCES",
                "CREATE TEMPORARY TABLES",
                "LOCK TABLES",
                "CREATE VIEW",
                "SHOW VIEW",
            ),
        ),
        Account(
            label="备份账号",
            user=validate_identifier(
                "备份账号",
                os.getenv("MYSQL_BACKUP_USER", "").strip() or DEFAULT_BACKUP_USER,
            ),
            password=read_secret("MYSQL_BACKUP_PASSWORD"),
            privileges=("SELECT", "LOCK TABLES", "SHOW VIEW", "EVENT", "TRIGGER"),
            global_privileges=("PROCESS",),
        ),
    ]


def account_statements(account: Account, database: str) -> list[str]:
    quoted_password = escape_literal(account.password)
    statements = [
        f"CREATE USER IF NOT EXISTS '{account.user}'@'%' IDENTIFIED BY '{quoted_password}'",
        f"ALTER USER '{account.user}'@'%' IDENTIFIED BY '{quoted_password}'",
        f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM '{account.user}'@'%'",
        f"GRANT {', '.join(account.privileges)} ON `{database}`.* TO '{account.user}'@'%'",
    ]
    for privilege in account.global_privileges:
        statements.append(f"GRANT {privilege} ON *.* TO '{account.user}'@'%'")
    return statements


def execute_statement(cursor: pymysql.cursors.Cursor, statement: str) -> None:
    try:
        cursor.execute(statement)
    except pymysql.MySQLError as exc:
        if exc.args and exc.args[0] == REVOKE_MISSING_GRANT_CODE:
            return
        raise


def connect_with_retry(host: str, port: int, password: str) -> pymysql.connections.Connection:
    attempts = max(1, int(os.getenv("DB_INIT_MAX_ATTEMPTS", "30")))
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return pymysql.connect(
                host=host,
                port=port,
                user="root",
                password=password,
                database="mysql",
                charset="utf8mb4",
                autocommit=True,
                connect_timeout=5,
            )
        except pymysql.MySQLError as exc:
            last_error = exc
            if attempt == attempts:
                break
            info(f"等待 MySQL 就绪（{attempt}/{attempts}）")
            time.sleep(2)
    fail(f"无法连接 MySQL：{last_error}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="幂等初始化 MySQL 最小权限账号")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不连接数据库")
    args = parser.parse_args(argv)

    database = resolve_database()
    accounts = build_accounts()

    if args.dry_run:
        info("dry-run：仅打印最小权限计划，不执行 SQL")
        for account in accounts:
            grants = ", ".join(account.privileges)
            if account.global_privileges:
                grants += "；全局 " + ", ".join(account.global_privileges)
            info(f"{account.label}: {account.user}（{grants}）")
        info(f"数据库: {database}")
        info("不会删除或重建数据库，不触碰已有台账")
        return 0

    for account in accounts:
        if not account.password:
            fail(f"缺少 {account.label}密码（MYSQL_*_PASSWORD 或 *_FILE）")

    root_password = read_secret("MYSQL_ROOT_PASSWORD")
    if not root_password:
        fail("缺少 MYSQL_ROOT_PASSWORD（环境变量或 MYSQL_ROOT_PASSWORD_FILE）")

    host, port = resolve_host_port()
    connection = connect_with_retry(host, port, root_password)
    with connection, connection.cursor() as cursor:
        for account in accounts:
            for statement in account_statements(account, database):
                execute_statement(cursor, statement)

    info("账号配置完成：" + "，".join(f"{item.label}={item.user}" for item in accounts))
    info("不会删除或重建数据库")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
