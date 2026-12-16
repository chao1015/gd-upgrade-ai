# 11 · 阿里云 ECS 部署完成报告

> 部署日期：2026-12-16　服务器：阿里云 ECS 广州　Ubuntu 24.04.5　2 核 / 2GB（实际 1740MB）/ 40GB
> 公网 IP：`<服务器公网IP>`　**访问地址：https://<服务器公网IP>:8443**

---

## 1. 怎么用（第一步：给设备装根证书）

因为没买域名，HTTPS 用的是**自建根证书 + IP 证书**。手机/电脑第一次访问前要各装一次根证书（已放到本机桌面：`ZB2027-根证书-ca.cer`）：

| 设备 | 步骤 |
|---|---|
| **Windows** | 双击 `ZB2027-根证书-ca.cer` → 安装证书 → 选“本地计算机” → 把所有证书放入“**受信任的根证书颁发机构**” → 完成，重启浏览器 |
| **macOS** | 双击证书导入“钥匙串访问” → 系统 → 双击 `ZB2027 Personal Root CA` → 信任 → 始终信任 |
| **iPhone / iPad** | 把 `ca.cer` 发给手机（微信文件/邮件）→ 用 Safari 打开并允许下载描述文件 → 设置 → 通用 → VPN 与设备管理 → 安装 → 再到 **通用 → 关于本机 → 证书信任设置** 打开“完全信任” |
| **Android** | 把 `ca.cer` 存到手机 → 设置 → 安全/加密与凭据 → 更多安全设置 → 加密与凭据 → 安装证书 → **CA 证书** → 选文件安装（不同品牌路径略有差异） |
| **Firefox** | 独立证书库：设置 → 隐私与安全 → 证书 → 查看证书 → 证书颁发机构 → 导入 → 勾选信任 |

装好后打开 **https://<服务器公网IP>:8443**，用原来的 PIN 登录。手机浏览器菜单里选“添加到主屏幕”即可安装 PWA。

---

## 2. 最终架构

```
浏览器 ──HTTPS:8443──▶ 宿主 Nginx 1.24（TLS1.2/1.3 · gzip · 静态 dist · /api 反代 · 登录限速）
                              │
                              ▼  127.0.0.1:8000（仅回环，公网不可达）
                        Docker 容器 zb2027-app（uvicorn 单进程，非 root，限 640MB/1.5 核）
                              │
                              ▼
                  /opt/zb2027/data/app.db（SQLite WAL，宿主机卷挂载，持久化）
```

**与评估报告（docs/10）的一处偏差**：原计划 nginx 也跑容器，但该服务器访问 Docker Hub 被阻断，国内加速器拉取 `nginx:1.27-alpine` 反复超时。于是改为 **nginx 直接装在宿主机（apt 内网源，秒装）**，只让 app 跑容器；少一个容器也省内存。业务代码零改动。

| 项 | 实际值 |
|---|---|
| 应用镜像 | `zb2027-app:local`（python:3.12-slim + gcc，非 root 运行，含 HEALTHCHECK） |
| 容器内存 | 限制 640MB，实测稳态约 **127MB** |
| 整机内存 | 空闲时约 490MB / 1740MB，另配 **2GB swap**（swappiness=10） |
| 外网监听端口 | **仅 8443**（+ 22 SSH）；8000 只绑 `127.0.0.1`，公网直连被拒 |
| 前端 | `frontend/dist` 3.1MB，含 PWA manifest、sw.js、5 个图标 |

---

## 3. 服务器目录 `/opt/zb2027`

```
/opt/zb2027
├── backend/            # Dockerfile + app/ + requirements.txt + .env(600)
├── frontend/dist/      # 构建产物（含 manifest.webmanifest、sw.js、icons/）
├── deploy/
│   ├── nginx.conf      # → /etc/nginx/conf.d/zb2027.conf
│   ├── gen_certs.sh    # 证书签发/轮换脚本
│   ├── backup.sh       # 备份脚本
│   └── certs/          # ca.crt/.cer、server.crt/.key（ca.key 与 server.key 为 600）
├── data/app.db         # 业务库（挂载进容器，uid 1000）
├── logs/               # 备份日志等（挂载进容器）
├── backups/            # 每日快照（db-*.db.gz，保留 30 天）
└── docker-compose.yml
```

镜像构建时 apt 与 pip 均已换阿里云源；构建产物不含 `.env`、数据、日志。

---

## 4. 安全加固（第四阶段）

| 要求 | 状态 | 做法 |
|---|---|---|
| API Key 只存后端 | ✅ | 库中 2 个自定义模型密钥沿用 `SECRET_KEY` 加密；接口只回掩码 `sk-7****e1bd`；实测无完整密钥输出 |
| 数据库不暴露公网 | ✅ | SQLite 文件在宿主机卷内，无任何对外端口；app 只绑回环 |
| SSH 密钥登录 | ✅ | 新增 `zb` 用户（sudo），`root` 与 `zb` 均写入了 ed25519 公钥；`PasswordAuthentication no`、`PermitRootLogin prohibit-password`；实测密码登录被拒 |
| 安全组/防火墙 | ✅ | 宿主 `ufw` 已启用，默认拒绝入站，仅放行 `22/tcp`、`8443/tcp`（阿里云安全组仍需你确认只开了这两个） |
| 不提交密钥 | ✅ | `.gitignore` 排除 `backend/.env`、`deploy/certs/`、数据/日志；`backend/.dockerignore` 排除同样内容；`.env` 权限 600 |
| 其他 | ✅ | nginx 关 `server_tokens`；登录接口 `limit_req 20r/m`；加 `nosniff/Referrer-Policy/X-Frame-Options`；上传上限 25MB |

**待你处理**：root 和 zb 的密码都曾在聊天里出现（密码登录已关，但建议登录后执行 `passwd` 换新密码）。

---

## 5. 备份与恢复

- 定时任务：`/etc/cron.d/zb2027-backup`，每天 **03:30** 执行 `deploy/backup.sh` → `backups/db-YYYYmmdd-HHMMSS.db.gz`（SQLite `.backup` 一致性快照，保留 30 天）；周日附带打包 `data/uploads`（保留 8 周）。
- 已试跑一次：生成 `db-20261216-145902.db.gz`（604KB）。
- **恢复步骤**：
  ```bash
  cd /opt/zb2027
  docker compose stop app
  gzip -dc backups/db-20261216-145902.db.gz > data/app.db
  rm -f data/app.db-wal data/app.db-shm
  chown 1000:1000 data/app.db
  docker compose start app
  ```
- 另外应用自身仍保留原有“每日备份到 data/backups”逻辑，双保险。

---

## 6. 证书有效期与续期

- 服务器证书：**2026-12-16 → 2027-07-04**（200 天，SAN = `IP:<服务器公网IP>`）
- 根证书：**2026-12-16 → 2036-12-13**（10 年，设备只需装一次）
- 到期前执行下面命令即可轮换服务器证书（**CA 不变，手机不用重装**）：
  ```bash
  bash /opt/zb2027/deploy/gen_certs.sh <服务器公网IP> && systemctl reload nginx
  ```

---

## 7. 测试结果（第五阶段）

| 测试项 | 结果 |
|---|---|
| 服务器内部健康检查 `/api/health` | `{"status":"ok","db":"ok","gcc":true,"ai_configured":true}` |
| **公网 https://<服务器公网IP>:8443** | 200，约 **70ms**（本机到广州） |
| 公网访问 8000 端口 | 连接被拒（未暴露） |
| 带登录态接口（题库/仪表盘） | 200，经 nginx 约 **49–79ms**；题库总数 **2333**、28 张表、integrity_check=ok |
| AI 功能（真实调用） | `POST /api/ai/solve` 200，**20.5s** 返回结构化讲解（DeepSeek 自定义模型，`user-deepseek`）；重启后 `/probe` 返回 `ok:true 连接正常 136ms` |
| 错题本/学习记录接口 | `/api/stats/dashboard` 200 |
| 重启服务器后恢复 | `reboot` 后 Nginx、Docker、容器全部自动拉起并 healthy，数据 4.2MB 完整、备份文件仍在 |
| PWA 资产 | `/manifest.webmanifest` 200 `application/manifest+json`；`/sw.js` 200；`/icons/icon-192.png` 200 |
| 手机移动网络 / 电脑 / 平板浏览器实测 | **需要你装完根证书后亲自打开确认**（我这边只能从一台机器测） |

说明：`/api/health` 里 `frontend_built:false` 是容器内没有 dist 目录所致（静态文件由宿主 nginx 提供），属预期，不影响使用。

---

## 8. 常用运维命令

```bash
# 看容器状态 / 日志
cd /opt/zb2027 && docker compose ps && docker compose logs -f app --tail 50
# 更新代码后重启（先上传新代码到 /opt/zb2027/backend 等）
cd /opt/zb2027 && docker compose up -d --build
# nginx
nginx -t && systemctl reload nginx
# 手动备份
bash /opt/zb2027/deploy/backup.sh
# 看防火墙
ufw status
```

---

## 8.5 安装引导组件（2026-12-16 追加）

- 新增 `frontend/src/components/InstallPrompt.tsx`，在 `App.tsx` 中挂载（Gate 内部，登录后各页面均可见）。
- 行为：
  - 安卓 Chrome / Edge / 桌面 Chrome：捕获 `beforeinstallprompt`，底部浮条显示「安装」按钮，点击直接调起浏览器原生安装框；
  - iOS Safari：提示「点底部 分享按钮 → 添加到主屏幕」；
  - iOS 其他浏览器：提示改用 Safari 打开；
  - 微信内置浏览器：提示「点右上角 ··· → 在默认浏览器中打开」；
  - 已以独立窗口运行（已安装）时不显示；点「以后再说」后 7 天内不再出现（localStorage：`zb-install-dismissed-at`）；`appinstalled` 后记为已安装（`zb-installed`）。
- 已重新构建并上传 `frontend/dist`，SW 缓存版本更新为 `zb-pwa-9e2ecfeffe`。

## 8.6 管理员账号与访问统计（2026-12-16 追加）

**新增内容**
- 管理员账号：用户名 + 密码（PBKDF2 哈希存 `app_config["admin"]`），独立 Cookie `zb_admin`（HttpOnly / SameSite=Lax / 7 天），与 PIN 门票互不通用。
- 入口：`https://<服务器公网IP>:8443/admin`（独立于 PIN 门禁）。页面含：当前在线 / 今日设备 / 今日请求 / 最近 1 小时活跃 四张卡片、每日访问设备柱状图（7/14/31 天切换）、设备列表（设备标签、IP、请求数、首次/最近访问、在线状态，30 秒自动刷新，可切换显示脚本客户端）、修改管理员密码。
- 后端新增：
  - `app/models/misc.py`：`AccessLog`（表 `access_logs`，字段 ts / device_id / ip / ua / path / status，保留 180 天，启动时清理过期）。
  - `app/services/access_stats.py`：UA 解析（安卓/iPhone/Windows/macOS/Linux、Chrome/Firefox/Edge/Safari、微信与 App 内浏览器）、设备指纹（IP+UA 的 SHA1 前 12 位）、midware 记录与聚合统计。脚本类（`Mozilla/5.0` 以外的 UA，如 curl/python）单独归类，不计入设备数。
  - `app/core/security.py`：`set_admin / verify_admin / issue_admin_token / verify_admin_token`（管理员票据签名混入当前密码哈希，改密后旧票据立即失效）。
  - `app/api/v1/admin.py`：`GET /api/admin/status`、`POST /api/admin/login`（失败限流复用 8 次/5 分钟）、`POST /api/admin/logout`、`POST /api/admin/password`、`GET /api/admin/overview?days=7`。
  - `app/main.py`：`/api/admin/*` 由 admin 路由自行鉴权（pin_guard 放行）；新增访问日志中间件记录 `/api/*`（跳过 `/api/health`）。
  - 运维脚本：`backend/scripts/set_admin.py`（创建/重置/删除管理员，已 COPY 进镜像）、`backend/scripts/import_access_log.py`（导入 Nginx 日志，已执行一次导入 229 条）。
- 前端：新增 `frontend/src/pages/Admin.tsx`；`App.tsx` 改为 `GatedShell` 布局路由，`/admin` 在 Gate 之外。
- Nginx：新增 `location = /api/admin/login` 限速（与 PIN 登录共用 20r/m）。
- `.dockerignore`：放行 `scripts/set_admin.py` 与 `scripts/import_access_log.py` 进镜像。

**运维命令**
```bash
# 新建 / 重置管理员密码（交互输入，不在命令行留痕）
cd /opt/zb2027 && docker compose exec app python scripts/set_admin.py admin
# 删除管理员账号
cd /opt/zb2027 && docker compose exec app python scripts/set_admin.py admin --remove
# 本地（Windows）重置
cd backend && python scripts/set_admin.py admin
```

**已知口径**
- 设备 = IP + UA 指纹：同一台手机换网络（WiFi↔流量）或换成应用内浏览器打开，会算成不同设备；
- 今日 / 每日统计按服务器本地时区（Asia/Shanghai）切日；
- 访问记录只存时间、指纹、IP、UA、路径、状态码，不含请求体、回答与密钥。

## 9. 遗留 / 建议

1. 在阿里云控制台确认安全组入方向**只有 22 和 8443**（8443 可限定来源 IP 更安全）。
2. 登录服务器后 `passwd` 换掉 root 和 zb 的旧密码。
3. 2027-07-04 前续签服务器证书（见第 6 节）。
4. 手机端装好根证书后，用移动网络打开一次 `https://<服务器公网IP>:8443`，登录、做一道题、调一次 AI、再加到主屏幕，即可完成最后的真机验收。
5. 将来如有域名并完成备案，把 nginx 的 8443 改成 443、换成正式证书即可，前端无需改动。
