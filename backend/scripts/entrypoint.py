from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]


def info(message: str) -> None:
    print(f"[entrypoint] {message}", flush=True)


def run(command: list[str]) -> int:
    return subprocess.run(command, cwd=APP_DIR).returncode


def main() -> int:
    info("执行数据库迁移")
    if run([sys.executable, "-m", "alembic", "upgrade", "head"]) != 0:
        info("数据库迁移失败，容器将退出等待重启")
        return 1

    info("检查管理员初始化状态")
    run([sys.executable, "scripts/bootstrap_admin.py"])

    info("启动 API 服务")
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
        ],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
