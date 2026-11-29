# 部署与运维手册

适用于 Ubuntu 22.04/24.04 单机部署。服务器只拉取 GHCR 镜像，不本地构建；构建由 GitHub Actions 完成。

## 1. 快速部署

要求：Docker Engine + Compose 插件，建议 2 核 4G、磁盘 20G 以上。

```bash
# 安装 Docker（已安装可跳过）
curl -fsSL https://get.docker.com | sh -s -- --mirror Aliyun
systemctl enable --now docker

# 获取代码
git clone https://github.com/IceFireIcer/manage_system.git
cd manage_system

# 私有 GHCR 包需要先登录
docker login ghcr.io -u <GitHub 用户名>

# 生成 .env、拉取镜像并启动
python3 scripts/deploy.py

# 查看管理员初始密码
docker compose logs backend | grep bootstrap
```

部署脚本等价于：

```bash
python3 scripts/init_env.py
docker compose pull
docker compose up -d
docker compose ps
```

正常状态：`db`、`backend`、`web` 为 `running/healthy`，`db-init` 为 `exited(0)`。

访问 `http://<服务器IP>:4900/`。正式环境建议由 Caddy 或外部反向代理提供 HTTPS，Docker 内部继续使用 HTTP；不要同时叠加 `docker-compose.https.yml` 与 Caddy。

## 2. 部署拓扑

| 服务 | 作用 |
| --- | --- |
| `db` | MySQL 8.0，数据保存在 `mysql_data` 卷 |
| `db-init` | 一次性服务，幂等创建应用、迁移、备份三个最小权限账号 |
| `backend` | FastAPI；启动时自动执行数据库迁移并检查管理员 |
| `web` | nginx + 前端静态资源，监听 `WEB_PORT`（默认 4900） |

只对外暴露 `WEB_PORT`；不要开放 3306 和 8000。

## 3. 安装 Docker

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
```

重新登录后验证：

```bash
docker compose version
```

国内网络较慢时，可配置 Docker 镜像加速或把 GHCR 镜像转存到 ACR/SWR；服务器正式部署仍优先 `docker compose pull`，不要改为源码构建。

## 4. 配置

首次部署运行 `python3 scripts/init_env.py` 生成 `.env`。不要提交 `.env`，也不要在数据库卷初始化后重新生成密钥。

生产至少确认：

| 变量 | 说明 |
| --- | --- |
| `MYSQL_ROOT_PASSWORD` | MySQL root 密码，仅用于初始化和应急运维 |
| `MYSQL_APP_PASSWORD` / `MYSQL_MIGRATE_PASSWORD` / `MYSQL_BACKUP_PASSWORD` | 应用、迁移、备份账号密码 |
| `JWT_SECRET_KEY` | JWT 签名密钥，至少 32 位随机值 |
| `SETTINGS_ENCRYPTION_KEY` | AI Key 加密密钥；已有加密数据后不要随意更换 |
| `APP_ENV` | 正式环境使用 `prod` |
| `TRUSTED_HOSTS` | 正式域名，逗号分隔；留空不限制 |
| `TRUSTED_PROXIES` | 反向代理所在私有网段，默认已覆盖 Docker 常用网段 |
| `WEB_PORT` | 对外 HTTP 端口，默认 4900 |
| `IMAGE_TAG` | 镜像版本，默认 `latest` |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | 可选；留空时补货建议使用规则模板 |

全部变量见 [.env.example](../.env.example)。`APP_ENV=prod` 时缺失有效密钥会拒绝启动；`db-init` 会自动创建或修复数据库账号，不需要手工执行 SQL。

## 5. 启用 HTTPS

推荐由宿主机 Caddy 终止 TLS：

```caddyfile
example.com {
  reverse_proxy 127.0.0.1:4900
}
```

- `.env` 保持 `APP_ENV=prod`，设置 `TRUSTED_HOSTS=example.com`
- 如 Caddy 不在宿主机，把 `TRUSTED_PROXIES` 改成实际来源网段
- 不要叠加 `docker-compose.https.yml`

无外部反向代理时可使用内置 HTTPS overlay。需要准备 `certs/fullchain.pem` 与 `certs/privkey.pem`：

```bash
docker compose -f docker-compose.yml -f docker-compose.https.yml pull
docker compose -f docker-compose.yml -f docker-compose.https.yml up -d
```

内置 overlay 默认占用 443，与宿主机 Caddy 二选一。

## 6. 初始化与系统重置

首次空库启动会创建超级管理员 `admin`，随机密码打印在日志中：

```bash
docker compose logs backend | grep bootstrap
```

默认账号/姓名可用 `ADMIN_INIT_ACCOUNT`、`ADMIN_INIT_NAME` 修改；`ADMIN_INIT_PASSWORD` 只对首次创建生效。首次登录必须修改密码，并完成初始化向导（至少创建一名教师）。

教师开通、班委交接与管理员恢复：

```bash
docker compose exec backend python scripts/manage_accounts.py status
docker compose exec backend python scripts/manage_accounts.py provision-teacher --account teacher01 --name 王老师
docker compose exec backend python scripts/manage_accounts.py handover-admin --from admin --account admin2 --name 李班委
docker compose exec backend python scripts/manage_accounts.py recover-admin --account admin --name 系统管理员
```

系统重置入口：**设置 → 重置系统**，仅超级管理员可用。执行后：

1. 清除耗材、领用、课程、账号、日志、AI 配置和系统参数
2. 重建权限目录并创建新的超级管理员
3. 当前登录立即失效
4. 使用新管理员账号登录，强制修改密码并重新完成初始化

重置前请先备份。接口为 `POST /api/v1/settings/system/reset`，需要确认文字「重置系统」。

## 7. 验证

```bash
# 容器状态
docker compose ps

# 后端存活检查
curl -fsS http://127.0.0.1:4900/api/v1/health
# 期望：{"status":"ok"}

# 业务就绪（数据库、迁移、初始化状态）
docker compose exec backend python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/bootstrap/readiness').read().decode())"

# 管理员初始化状态
docker compose exec backend python scripts/manage_accounts.py status
```

浏览器打开 `http://<服务器IP>:4900/`；正式域名应通过 HTTPS 访问。登录 Cookie 带 `HttpOnly`、`Secure`、`SameSite=Lax`。

## 8. 升级、回滚与备份

升级前先备份：

```bash
bash scripts/db-backup.sh
```

升级：

```bash
docker compose pull
docker compose up -d
docker compose ps
```

后端启动时会自动执行数据库迁移。回滚镜像：

```bash
IMAGE_TAG=sha-<short> docker compose pull
IMAGE_TAG=sha-<short> docker compose up -d
```

数据库迁移通常不可逆；回滚代码前确认旧版本与当前表结构兼容。

常用运维命令：

```bash
docker compose logs -f backend
docker compose logs --tail=200 web
docker compose restart backend
docker compose stop
docker compose down          # 保留数据卷
docker compose down -v       # 删除数据卷，会丢数据，慎用
```

备份恢复、隔离恢复演练与凭据轮换：

```bash
bash scripts/db-backup.sh
bash scripts/db-restore-rehearsal.sh --backup-file backups/manage_system_<时间戳>.sql
bash scripts/db-rotate-credentials.sh --target all
```

不要在未备份的情况下执行 `docker compose down -v`。

## 9. 常见问题

| 现象 | 处理 |
| --- | --- |
| `docker: unknown command: docker compose` | 安装 Compose 插件：`sudo apt-get install -y docker-compose-plugin` |
| `docker compose up` 报端口被占用 | 检查 4900 是否被宿主机服务占用，或在 `.env` 修改 `WEB_PORT` |
| `backend` 一直 unhealthy | `docker compose logs backend`；确认 db 健康、密钥格式正确、迁移成功 |
| `db-init` 报 `Access denied for user 'root'` | 核对 `.env` 的 `MYSQL_ROOT_PASSWORD` 与数据卷初始化时是否一致 |
| 页面提示「请求编号」 | 用编号查后端日志：`docker compose logs backend \| grep '<请求编号>'` |
| 看不到管理员初始密码 | 管理员可能已存在；执行 `docker compose logs backend \| grep bootstrap` 查看 |
| `docker compose pull` 很慢或 404 | 先 `docker login ghcr.io`，确认镜像名为 `icefireicer/labstock-api` / `labstock-web` |
| 补货建议只有固定模板 | `LLM_API_KEY` 未配置或调用失败，属于规则模板回退 |

## 10. CI 与镜像发布

- 工作流：`.github/workflows/ci.yml`
- 推送到 `main` 或 `v*` 标签后，CI 通过后构建并推送 `ghcr.io/icefireicer/labstock-api` 与 `labstock-web`
- 标签包含 `latest`、`sha-<short>`，版本标签推送时附带版本号
- 服务器只执行 `pull`，不要执行 `docker compose up --build`
- 本地开发构建使用：`docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`

## 11. 上线检查

- [ ] Docker Compose 插件可用，`.env` 已备份
- [ ] `APP_ENV=prod`，数据库密码和 JWT/加密密钥均为随机值
- [ ] `db-init` 退出码为 0
- [ ] 健康检查和业务就绪检查通过
- [ ] 正式域名 HTTPS 可访问，登录 Cookie 带 `Secure`
- [ ] 管理员初始密码已修改，初始化向导已完成
- [ ] 已建立数据库备份，并验证过恢复流程
## 12. 可选演示环境

演示环境使用独立 project 和独立数据卷，不影响正式库：

```bash
docker compose -f docker-compose.yml -f docker-compose.demo.yml up -d
docker compose -f docker-compose.yml -f docker-compose.demo.yml exec backend \
  python scripts/seed_demo.py --yes
```

访问 `http://<服务器IP>:4901/`。演示账号见脚本输出；`seed_demo.py` 在 `APP_ENV=prod` 时会拒绝执行。不要将演示库指向正式数据库。