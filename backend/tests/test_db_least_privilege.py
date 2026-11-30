import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from app.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
PROVISION_SCRIPT = REPO_ROOT / "backend" / "scripts" / "provision_db.py"
ROTATE_SCRIPT = REPO_ROOT / "scripts" / "db-rotate-credentials.sh"
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"
ENV_EXAMPLE = REPO_ROOT / ".env.example"
DEPLOY_DOC = REPO_ROOT / "docs" / "deploy.md"

VALID_JWT_SECRET = "0123456789abcdef0123456789abcdef0123456789abcdef"
APP_URL = "mysql+pymysql://appuser:S3cureAppPassw0rd@db:3306/manage_system?charset=utf8mb4"
MIGRATE_URL = (
    "mysql+pymysql://labstock_migrator:S3cureMigratePassw0rd@db:3306/manage_system?charset=utf8mb4"
)

BASH = shutil.which("bash")


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def _run_bash(args: list[str]) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    return _run([BASH, *args])


def _settings(**overrides) -> Settings:
    data = {
        "app_env": "prod",
        "jwt_secret_key": VALID_JWT_SECRET,
        "database_url": APP_URL,
        "migration_database_url": MIGRATE_URL,
    }
    data.update(overrides)
    return Settings(_env_file=None, **data)


def test_least_privilege_provisioner_exists_and_compiles() -> None:
    assert PROVISION_SCRIPT.is_file(), f"缺少脚本：{PROVISION_SCRIPT}"
    result = _run([sys.executable, "-m", "py_compile", PROVISION_SCRIPT.as_posix()])
    assert result.returncode == 0, result.stderr

    if BASH is not None:
        assert ROTATE_SCRIPT.read_text(encoding="utf-8").splitlines()[0] == "#!/usr/bin/env bash"
        syntax = _run_bash(["-n", ROTATE_SCRIPT.as_posix()])
        assert syntax.returncode == 0, syntax.stderr


def test_app_account_is_granted_only_required_dml() -> None:
    content = PROVISION_SCRIPT.read_text(encoding="utf-8")

    assert '"SELECT", "INSERT", "UPDATE", "DELETE"' in content
    assert "GRANT ALL" not in content
    assert "process" not in content.lower().split("global_privileges")[0]


def test_migration_and_backup_accounts_have_bounded_privileges() -> None:
    content = PROVISION_SCRIPT.read_text(encoding="utf-8")

    assert "labstock_migrator" in content
    assert '"CREATE",' in content and '"ALTER",' in content and '"DROP",' in content
    assert "labstock_backup" in content
    assert '("SELECT", "LOCK TABLES", "SHOW VIEW", "EVENT", "TRIGGER")' in content
    assert 'global_privileges=("PROCESS",)' in content


def test_provisioner_dry_run_does_not_require_passwords() -> None:
    result = _run([sys.executable, PROVISION_SCRIPT.as_posix(), "--dry-run"])

    assert result.returncode == 0, result.stderr
    assert "应用账号: appuser" in result.stdout
    assert "不会删除或重建数据库" in result.stdout


@pytest.mark.skipif(BASH is None, reason="需要 bash 才能校验轮换脚本")
def test_rotation_script_preserves_data_and_verifies_ledger() -> None:
    content = ROTATE_SCRIPT.read_text(encoding="utf-8")

    assert "ALTER USER" in content
    assert "SELECT COUNT(*) FROM consumables" in content
    assert "compose down -v" not in content
    assert "DROP DATABASE" not in content
    assert "DROP TABLE" not in content
    assert "rm -rf" not in content


@pytest.mark.skipif(BASH is None, reason="需要 bash 才能校验轮换脚本")
def test_rotation_dry_run_reports_no_volume_removal(tmp_path: Path) -> None:
    result = _run_bash(
        [ROTATE_SCRIPT.as_posix(), "--dry-run", "--env-file", str(tmp_path / ".env")]
    )

    assert result.returncode == 0, result.stderr
    assert "ALTER USER" in result.stdout
    assert "不会执行 down -v" in result.stdout
    assert "consumables" in result.stdout


def test_compose_runs_python_db_init_and_uses_dedicated_accounts() -> None:
    content = COMPOSE_FILE.read_text(encoding="utf-8")

    assert "DATABASE_URL: mysql+pymysql://${MYSQL_APP_USER" in content
    assert "MIGRATION_DATABASE_URL: mysql+pymysql://${MYSQL_MIGRATE_USER" in content
    assert "DATABASE_URL: mysql+pymysql://root:" not in content
    assert "db-init:" in content
    assert 'command: ["python", "scripts/provision_db.py"]' in content
    assert "condition: service_completed_successfully" in content
    assert "/docker-entrypoint-initdb.d" not in content
    assert "MYSQL_APP_PASSWORD" in content
    assert "MYSQL_MIGRATE_PASSWORD" in content
    assert "MYSQL_BACKUP_PASSWORD" in content


def test_init_env_generates_secrets_and_preserves_existing_values(tmp_path: Path) -> None:
    example = tmp_path / ".env.example"
    env_file = tmp_path / ".env"
    example.write_text(
        "\n".join(
            [
                "MYSQL_ROOT_PASSWORD=change-me-root",
                "MYSQL_APP_PASSWORD=change-me-app",
                "MYSQL_MIGRATE_PASSWORD=",
                "MYSQL_BACKUP_PASSWORD=already-strong-value",
                "JWT_SECRET_KEY=change-me-jwt",
                "SETTINGS_ENCRYPTION_KEY=",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    result = _run(
        [
            sys.executable,
            (REPO_ROOT / "scripts" / "init_env.py").as_posix(),
            "--env-file",
            str(env_file),
            "--example-file",
            str(example),
        ]
    )

    assert result.returncode == 0, result.stderr
    content = env_file.read_text(encoding="utf-8")
    assert "change-me-root" not in content
    assert "change-me-app" not in content
    assert "change-me-jwt" not in content
    assert "MYSQL_BACKUP_PASSWORD=already-strong-value" in content
    for key in ("MYSQL_ROOT_PASSWORD", "MYSQL_APP_PASSWORD", "JWT_SECRET_KEY",
                "SETTINGS_ENCRYPTION_KEY"):
        value = next(
            line.split("=", 1)[1]
            for line in content.splitlines()
            if line.startswith(f"{key}=")
        )
        assert len(value) >= 32

    first_run = content
    second = _run(
        [
            sys.executable,
            (REPO_ROOT / "scripts" / "init_env.py").as_posix(),
            "--env-file",
            str(env_file),
            "--example-file",
            str(example),
        ]
    )
    assert second.returncode == 0, second.stderr
    assert env_file.read_text(encoding="utf-8") == first_run


def test_backend_image_starts_without_shell() -> None:
    dockerfile = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")

    assert 'CMD ["python", "scripts/entrypoint.py"]' in dockerfile
    assert '"sh", "-c"' not in dockerfile


def test_nginx_config_is_baked_into_image_not_mounted_from_host() -> None:
    compose_content = COMPOSE_FILE.read_text(encoding="utf-8")
    dockerfile = (REPO_ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")

    assert "./frontend/nginx.conf:/etc/nginx/conf.d/default.conf" not in compose_content
    assert "COPY nginx.conf /etc/nginx/conf.d/default.conf" in dockerfile


def test_nginx_forwarded_proto_falls_back_to_direct_scheme() -> None:
    content = (REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")

    assert "map $http_x_forwarded_proto $forwarded_proto" in content
    assert "default $http_x_forwarded_proto;" in content
    assert '""      $scheme;' in content
    assert "proxy_set_header X-Forwarded-Proto $forwarded_proto;" in content


def test_env_example_and_docs_document_rotation() -> None:
    env_content = ENV_EXAMPLE.read_text(encoding="utf-8")
    doc_content = DEPLOY_DOC.read_text(encoding="utf-8")

    for key in ("MYSQL_APP_PASSWORD", "MYSQL_MIGRATE_PASSWORD", "MYSQL_BACKUP_PASSWORD"):
        assert f"{key}=" in env_content
        assert key in doc_content
    assert "最小权限账号" in doc_content
    assert "scripts/db-rotate-credentials.sh" in doc_content
    assert "保留数据卷" in doc_content
    assert "down -v" in doc_content


def test_production_accepts_rotated_password_for_same_database() -> None:
    rotated_url = APP_URL.replace("S3cureAppPassw0rd", "RotatedAppPassw0rd9")
    old_parts = urlsplit(APP_URL)
    new_parts = urlsplit(rotated_url)

    assert (old_parts.hostname, old_parts.port, old_parts.path) == (
        new_parts.hostname,
        new_parts.port,
        new_parts.path,
    )
    assert old_parts.password != new_parts.password

    settings = _settings(database_url=rotated_url)
    settings.validate_production()

    assert settings.database_credentials() == ("appuser", "RotatedAppPassw0rd9")
    assert settings.resolved_migration_database_url == MIGRATE_URL


def test_production_rejects_root_and_migration_placeholders() -> None:
    root_settings = _settings(
        database_url="mysql+pymysql://root:StrongPassw0rd@db:3306/manage_system"
    )
    root_errors = root_settings.production_config_errors()
    assert any("root" in error for error in root_errors)

    placeholder_settings = _settings(
        migration_database_url=(
            "mysql+pymysql://labstock_migrator:change-me-migrate-password@db:3306/manage_system"
        )
    )
    assert "MIGRATION_DATABASE_URL 仍为占位凭据" in placeholder_settings.production_config_errors()


def test_migration_url_falls_back_to_application_url() -> None:
    settings = _settings(migration_database_url="")

    assert settings.resolved_migration_database_url == APP_URL
    settings.validate_production()


def test_backup_script_uses_backup_account() -> None:
    content = (REPO_ROOT / "scripts" / "db-backup.sh").read_text(encoding="utf-8")

    assert "MYSQL_BACKUP_PASSWORD" in content
    assert 'mysqldump -u"$BACKUP_USER"' in content
    assert "mysql -uroot -p" not in content

def test_compose_has_no_builtin_database_secrets() -> None:
    content = COMPOSE_FILE.read_text(encoding="utf-8")

    for marker in (
        "ManageSystem2026",
        "change-me-app-password",
        "change-me-migrate-password",
        "change-me-backup-password",
    ):
        assert marker not in content


def test_env_example_leaves_secrets_for_init_env() -> None:
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()

    for key in (
        "MYSQL_ROOT_PASSWORD",
        "MYSQL_APP_PASSWORD",
        "MYSQL_MIGRATE_PASSWORD",
        "MYSQL_BACKUP_PASSWORD",
        "JWT_SECRET_KEY",
    ):
        assert [line for line in lines if line.startswith(f"{key}=")] == [f"{key}="]


def test_init_env_refuses_to_regenerate_on_existing_volume() -> None:
    content = (REPO_ROOT / "scripts" / "init_env.py").read_text(encoding="utf-8")

    assert "database_volume_exists" in content
    assert "labstock_mysql_data" in content
    assert "docker compose down -v" in content
