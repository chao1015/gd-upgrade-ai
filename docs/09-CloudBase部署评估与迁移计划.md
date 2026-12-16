# 09 · 腾讯云 CloudBase 部署评估与迁移计划

> 检查日期：2026-12-16
> 范围：现有「2027 广东专升本 AI 智能备考系统」全量技术盘点 + 腾讯云 CloudBase（免费体验版）迁移可行性研究
> 约束：本报告只做检查与规划，**未修改任何业务代码、未执行部署、未购买/开通任何收费资源、未改动数据库**

---

## 0. 结论摘要（先看这里）

1. **项目现状**：单进程 FastAPI 单体（同时托管 React 前端构建产物）+ SQLite 本地文件 + 本机 gcc 判题 + 可选的本地 OCR，是为「单机/局域网常驻」设计的，**不是为 Serverless 设计的**。数据库共 28 张表、2333 道题（政治 937 + 计算机 1396，其中包含你刚导入的 102 道简答题）、85 个知识点，SQLite 主文件约 2 MB（含 WAL 约 4.5 MB）。
2. **CloudBase 环境检查**：本会话**尚未安装「腾讯云 CloudBase」连接器**，本机也没有 CloudBase CLI（tcb/cloudbase）、没有腾讯云凭据环境变量、项目里也没有 `cloudbaserc.json` 或 `.workbuddy/applications.yaml` 绑定记录。→ **账号里那个免费体验版环境的真实环境 ID、地域、到期时间、资源点余额、已有资源清单我目前读不到**，需要你点一下连接器授权（或提供控制台截图），我再补全第 2 部分的实测数据。报告里的套餐/配额规则来自腾讯云官方文档（2026-11/12 版）。
3. **能否直接部署**：**不能“原样直接跑”**，但**不需要推倒重写**。真正要改的只有部署层 4 件事：
   - SQLite 文件 → CloudBase 托管 MySQL/PostgreSQL；
   - 新增一个 Dockerfile 上云托管（云函数免费版 3 秒超时 / 256 MB 内存，跑不了 AI 长请求）；
   - 本地磁盘每日备份在容器里没有持久盘 → 改为导出/云存储；
   - `SECRET_KEY` 必须原样作为环境变量带上，否则库里 2 个自定义模型的密钥解不开。
   前端 `dist`（3.1 MB）可直接托管；其余业务代码（路由、SQLAlchemy 模型、AI 服务、PWA 适配）基本不动。
4. **推荐路线**：**方案 A · 单服务云托管**——FastAPI 继续同时托管前端（保持同源，Cookie/CORS 零改动）+ CloudBase MySQL/PostgreSQL + 云托管「低成本模式」（0.25 核 0.5 GB，无流量 30 分钟缩容到 0）。前端静态托管拆分（方案 B）更省流量点，但会引入跨域 Cookie 问题，建议后置。
5. **免费额度**：免费体验版 **3000 资源点/月**（1000 点 ≈ 1 元）、有效期 6 个月、**用完即停、不支持按量付费和资源包**。容器按 0.25 核 0.5 GB 折算约 **30 点/小时**：每天活跃 1 小时 ≈ 900 点/月，2 小时 ≈ 1800 点/月，3 小时 ≈ 2700 点/月，7×24 常驻 4 天多就烧完。**个人每天 1～2 小时够用但偏紧；多人使用不够，需要个人版**。
6. **6 个月后**：不续费/不升级 → 环境停服隔离后销毁（**数据要提前导出**）。升级个人版 **¥19.9/月（限时价，刊例 ¥39.9/月）含 40,000 点/月**，个人使用足够；标准版 ¥199/月（330,000 点）。另外要留意官方活动页写的「到期前 1 个月内可参与社交分享活动 0 元续期 6 个月（活动有效期至 2026-12-30）」——属于活动，不是长期承诺。AI 模型费用走你自己的 API Key，不含在 CloudBase 内。
7. **PWA**：项目是教科书式的可 PWA 化 SPA（同源 API + 已做移动端适配 + 已有 `viewport-fit=cover` 和 `theme-color`）。目前**缺 manifest、Service Worker、图标**三样。用 `vite-plugin-pwa` 补三处即可：manifest + 图标、SW（壳缓存 + `/api` 直连不缓存）、安装引导/更新提示。需要 HTTPS 环境（CloudBase 默认域名天然有）。

---

## 1. 项目技术架构检查

### 1.1 总览

```
┌────────────────────────────────────────────────────────────┐
│  浏览器 / 手机（React 18 + TypeScript + Vite 5 SPA）         │
│  · 16 个页面，BrowserRouter，zustand 状态，ECharts / KaTeX   │
│  · API 基地址 /api（相对路径，同源）                          │
└───────────────────────────┬────────────────────────────────┘
                            │ HTTP（同源，默认无 CORS）
┌───────────────────────────▼────────────────────────────────┐
│  FastAPI 0.168 / Python 3.13 / uvicorn 0.57（单进程 :8000）  │
│  · 15 个路由模块 / 约 123 个 /api 端点                        │
│  · 中间件：PIN 门禁（除 health/auth 外全部 /api 验票）         │
│  · 托管 frontend/dist 静态资源 + SPA fallback                │
├───────────────┬───────────────┬───────────────┬─────────────┤
│ SQLAlchemy 2  │ AI 服务层      │ 判题           │ 其他服务     │
│ SQLite WAL    │ 默认/备用/视觉  │ 本机 gcc 编译  │ OCR(可选)    │
│ data/app.db   │ OpenAI 兼容 /  │ 运行 C 用例    │ 备份/计划/    │
│ 28 张表        │ Anthropic     │ 超时+黑名单    │ 复习/单词/统计│
└───────┬───────┴───────┬───────┴───────┬───────┴──────┬──────┘
        │               │               │              │
   data/app.db    external API      gcc 16.2      data/backups
   data/uploads   (DeepSeek 等)     (MinGW)       (每日快照)
```

### 1.2 后端清单

| 项目 | 现状 |
|---|---|
| 框架 | FastAPI 0.168 + uvicorn 0.57，Python 3.13 |
| ORM | SQLAlchemy 2.1，Pydantic 2.14 / pydantic-settings |
| 数据库 | SQLite（`sqlite:///backend/data/app.db`，WAL + 15s 锁等待 + 外键 ON） |
| 结构迁移 | `init_db()`：`create_all` 建新表 + `db/migrate.py` 手写清单（`ADDED_COLUMNS` 用 `ALTER TABLE ... ADD COLUMN`，`ADDED_INDEXES` 用 `CREATE INDEX IF NOT EXISTS`）——**带 SQLite 方言**（`JSON`/`DATETIME` 类型名、`IF NOT EXISTS` 语法） |
| 路由模块（15） | `ai`(15) `auth`(5) `exams`(10) `knowledge`(5) `mistakes`(5) `plans`(11) `practice`(7) `questions`(9) `review`(4) `stats`(2) `study`(4) `subjects`(5) `system`(9) `vocab`(32) |
| 服务层 | `ai.py`（多模型、降级链、额度/费用）、`ai_custom.py`、`secret_store.py`（Fernet+HKDF）、`ai_prompts.py`（分科目提示词）、`ocr_local.py`（RapidOCR，可选）、`grading.py`、`exam_service.py`、`planner.py`、`review.py`、`vocab_srs.py`、`vocab_import.py`、`backup.py` |
| 工具 | `utils/code_runner.py`（**调用本机 `gcc` 子进程**编译运行 C 代码，2s 超时 + 危险调用黑名单）、`utils/question_import.py`（CSV/XLSX 解析） |
| 静态托管 | `main.py`：挂载 `frontend/dist/assets`，其余路径回退 `index.html` |
| 依赖清单 | `requirements.txt`：fastapi / uvicorn[standard] / SQLAlchemy / pydantic / pydantic-settings / python-multipart / httpx / pytest / segno / cryptography / openpyxl。**注意：OCR 用的 `rapidocr`、`Pillow`、`numpy` 不在 requirements.txt 里**（本机另装，属可选增强） |

### 1.3 前端清单

| 项目 | 现状 |
|---|---|
| 技术栈 | React 18.3 + TypeScript 5.6 + Vite 5.4 + Tailwind 3.4 + zustand 4.5 |
| 依赖 | echarts、katex + react-markdown/remark-gfm/rehype-katex、react-router-dom 6 |
| 页面（16） | Dashboard、Plan、Knowledge、Questions、AiOcr、Practice、Exam、Mistakes、Review、Stats、Settings、Vocab、VocabStudy、VocabMistakes、VocabStats（+ 路由 `/ai/ocr`、`/vocab/*`） |
| 入口 | `src/main.tsx`：BrowserRouter；`index.html` 已有 `viewport-fit=cover`、`theme-color #fbfbfa`，标题「专升本 AI 备考系统」 |
| API 访问 | `src/api/client.ts`：`const BASE='/api'` 相对路径；401 时派发 `zb:unauthorized` 事件由门禁页接管 |
| 构建产物 | `frontend/dist` 3.1 MB（含 KaTeX 字体 woff/woff2/ttf 多份） |
| PWA 现状 | **无** manifest、无 Service Worker、无图标（public 目录也没有）、无 apple-touch-icon / apple-mobile-web-app-capable |

### 1.4 数据与本地状态

| 数据 | 位置/规模 | 迁移关注点 |
|---|---|---|
| 主库 | `backend/data/app.db` 2.0 MB（WAL 另约 2.4 MB） | 需完整一致性快照（`backup` 服务用 `sqlite3.backup()` 正确处理 WAL） |
| 业务数据 | 科目 4、题目 2333、知识点 85、题目-知识点关联 2333、练习会话 6 / 练习项 60、错题 2、复习项 3、计划 2 / 任务 3、学习会话 1 | 迁移后按这些行数对账（注意：数字会随你继续使用变化） |
| 英语单词 | `vocab_books` 1 本，其余单词表当前 0 行 | — |
| AI | `ai_threads` 2、`ai_messages` 4、`ai_usage_logs` 3、`ai_custom_models` **2**（API Key 为 Fernet 密文，依赖 `SECRET_KEY` 解密） | **必须沿用原 `SECRET_KEY`**，否则 2 个自定义模型密钥作废需重导 |
| 配置 | `app_config` 5 条：`security`（PIN 哈希+盐）、`exam`、`goal`、`grading`、`ai` | 与业务表一起迁移 |
| 备份 | `data/backups/app-*.db`，启动时超 24h 自动快照，自动留 7 份 / 手动留 20 份 | 容器本地盘无持久化，需改方案 |
| 文件上传 | `data/uploads` 为空，`attachments` 表 0 行；OCR 图片、导入文件都在内存处理 | **初期不需要对象存储** |
| 代码提交 | `code_submissions` 0 行；题库中 `code` 题型 0 题 | 判题功能有代码但当前无题使用 |

### 1.5 鉴权与安全现状

- 访问口令：PIN 用 PBKDF2-SHA256（12 万轮）+ 随机盐存 `app_config.security`，不存明文；会话为 HMAC 签名的时间戳，Cookie `zb_session`（HttpOnly、SameSite=Lax、HTTPS 下 Secure、30 天），**重启不掉线**。
- 门禁：口令启用时，除 `/api/health`、`/api/auth/status`、`/api/auth/login` 外所有 `/api/*` 均需有效 Cookie；静态资源放行（页面内无学习数据）。
- CORS：仅放行 `http://localhost:5173`、`http://127.0.0.1:5173`（开发用，生产靠同源）。
- 密钥：`backend/.env` 里 `SECRET_KEY`、`AI_API_KEY`、`ACCESS_PIN` 等；`config.py` 首次启动会生成随机 `SECRET_KEY` 并写回 `.env`（**云端环境变量里必须显式给出，否则每次冷启动都会变，导致会话全失效 + 自定义模型密钥解不开**）。
- 安全提醒：项目带「访问 PIN」单用户模式，无多用户隔离；一旦公网可访问，编程题的 gcc 执行面（有黑名单与超时）仍建议保留 PIN 并只给自己/小范围使用。

### 1.6 部署/运维现状（本地）

- `start.bat`：`cd backend && python -m uvicorn app.main:app --host 0.0.0.0 --port 8000`
- `share.bat`：cloudflared 内网穿透（手机用流量访问用）
- 本机 Windows 计划任务 `Zenbi2027Server`：`pythonw.exe backend/serve_daemon.py`，登录自启 + 每分钟看护（**现状**，迁云后需退役）
- 无 Dockerfile、无容器构建、无 CI；73 个 pytest 用例（8 个文件）

---

## 2. 腾讯云 CloudBase 环境与可用资源检查

### 2.1 检查到什么（以及没检查到什么）

| 检查项 | 结果 |
|---|---|
| WorkBuddy 已启用的连接器 | 腾讯会议、腾讯文档、金山文档、GitHub、ima；**没有「腾讯云 CloudBase」** |
| WorkBuddy 内置云服务 | `inspect` 结果：本会话无应用（`activated:false, count:0`）——那是 WorkBuddy 自己的托管后端，与你的腾讯云 CloudBase 账号是两回事 |
| 本机 CloudBase CLI | `tcb` / `cloudbase` 均未安装 |
| 本机腾讯云凭据 | 无 `TENCENTCLOUD_*` / `TCB_*` 环境变量，无 `~/.cloudbase`、`~/.tcb` 配置 |
| 项目内 CloudBase 绑定 | 无 `cloudbaserc.json`、无 `.workbuddy/applications.yaml`、无 `.genie` 应用标记 |

**结论**：我无法在未获授权的情况下读取你账号里的环境信息。**请点击我随消息发出的「腾讯云 CloudBase」连接器卡片安装/授权**（或把控制台「环境概览 + 套餐用量」截图发我）。授权后我会补做一次巡检：环境 ID、地域（**上海 / 新加坡，决定数据库类型是否支持 MySQL**）、当前套餐、到期时间、当月资源点已用/剩余、已有云函数/云托管服务/数据库/存储桶/静态托管站点清单。

### 2.2 免费体验版规则（官方文档口径，2026-11/12）

来源：腾讯云《云开发 CloudBase 价格文档》《资源点价格文档》《版本配置说明》。**最终以你控制台展示为准**。

- **额度**：0 元/月，**3000 资源点/月**（1000 点 ≈ 1 元）。每个云开发账号限 1 个免费体验环境。
- **有效期**：单次 6 个月；到期前 1 个月内可**手动**续 6 个月；**不支持自动续费**；**不支持加购资源包、不支持按量付费**（点数用完当月即停）；手动转付费后不可降回免费版。
- **体验版硬规格限制**：云函数**超时 3 秒、内存 256 MB，均不可修改**；日志保存 1 小时；内部用户 2 个；环境 QPS 体验级。→ **这一条直接排除了「FastAPI 上云函数」的路线**（AI 单次请求 5～90 秒、OCR 更久）。
- **地域差异**：上海地域免费版支持 MySQL、PostgreSQL、云函数、**云托管**、云存储、静态网站托管、HTTP 网关、身份认证；**新加坡地域仅支持 PostgreSQL 且云托管不支持**。→ 若环境在新加坡，可选项会少很多。
- **计费单价（上海，资源点）**：

| 资源 | 单价 | 折算 |
|---|---|---|
| 云托管-CPU | 55 点/(核·小时) | 0.055 元/核·时 |
| 云托管-内存 | 32 点/(GB·小时) | 0.032 元/GB·时 |
| 云托管-外网出流量 | 800 点/GB | 0.80 元/GB |
| 静态网站托管-流量 | 210 点/GB | 0.21 元/GB |
| 静态网站托管-存储 | 3.94 点/GB·天 | ≈0.004 元/GB·天 |
| 云存储 | 3.94 点/GB·天（标准存储）；CDN 流量 210 点/GB | — |
| MySQL / PostgreSQL | CPU 342 点/(核·时)；容量 0.5 点/(GB·时) | 1 GB 存一个月 ≈ 360 点 |
| 文档型数据库 | 调用 200 点/万次；容量 40 点/GB·天 | — |
| HTTP 网关调用 | 30 点/万次 | — |
| 身份认证调用 | 500 点/万次 | — |

- **云托管扩缩容**（不额外花钱的关键）：「低成本模式」副本数最小值可为 0，**连续 30 分钟无流量自动缩容到 0，不再计费**；再次访问冷启动约 30 秒；默认最小规格即 0.25 核 0.5 GB。「高可用模式」最小副本 ≥1，**无流量也持续计费**。
- **其他**：官方公告提到 2026-12-21 起新增「环境-出流量」计费（0.80 元/GB，仅下行流量），属于付费/按量口径，免费版本来就无按量——**需要在你控制台核实免费版是否受影响**。
- **续期活动**：官方购买页提到「到期前一个月可参与社交分享活动 0 元续期 6 个月（活动有效期至 2026-12-30）」——是活动，不等于必能续，建议到期前 60 天就做判断。

### 2.3 需要你提供的（拿到后才能完成第 2 步实测）

1. 点连接器卡片安装「腾讯云 CloudBase」并授权（推荐，之后我能直接巡检 + 后续帮你部署）；
2. 或截图：云开发控制台 → 环境概览（环境 ID、地域、套餐、到期时间）+ 套餐用量页（资源点已用/剩余、各项用量）。

---

## 3. 现有项目能否直接部署到 CloudBase（逐项对照）

| 维度 | 现状 | CloudBase 免费体验版能力 | 能直接上吗 | 需要的改造（均在部署层） |
|---|---|---|---|---|
| 前端静态 SPA | 已构建 `dist` 3.1 MB，由后端托管 | 静态托管 / 云托管均可 | ✅ 可以 | 无（若拆分静态托管见 4.1 方案 B） |
| FastAPI 进程 | 单个 uvicorn 常驻进程，端口 8000 | **云函数**：3s/256MB → ❌ 不可用；**云托管**：容器，任意语言，支持 | ⚠️ 需容器化 | 新增 `Dockerfile`（python:3.13-slim + 依赖 + gcc + 把 `frontend/dist` 放进镜像）；云托管创建服务时端口填 8000，健康检查 `/api/health` |
| 请求耗时 | AI 解题 `AI_TIMEOUT=90s`，非流式；OCR 模型推理数秒 | 云托管需确认网关/请求超时上限（一般可配到 60s 以上，需实测；云函数 3s 已排除） | ⚠️ 待实测 | 若云托管超时 <90s，把 AI 超时调低到网关上限以内（属于配置/小幅调整，不重写） |
| 数据库 | SQLite 本地文件，WAL 模式 | 云托管容器本地盘**临时**（重启/缩容即丢），不可作持久库；免费版支持托管 MySQL / PostgreSQL（上海） | ❌ 需切换 | 改 `DATABASE_URL` 为 MySQL（PyMySQL）或 PostgreSQL（psycopg）；`db/migrate.py` 的 SQLite 方言做适配或首次直接 `create_all` 建表；`session.py` 里 PRAGMA 已按 `_is_sqlite` 守护；JSON 列 SQLAlchemy 通吃；**SQLite 专用备份逻辑需关闭** |
| gcc 判题 | `code_runner.py` 调本机 gcc 真编译运行（2s 超时+黑名单） | 云托管容器内可装 gcc（镜像增约 150 MB） | ✅ 可保留 | Dockerfile 里 `apt-get install gcc libc6-dev`；注：当前题库 `code` 题型为 0 题，短期也可先不判题，`/api/health` 的 `gcc` 字段会返回 false（前端不显示编程判分入口即可） |
| 本地 OCR | rapidocr/onnxruntime 本机可选；**不在 requirements.txt** | 安装后镜像 +数百 MB，冷启动慢、内存占用高 | ⚠️ 不建议装 | 云端默认不装 rapidocr，图片识题走「视觉模型」；`ai.py` 已有友好报错提示（未配视觉模型且无 OCR 引擎时提示去设置导入视觉模型） |
| 文件上传/附件 | `data/uploads` 空，attachments 0 行，处理全在内存 | 云存储可用 | ✅ 目前不需要 | 无需改动；将来若要留存附件再接入云存储 |
| 每日自动备份 | 启动时超 24h 就 `sqlite3.backup()` 写 `data/backups` | 容器本地盘无持久化；免费版数据库无回档 | ❌ 需替换 | 迁移前先导出固化快照；云端改用已有 `/api/questions/export/all` + `/api/system/backup` 下载，或（可选）定时云函数写云存储/邮件 |
| 鉴权 Cookie | `zb_session` HttpOnly + SameSite=Lax + Secure(https) | 同源部署无影响 | ✅ 同源没问题 | **不要**把前端拆到另一个域名再直连云托管域名 API：跨站 Cookie 会被浏览器拦，必须改 SameSite=None+Secure 或自定义域名统一入口——这是推荐方案 A（单服务同源）的核心理由 |
| 密钥与加密 | `SECRET_KEY` 派生密钥给自定义模型 API Key 加密；`AI_API_KEY` 等 | 云托管环境变量（加密存储） | ⚠️ 关键 | 环境变量里**原样带 `SECRET_KEY`**（否则 2 个自定义模型的密钥解不开，需重导）；不要打包 `.env` 进镜像 |
| 出网 | 调 DeepSeek 等外部模型 API | 云托管可出公网；出流量 800 点/GB | ✅ | 无（文字量小，流量可忽略） |
| CORS | 放行 localhost:5173 | 同源不需要 | ✅ | 保持现状即可 |
| 计划任务/常驻 | Windows 计划任务 + pythonw 看护 | 云托管缩容到 0 即可，无需看护 | — | 迁云后停用本机计划任务即可（保留可回滚） |

**一句话**：**「前端 dist 可以直接托管；整个后端不能不改就上」**。改动全部集中在部署层（Dockerfile、数据库连接、备份开关、环境变量），业务路由、SQLAlchemy 模型、AI 服务、前端页面不需要重写。

---

## 4. 部署方案（前端 / 后端 / 数据库 / 文件存储）

### 4.1 方案 A（推荐）：单服务云托管 + 托管 MySQL（同源）

```
                 手机 PWA / 浏览器  https://<云托管默认域名>
                                │
                    ┌───────────▼────────────┐
                    │ CloudBase 云托管 服务    │
                    │ 镜像：FastAPI + dist     │
                    │ 规格：0.25 核 0.5 GB     │
                    │ 低成本模式：缩容到 0      │
                    │ 端口 8000 / 健康检查      │
                    └───────┬────────┬────────┘
              内网（同环境） │        │ HTTPS 出网
                    ┌───────▼──┐  ┌──▼──────────────────┐
                    │ 云数据库  │  │ AI 模型 API          │
                    │ MySQL /  │  │ (DeepSeek 等，Key 在  │
                    │ PG       │  │  云托管环境变量)       │
                    └──────────┘  └─────────────────────┘
                          ▲
                    （可选）云存储：手动导出备份 / 快照
```

- **前端**：继续由 FastAPI 托管（零改动），同源 → Cookie、CORS、路由 fallback 全部保持现状。
- **后端**：云托管，低配 0.25 核 0.5 GB + 低成本模式（缩容到 0）。30 秒冷启动对个人学习场景可接受；若觉得慢，可改「高可用 min=1」但点数会 7×24 消耗（见第 5 节）。
- **数据库**：**CloudBase 托管 MySQL（推荐，SQLAlchemy + PyMySQL 改动最小，utf8mb4）**，备选 PostgreSQL（psycopg3）。CloudBase 同环境云托管走内网连接串（控制台获取，写入环境变量 `DATABASE_URL`）；建表用现有 `create_all` + 迁移清单适配；导出用「数据导入/导出」或一次性脚本。
- **文件存储**：初期**不需要对象存储**（无附件、无上传落盘）。可选：云存储放导出备份（几 MB/月，资源点成本≈0）。
- **域名/HTTPS**：云托管默认域名自带 HTTPS；自定义域名需已备案（可选，后期再说）。
- **成本结构**：主要消耗 = 容器活跃时长 × ~30 点/小时 + MySQL 用量 + 静态资源流量（若走容器，出流量 800 点/GB，比静态托管 210 点/GB 贵近 4 倍；个人流量小，初期可忽略）。

### 4.2 方案 B（进阶/省点数）：前端静态托管 + 后端云托管纯 API

- 前端放「静态网站托管」（CDN 流量 210 点/GB，比容器出流量便宜 4 倍），后端云托管只跑 `/api`，业务代码不变。
- **代价（必须先解决）**：前端与 API 不同源 → API 域名的 `zb_session` Cookie 变第三方/跨站，SameSite=Lax 下浏览器不会随请求发送 → 必须改 `SameSite=None; Secure`（并接受 Safari ITP 等限制）+ CORS 加白名单；或者买自定义域名，用同一域名下路径分流（静态托管 + 云托管路由规则/反代，需确认免费版支持能力）。
- **建议**：先用方案 A 跑通并观测 1～2 周的资源点消耗；如果发现容器出流量点数占比高，再拆 B。

### 4.3 方案 C（零成本，不推荐作为长期方案）：CloudBase 只做静态托管 + 后端仍在本机

- 前端 `dist` 放静态托管（可从手机 PWA 安装、HTTPS），但 API 仍指向本机 → 需要内网穿透（现有 `share.bat` cloudflared）且本机必须开机，Cookie 同源/跨域同样要处理。→ 只适合「不想迁库、先体验 PWA」，不建议作为正式部署。

### 4.4 为什么不选「云函数（Serverless Functions）」

- 免费体验版：超时 **3 秒**、内存 **256 MB**，均不可调；FastAPI + SQLAlchemy + cryptography + AI 长请求 + OCR 模型全都放不下也跑不完；即便付费，把单体 FastAPI 拆成函数还需要 Mangum 适配、路由重排、冷启动管理——属于「重写架构」，违反你的约束。

### 4.5 改造成本清单（仅规划，确认后才动手）

| 类型 | 内容 | 工作量 |
|---|---|---|
| 新增 | `Dockerfile`（两段：node 构建前端或直接拷贝已有 `dist`；`python:3.13-slim` + `requirements.txt` + `gcc`；非 root 用户；`CMD uvicorn app.main:app --host 0.0.0.0 --port 8000`）、`.dockerignore` | S |
| 小改 | `app/core/config.py`：`DATABASE_URL` 环境变量优先（现已支持 pydantic-settings 覆盖）、当非 sqlite 时关闭自动备份、允许 `FRONTEND_DIST` 路径可通过环境变量指定 | S |
| 小改 | `app/db/migrate.py`：非 SQLite 时跳过或仅跑兼容的迁移（首次 `create_all` 后其实不需要，只有未来增量迁移要注意方言） | S |
| 小改 | `app/services/backup.py`：非 sqlite 时 `maybe_auto()` 直接返回 None；备份改为手动导出下载 | S |
| 新增 | `scripts/migrate_sqlite_to_mysql.py`（一次性迁移：按外键顺序搬 28 张表，保留自增 ID，校验每表行数 + 抽检） | M |
| 配置 | 云托管环境变量：`DATABASE_URL`、`SECRET_KEY`（沿用原值）、`AI_PROVIDER/AI_BASE_URL/AI_MODEL/AI_API_KEY/AI_MODELS/...`（按你现有 `.env` 与自定义模型情况） | S |
| 前端 | PWA（见第 6 节，独立于部署） | M |
| 文档 | 更新 README/部署说明 + 回滚手册 | S |

> 说明：`SECRET_KEY` 现在也在 `.env` 里，迁移时**原样搬过去**。若你想换新 key，必须在设置页把 2 个自定义模型删除后重新导入（数据库里的旧密文解不开）。

### 4.6 迁移实施阶段（确认后按此推进，每步可单独中止）

| 阶段 | 做什么 | 线上影响 | 回滚 |
|---|---|---|---|
| P0 巡检 | 装 CloudBase 连接器并巡检：环境 ID/地域/套餐到期/资源点/现有资源；确认上海还是新加坡 | 无 | — |
| P1 冻结与备份 | 本地：`sqlite3.backup` 生成一致性快照；`/api/questions/export/all` 导出 JSON；记下各表行数基线（题目 2333、知识点 85…） | 只读 | — |
| P2 适配 | 新建分支：Dockerfile、DB 切换、迁移脚本；本地连测试库跑 73 个 pytest + 冒烟 | 无 | — |
| P3 云端预发 | 建云托管服务（0.25C/0.5G，低成本模式，端口 8000）、建 MySQL、建库/导入、配环境变量；用默认域名验收全链路（PIN 登录、题库、刷题、AI、错题、计划、复习、统计、PWA） | 无（未切主入口） | 删除服务即可 |
| P4 切换 | 通知你暂停写入（几分钟）→ 增量导出/全量重导 → 行数对账 → 给你新地址；本地服务保留只读 7 天 | 短暂只读 | 切回本地计划任务服务（数据未动） |
| P5 PWA | manifest / SW / 图标 / 安装引导上线，手机实测安装 | 无 | 前端回退上一版 dist |
| P6 观测与退役 | 每日看资源点消耗；设置阈值提醒；到期前 60 天决定续费/升级；确认稳定后停掉本机计划任务 `Zenbi2027Server` | 无 | 随时可重启本地服务 |

---

## 5. 免费额度评估与 6 个月后费用

### 5.1 免费体验版（3000 点/月）够不够？

按方案 A、最小规格 0.25 核 + 0.5 GB、低成本模式（缩容到 0）测算（单位：资源点）：

| 场景 | 容器活跃 | 容器消耗 | 数据库+静态+杂项（估） | 合计/月 | 结论 |
|---|---|---|---|---|---|
| 个人自用，每天活跃 ≤1h | 30 h/月 | 30×29.75 ≈ **893** | 200～600 | **≈1100～1500** | ✅ 够用，约用掉一半 |
| 个人自用，每天活跃 2h | 60 h/月 | ≈ **1785** | 200～600 | **≈2000～2400** | ✅ 勉强够，剩约 20%～30% |
| 个人自用，每天活跃 3h | 90 h/月 | ≈ **2678** | 200～600 | **≈2900～3300** | ⚠️ 大概率触顶（当月用完即停） |
| 分享给 5～10 人每天用 | 5～10 h/天 | 4500～9000 | 500～1000 | 5000～10000 | ❌ 不够，需要个人版 |
| 高可用常驻（min=1） | 720 h/月 | ≈ **21,420** | — | — | ❌ 4 天左右烧完 3000 点 |

> 说明：① 数据库按 MySQL 容量 0.5 点/GB·时（1 GB 一个月 ≈360 点）+ CPU 342 点/核·时估算；共享实例实际按用量计量，低负载下应远小于上表的「200～600」高阶值，**接入连接器后看真实用量再校准**。② 静态资源若由容器出（800 点/GB），每次 3 MB 首屏 ≈ 2.4 点；若拆静态托管（210 点/GB）≈ 0.63 点，个人量级都忽略不计。③ 超过 3000 点：免费版**不能按量付费**，当月服务停止（下月 1 号恢复额度），所以要把「点数余额」当运维第一指标。

**结论**：免费体验版适合「你自己每天刷题 1～2 小时」且能接受 30 秒冷启动；**不适合**多人同时用或长时间挂着。若你每天的 AI 调用频繁（每次解题都是几次模型请求，但 AI 费用走你自己的 key，不耗资源点——只有容器活跃时间在耗），主要是打开页面学习的时长在消耗点数，**关掉页面 30 分钟后容器自动缩容就不计费**。

### 5.2 六个月结束后的选择与费用

| 选项 | 费用 | 说明 |
|---|---|---|
| 什么都不做 | ¥0 | 到期进入停服隔离期，最后**环境销毁、数据丢失**；必须提前导出 `app.db`/JSON |
| 活动续期 | ¥0 | 官方购买页写到「到期前 1 个月内可参与社交分享活动 0 元续期 6 个月（活动有效期至 2026-12-30）」；需在控制台确认能否参与，不保证 |
| **个人版（推荐）** | **¥19.9/月起（限时优惠；刊例 ¥39.9/月）** | 40,000 点/月（≈13 倍免费额度），支持按量付费与资源包，余额 <10% 告警；个人 + 小范围分享足够 |
| 标准版 | ¥199/月 | 330,000 点/月，增加数据回档 14 天、连接自有 MySQL 等；个人用不上 |
| 企业版 | ¥999/月起 | 不适用 |
| 回到本地部署 | ¥0 云资源 | 现有本机 + `start.bat`/计划任务即可；PWA 需要 HTTPS（cloudflared 等临时域名）才能安装 |

**6 个月后一年期预算（个人版、限时价假设不变）**：免费 6 个月 + 个人版 6 个月 ≈ **¥119/年**；若恢复刊例价 ¥39.9/月，则 ≈ ¥239/年。**另计**：AI 模型 API 费用（你自己的 DeepSeek 等 key，按 token 计费，不计入 CloudBase 资源点；粗估单次解题约 0.01～0.02 元量级，以模型官网为准）、可选自定义域名（需备案，域名年费另计）。

**省钱建议**：① 严格用低成本模式别开 min=1；② 个人用量阶段留在方案 A，别急着拆静态托管；③ 数据库选 MySQL 共享实例，避免大表和高频写；④ 到期前 60 天设提醒，确认续期活动或升级个人版；⑤ 始终保留本地 `app.db` 快照做双保险。

---

## 6. 把现有网站改造成 PWA（手机可安装）

### 6.1 可行性

- 项目是标准 SPA + 同源 `/api` + 已有移动端适配与 `viewport-fit=cover`、`theme-color`；**无需改动路由或业务逻辑**，只需新增 PWA 三件套 + 少量入口 meta。
- PWA 安装前提：**HTTPS**（CloudBase 默认域名自带；本地 `localhost` 也视为安全上下文可调试）。iOS 用 Safari「添加到主屏幕」，Android Chrome 会弹安装引导。

### 6.2 要加的东西（规划）

1. **Web App Manifest**（`frontend/public/manifest.webmanifest` 或 `vite-plugin-pwa` 生成）：
   - `name`：2027 广东专升本 AI 备考系统；`short_name`：专升本备考；`lang`：zh-CN；`start_url`：`/`；`scope`：`/`；`display`：`standalone`；`orientation`：`portrait`；`theme_color`：`#fbfbfa`；`background_color`：`#fbfbfa`；`icons`：192×192、512×512、512×512 maskable。
2. **图标**：项目目前没有任何 logo/icon 资源（`public/` 目录不存在）。需要准备 192/512/maskable + `apple-touch-icon`（180）+ favicon；可以你提供图，或我按现有配色设计一套（如深色底 + 书本/闪光符号）。
3. **Service Worker（缓存策略）**：
   - 预缓存（precache）：`index.html`、带 hash 的 JS/CSS、KaTeX 字体（`woff2` 优先，可排除 `.woff/.ttf` 瘦身）；
   - `/api/*`：**NetworkOnly**（不缓存）：数据是 PIN 门禁后的私人学习数据，且避免离线提交答案/错题导致状态不一致；离线时页面给出「网络不可用」提示；
   - 其余静态资源：CacheFirst / StaleWhileRevalidate；
   - 导航请求失败回退 `/index.html`（App Shell）；
   - 版本更新：`skipWaiting` + 前端提示「有新版本，点击刷新」，避免长期停留旧缓存。
4. **入口 meta**（`index.html`）：`<link rel="manifest">`、`apple-touch-icon`、`apple-mobile-web-app-capable` / `mobile-web-app-capable`、`apple-mobile-web-app-status-bar-style`、按 `prefers-color-scheme` 的两套 `theme-color`。
5. **安装引导**：Android（`beforeinstallprompt` 事件）在「设置」或首屏顶部放「安装到桌面」按钮；iOS 给出“Safari → 分享 → 添加到主屏幕”的图文提示（iOS 无自动安装事件）。
6. **兼容细节**：
   - standalone 模式下 iOS 的 Cookie 存储与浏览器独立 → 首次打开需重新输一次 PIN（30 天内有效）；清缓存/换图标需重输；
   - 使用 `env(safe-area-inset-*)` 适配刘海屏（现有 `viewport-fit=cover` 已具备前提，抽查顶部/底部安全区）；
   - 不引入离线写队列（避免重复提交），离线只保留已缓存界面与只读提示；
   - 工具链：`vite-plugin-pwa`（选与 Vite 5 兼容的版本，实施时按 lockfile 验证）或手写 `sw.js`；只影响前端构建，不动后端。
7. **验证清单**：Chrome DevTools → Application → Manifest/Service Workers 无报错；Lighthouse PWA 可安装；手机 Chrome/Safari 添加到主屏幕后全屏打开、图标/名称正确、PIN 登录可用、AI 解题可用（需网络）、断网打开显示离线提示不白屏。

> 工作量：图标/清单/注册（S）+ 缓存策略与更新提示（S）+ 安装引导（S），互不阻塞，可先上线 PWA 再迁 CloudBase。

---

## 7. 风险与待确认事项

### 7.1 待你确认（确认前我不会执行任何改动）

| # | 事项 | 我的建议 |
|---|---|---|
| 1 | 安装「腾讯云 CloudBase」连接器并授权，让我巡检环境（或发控制台截图） | 必做，否则第 2 节环境实测缺失 |
| 2 | 环境地域是上海还是新加坡？ | 若新加坡：云托管不可用、仅 PostgreSQL，方案要重评估 |
| 3 | 数据库选 MySQL 还是 PostgreSQL | MySQL（SQLAlchemy+PyMySQL 改动最小） |
| 4 | 容器副本模式：低成本（缩容到 0，30s 冷启动）还是高可用常驻（烧点快） | 低成本 |
| 5 | PWA 图标：你提供还是我设计 | 我可以按现有配色设计一套 |
| 6 | 是否接受切换时几分钟只读 + 本地保留 7 天回滚 | 接受 |
| 7 | 是否迁移完成后退役本机计划任务 `Zenbi2027Server` | 稳定 1～2 周后再退役 |
| 8 | 是否绑定自定义域名（需备案） | 先用默认域名 |

### 7.2 风险清单

| 风险 | 影响 | 对策 |
|---|---|---|
| 数据迁移遗漏/错行 | 学习记录丢失 | 迁移前双备份（sqlite backup + JSON 导出），迁移后按表对账 + 抽检；本地原库 7 天只读保留 |
| `SECRET_KEY` 变更 | 自定义模型密钥解不开 | 环境变量沿用原值；变更时在设置页重导 |
| 免费点数耗尽 | 当月停服 | 每日看用量，阈值提醒；必要升级个人版 |
| 30s 冷启动 | 首次打开慢 | 个人可接受；或改用高可用（成本上升）；或前端静态托管减轻容器负担（方案 B） |
| 云托管请求超时 < AI 超时 | AI 解题被网关掐断 | 上线前实测，必要时把 `AI_TIMEOUT` 调到网关上限内 |
| 免费环境到期销毁 | 数据丢失 | 到期前 60 天处理续费/升级；保留本地快照 |
| 公开访问代码判题被滥用 | 安全风险 | 保持 PIN 门禁、不公开分享链接；gcc 黑名单/超时保留 |
| 免费版功能调整 | 需重新评估 | 以控制台与实际巡检为准 |

### 7.3 本报告明确「没有做」的事

- 没有修改任何代码文件、没有新增 Dockerfile、没有执行任何部署；
- 没有开通/购买任何资源、没有调用任何会产生费用的接口；
- 没有改动数据库与 `.env`。

---

## 8. 附：参考来源

- 腾讯云《云开发 CloudBase 价格文档》（2026-11-23 更新）：https://cloud.tencent.com/document/product/876/45494
- 腾讯云《资源点价格文档》（含免费体验版规则、配额表、计费标准）：https://cloud.tencent.com/document/product/876/127357
- 腾讯云《云托管 版本配置说明》（低成本/高可用、缩容到 0、最小规格）：https://cloud.tencent.com/document/product/1243/49177
- 腾讯云《云托管》产品页：https://cloud.tencent.com/document/product/876/45131
- 腾讯云开发 CloudBase 定价页：https://tcb.cloud.tencent.com/pricing
