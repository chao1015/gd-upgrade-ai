# 10 阿里云 ECS 部署评估报告（第一阶段）

> 目标服务器：阿里云 ECS · Ubuntu 24.04 · 2 核 2GB · 40GB 盘 · 广州 · 公网 IPv4 · 3Mbps 带宽
> 评估日期：2026-12-16　状态：**仅评估，未改代码、未迁移数据、未连接服务器**
> 说明：本文取代 `docs/09-CloudBase部署评估与迁移计划.md` 作为部署主线（09 保留作备选记录，不删除）。

---

## 一、结论摘要

| 问题 | 结论 |
|---|---|
| 现有架构能否直接上云 | **能，且不需要推倒重写**。前后端同源单体：FastAPI 同时提供 `/api` 与前端静态文件，天然适合单机 Docker 部署 |
| 项目是否支持 Docker | **暂不支持**：仓库内没有 `Dockerfile` / `docker-compose.yml` / `.dockerignore`，第二阶段需新增（纯增量，不改业务代码） |
| 2GB 内存是否够 | **够**。稳态内存约 350–500MB（含 Docker 守护进程），建议加 2GB swap 兜底；只要不在服务器上装本地 OCR（onnxruntime）和跑前端构建，就很宽裕 |
| 3Mbps 带宽是否够 | **够**。前端构建产物仅 3.1MB，gzip 后首屏约 1MB 以内；AI 为 JSON 响应非流式，文字流量很小 |
| 数据能否完整搬过去 | **能**。SQLite 用 `sqlite3.backup()` 出一致性快照再上传；上传目录为空；数据库里的 2 个自定义模型 API Key 用 `SECRET_KEY` 派生密钥加密，**必须原样沿用 SECRET_KEY** |
| 当前主要缺口 | ① 无 Docker 化配置 ② 无 PWA（缺 manifest、图标、Service Worker、apple 元信息）③ HTTPS 需要域名（广州机房还涉及 ICP 备案，见第七节）④ 尚缺服务器 SSH 信息与域名 |

---

## 二、项目现状盘点（只读检查结果）

### 2.1 目录与体量

```
项目根/
├── backend/            # FastAPI 后端（约 11MB，含数据与备份）
│   ├── app/            # api/(15 模块) core/ db/ models/ schemas/ services/ utils/
│   ├── data/           # app.db + wal/shm、uploads/、backups/
│   ├── logs/           # uvicorn 日志
│   ├── scripts/        # import_cs_bank.py / reset_pin.py / seed_demo.py
│   ├── tests/          # pytest
│   ├── .env            # 真实配置（含 SECRET_KEY）——绝不可提交/打进镜像
│   ├── .env.example
│   ├── requirements.txt
│   └── serve_daemon.py # 本机计划任务用的无窗口启动器（服务器上不用）
├── frontend/           # React 18 + TS + Vite 5
│   ├── src/            # 16 个页面 + components/ + stores/ + api/ + styles/
│   ├── dist/           # 已构建产物 3.1MB（index.html + assets/）
│   └── package.json
├── datasets/           # 题库原始 CSV
├── docs/               # 文档（00–09）
└── 启动脚本 / 交付 zip 等
```

### 2.2 技术栈与运行方式

- **后端**：FastAPI + uvicorn + SQLAlchemy + Pydantic Settings；Python 3.13（本机）
- **依赖清单**（`requirements.txt`）：`fastapi`、`uvicorn[standard]`、`SQLAlchemy`、`pydantic`、`pydantic-settings`、`python-multipart`、`httpx`、`pytest`、`segno`、`cryptography`、`openpyxl`
- **接口**：`backend/app/api/v1/` 共 15 个模块、**123 个路由**；`/api/health` 供探活
- **测试**：`backend/tests/` 共 **73 个** pytest 用例
- **前端**：React 18 + TypeScript + Vite 5 + Tailwind + zustand + ECharts + KaTeX/react-markdown；**API 全部走相对路径 `/api`（同源）**，16 个页面
- **后端同时托管前端**：`app/main.py` 把 `frontend/dist/assets` 挂到 `/assets`，其余非 `api/` 路径回落到 `index.html`（SPA 路由）；**这意味着只要保留“同源”，前端几乎不需要为部署改代码**

### 2.3 数据库与数据

- SQLite 单文件 `backend/data/app.db`，WAL 模式（`journal_mode=WAL`、`timeout=15`，适配多设备并发写）
- 实测规模：**28 张表**，`app.db` 2.0MB + `app.db-wal` 2.4MB；`PRAGMA integrity_check` = **ok**
- 关键数据：`questions` **2333** 题、`knowledge_nodes` 知识点树、`plans` 3 条计划、`mistakes` 3 条、`ai_custom_models` **2 个**（API Key 密文，密钥由 `SECRET_KEY` 经 HKDF 派生）
- 既有自动备份：`backend/data/backups/` 下 4 份快照（启动时满 24 小时自动做一份，自动留 7 份、手动留 20 份）
- `data/uploads/` 为空、`attachments` 表 0 行 → **当前没有需要迁移的二进制资料**，但目录结构要保留
- `data/demo-s4.db*` 是演示/测试产物，**不迁移**
- 鉴权：PIN 存数据库（PBKDF2），会话 Cookie `zb_session`（HttpOnly / SameSite=Lax / HTTPS 时自动加 Secure，已正确读取 `X-Forwarded-Proto`）；除 `/api/health`、`/api/auth/status`、`/api/auth/login` 外全部校验
- CORS 仅放行 `localhost:5173`，同源部署下无影响

### 2.4 外部依赖与可选能力

| 能力 | 依赖 | 部署处理建议 |
|---|---|---|
| AI 解题 / 追问 | `httpx` 调第三方 OpenAI 兼容 / Anthropic 接口，超时 90s，**非流式 JSON** | 服务器可直连外网即可；Nginx 超时需 > 120s |
| 图片识题（视觉模型） | 走第三方视觉模型，无需本地依赖 | 推荐主用这个 |
| 本地 OCR 兜底 | `Pillow`、`numpy`、`rapidocr`（**均不在 requirements.txt**，代码里是可选导入，缺了自动降级） | **2GB 服务器不建议装**（onnxruntime 吃内存）；缺了只影响“无视觉模型时”的兜底 |
| C 语言判题 | 本机 `gcc` 子进程编译运行（`code` 题型） | 可装 `gcc`（约 100MB 磁盘，按需启动），不装则编程题判分不可用；当前题库以选择题/简答为主 |
| 每日备份 | 写 `backend/data/backups/` | 容器内挂载可写卷即可，现有逻辑不用改 |

### 2.5 安全现状（部署时要保持/加固的点）

- **密钥**：`backend/.env` 里 `SECRET_KEY` 已设置（64 位十六进制）；`AI_API_KEY` / `AI_MODELS` / `DEEPSEEK_API_KEY` / `DASHSCOPE_API_KEY` 当前为空 → AI 目前靠网页里导入的自定义模型（密文在库）
- 上传体量：`backend/` 约 11MB、`frontend/dist` 3.1MB、`docs` 2.6MB、`datasets` 416KB；`frontend/` 整体 157MB 但其中约 154MB 是 `node_modules`，**不上传**；`data/uploads` 为 0 字节
- **无 `.git` 目录、无 `.gitignore`**：目前不存在提交泄露问题；第二阶段新增 Docker 文件时应一并加 `.gitignore` 与 `.dockerignore`，把 `.env`、`data/`、`logs/`、`node_modules/` 排除
- 交付 zip 内含 `backend/.env`（此前已提示，不要外发）

---

## 三、Docker 支持检查

| 项 | 现状 | 处理 |
|---|---|---|
| `Dockerfile` | 无 | 第二阶段新增 `backend/Dockerfile`（python slim 基础镜像 + requirements + app 代码） |
| `docker-compose.yml` | 无 | 新增 `docker-compose.yml`：`app` + `nginx`（+ 可选 `certbot`） |
| `.dockerignore` | 无 | 新增：排除 `data/`、`logs/`、`__pycache__`、`.pytest_cache`、`.env`、`tests/` 等 |
| 前端构建 | 已有 `frontend/dist`（3.1MB） | **不在服务器上跑 npm build**（省内存）。本地已构建好，上传 `dist` 由 Nginx 直接托管或挂给容器；以后改前端再在本地构建后上传 |
| 持久化 | 需挂载 `/app/data`、`/app/logs` | Compose 里用 host bind mount 到 `/opt/zb2027/data`（方便直接备份、查看） |

**结论**：Docker 化是“加文件”级别的工作，不改任何业务代码；`serve_daemon.py`、`.bat`、计划任务这些 Windows 本地托管方式在服务器上不启用。

---

## 四、2GB 内存可行性评估

### 4.1 稳态内存预算（估算）

| 组件 | 预计常驻内存 | 说明 |
|---|---|---|
| Docker daemon + containerd | 100–150MB | 系统级 |
| `app` 容器（uvicorn 单 worker + FastAPI + SQLAlchemy） | 120–200MB | 单用户，无需多 worker |
| `nginx` 容器（或宿主机 nginx） | 10–20MB | 静态 + 反代 |
| SQLite | 随 `app` 进程 | 无需独立内存 |
| 系统 + sshd + 日志等 | 150–250MB | Ubuntu 24.04 最小化 |
| **合计（不含 AI 调用峰值）** | **约 400–600MB** | 占 2GB 的 20%–30% |
| AI 请求峰值（httpx 并发 1–3 个，90s 超时） | +50–100MB | 个人使用几乎不可能同时很多并发 |
| 本地 OCR（如安装） | +250–450MB | **不建议装**，用视觉模型替代 |
| 服务器上跑 npm build（如这么做） | +500–1000MB 瞬时 | **避免**，用本地 dist |

### 4.2 建议措施

1. **加 2GB swap**（40GB 盘很充裕）：`fallocate -l 2G /swapfile` + 写入 `/etc/fstab`，防止偶发峰值 OOM。
2. 容器设置内存上限（compose `deploy.resources.limits.memory: 512m` 给 app），出问题只影响容器不会拖垮整机。
3. uvicorn **单 worker**（别加 `--workers 4`），单用户场景足够。
4. 不装 `rapidocr`/`onnxruntime`/`torch`；需要识题时在网页里配视觉模型（通义千问 VL 等）即可。
5. 日志做轮转（docker `json-file` 限制 `max-size=10m, max-file=3`），避免 40GB 盘被日志慢慢吃掉。

**结论：2 核 2GB 完全可行，且余量充足。**

---

## 五、目标部署架构（方案 A · 推荐）

```
                 手机 / 电脑 / 平板（HTTPS，同源）
                          │  443（+80 跳转/证书续期）
            ┌─────────────▼─────────────┐
            │  阿里云 ECS 广州  Ubuntu 24.04 │
            │  安全组：仅 22 / 80 / 443      │
            │  ┌───────────────────────┐  │
            │  │ Nginx（容器或宿主机）     │  │  TLS 终止、gzip、
            │  │  /  → frontend/dist      │  │  静态缓存、反代 /api
            │  │  /api/ → app:8000        │  │
            │  └─────────┬─────────────┘  │
            │  ┌─────────▼─────────────┐  │
            │  │ app 容器（FastAPI）      │  │  uvicorn 单 worker
            │  │  /app/data ← 宿主机卷     │  │  SQLite (WAL)
            │  │  /app/logs ← 宿主机卷     │  │  backups/
            │  └───────────────────────┘  │
            └──────────────┬──────────────┘
                           │ 出站 HTTPS
                   第三方 AI API（DeepSeek / 通义等）
```

- **同源保持不变**：浏览器只访问 `https://你的域名`；`/api/*` 反代到容器内 8000 端口；**容器端口只绑定 `127.0.0.1`（或仅 Docker 内网），不对外暴露**
- 前端 `dist` 两种托管都行：① Nginx 直接读 `frontend/dist` ② 继续由 FastAPI 托管、Nginx 全量反代。**推荐 ①**（静态文件走 Nginx 更快、也方便给 manifest/sw 配缓存头）；两者都不改业务代码
- **SQLite 保持不动**：单用户、2333 题、WAL 已为多设备并发做准备；容器重启挂回同一个 `data/` 目录即恢复
- 系统层用 `docker compose` + `restart: unless-stopped`，服务器重启后自动拉起；再配 systemd（Docker 自启已足够）

---

## 六、数据迁移与持久化、备份计划

### 6.1 迁移（可回滚，不动源）

1. 在**当前机器**用只读方式生成一致性快照：`python -c "import sqlite3; src=sqlite3.connect('backend/data/app.db'); dst=sqlite3.connect('app-migrate.db'); src.backup(dst)"`
2. 校验快照：`PRAGMA integrity_check` + 各表行数（questions=2333 等）与源库一致
3. 上传 `app-migrate.db` → 服务器 `/opt/zb2027/data/app.db`；`uploads/` 空目录一并建好；旧快照按需带 1 份作对照（其余不带，减少上传量）
4. **`backend/.env` 整份上传（chmod 600），`SECRET_KEY` 保持原值** —— 否则库里 2 个自定义模型的加密 Key 解不开，需要重新导入
5. 本地原库**保持不动**，验证服务器读写正常、连续用几天没问题后再决定本地是否退役
6. 首次启动前，先在服务器上把该库再备份一份 `app.db.pre-deploy`

### 6.2 持久化

- `/opt/zb2027/data` → 容器 `/app/data`（`restart` 不丢）；`/opt/zb2027/logs` → `/app/logs`
- 备份目录 `/opt/zb2027/data/backups` 沿用现有自动快照逻辑（不额外改代码）

### 6.3 自动备份（新增 cron，不影响现有逻辑）

- 每天 03:30：用 `sqlite3` 的 `backup()` 或 `sqlite3 app.db ".backup ..."` 生成快照 → gzip → 放 `/opt/zb2027/backups/`，保留最近 30 天；每周留 1 份“周档”保留 3 个月
- 每次部署/升级前手动留一份 `pre-xxx` 快照
- 可选（免费）：每周把最新备份 `scp` 回你的电脑一份，实现异地双份

---

## 七、HTTPS、域名与备案（需要你先决策）

这是当前**唯一卡住第二阶段的硬约束**：

1. **HTTPS 必须有域名**：Let's Encrypt 不给纯 IP 签证书；PWA 安装又**必须 HTTPS**（`localhost` 除外）。
2. **阿里云广州属于中国内地节点**：域名解析到内地 ECS 后，走 80/443 端口的 HTTP(S) 访问需要域名完成 **ICP 备案**，否则会被阿里云拦截（提示未备案）。备案免费但通常要 1–3 周（需域名实名、提交资料、管局审核）。非标准端口（如 8443）通常能绕过 80/443 拦截，但体验和 Let's Encrypt 默认验证都会受影响。
3. 可选路线（都不额外花钱，你选一个）：

| 方案 | 做法 | 优点 | 缺点 |
|---|---|---|---|
| **A. 自有域名 + 备案 + Let's Encrypt** | 域名解析到 ECS，按阿里云流程备案，certbot 自动续期 | 最稳、最正式、HTTPS 标准 443 | 要等备案；需要你有一个域名 |
| **B. 自有域名 + DNS 验证证书 + 非标端口** | 不等备案，用 DNS-01 拿证书，监听 8443 | 馬上能用 | 要带端口访问；备案期间不算合规长期方案 |
| **C. Cloudflare Tunnel（零成本）** | 域名托管 Cloudflare，`cloudflared` 连到本机 8000，边缘 HTTPS | 不需要 80/443 与备案即可访问，HTTPS 自动 | 依赖第三方；域名仍需在 CF 托管；国内速度一般 |
| **D. 先 IP + 自签证书** | 直接 `https://IP:8443` 自签 | 零准备 | 浏览器告警、**PWA 无法安装**，不推荐作为最终态 |

> 我的建议：**有域名 → A/B**；没有域名且想马上用 → 先把网站按 A 的 Nginx 配置好、临时用 C 或 D 过渡，之后备案完成切到 443。

---

## 八、PWA 现状与改造清单（第三阶段）

### 8.1 现状

| 项 | 现状 |
|---|---|
| `manifest.json` / `manifest.webmanifest` | **无** |
| Service Worker | **无**（`frontend/` 下无 `public/` 目录，无 `sw.js`） |
| 图标 | **无** 192/512/maskable 图标，无 `apple-touch-icon`，无 favicon |
| `index.html` | 已有 `<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">`、`theme-color=#fbfbfa`、`lang="zh-CN"`；缺 `apple-mobile-web-app-capable`、`apple-mobile-web-app-status-bar-style`、`manifest` link |
| 移动适配 | 16 个文件用 Tailwind 响应式类；未发现 `env(safe-area-inset-*)` 适配（刘海屏安装成独立窗后需要补内边距）；无 `100dvh` 处理 |

### 8.2 改造内容（纯增量，不改业务逻辑）

1. **`manifest.webmanifest`**：`name`「2027 广东专升本 AI 备考」、`short_name`「专升本备考」、`start_url: "/"`、`scope: "/"`、`display: "standalone"`、`orientation: "portrait"`、`background_color / theme_color: "#fbfbfa"`、icons（192、512、`purpose: "maskable"` 各一份）
2. **图标三件套**：192×192、512×512、maskable 512×512（可基于现有品牌色生成）；外加 `apple-touch-icon` 180×180 与 `favicon`
3. **Service Worker**（两种做法，推荐第一种）：
   - 用 `vite-plugin-pwa`（Workbox）：预缓存 `index.html` + 带 hash 的 `assets/*`（含 KaTeX 字体），`/api/*` 一律 **NetworkOnly 不缓存**（学习记录、错题是私人数据，绝不落 Cache Storage）；导航请求 fallback 到 `index.html`
   - 或手写 `sw.js`：安装时预缓存壳，`fetch` 时静态资源 cache-first、`/api` network-only、其余 network-first
   - 策略：`skipWaiting` + `clientsClaim` 并给用户“新版本已就绪，点击刷新”提示；更新后的旧缓存清理
4. **index.html 补充**：`<link rel="manifest">`、`apple-mobile-web-app-capable`、`apple-mobile-web-app-title`、`apple-touch-icon`
5. **样式**：在容器顶部加 `padding: env(safe-area-inset-top/right/bottom/left)` 适配；弹窗/底部栏避开安全区
6. **验证**：Chrome DevTools → Application → Manifest/Service Workers；Android Chrome「安装应用」；iOS Safari「添加到主屏幕」；离线打开壳；Lighthouse PWA 检查

> 注意：Service Worker 只在 HTTPS（或 localhost）下生效，所以第七节的证书是 PWA 的前置条件。

---

## 九、安全加固清单（第四阶段）

| 项 | 现状 | 计划 |
|---|---|---|
| API Key 只在后端 | ✅ `.env` + 数据库密文；前端仅显示掩码 | 保持；`.env` 不进镜像、不进 git，容器 `chmod 600`，`docker inspect` 不打印 env |
| 数据库不暴露公网 | ✅ SQLite 文件，无网络端口 | 容器不 map 8000 到 `0.0.0.0`，只绑 `127.0.0.1:8000` 给 Nginx；安全组不放 8000 |
| 安全组 | 待配置 | 入方向只开 **22 / 80 / 443**（22 建议限制来源为常用 IP 或改密钥后关闭密码登录） |
| SSH 密钥登录 | 待做 | 上传你的公钥 → 验证登录 → sshd 关闭 `PasswordAuthentication`、`PermitRootLogin no`（用普通用户 + sudo） |
| Cookie | ✅ HttpOnly + SameSite + Secure(https) | Nginx 必设 `X-Forwarded-Proto $scheme` 与 `X-Forwarded-For`；`proxy_set_header Host $host` |
| 登录防爆破 | 现状未知（未细查） | 可选安装 fail2ban（免费）；Nginx 对 `/api/auth/login` 做 limit_req 限速，低内存开销 |
| Secrets 不进 Git | ⚠️ 无 `.git`、无 `.gitignore` | 新增 `.gitignore` + `.dockerignore` 排除 `.env`、`data/`、`logs/`、`*.db`、`node_modules/`；镜像里不 `COPY .env` |
| 依赖与系统更新 | — | `unattended-upgrades` 安全更新（可选）；Docker 镜像固定 tag 不用 latest |

---

## 十、分阶段计划（待你确认后执行）

### 第一阶段：检查 ✅ 本报告完成
### 第二阶段：部署（需要先拿到：ECS 公网 IP、SSH 用户名/密钥或密码、域名决策）
1. SSH 登录，确认系统信息、磁盘、内存、swap、时区
2. 新建普通用户 `zb`，配好 SSH 公钥，处理安全组（只留 22/80/443，**这一步会改云控制台，需你确认**）
3. 安装 Docker Engine + Docker Compose 插件（Ubuntu 24.04 官方源；国内镜像加速按需配置）
4. 新增 `backend/Dockerfile`、`frontend/Dockerfile`（或静态拷贝）、`docker-compose.yml`、`.dockerignore`、`.gitignore`、`deploy/nginx.conf`、`deploy/backup.sh`（**新增文件，不改业务代码**）
5. 上传：`backend/`（不含 `.env`→单独传）、`frontend/dist/`、一致性数据库快照
6. 服务器上 `docker compose up -d`；配置 Nginx、证书（按第七节选定方案）、HTTPS 跳转
7. 配置 cron 自动备份 + 每日快照
8. 冒烟测试：`/api/health`、登录、题目列表、错题本、AI 调用

### 第三阶段：PWA 改造（第二或第三阶段之间可并行准备图标/清单）
- 按第八节落地 manifest、图标、SW、meta、安全区适配；本地构建后上传验证

### 第四阶段：安全加固
- 按第九节逐项验证并回填结果

### 第五阶段：测试
- 手机 4G/5G 流量访问、电脑浏览器、平板；登录 PIN；AI 解题/追问/图片识题；错题本与学习记录写入；`docker compose restart` 与整机重启后的数据恢复；浏览器安装 PWA 到桌面
- 测试报告写入 `docs/11-阿里云部署测试报告.md`

---

## 十一、需要你确认/提供的事项（确认后我再动手）

1. **ECS 连接信息**：公网 IP、SSH 用户名（root 还是 ubuntu）、认证方式（密钥 or 密码）——用于第二阶段登录
2. **域名与 HTTPS 路线**：有没有域名？选第七节 A/B/C/D 哪条？（建议 A 或 B）
3. **数据迁移确认**：同意把本地 `data/app.db` 的一致性快照 + `backend/.env` 上传到服务器（**本地原库保留不删、可回滚**）
4. **AI 配置方式**：`.env` 里的 `AI_API_KEY` 仍留空（沿用库里 2 个自定义模型，需保持 `SECRET_KEY`）还是由你在服务器 `.env` 里填写 DeepSeek/通义 key
5. **是否安装 gcc**（编程题判题需要，约 100MB 磁盘；不装不影响其他功能）；**不安装** rapidocr/本地 OCR
6. **SSH 加固范围**：是否允许我关闭密码登录、改用密钥 + 普通用户？（需先确保密钥能登）
7. **管理口令**：当前 PIN 是你本地在用的那个，迁移后沿用，没问题吧？

---

### 附：本次检查确认的“不动清单”

- ❌ 未修改任何代码文件
- ❌ 未修改/删除 `backend/data/app.db` 及备份（统计是在临时副本上进行的，副本已删除）
- ❌ 未连接任何服务器、未登录云控制台、未产生任何费用
- ✅ 仅新增本报告文件
