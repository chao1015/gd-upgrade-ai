# 部署与运维指南

> 面向接手者。涵盖本地 Docker、生产服务器（阿里云 ECS）的部署 / 更新 / 回滚、环境变量、备份恢复、证书与防火墙。
> 配套：[ARCHITECTURE.md](ARCHITECTURE.md)、[DATABASE.md](DATABASE.md)、[DEVELOPMENT.md](DEVELOPMENT.md)。
>
> ⚠️ **安全红线**：本文所有密钥、密码、令牌均以占位符表示。真实凭据只存在于服务器 `backend/.env` 和管理员手中，**绝不写入任何文档、代码或提交**。

---

## 1. 部署架构总览

```
公网用户（手机 PWA / 电脑 / 平板）
   │  https://<服务器公网IP>:8443（自签证书，IP SAN）
   ▼
宿主 Nginx（apt 安装）
   ├─ 静态资源 → /opt/zb2027/frontend/dist
   └─ /api/*   → 反代 127.0.0.1:8000
                       ▼
                 Docker 容器 zb2027-app-1（镜像 zb2027-app:local）
                   uvicorn app.main:app，限 640MB / 1.5 CPU
                   环境变量来自 backend/.env（env_file）
                       ▼
                 宿主卷挂载：./data → /app/data（app.db / uploads / backups）
                             ./logs → /app/logs
```

**为什么这样设计**：服务器只有 2GB 内存，Nginx 装在宿主（不进容器）、app 只绑定回环 8000（公网不可直连），既省内存又安全；数据与代码分离，容器重建不丢数据。

---

## 2. 生产服务器信息

| 项 | 值 |
|---|---|
| 云厂商 | 阿里云 ECS |
| 系统 | Ubuntu 24.04 |
| 配置 | 2 核 / 2GB 内存 / 40GB 盘 / 3Mbps |
| 地域 | 广州 |
| 公网 IP | `<服务器公网IP>` |
| 域名 | 无（用自签证书 + IP SAN） |
| 访问地址 | `https://<服务器公网IP>:8443` |
| 项目目录 | `/opt/zb2027` |
| SSH | 密钥登录（密码登录已关闭）；root 密码登录禁用 |
| 防火墙 | UFW，仅放行 22 / 8443（8000 仅回环） |

> 登录凭据由项目所有者保管，文档中一律不记录。需要 SSH 时用项目自带的密钥（历史部署脚本 `.workbuddy/tmp/deploy/sshx.py` 曾用过，属本机临时工具，非项目运行依赖）。

---

## 3. Docker 配置

### 3.1 `docker-compose.yml`（根目录）

- 单服务 `app`，`build.context: ./backend`，镜像名 `zb2027-app:local`
- `restart: unless-stopped`（开机自启、崩溃自拉）
- `env_file: ./backend/.env`
- 卷：`./data:/app/data`、`./logs:/app/logs`
- 端口：`127.0.0.1:8000:8000`（**仅回环**）
- 资源：`mem_limit: 640m`、`cpus: 1.5`
- 日志：`json-file`，单文件 10MB / 最多 3 个

### 3.2 `backend/Dockerfile`

- 基础镜像 `python:3.12-slim`，apt/pip 换阿里云源（避免国内拉包超时）
- 装 `gcc libc6-dev`（编程题判分），非 root 用户 `appuser` 运行
- `COPY app ./app` + 两个运维脚本；**不含** `.env`、`data/`、`tests/`
- HEALTHCHECK 每 30s 访问 `/api/health`

### 3.3 `backend/.dockerignore`

排除 `.env*`、`data/`、`logs/`、`tests/`、`__pycache__`、`*.db*` 等，仅放行 `scripts/set_admin.py` 与 `scripts/import_access_log.py`。

### 3.4 宿主 Nginx（`deploy/nginx.conf`）

- 监听 `8443 ssl http2`，证书 `/opt/zb2027/deploy/certs/server.crt`
- `root /opt/zb2027/frontend/dist`，SPA `try_files` 回退 `index.html`
- `/sw.js`、`/manifest.webmanifest` 单独 location（正确 MIME、不缓存 API）
- `/api/` 反代 `http://127.0.0.1:8000`，透传真实 IP/协议头
- 登录接口 `/api/auth/login`、`/api/admin/login` 限速 `20r/m`（`limit_req`）
- 安全头：`X-Content-Type-Options`、`Referrer-Policy`、`X-Frame-Options`
- `client_max_body_size 25m`（图片识题上传）

---

## 4. 环境变量配置（`backend/.env`）

复制 `backend/.env.example` 为 `backend/.env`。**以下仅列键名与说明，值为占位示例，严禁填入真实密钥到文档。**

| 变量 | 默认值 | 说明 |
|---|---|---|
| `APP_PORT` | `8000` | 服务端口 |
| `SECRET_KEY` | `change-me-...` | 会话票据签名 + API Key 加密主密钥（HKDF 派生）。**生产必须改成随机串**；改回占位值会让所有设备重新登录 |
| `DATABASE_URL` | `sqlite:///data/app.db` | 数据库连接串，一般不用改 |
| `AUTH_DISABLED` | `false` | 调试用，生产保持 false |
| `AI_PROVIDER` | `openai_compatible` | 单模型模式的服务商 |
| `AI_BASE_URL` | — | 单模型接口地址 |
| `AI_MODEL` | — | 单模型名称 |
| `AI_API_KEY` | 空 | 单模型密钥（**填真实值到 .env，不要写进文档**） |
| `AI_MODELS` | 空 | 多模型 JSON 数组（填此项时单模型被忽略）。每项含 `id/label/provider/base_url/model/api_key_env/price_in/price_out/vision` |
| `AI_DEFAULT_MODEL` / `AI_FALLBACK_MODELS` / `AI_VISION_MODEL` | 空 | 默认 / 备用 / 视觉模型 id |
| `AI_DAILY_TOKEN_LIMIT` / `AI_DAILY_COST_LIMIT` | `0` | 每日额度，0 = 不限 |
| `AI_TEMPERATURE` / `AI_TIMEOUT` | `0.3` / `90` | 采样温度 / 超时秒 |
| `AI_MAX_OUTPUT_TOKENS` / `AI_CONTEXT_CHARS` / `AI_OCR_MAX_MB` | `1800`/`12000`/`8` | 输出上限 / 追问历史长度 / 图片上传上限 |
| `MAX_UPLOAD_MB` | `10` | 通用上传上限 |

> 多模型写法：密钥本身放在 `.env` 的同名变量（如 `DEEPSEEK_API_KEY=<真实密钥>`），`AI_MODELS` 里用 `api_key_env` 引用变量名——前端永不见密钥。详见 `.env.example` 注释。

---

## 5. 首次部署流程（从零）

> 仅在全新服务器上执行；本项目**已完成部署**，日常只需看 §6。

1. **装基础软件**：Docker、Docker Compose、Nginx、sqlite3、UFW、cron。
2. **建目录**：`mkdir -p /opt/zb2027/{backend,frontend,data,logs,backups,deploy}`。
3. **上传代码**：源码（backend/app、Dockerfile、requirements.txt、frontend/dist、deploy、docker-compose.yml）到对应目录。
4. **配置 .env**：`cp backend/.env.example backend/.env`，填入 `SECRET_KEY` 与 AI 密钥，`chmod 600 backend/.env`。
5. **生成证书**：`bash /opt/zb2027/deploy/gen_certs.sh <服务器公网IP>`。
6. **配 Nginx**：把 `deploy/nginx.conf` 放到 `/etc/nginx/sites-available/`，软链到 `sites-enabled/`，`nginx -t && systemctl reload nginx`。
7. **启动 app**：`cd /opt/zb2027 && docker compose up -d --build`。
8. **初始化**：浏览器打开 `https://<服务器公网IP>:8443`，第一个注册账号成为管理员。
9. **配备份 cron**：`deploy/backup.sh` 加入 `/etc/cron.d/zb2027-backup`（每天 03:30）。
10. **配防火墙**：`ufw allow 22/tcp`、`ufw allow 8443/tcp`、`ufw enable`。

---

## 6. 日常更新流程（代码改动后上线）

```bash
# 1) 先备份数据库（强烈建议，见 §8）
cd /opt/zb2027 && bash deploy/backup.sh

# 2) 上传新代码到对应目录（见 §10 上传方式）
#    后端 app/ → /opt/zb2027/backend/app/
#    前端 dist → /opt/zb2027/frontend/dist/

# 3) 重建镜像并重启（迁移在容器启动 lifespan 中自动执行）
cd /opt/zb2027 && docker compose up -d --build

# 4) 观察健康状态与日志
docker compose ps
docker compose logs -f app --tail 50
curl -s http://127.0.0.1:8000/api/health        # 应返回 {"status":"ok",...}
```

**注意**：
- 只改前端时，上传新 `dist` 即可，无需重建镜像（Nginx 直接读宿主文件，刷新浏览器缓存即可；SW 版本号会更新）。
- 改了后端模型字段，务必在 `db/migrate.py` 登记新列/索引（见 DATABASE.md §5），否则旧库不会补列。
- `docker compose up -d --build` 会重建容器，但数据卷独立，数据不丢。

---

## 7. 回滚流程

### 7.1 回滚数据库（用备份快照）

```bash
cd /opt/zb2027
docker compose stop app
# 选一个快照
ls -lh backups/db-*.db.gz
gzip -dc backups/db-<时间戳>.db.gz > data/app.db
rm -f data/app.db-wal data/app.db-shm      # 必须删伴随文件，避免旧 WAL 污染
chown 1000:1000 data/app.db
docker compose start app
curl -s http://127.0.0.1:8000/api/health
```

### 7.2 回滚代码

- 用上一版源码包重新上传 `backend/app` 与 `frontend/dist`，再 `docker compose up -d --build`。
- 若数据库结构也变了，需**先**按 7.1 恢复数据库快照，**再**回滚代码（顺序不能反）。
- 已有的源码包：`2027广东专升本备考系统-完整源码-v0.2.0.zip`、`v0.3.0.zip`（v0.3.0 为多租户版）。

### 7.3 回滚 Nginx / 证书

```bash
nginx -t && systemctl reload nginx    # 配置改错先恢复配置再 reload
bash /opt/zb2027/deploy/gen_certs.sh <服务器公网IP> && systemctl reload nginx   # 重签证书
```

---

## 8. 备份与恢复指南

### 8.1 备份机制（两层）

1. **应用层**：`services/backup.py`，每次服务启动检查，一天最多一份，存 `data/backups/`，设置页可手动备份/下载。
2. **系统层**：`deploy/backup.sh`（cron 每天 03:30），用 `sqlite3 .backup` 生成一致性快照到 `backups/`，保留 30 天；周日额外打包 `data/uploads`（保留 8 周）。

> **关键**：WAL 模式下不要用 `cp` 复制 `app.db`——会拿到不一致状态。必须用 `sqlite3 .backup` 或 SQLite 的 `Connection.backup()` API。

### 8.2 手动备份

```bash
bash /opt/zb2027/deploy/backup.sh
# 或应用层：设置页 →「立即备份」
```

### 8.3 恢复步骤

见 §7.1。要点：停服务 → 解压快照覆盖 `app.db` → 删除 `-wal`/`-shm` → 修属主 → 启服务 → 健康检查。

### 8.4 验证备份完整性

```bash
gzip -dc backups/db-<时间戳>.db.gz > /tmp/check.db
sqlite3 /tmp/check.db "PRAGMA integrity_check;"    # 应输出 ok
sqlite3 /tmp/check.db "select count(*) from questions;"   # 核对题量
```

---

## 9. 证书与 HTTPS

- 无域名，用自签 CA + IP SAN（SAN = `IP:<服务器公网IP>`）。
- 根证书：约 10 年，设备装一次；服务器证书：约 200 天，到期前用 `gen_certs.sh` 轮换（**CA 不变，设备无需重装**）。
- 手机必须用 `https://<服务器公网IP>:8443` 打开，且安装根证书；用 `http://` 会被 Nginx 以 `400 The plain HTTP request was sent to HTTPS port` 拒绝（历史故障，已在 `docs/11` 记录）。
- 续期：`bash /opt/zb2027/deploy/gen_certs.sh <服务器公网IP> && systemctl reload nginx`。

---

## 10. 常用运维命令

```bash
# 容器
cd /opt/zb2027 && docker compose ps
docker compose logs -f app --tail 50
docker compose up -d --build             # 更新后重启
docker compose stop app / start app      # 停/起（恢复数据库时用）

# Nginx
nginx -t && systemctl reload nginx

# 备份
bash /opt/zb2027/deploy/backup.sh

# 防火墙 / 定时任务
ufw status
cat /etc/cron.d/zb2027-backup

# 健康检查
curl -s http://127.0.0.1:8000/api/health
curl -s -k https://<服务器公网IP>:8443/api/health    # 公网（-k 忽略自签）
```

**上传方式**（本机 → 服务器）：历史用过 paramiko 脚本（SFTP put）。接手者可用 `scp`、`rsync` 或任意 SFTP 工具，把打包好的 `app.tar.gz` / `dist.tar.gz` 上传后在服务器解包到对应目录。注意保持 `.env` 不被覆盖。

---

## 11. 部署历史与故障记录

- 详细五阶段部署记录：[docs/10-阿里云ECS部署评估报告.md](10-阿里云ECS部署评估报告.md)、[docs/11-阿里云ECS部署完成报告.md](11-阿里云ECS部署完成报告.md)。
- 多租户上线记录：[docs/12-多租户账号体系上线报告.md](12-多租户账号体系上线报告.md)。
- 已踩过的坑：Docker Hub 拉 `nginx` 超时（改用宿主 apt 装）、Ubuntu Nginx 不支持独立 `http2 on;`（改为 `listen 8443 ssl http2;`）、`.env` CRLF 导致 Cookie 票据带 `\r`（`sed -i 's/\r$//'` 修复）、手机误用 http（§9）。
- PWA / CloudBase 评估：[docs/09-CloudBase部署评估与迁移计划.md](09-CloudBase部署评估与迁移计划.md)（CloudBase 最终未采用，转阿里云 ECS）。
