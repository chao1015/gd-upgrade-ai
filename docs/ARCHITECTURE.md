# 项目架构说明

> 面向接手的 AI Agent / 开发者。读完本文应能理解系统由哪些部分组成、数据如何流动、代码放在哪里。
> 配套文档：[DATABASE.md](DATABASE.md)（数据结构）、[API.md](API.md)（接口清单）、[DEPLOYMENT.md](DEPLOYMENT.md)（部署）、[DEVELOPMENT.md](DEVELOPMENT.md)（开发与功能状态）。

---

## 1. 一句话定位

面向 **2027 年广东专升本** 的个人备考系统：科目 → 知识点 → 题库 → 刷题判分 → 错题本 → 复习队列 → 学习计划 → 模拟考试 → 数据看板，外加 **AI 智能解题 / 连续追问 / 错题分析 / 图片识题 / 多模型** 与 **英语单词学习**。单体应用，Python 后端 + React 前端 + SQLite 单文件库，同源部署，支持多账号数据隔离并已上线公网（自签 HTTPS + PWA）。

---

## 2. 技术栈

| 层 | 技术 | 版本 / 说明 |
|---|---|---|
| 后端 | Python + FastAPI | `fastapi>=0.115`、`uvicorn[standard]>=0.30` |
| ORM | SQLAlchemy | `>=2.0.30`，2.0 风格 `Mapped` / `mapped_column` |
| 数据校验 | Pydantic v2 | `pydantic>=2.7`、`pydantic-settings>=2.3` |
| 数据库 | SQLite | 单文件 `data/app.db`，WAL 模式 |
| AI | httpx | 多服务商：OpenAI 兼容 / Anthropic |
| 加密 | cryptography | Fernet + HKDF，加密用户导入的 API Key |
| 前端 | React 18 + TypeScript | `react-router-dom` v6、`zustand` 状态管理 |
| 构建 | Vite 5 | `tailwindcss` 3、`echarts` 图表、`react-markdown` + katex |
| 测试 | pytest | 后端 89 个用例（含多租户与迁移测试） |
| 部署 | Docker + 宿主 Nginx | app 容器限 640MB / 1.5 CPU，Nginx 负责 TLS 与静态资源 |

---

## 3. 目录结构（完整）

```
项目根/
├── README.md                      # 项目入口与文档导航
├── docker-compose.yml             # 生产编排（仅 app 服务，绑定 127.0.0.1:8000）
├── start.bat / start.sh           # 本地一键启动（装依赖+构建前端+起服务）
├── share.bat                      # 临时公网隧道（局域网外用）
├── .gitignore                     # 排除 .env / data / node_modules / zip
│
├── backend/
│   ├── .env                       # 真实配置（密钥，不入库不入包，禁止外泄）
│   ├── .env.example               # 脱敏配置模板
│   ├── Dockerfile                 # 运行镜像（python:3.12-slim + gcc）
│   ├── .dockerignore              # 排除 .env / data / tests / __pycache__
│   ├── requirements.txt           # Python 依赖
│   ├── serve_daemon.py            # Windows 计划任务守护入口
│   ├── app/
│   │   ├── main.py                # FastAPI 入口、lifespan、账号门禁中间件
│   │   ├── seed.py                # 建表 create_all + 迁移 + 初始科目/配置
│   │   ├── api/v1/                # 16 个路由模块（见 API.md）
│   │   ├── core/                  # config / security（PIN+票据）/ tenancy（多租户）/ time
│   │   ├── db/                    # base（Model/归属Mixin）/ session / migrate / types
│   │   ├── models/                # 7 个模型文件，共 33 张表
│   │   ├── schemas/               # Pydantic 请求/响应模型
│   │   ├── services/              # 业务逻辑（AI、判分、复习、规划、账号、备份…）
│   │   └── utils/                 # code_runner（gcc 判分）/ question_import
│   ├── scripts/                   # 运维脚本（set_admin / 导入题库 / 重置 PIN / 造演示数据）
│   ├── tests/                     # pytest 测试（11 个测试文件，93 个用例）
│   ├── data/                      # 运行时数据（app.db、backups、uploads；不入库）
│   └── logs/                      # 运行日志（不入库）
│
├── frontend/
│   ├── package.json / package-lock.json
│   ├── vite.config.ts / tailwind.config.js / tsconfig.json
│   ├── src/
│   │   ├── main.tsx / App.tsx     # 入口与路由（Gate 门禁 / Layout 布局 / admin 独立）
│   │   ├── api/                   # client（fetch 封装）/ auth / ai / vocab / types
│   │   ├── components/            # Gate、Layout、UserMenu、InstallPrompt、AiPanel、ui 等
│   │   ├── pages/                 # 18 个页面（Dashboard/Plan/Questions/Vocab/Materials/Admin…）
│   │   └── styles/index.css       # Tailwind + 主题变量
│   ├── public/                    # manifest.webmanifest + PWA 图标
│   ├── scripts/build-sw.mjs       # 构建时生成 Service Worker
│   └── dist/                      # 构建产物（Nginx 直接提供，不入库）
│
├── deploy/
│   ├── nginx.conf                 # 宿主 Nginx：TLS(8443) + 静态 + /api 反代 + 限速
│   ├── gen_certs.sh               # 自签 CA + IP SAN 服务器证书生成
│   └── backup.sh                  # 每日快照 + 周备份上传资料（cron 调用）
│
├── datasets/                      # 题库原始数据（cs_bank.csv 等）
├── docs/                          # 全部文档与本交接体系
└── 计算机简答题-102题.csv          # 待导入题库源文件
```

---

## 4. 前端、后端、数据库三者的关系

### 4.1 部署形态（同源）

```
浏览器 / 手机 PWA
      │  https://<服务器公网IP>:8443
      ▼
宿主 Nginx（8443）
      ├─ 静态资源  ──► frontend/dist（HTML/JS/CSS/图标/manifest/sw）
      └─ /api/*    ──► 反向代理 ──► 127.0.0.1:8000（容器 app）
                                        │
                                        ▼
                                  FastAPI 应用
                                        │  ORM
                                        ▼
                                  SQLite data/app.db（宿主卷挂载，持久化）
```

- **前端不直连数据库**：所有数据读写都通过 `/api/*` 走后端。
- **前后端同源**：Nginx 把静态页面和 API 放在同一域名/端口下，避免跨域；`frontend/src/api/client.ts` 统一加 `/api` 前缀。
- **密钥双通道**：`.env` 里的模型密钥由后端进程读取；网页「导入自己的 API」的密钥由后端加密后存入 `ai_custom_models`，前端只拿到掩码。
- **数据持久化**：数据库和上传文件通过 Docker 卷 `./data:/app/data` 映射到宿主，容器重建不丢数据。

### 4.2 一次请求的完整链路（以「普通账号添加任务」为例）

1. 浏览器 `POST /api/plans/tasks` 携带 Cookie `zb_session`（账号票据）。
2. Nginx 反代到 `127.0.0.1:8000`。
3. FastAPI `account_guard` 中间件校验票据 → 得到 `user.id` 与 `role=user`。
4. 中间件把 `current_uid=user.id` 写入 `ContextVar`（`app/core/tenancy.py`）。
5. 端点 `plans.create_task` 通过 `Depends(get_db)` 拿到 Session，构造 `PlanTask`。
6. ORM `before_flush` 钩子自动给新记录盖上 `user_id = current_uid`。
7. 提交入库。此后该账号查询时，`do_orm_execute` 钩子自动追加 `WHERE user_id = 当前账号`，其它账号看不到。

> 这套「自动作用域 + 自动盖章」机制是多租户的核心，详见 [DATABASE.md §多租户](DATABASE.md)。

### 4.3 前端结构

- **路由与门禁**：`App.tsx` 中 `/admin` 独立（管理后台），其余业务页面包在 `Gate` 内。未登录时 `Gate` 只渲染登录/注册卡片，不挂载业务页面（DOM 里没有学习数据）。
- **全局状态**：zustand + 组件本地 state；无 Redux。
- **API 封装**：`api/client.ts` 的 `request()` 统一处理 JSON、错误信息、401 事件（`zb:unauthorized` 通知 Gate 退回门禁）。
- **PWA**：`beforeinstallprompt` 由 `InstallPrompt` 组件处理；`build-sw.mjs` 在构建时生成预缓存清单，`/api/*` 不缓存。

---

## 5. 后端分层

| 目录 | 职责 | 约定 |
|---|---|---|
| `api/v1` | HTTP 层：路由、状态码、请求解析 | 只做 HTTP 语义，不写复杂业务 |
| `schemas/` | Pydantic 模型 | 定义请求/响应形状，自动校验 |
| `services/` | 业务逻辑 | AI 调用、判分、SM-2 复习、规划、账号、备份、加密等；可被多个路由复用 |
| `models/` | ORM 实体 | 一张表一个类，字段用 `Mapped` 声明 |
| `core/` | 横切关注点 | 配置、安全票据、多租户 ContextVar、时间工具 |
| `db/` | 数据基础设施 | Session、迁移、Model 基类、归属 Mixin、自定义时间类型 |
| `utils/` | 工具 | gcc 代码判分、题库导入解析 |

**关键服务**：
- `services/ai.py`：统一 AI 调用层（多模型、备用降级、额度/费用记录、脱敏）
- `services/ai_custom.py` + `secret_store.py`：用户导入模型的校验与密钥加密
- `services/review.py`：SM-2 复习 + 掌握度（按用户隔离）
- `services/planner.py`：计划生成与任务完成
- `services/accounts.py`：注册/登录/PBKDF2 哈希/票据签发校验
- `core/tenancy.py`：多租户自动作用域（不在 services 目录）
- `services/access_stats.py`：设备指纹与访问统计
- `services/backup.py`：应用内每日快照

---

## 6. 鉴权与安全模型（两套账号，互不混淆）

| 体系 | Cookie | 用途 | 入口 |
|---|---|---|---|
| 用户账号 | `zb_session`（账号票据） | 普通登录/注册，决定 `user_id` 与归属 | `/api/auth/*` |
| 管理后台账号 | `zb_admin` | 仅 `/admin` 访问统计页，独立于用户账号 | `/api/admin/*` |
| 旧 PIN（兼容） | `zb_session`（PIN 票据） | 历史升级期兼容，等同管理员上下文 | `/api/auth/pin` |

- 第一个注册的用户自动成为 `role=admin`（用户系统管理员，可维护全局内容）。
- `/admin` 统计页用独立的管理员账号（脚本 `scripts/set_admin.py` 创建），与普通账号互不通用。
- 密码：PBKDF2-HMAC-SHA256 + 随机盐；票据 HMAC 签名且混入密码哈希（改密后旧票失效）。
- 登录失败限流 8 次 / 300 秒；登录接口在 Nginx 层还有 `20r/m` 限速。

---

## 7. 部署现状（摘要）

- 生产：阿里云 ECS（2 核 / 2GB / 40GB / 3Mbps），Ubuntu 24.04，公网 IP `<服务器公网IP>`。
- 访问：`https://<服务器公网IP>:8443`（自签 CA，IP SAN；无域名）。
- 容器：`zb2027-app-1`，镜像 `zb2027-app:local`；仅绑定回环 8000，公网不可直连。
- 备份：cron 每天 03:30 执行 `deploy/backup.sh`，快照保留 30 天。
- 详细部署/更新/回滚/备份步骤见 [DEPLOYMENT.md](DEPLOYMENT.md)。


## 历年真题资料库模块（阶段一–阶段五）

- 后端服务：`services/exam_dedupe.py`（两级查重与候选打标）、`services/exam_review.py`（核定答案/转正/批量通过/发布取消发布/溯源/抽样/双口径质量统计）、`services/exam_stats.py`（`official_stats_query` 官方口径、考点/题型/难度/趋势/来源对比/试点单列、`retrieve`、考纲文本提取）、`services/exam_parse.py` 在解析落库后调用查重打标。
- 接口：`api/v1/exam_bank.py`（38 个端点，前缀 `/api/exam-bank`，全部管理员）；`api/v1/questions.py` 增加可选 `source_type/source_year/paper_id` 过滤（向后兼容）。
- 前端：`/exam-bank` 资料库（发布/取消发布）、`/exam-bank/papers/:id/review` 审核工作台（核定答案/通过/相似对比/溯源/批量通过/抽样）、`/exam-bank/quality` 质量与核验、`/exam-bank/stats` 真题分析。
- 数据流：上传 → 提取原文（只增）→ AI 拆题候选（待审池，永不自动入库）→ 查重打标 → 人工审核/核定 → 转正 `questions`（`is_active` 跟随试卷发布状态，默认 `pilot` 不可见）→ 发布可见 → 官方统计/检索；全程 `candidate_revisions` 与 `exam_bank_audit.jsonl` 审计，无硬删除接口。

## 英语阅读训练模块（阶段 1 + 阶段 2 B+）

- 后端服务：`services/reading_match.py`（纯本地词形匹配：归一化/复数/时态/不规则/派生低置信，连字符/点号/多词词条短语预匹配；阶段 2 新增目标词命中与保守屈折覆盖 `inflection_bases/apply_target_matches`：仅目标词唯一屈折变形才覆盖并留 `target_inflection` 待确认，不调 AI）、`services/reading_service.py`（文章归一化含 targets、内容指纹查重、只读预览、导入只写新表、目标词/统计、阅读状态）、`services/reading_docx.py`（真实训练册 DOCX 固定六节解析适配，输出 targets/target_words，纯格式转换，不写库）。
- 新表（只新增，不改任何现有表）：`reading_articles`（正文 JSON 段落 + 翻译/题目/答案/解析预留 + 指纹 + 发布状态，Shared 归属）、`reading_article_targets`（阶段 2：本篇目标词 word_id/原形/词性/训练册释义 + 命中统计，从属于文章）、`reading_word_occurrences`（每条出现带 `para_index/start_offset/end_offset/surface_form/surface_norm/sentence_context/word_id/review_status`，从属于文章、无归属列）、`reading_user_progress`（按账号隔离，Owned 归属）。已注册进 `tenancy` 的 owned/shared 模型列表。
- 接口：`api/v1/reading.py`（11 端点，前缀 `/api/reading`；用户端只读已发布文章，管理端写操作全部 `require_admin()`；阶段 2 详情增加 `is_target/targets/target_count/target_hit_count`，`/admin/reviews` 支持 `match_method` 过滤）。`api/v1/vocab.py` 新增只读 `GET /vocab/words/{id}`。
- 前端：`/vocab/reading`（VocabTabs 新增「阅读训练」），文章列表/详情 + 段落内高亮分层（仅 `is_target` 目标词加淡黄高亮；其他已确认考纲词无静态样式、悬停浅底、可点击查词）+ 点击查词弹窗（复用收藏/错词本/立即练三个现有接口）+ 本篇目标词面板，管理端导入预览/确认/发布/下架/匹配审核/目标词变形确认。学习页 `VocabStudy` 新增 `?words=` 入口（`study/queue` 传 `word_ids`）。
- 工具：`scripts/reading_import_preview.py` 只读预览脚本（支持 JSON 与训练册 `.docx`，`--only`/`--md`），输出预览、目标词交叉核验（含屈折变形待确认清单）与匹配报告（未匹配/低置信全册聚合），不写库；建议指向隔离库副本运行。
