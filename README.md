# 班级实训耗材智能管理系统

面向班级实训场景的耗材管理系统，覆盖耗材档案、批量领用、撤销红冲、库存预警、补货入库、统计审计与系统初始化。前后端分离，可通过 Docker Compose 在单台 Ubuntu 服务器上部署。

## 功能

- **权限与班级**：超级管理员、教师、班委、学生四类角色，按权限键判权；教师与超级管理员可切换班级
- **耗材与领用**：耗材建档、停用/启用、安全库存设置；批量领用整单原子扣减，库存不足整单回滚
- **撤销与纠错**：红冲撤销、学生纠错申请、实物退库与报损，保留完整流水
- **补货与统计**：低库存预警、补货建议、处置入库、7/30 天消耗统计
- **审计**：操作日志、审计记录与 CSV 导出
- **初始化与重置**：空库自动创建超级管理员；设置中心可重置系统并重新完成初始化

## 技术栈

- 后端：Python 3.12、FastAPI、SQLAlchemy、Alembic、MySQL 8.0
- 前端：Vue 3、Vite、Element Plus、Pinia、ECharts
- 部署：Docker Compose（MySQL + FastAPI + nginx）、GHCR 镜像、GitHub Actions

## 服务器部署

服务器只拉取镜像，不在本地构建。需要 Docker Engine + Compose 插件，建议 2 核 4G、磁盘 20G 以上。

```bash
# 1. 安装 Docker（已安装可跳过）
curl -fsSL https://get.docker.com | sh -s -- --mirror Aliyun
systemctl enable --now docker

# 2. 获取代码
git clone https://github.com/IceFireIcer/manage_system.git
cd manage_system

# 3. 一键部署：生成 .env 密钥、拉取镜像并启动
#    私有 GHCR 包需先执行：docker login ghcr.io -u <GitHub 用户名>
python3 scripts/deploy.py

# 4. 获取管理员初始密码
docker compose logs backend | grep bootstrap
```

打开 `http://<服务器IP>:4900/`，使用管理员账号登录。正式环境建议由 Caddy 或外部反向代理提供 HTTPS，Docker 内部继续使用 HTTP；不要与内置 HTTPS overlay 同时占用 443。完整配置见 [docs/deploy.md](docs/deploy.md)。

```bash
# 检查服务状态与健康接口
docker compose ps
curl -fsS http://127.0.0.1:4900/api/v1/health
```

- 镜像：`ghcr.io/icefireicer/labstock-api`、`ghcr.io/icefireicer/labstock-web`，版本由 `IMAGE_TAG` 指定
- 升级：修改 `IMAGE_TAG` 后执行 `docker compose pull && docker compose up -d`
- 回滚：切回历史 `IMAGE_TAG` 后重新 pull 并启动
- 服务器部署不要使用 `docker-compose.build.yml`；该文件仅用于本地开发构建

## 管理员与系统重置

首次启动空库时，后端自动创建超级管理员 `admin`，随机密码打印在日志中；登录后必须修改密码并完成初始化（至少创建一名教师）。

- 自定义首次管理员：在 `.env` 设置 `ADMIN_INIT_ACCOUNT`、`ADMIN_INIT_PASSWORD`、`ADMIN_INIT_NAME`
- 忘记管理员密码：`docker compose exec backend python scripts/manage_accounts.py recover-admin --account admin --name 系统管理员`
- 重置整个系统：进入「设置 → 重置系统」（仅超级管理员），填写新管理员账号和密码并输入确认文字。系统会清除全部业务数据、账号和配置，当前登录失效，随后用新管理员账号重新登录并完成初始化

详细账号交接、恢复与密钥轮换见 [docs/deploy.md](docs/deploy.md)。

## 配置

生产配置放在仓库根目录 `.env`，禁止提交真实密钥。首次部署执行 `python3 scripts/init_env.py`（`scripts/deploy.py` 会自动执行）生成随机值，已有非占位值不会被覆盖。

生产至少确认：

- `MYSQL_ROOT_PASSWORD`、`MYSQL_APP_PASSWORD`、`MYSQL_MIGRATE_PASSWORD`、`MYSQL_BACKUP_PASSWORD`
- `JWT_SECRET_KEY`、`SETTINGS_ENCRYPTION_KEY`
- `APP_ENV=prod`；使用域名时设置 `TRUSTED_HOSTS` 与 `TRUSTED_PROXIES`
- 可选：`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`；留空时补货建议使用规则模板

全部变量及默认值见 [.env.example](.env.example)。数据库账号由 Compose 的 `db-init` 服务在每次启动时幂等创建或修复，无需手工执行 SQL 脚本。

## 本地开发

```bash
# Windows PowerShell
powershell -ExecutionPolicy Bypass -File scripts/dev-start.ps1

# Windows Git Bash / Linux / macOS
bash scripts/dev-start.sh
```

默认后端使用 SQLite，前端访问 <http://127.0.0.1:5173>。改用本机 MySQL 时修改 `backend/.env` 的 `DATABASE_URL`。

## 测试

```bash
cd backend && pytest
cd backend && ruff check .
cd frontend && npm run build
```

## 文档

- [部署与运维手册](docs/deploy.md)
- [交付说明](docs/delivery.md)
- [验收清单](docs/acceptance-checklist.md)
- [架构决策记录](docs/adr/)
- [术语表](GLOSSARY.md)

## 维护

问题与需求通过 GitHub Issues（`IceFireIcer/manage_system`）跟踪。仓库当前未附 LICENSE，正式分发前请确认授权范围。