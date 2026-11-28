#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

bash "${ROOT_DIR}/scripts/init-env.sh"

cd "$ROOT_DIR"
docker compose pull
docker compose up -d db
db_id="$(docker compose ps -q db)"
for _ in $(seq 1 60); do
  status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$db_id" 2>/dev/null || true)"
  if [ "$status" = "healthy" ]; then
    break
  fi
  sleep 1
done
if [ "${status:-}" != "healthy" ]; then
  echo "[deploy] db 未达到 healthy 状态" >&2
  exit 1
fi
docker compose exec -T db bash /docker-entrypoint-initdb.d/01-least-privilege-accounts.sh
docker compose up -d
docker compose ps

echo "[deploy] 完成；管理员初始密码：docker compose logs backend | grep bootstrap"