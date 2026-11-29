from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]


def info(message: str) -> None:
    print(f"[deploy] {message}", flush=True)


def run(command: list[str]) -> int:
    info("执行：" + " ".join(command))
    return subprocess.run(command, cwd=ROOT_DIR).returncode


def main() -> int:
    if run([sys.executable, "scripts/init_env.py"]) != 0:
        return 1
    if run(["docker", "compose", "pull"]) != 0:
        return 1
    if run(["docker", "compose", "up", "-d", "--remove-orphans"]) != 0:
        return 1
    run(["docker", "compose", "ps"])
    info("部署完成；管理员初始密码：docker compose logs backend | grep bootstrap")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
