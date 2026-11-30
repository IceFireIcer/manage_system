from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = ROOT_DIR / ".env"
DEFAULT_EXAMPLE_FILE = ROOT_DIR / ".env.example"
DEFAULT_DB_VOLUME = "labstock_mysql_data"
SECRET_BYTES = {
    "MYSQL_ROOT_PASSWORD": 16,
    "MYSQL_APP_PASSWORD": 16,
    "MYSQL_MIGRATE_PASSWORD": 16,
    "MYSQL_BACKUP_PASSWORD": 16,
    "JWT_SECRET_KEY": 32,
    "SETTINGS_ENCRYPTION_KEY": 32,
}
DATABASE_SECRET_KEYS = (
    "MYSQL_ROOT_PASSWORD",
    "MYSQL_APP_PASSWORD",
    "MYSQL_MIGRATE_PASSWORD",
    "MYSQL_BACKUP_PASSWORD",
)
PLACEHOLDER_MARKERS = ("change-me", "changeme", "user:password")


def info(message: str) -> None:
    print(f"[init-env] {message}")


def fail(message: str) -> None:
    print(f"[init-env] 错误：{message}", file=sys.stderr)
    raise SystemExit(1)


def is_placeholder(value: str) -> bool:
    normalized = value.strip().lower()
    return not normalized or any(marker in normalized for marker in PLACEHOLDER_MARKERS)


def read_value(lines: list[str], key: str) -> str:
    prefix = f"{key}="
    for line in reversed(lines):
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return ""


def set_value(lines: list[str], key: str, value: str) -> None:
    prefix = f"{key}="
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].startswith(prefix):
            lines[index] = f"{key}={value}"
            return
    lines.append(f"{key}={value}")


def database_volume_exists() -> bool:
    try:
        result = subprocess.run(
            ["docker", "volume", "inspect", DEFAULT_DB_VOLUME],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成生产部署 .env 与随机密钥")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--example-file", type=Path, default=DEFAULT_EXAMPLE_FILE)
    args = parser.parse_args(argv)

    env_file: Path = args.env_file
    if not env_file.exists():
        if not args.example_file.exists():
            fail(f"缺少模板文件：{args.example_file}")
        env_file.write_text(args.example_file.read_text(encoding="utf-8"), encoding="utf-8")
        info(f"已从模板创建 {env_file}")

    lines = env_file.read_text(encoding="utf-8-sig").splitlines()
    needs_database_secret = any(
        is_placeholder(read_value(lines, key)) for key in DATABASE_SECRET_KEYS
    )
    if (
        needs_database_secret
        and args.env_file.resolve() == DEFAULT_ENV_FILE.resolve()
        and database_volume_exists()
    ):
        fail(
            "检测到已有数据库数据卷 labstock_mysql_data，但 .env 中数据库密码为空或仍为占位值。"
            "为避免生成的新密码与已有数据库冲突，已停止。若确认是空库，请先执行 "
            "docker compose down -v；若已有数据，请手动填写原数据库密码后重试。"
        )
    for key, byte_count in SECRET_BYTES.items():
        current = read_value(lines, key)
        if not is_placeholder(current):
            info(f"{key} 已配置，保留")
            continue
        set_value(lines, key, secrets.token_hex(byte_count))
        info(f"已生成 {key}")

    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    if os.name != "nt":
        env_file.chmod(0o600)
    info(f"密钥已就绪：{env_file}")
    info("数据库数据卷初始化后请勿重新生成这些值，否则后端将无法连接已有数据库")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
