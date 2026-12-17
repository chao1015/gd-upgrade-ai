# 安全审计报告

> 审计日期：2026-12-16
> 审计范围：当前代码（`backend/`、`frontend/`、`deploy/`）与线上服务器只读核对（文件权限、SSH 生效配置、证书、防火墙、当前账号/配置状态）
> 审计方法：代码走查 + 现有（及新增）自动化测试 + 本地临时库实测越权 + 线上只读命令
> **未做**：第三方渗透测试、漏洞扫描器、压力测试、真机/iOS 安全测试。

---

## 0. 风险总览（先看这里）

| 级别 | 问题 | 位置 | 状态 |
|---|---|---|---|
| 🔴 **严重**（已修复） | **任意已登录普通账号可列出并下载整库备份**（含全部用户的密码哈希、私人数据、AI 密钥密文） | `GET /api/system/backups`、`GET /api/system/backups/{name}`、`POST /api/system/backup` 原未调用 `require_admin()` | **✅ 已修复并部署（2026-12-16）**，见 §4.2；线上验证普通账号 403 |
| 🟠 中（已修复） | 普通账号可向管理员全局词书追加单词（`POST /api/vocab/words`、`POST /api/vocab/import/commit` 未校验书归属） | `backend/app/api/v1/vocab.py` | **✅ 已修复并部署（2026-12-16）**，见 §4.3；线上验证普通账号 403 |
| 🟠 中 | 开放自助注册：无邮箱/手机验证、注册接口无限流；新部署时"首个注册者自动成为管理员"（抢注风险，当前线上已有管理员） | `/api/auth/register`、`services/accounts.py` | 已记录（设计取舍，建议后续收紧） |
| 🟡 低 | 旧 PIN 兼容：`/api/auth/pin` 仍保留；旧 PIN 票在门禁中被视为管理员；`DELETE /api/auth/pin?current_pin=` 用 query 参数可能进访问日志（线上 PIN 已禁用 `pin enabled: False`） | `main.py`、`api/v1/auth.py`、`core/security.py` | 已记录（建议后续移除兼容路径） |
| 🟡 低 | 会话退出仅删除 Cookie，无服务端吊销（被窃取的票在 30 天内仍有效；改密可使所有旧票失效） | `services/accounts.py` | 已记录 |
| 🟡 低 | `/api/system/lan`、`/api/system/qr`、`/api/config/ai/probe` 对普通账号开放（泄露内网 IP / 可触发探活） | `api/v1/system.py` | 已记录（低影响） |
| 🟡 低 | CORS 仍允许 `http://localhost:5173` / `127.0.0.1:5173`（生产同源部署不需要） | `main.py` | 已记录 |
| 🟡 低 | 线上 `data/app.db` 权限 644、手动备份 `pre-accounts-*.db.gz` 权限 644（建议 600） | 服务器 `/opt/zb2027/` | 已记录（未改动线上文件权限） |
| 🟡 低 | 响应头无 HSTS / CSP；自签证书需设备安装 CA（无域名固有取舍） | `deploy/nginx.conf` | 已记录 |
| 🟡 低 | 登录失败计数 `_fails` 在进程内存：重启清零、多实例不共享（当前单 worker 可接受） | `services/accounts.py`、`core/security.py` | 已记录 |
| 🟡 低 | 上传做了类型/大小校验，但未限制 zip/apkg 解压后的体积（zip bomb 资源消耗风险） | `services/vocab_import.py`、`services/ocr_local.py` | 已记录 |

> 下文逐项说明。**本次审计发现的两项越权问题已获所有者授权修复并部署上线**（见 §4.2 / §4.3）；其余为已记录的风险与加固建议，相关业务逻辑未改动。

---

## 1. 用户与管理员权限边界

### 1.1 两套管理员要分清

| 体系 | 凭证 | 作用 | 存储 |
|---|---|---|---|
| **业务管理员**（`users.role = "admin"`） | 账号密码，Cookie `zb_session` | 管理全局内容：题目/知识点/词书/网盘资料（网盘链接）/全局 AI 模型/判分策略/AI 设置；查看全部账号数据；查看注册账号列表并重置他人密码（看不到任何密码明文） | `users` 表（PBKDF2 哈希 + 随机盐） |
| **管理后台管理员**（`/admin`） | 账号密码，Cookie `zb_admin` | 查看访问统计、设备列表、改管理后台密码、查看/下载/创建应用备份（`/api/system/*` 属于业务接口，受 `zb_session` 门禁约束） | `app_config['admin']`（PBKDF2 哈希 + 随机盐） |
| **旧访问口令 PIN（兼容遗留）** | 口令，Cookie `zb_session`（旧票格式） | 升级过渡用；当前线上 `pin enabled: False` | `app_config['security']` |

- 两套票据互不通用（`test_admin.py` 已验证：只带 `zb_admin` 访问业务接口 401；只带 `zb_session` 访问 `/api/admin/overview` 401）。
- 管理员票据与普通账号票据都混入了密码哈希；改密后旧票自动失效（已验证）。

### 1.2 权限守卫（`core/tenancy.py`）

| 函数 | 语义 | 应用示例 |
|---|---|---|
| `require_admin()` | 仅业务管理员（`current_uid is None`） | 科目/知识点结构增删改、`PUT /api/config` 的 `grading`、`PUT /api/ai/settings`、全局词书/题目修改、网盘资料 `POST/PATCH/DELETE /api/materials` |
| `require_shared_owner(obj)` | 共享内容：管理员全局内容仅管理员可改/删；私有内容仅本人可改 | 题目 PATCH/DELETE、词书 PATCH/DELETE、单词 PATCH/DELETE、AI 自定义模型 PATCH/DELETE |
| `require_can_use_shared(obj)` | 使用共享内容：全局内容所有人可用；私有内容仅本人可用 | AI 模型探活等 |
| `require_owner(obj)` | 仅记录所有者（个人表） | 预留/内部使用 |

### 1.3 已核对的关键边界

- 未登录访问任何业务 `/api/*` → 401（除 `PUBLIC_PATHS`：`/api/health`、`/api/auth/status`、`/api/auth/login`、`/api/auth/register`、`/api/auth/switch`、`/api/auth/forget`；后两个只操作本机签名 Cookie `zb_accounts`，不返回业务数据；`/api/admin/*` 独立校验）。
- 普通账号修改全局判分策略、AI 设置 → 403（测试覆盖）。
- 用户管理：`GET /api/auth/users`、`POST /api/auth/users/{id}/reset-password` 仅业务管理员可用（`require_admin()`，普通账号 403、未登录 401）；响应只含账号资料与时间，不含 `pwd_hash`/`salt`；密码只存 PBKDF2 加盐哈希，任何人（含管理员、数据库持有者）都无法还原明文，只能重置；管理员不能通过该接口改自己密码（400）；被重置账号的旧会话票据立即失效（`test_tenancy.py::test_user_list_and_reset_password_admin_only` 覆盖）。
- 普通账号修改/删除管理员全局题、他人私有题 → 403 或 404（测试 `test_cross_user_write_is_forbidden` 覆盖）。
- 普通账号不能改/删管理员全局 AI 模型，不能探活/使用他人私有模型 → 403/404（测试覆盖）。
- 网盘资料（网盘链接）：所有登录账号可读上架资料，新增/修改/删除仅业务管理员（`require_admin()`，普通账号 403、未登录 401）；链接仅接受 `http://` 或 `https://` 开头（`javascript:` 等协议 422）；普通账号即使传 `include_inactive=true` 也看不到下架资料；响应不含 `owner_id`/`user_id`（`test_tenancy.py::test_materials_admin_write_users_read_only` 覆盖）。
- 本机账号免密切换：`zb_accounts` Cookie 仅存本机登录过的账号票据（列表上限 5 个），由 `SECRET_KEY` 做 HMAC-SHA256 签名，`HttpOnly`、`SameSite=Lax`、`Secure`（HTTPS），前端 JS 读不到票据；`POST /api/auth/switch` 只接受列表内且仍能通过 `verify_token` 的票据（有效期 30 天、改密/被重置/停用即失效并自动剔除），不验密码但也不能凭空切到未在本机登录过的账号；伪造 Cookie 一律 401；退出登录只清当前会话，移除本机账号走 `POST /api/auth/forget`（`test_tenancy.py::test_account_switch_ring_flow` 覆盖）。
- 原缺口（2026-12-16 已修复并上线）：备份接口缺少 `require_admin()`；普通账号可向全局词书加词（见 §4.2 / §4.3）。

---

## 2. 多租户数据隔离

### 2.1 机制（已上线）

- `core/tenancy.py` 的 `do_orm_execute` 钩子对**所有 ORM SELECT**（含 `db.get()`、关系懒加载、聚合子查询）自动追加归属条件：
  - 个人表（`OwnedMixin`，21 张）：`user_id == 当前账号 id`；
  - 共享表（`SharedMixin`，5 张：`questions`/`vocab_books`/`vocab_words`/`ai_custom_models`/`study_materials`）：`owner_id IS NULL OR owner_id == 当前账号 id`；
  - 管理员上下文（`current_uid=None`）不加过滤，看全部。
- `before_flush` 钩子自动给新记录写 `user_id` / `owner_id`。
- ContextVar 在 HTTP 中间件按请求设置、请求结束重置；AI 线程池调用已用 `copy_context()` 传递上下文。

### 2.2 实测验证（本次审计复测）

在临时 SQLite 库中实测：账号 B 访问账号 A 的 `Plan` / `PlanTask`：

```
u2 SELECT Plan: 0 | db.get(Plan): False | SELECT Task: 0 | db.get(Task): False | count tasks: 0
u1 SELECT Plan: 1 | db.get(Plan): True
admin SELECT Plan: 1 | db.get(Plan): True
u2 尝试拿对象修改：db.get 返回 None → 改不动
```

结论：**`db.get()` 也受租户作用域约束，按 id 直接访问他人数据拿不到记录**（`with_loader_criteria` 生效）。

### 2.3 自动化测试覆盖（`tests/test_tenancy.py` 11 个用例）

任务隔离、题目（全局/私有）隔离、掌握度隔离、AI 模型隔离、配置隔离、注册/登录/改密/锁定、跨用户越权写。详见 [TESTING.md](TESTING.md)。

### 2.4 已知限制（新代码必须注意）

1. **批量 `UPDATE` / `DELETE` 语句不受租户自动作用域约束**：`do_orm_execute` 只处理 `is_select`。当前代码中唯一的批量删除是对全局表 `access_logs` 的过期清理（`access_stats.py`），不涉及用户数据；对个人/共享表的删除都走 ORM 加载（`db.get`/`select`）+ 守卫 + `db.delete(obj)`。**后续禁止对 Owned/Shared 表写 `db.execute(delete(...).where(...))` 或 `update(...)` 而不显式校验归属。**
2. `user_id` / `owner_id` 允许手工指定（`before_flush` 只在为空时盖章）。新增接口如果接收用户传入的 `owner_id`/`user_id`，必须忽略或校验，否则可能伪造归属。当前主要模型的 Schema（如 `QuestionUpdate`、`BookCreate`）不含归属字段。
3. `session.execute(text(...))` 原生 SQL 不会自动加作用域，目前只有 `SELECT 1`（健康检查），未发现用户数据场景；后续要避免用原生 SQL 查租户数据。

---

## 3. API Key 的保存方式

| 场景 | 存放位置 | 保护方式 |
|---|---|---|
| `.env` 单模型 / `AI_MODELS` | `/opt/zb2027/backend/.env`（宿主机文件，容器 `env_file` 注入） | 文件权限 **600**（已核对 root:root）；`.gitignore` 排除 `backend/.env`；`.dockerignore` 排除 `.env*`；前端永远拿不到；不在接口/日志中输出 |
| 网页导入的自定义模型 | 数据库 `ai_custom_models.api_key_enc` | **Fernet 对称加密**（`services/secret_store.py`，`enc:v1:` 信封；主密钥由 `SECRET_KEY` 经 HKDF-SHA256 派生，不另存盘）；无 `cryptography` 时降级为进程内存，**绝不降级明文入库** |
| 前端展示 | `key_masked`（如 `sk-1***abcd`） | 任何接口只返回掩码；`/api/ai/models` 公开视图不含密钥（测试覆盖） |
| 错误信息 | — | `services/ai.py` 的 `_scrub()` / `_scrub_all()` 会把已知密钥替换为 `***`，并把形似 `sk-...` 的串抹掉；错误信息写库前已脱敏 |
| 探活接口 | — | 使用已存密钥但只返回连通结果/延迟，不回显密钥（测试覆盖） |
| 配置接口 | — | `PUT /api/config` 明确拒绝接收 `ai` 密钥字段（返回 400），避免密钥进入日志/请求记录 |

**注意**：`SECRET_KEY` 同时用于会话票据签名与自定义模型密钥加密；**更换 `SECRET_KEY` 会使已导入的自定义模型密钥无法解密，需重新导入**（`.env` 模型不受影响）。生产 `.env` 权限 600，配置逻辑在首次启动检测到占位值时会自动生成随机串回写 `.env`。

---

## 4. 跨用户私人数据访问专项检查

### 4.1 检查方法

1. 逐项走查所有按 id 取对象的接口（`db.get` / `select`），确认旧 ORM 作用域覆盖（并实测 `db.get` 生效）。
2. 走查共享内容的写入口（题目、词书、单词、AI 模型、网盘资料）是否有 `require_shared_owner` / `require_admin`。
3. 走查系统/备份/管理员类接口是否有 `require_admin` 或独立管理员票据。
4. 用普通账号实际请求敏感端点验证。

### 4.2 ✅ 已修复（原🔴严重）：备份接口缺少管理员守卫

**审计时现象（2026-12-16 修复前）**：在临时测试库中注册一个管理员 + 一个普通账号，普通账号请求：

```
normal GET /api/system/backups            -> 200 | 能看到备份数: 3
normal GET /api/system/backups/not-exists.db -> 404（说明没有 403 管理员拦截）
```

**影响**：`GET /api/system/backups` 会列出 `backend/data/backups/` 下的快照名；`GET /api/system/backups/{name}` 可下载整个 SQLite 快照（包含**所有账号**的 `users` 表密码哈希/盐、私人学习数据、AI 使用记录、自定义模型密文），`POST /api/system/backup` 可让普通账号反复生成快照消耗磁盘。这直接违反"每个账号的私人数据互相隔离"。

**位置**：`backend/app/api/v1/system.py` 的 `list_backups`、`create_backup`、`download_backup`。

**修复内容（2026-12-16，已提交 `59c6d33`，已部署）**：
- 3 个备份路由函数开头均加 `tenancy.require_admin()`（普通账号 403，管理员正常，未登录仍 401）。
- 前端 `frontend/src/pages/Settings.tsx` 的「数据备份」卡片改为仅业务管理员可见（普通账号不再看到报错入口）。
- 新增回归测试 `tests/test_tenancy.py::test_backup_endpoints_admin_only`：普通账号列出/创建/下载备份均 403；管理员可列出备份清单。
- 全量后端测试：`89 passed`；前端 `npm run build` 通过。

**线上部署与验证（2026-12-16 21:40~21:43）**：
1. 部署前一致性快照：`/opt/zb2027/backups/pre-secfix-20261216-214030.db.gz`（915K，`chmod 600`，`gzip -t` 与 `PRAGMA integrity_check` 均 ok）；
2. 上传后端 app 与前端 dist → `docker compose up -d --build` → 健康检查 `{"status":"ok",...}`；
3. 数据核对无变化：`questions=2333`、`users=3`、`plans=7`、`mistakes=7`、`knowledge_nodes=85`、`integrity=ok`；
4. 公网 HTTPS 真实请求验证（临时普通账号 `zzsec97428462`，验证后已删除）：
   - 未登录 `GET /api/system/backups` → **401**
   - 普通账号 `GET /api/system/backups` → **403**
   - 普通账号 `GET /api/system/backups/<任意名>` → **403**
   - 普通账号 `POST /api/system/backup` → **403**
   - 清理后 `users=3`，`vocab_words=3003` 无变化，无残留数据。

> 附注：未登录访问仍由全局门禁返回 401；修复后风险面收敛为"仅业务管理员可访问备份接口"。

### 4.3 ✅ 已修复（原🟠中）：词书全局内容的写入校验缺口

**审计时缺口**：
- `POST /api/vocab/words`：原仅调 `_book_or_404(db, payload.book_id)`（只确认词书对当前账号可见），**没有校验书归属** → 普通账号可往管理员的全局词书里加单词。
- `POST /api/vocab/import/commit`：原同样只调 `_book_or_404`，普通账号可向全局词书批量导入单词。
- 已有防护：词书 PATCH/DELETE 与单词 PATCH/DELETE 已调用 `require_shared_owner`；普通账号看不到其他账号的私有词书。

**修复内容（2026-12-16，同一提交，已部署）**：
- `create_word` 与 `import_commit` 中先取 `book = _book_or_404(...)`，再调用 `tenancy.require_shared_owner(book)`（全局词书对普通账号返回 403，管理员/私有书本人正常）。
- 新增回归测试 `tests/test_tenancy.py::test_user_cannot_add_words_to_admin_global_book`：普通账号对全局词书加词 403、改词书 403、导入提交 403；管理员可正常加词。
- **线上验证（临时普通账号）**：对全局词书 `id=1` 调 `POST /api/vocab/words` → **403**（`这是管理员共享的内容，普通账号不能修改或删除`），并确认 `vocab_words=3003` 无变化、无测试词残留。

### 4.4 已确认无越权的范围

| 数据 | 隔离方式 | 验证 |
|---|---|---|
| 计划/任务/复习项/学习记录/错题/练习/模考/笔记 | `user_id` 自动作用域 + `db.get` 受约束 | 测试 + 实测 |
| AI 会话/消息/用量记录 | `user_id` 自动作用域 | 测试 |
| 知识点掌握度 | `node_progress` 按用户 | 测试 `test_mastery_is_per_user` |
| 词汇进度/错词/笔记 | `user_id` 自动作用域 | 相关测试 |
| 题目（私有/全局） | `owner_id` 作用域 + 写守卫 | 测试 `test_global_questions_shared_private_import_isolated`、`test_cross_user_write_is_forbidden` |
| AI 自定义模型 | `owner_id` 作用域 + 写守卫 | 测试 `test_custom_ai_models_isolated_and_admin_global_readonly` |
| 管理后台统计（`/api/admin/*`） | 独立 `zb_admin` 票据 + 限流 | 测试 `test_admin_flow` |
| 数据库备份 API | `require_admin()` + 回归测试 | 已修复（§4.2） |
| 全局词书加词/导入 | `require_shared_owner(book)` + 回归测试 | 已修复（§4.3） |

---

## 5. 数据库安全

- 类型：SQLite（WAL），无对外数据库端口；仅容器挂载的本地文件。
- 注入风险：业务查询均走 SQLAlchemy ORM / 参数化；全仓未发现把用户输入拼进原生 SQL 的情况（仅 `SELECT 1` 健康检查）。布尔/枚举/长度由 Pydantic Schema 校验。
- 文件权限（线上实测）：
  - `backend/.env` 600 root:root ✅
  - `deploy/certs/server.key` 600 root:root ✅
  - `data/app.db` **644 zb:zb** ⚠️ 建议 `chmod 600`（属主不变；目前仅宿主 zb 账号可读，但同机其他用户可读）
  - `data/` 755 ⚠️ 可收紧为 750
  - 自动备份 `backups/db-*.db.gz` 600 root:root ✅
  - 手工备份 `backups/pre-accounts-20261216-161909.db.gz` **644 root:root** ⚠️ 建议 600（脚本/手动生成时加 `chmod 600`）
- 备份泄露面：应用层备份接口缺管理员守卫（§4.2）；备份文件本身包含全部用户数据，应严格限制权限与访问。
- 数据损坏防护：`PRAGMA integrity_check` 已用于恢复校验；备份用 `.backup()` 处理 WAL；恢复步骤见 [DEPLOYMENT.md §8](DEPLOYMENT.md)。
- 数据库账号/口令：SQLite 无独立账号，依赖宿主文件权限 + SSH 加固。

---

## 6. 文件上传安全

当前只有 3 个上传端点，**文件均在内存中解析、不落盘保存**（`data/uploads/` 目录存在但目前无代码写入，`attachments` 表未被接口使用）：

| 端点 | 大小上限 | 类型校验 | 存储/透传 | 风险与缓解 |
|---|---|---|---|---|
| `POST /api/ai/ocr`（图片识题） | `AI_OCR_MAX_MB` 默认 **8MB**（另受 Nginx `client_max_body_size 25m`） | Pillow 解析，白名单 PNG/JPEG/WEBP/BMP；宽高 16–8000；超 2000px 或 >4MB 会压缩转 JPEG | 仅内存；base64 发给视觉模型 | 解析失败/非法格式返回 400，测试覆盖 |
| `POST /api/questions/import-file`（题库 CSV/XLSX） | `MAX_UPLOAD_MB` 默认 **10MB** | 仅 CSV / XLSX（`openpyxl read_only=True, data_only=True`，不执行宏） | 仅内存解析 | 坏行逐行报错不中断 |
| `POST /api/vocab/import/preview`（词书 CSV/XLSX/TXT/APKG） | `max(MAX_UPLOAD_MB, 20)` = **20MB** | 按扩展名/魔数；XLSX 只读；APKG 用 `zipfile` 只读取 `collection.anki2/anki21` 条目写入 `mkstemp` 临时文件，用完即删 | 临时 `.anki2` 文件（系统临时目录，随机名） | 未见路径穿越/任意写；**未限制解压后体积**（zip bomb 可致内存/CPU 消耗） |

### 6.1 真题资料库原始文件（阶段一，2026-12-17）

| 项 | 现状 |
|---|---|
| 权限 | `/api/exam-bank/*` 全部接口仅业务管理员（`tenancy.require_admin()`）：普通账号 403、匿名 401；不属于 `/api/admin/*` 后台票体系 |
| 上传校验 | 扩展名白名单 `.pdf/.docx/.png/.jpg/.jpeg/.webp/.bmp` + **magic 字节校验**（`%PDF-` / `PK\x03\x04` / 图片头）+ 单文件 50MB + 单卷 30 个/200MB + 全库 5GB 配额（`EXAM_*` 可配）；超限 413、类型/魔数不符 400 |
| 落盘 | 经 `services/storage.py` 抽象层；`storage_key = exam_papers/{paper_id}/{uuid}{ext}`（随机名，不拼原文件名，`..`/绝对路径/反斜杠/冒号一律拒绝）；本地文件 600、子目录 700；数据库不存绝对路径，只存 `storage_key + storage_backend` |
| 读取 | `GET /api/exam-bank/files/{id}` 鉴权流式返回（64KB 分块），支持 `?inline=1` 预览；`X-Content-Type-Options: nosniff`、`Cache-Control: private, no-store`；不挂静态目录、Nginx 只反代 `/api`，普通用户无法拿到原始 PDF/Word/图片 |
| 下载审计 | 每次预览/下载写 `data/logs/exam_bank_audit.jsonl`（`paper_id,file_id,filename,actor_id,actor_name,ip,at`，只追加），可按卷 `GET /papers/{id}/audit` 查看 |
| 元数据与版权 | `source_note`、`copyright_status`、`paper_kind` 上传必填；`authorized` 必须填 `rights_holder`；`source_url` 只接受 http/https，`javascript:` 等 422 |
| 审计不可删 | `exam_paper_files / exam_paper_pages / question_candidates / candidate_revisions / parse_quality_reviews / parse_batches` 外键 `ON DELETE RESTRICT`（SQLite `PRAGMA foreign_keys=ON` 已开启）+ ORM 无 `delete-orphan`；候选题无删除接口（仅 `rejected/superseded`）；试卷仅「零候选/零批次/零审计/零转正题的干净卷」可软删（`deleted_at`），有历史只能归档；直接 SQL 删父行报 `IntegrityError`（测试覆盖） |
| 试点隔离 | 试卷 `publish_status` 默认 `pilot`；后续转正题写 `is_active=False`，现有题库/练习/组卷/统计查询天然不返回；须管理员显式发布才对普通用户可见 |
| 阶段二解析安全 | 解析/候选接口全部仅管理员；AI 只做抽取，服务端复核答案是否在原文/选项/答案卷中，不通过则移入 `ai_suggested_answer` 并标 `inferred`，绝不写 `answer`；候选题只进 `question_candidates`（待审池），**没有自动写入 `questions` 的路径**，也未提供 approve/转正接口；AI 输出严格 JSON + Pydantic 校验，格式异常整批失败不落库；解析期间冻结审核操作（409）；候选编辑/忽略只增写 `candidate_revisions`，`parsed_snapshot` 永不被编辑覆盖；扫描页/图片仅经已配置的视觉模型转写，未配置时记 `none` 不猜测文字；模型密钥仍只经 `services/ai.py` 从 `.env`/加密存储读取，不落库 |
| 已知限制 | ① 阶段二已接入提取/拆题/候选审核，但转正/发布/统计/查重仍待阶段三及以后，候选题不会进入正式题库；② 软删后物理文件保留不自动清理，靠 `GET /storage` 查看用量；③ 对象存储 `s3` 为预留骨架，密钥仅读 `.env`，未安装 boto3 时明确报错不降级；④ 上传仅管理员可用，未接病毒扫描（PDF/图片由管理员渠道提供，需控制来源可信）；⑤ 解析在后台线程串行执行，无 OCR 结果可信度评分（`ocr_confidence` 暂空），人工审核为准 |

其他：

- 上传文件名仅用于判断扩展名，不用于拼接存储路径（无目录穿越风险）。
- `backup.resolve(name)` 用严格正则 `^app-\d{8}-\d{6}-(auto|manual)\.db$` 校验，挡掉 `../` 路径穿越（测试覆盖）。
- 建议（规划/加固）：对 APKG/XLSX 解压大小与条目数设上限；对上传内容大小在读取前检查 `Content-Length`；如未来开放附件持久化，需加类型白名单、随机存储名、权限隔离与病毒扫描评估。

---

## 7. 接口访问限制

| 层 | 机制 | 现状 |
|---|---|---|
| Nginx | `limit_req_zone` 20 req/min（burst 10）仅作用于 `/api/auth/login`、`/api/admin/login` | 已配置 |
| 应用层（账号登录） | 按客户端 IP：`MAX_FAILS=8` 次失败 / `LOCK_SECONDS=300` 秒 → 429；成功登录清空 | 已实现；**内存存储**（重启清空、单进程有效） |
| 应用层（管理员登录） | 同样 8 次/5 分钟锁定（key 前缀 `admin:`） | 已实现 |
| 应用层（旧 PIN 登录） | 同样锁定（key 前缀 `pin:`，仅 PIN 启用时） | 已实现（当前 PIN 禁用） |
| 注册接口 | **无限流**（Nginx 仅限登录）；可被批量注册账号 | ⚠️ 建议增加限流/邀请码/关闭注册开关 |
| 其他业务接口 | **无全局限流**（依赖单 worker 与资源限制） | 已知取舍 |
| AI 调用 | 每日 token/费用额度（管理员配置，当前未设置 = 0 不限）；单次最大输出限制 | 已实现，详见 [AI_COST_MANAGEMENT.md](AI_COST_MANAGEMENT.md) |
| 备份接口 | 仅业务管理员（`require_admin()`） | ✅ 已修复（原无限制，见 §4.2） |

客户端 IP 取值：优先 `cf-connecting-ip` / `x-real-ip`，其次 `x-forwarded-for` 首段，最后 socket；Nginx 已透传 `X-Real-IP`/`X-Forwarded-For`。注意这些头可被客户端伪造——只有经过自家 Nginx 时（`proxy_set_header X-Real-IP $remote_addr` 覆盖）才可靠；若未来直接暴露应用端口，限流可被伪造头绕过（当前 app 只监听 `127.0.0.1:8000`，公网只能经 Nginx）。

---

## 8. 登录安全

### 8.1 已实现的安全特性

| 项 | 实现 |
|---|---|
| 密码存储 | PBKDF2-HMAC-SHA256，120,000 轮，每个账号独立 16 字节随机盐（`secrets.token_hex(16)`）；不存明文；比较用 `hmac.compare_digest` |
| 防用户名枚举（登录） | 账号不存在时也执行一次等成本哈希；错误提示统一为"账号或密码不对，还可再试 N 次"（不区分账号是否存在/密码错） |
| 账号格式/密码强度 | 用户名 `[A-Za-z0-9_.-]{2,32}`；密码至少 8 位（无复杂度要求） |
| 会话票据 | `uid.expires.HMAC(secret_key:pwd_hash, "uid.expires")`；有效期 30 天；改密后所有旧票自动失效 |
| 管理员票据 | 独立 HMAC（key 含 `admin:` 前缀与管理员密码哈希，与普通票据不通用）；有效期 7 天；改密失效 |
| Cookie 安全属性 | `HttpOnly`、`SameSite=Lax`、`Path=/`、`Secure`（当 `X-Forwarded-Proto: https`，线上 Nginx 已设置）；`zb_session` / `zb_admin` / `zb_accounts` 均适用 |
| 本机账号切换 | `zb_accounts` = HMAC 签名的本机已登录账号票据列表（最多 5 个，30 天）；切换仅接受列表内仍有效票据，改密/被重置/停用即时失效；`forget` 可移除；前端 JS 不接触任何票据 |
| CSRF | 依赖 `SameSite=Lax` + 仅 JSON 正文（跨站表单无法直接发 `application/json`）+ CORS 仅允许 localhost 开发源；无独立 CSRF Token（对当前同源 SPA 可接受） |
| 登录锁定 | 8 次失败锁 5 分钟（应用层）+ Nginx 20r/m（见 §7） |
| 首个账号 | 第一个注册账号自动成为业务管理员（`users_count == 0`） |
| 管理员初始化 | `/admin` 管理员由服务器脚本 `scripts/set_admin.py` 创建，不由公网接口创建 |

### 8.2 已识别不足

1. **自助注册开放**：无邮箱/短信验证、无邀请码、无限流、无验证码；垃圾账号无法被管理员在界面禁用（`is_active` 字段存在但无管理界面）。
2. **首个注册者自动成为管理员**：全新部署且公网可达时存在被抢注风险。当前线上已有管理员（`users=3`），此风险已过窗口；新部署时应先通过内网/本机完成首个注册，或改为脚本创建管理员。
3. **退出登录不做服务端吊销**：仅删除当前会话 Cookie；若票被窃取，在 30 天有效期内仍可用（改密可使其全部失效）。为支持免密切换，退出后本机仍保留 `zb_accounts` 账号列表（HttpOnly 签名 Cookie，最多 5 个账号），持有该 Cookie 的人可在这些账号间直接切换；共用设备请在登录页点右侧 × 移除不再使用的账号。没有"设备管理/踢下线/强制登出"功能。
4. **无自助找回密码**：忘记密码需管理员/服务器脚本重置（`accounts.set_password` 有服务函数，但无对外重置接口）。
5. 密码无复杂度策略、无 2FA（当前为个人/小规模使用，可接受）。
6. 旧 PIN 兼容路径保留（`/api/auth/pin`、旧 PIN 票=管理员），建议在确认无旧客户端后移除。

---

## 9. 日志脱敏

| 位置 | 处理 |
|---|---|
| AI 错误信息 | `_scrub`/`_scrub_all` 抹掉已知 API Key、`sk-...` 模式后再写 `ai_usage_logs`/返回错误（测试 `test_fallback_to_backup_model_and_error_scrub` 覆盖） |
| 模型清单/探活/用量 | 仅返回 `key_masked`、模型信息与 token/费用，不返回密钥 |
| 请求体/口令 | 业务日志不打印请求体；密码/口令通过 JSON body 传输，不进入 URL（**例外**：旧 `DELETE /api/auth/pin?current_pin=...` 用 query 传旧口令，会进 Nginx/uvicorn 访问日志；线上 PIN 未启用，且该接口仅兼容遗留） |
| 访问日志（`access_logs` 表） | 仅记录：时间、设备指纹（`sha1(ip|设备签名)` 前 12 位，设备签名只含 OS/机型不含浏览器，同一设备换浏览器合并统计）、IP、User-Agent、路径、状态码；不含请求体与密钥；保留 180 天，启动时清理过期；仅管理员通过 `/admin` 查看 |
| 服务端日志 | uvicorn/Nginx 标准访问日志（路径+状态码+UA），`server_tokens off` 隐藏 Nginx 版本；日志文件在宿主机 `/opt/zb2027/logs` |
| `.env` / 备份 | 不写入日志；`.env` 600；备份含敏感数据需 600 |

**建议**：未来如启用 PIN 或任何带凭证的操作，一律走 JSON body，不要放 URL query；Nginx 访问日志可配置脱敏或关闭 query 记录。

---

## 10. HTTPS 与证书管理

| 项 | 现状（2026-12-16 核对） |
|---|---|
| 域名 | 无，使用 **IP SAN 自签证书**（`SAN = IP:<服务器公网IP>`） |
| 证书位置 | `/opt/zb2027/deploy/certs/`（`ca.crt`、`server.crt`、`server.key`，`server.key` 权限 600 root:root；`deploy/certs/` 已在 `.gitignore`） |
| 有效期 | 服务器证书：2026-12-16 → **2027-07-04**（约 200 天）；CA 根证书：→ **2036-12-13**（约 10 年） |
| TLS | `listen 8443 ssl http2; ssl_protocols TLSv1.2 TLSv1.3;`；`ssl_session_tickets off` |
| 端口 | 仅 8443 对外（UFW），80/443 未开放；APP 绑定 127.0.0.1:8000 仅回环 |
| 客户端使用 | 手机/电脑必须用 `https://<服务器公网IP>:8443` 并安装根证书 `ca.crt`；用 `http://` 会被 Nginx 400 拒绝 |
| 续期 | `bash /opt/zb2027/deploy/gen_certs.sh <服务器公网IP> && systemctl reload nginx`（CA 不换，设备无需重新安装根证书） |
| 安全响应头 | `X-Content-Type-Options: nosniff`、`Referrer-Policy: same-origin`、`X-Frame-Options: SAMEORIGIN`、`server_tokens off` |
| 缺失 | 无 `Strict-Transport-Security`（自签场景可加但效果有限）；无 `Content-Security-Policy` |

**自签证书的固有风险**：需要引导用户信任私有 CA（`ca.crt` 分发需通过可信渠道，否则有中间人替换风险）；部分浏览器/系统对自签证书有警告。未来若有域名，建议换 Let's Encrypt 正规证书并启用 HSTS。

---

## 11. 生产环境安全配置（线上只读核对）

| 项 | 实际状态 | 评价 |
|---|---|---|
| 防火墙 | UFW active，仅放行 `22/tcp`、`8443/tcp` | ✅ 仅必要端口 |
| SSH 生效配置 | `sshd -T`：`permitrootlogin without-password`、`passwordauthentication no`、`pubkeyauthentication yes`、`kbdinteractiveauthentication no`（由 `/etc/ssh/sshd_config.d/99-zb-hardening.conf` 覆盖主配置） | ✅ 密钥登录，密码登录关闭 |
| 应用端口 | Docker 只绑定 `127.0.0.1:8000` | ✅ 公网不可直连 app |
| 容器用户 | 镜像内 `appuser`（uid 1000），非 root | ✅ |
| 容器资源限制 | `mem_limit 640m`、`cpus 1.5`，日志 json-file 10MB×3 | ✅ 控内存/防日志撑爆 |
| 环境变量 | `/opt/zb2027/backend/.env` 权限 **600 root:root**；未设置 `AUTH_DISABLED`（默认 false） | ✅ |
| 当前认证状态 | 业务账号系统启用（3 个真实账号已注册）；`pin enabled: False`；`/admin` 管理员已配置 | ✅ 符合预期 |
| Nginx 配置 | 语法校验通过；安全头、限速、`client_max_body_size 25m`、`server_tokens off` | ✅（缺 HSTS/CSP，见 §10） |
| 定时备份 | `/etc/cron.d/zb2027-backup` 每天 03:30 执行 `deploy/backup.sh` | ✅ |
| 数据库/备份文件权限 | `app.db` 644、部分手工备份 644（见 §5） | ⚠️ 建议收紧 600 |
| CORS | 允许 `http://localhost:5173`、`http://127.0.0.1:5173` | ⚠️ 生产可移除（见 §0） |

---

## 12. 审计结论与建议

### 12.1 好的方面

- 多租户隔离的 ORM 作用域机制（含 `db.get`）经实测有效，核心私人数据（任务、错题、进度、AI 会话、模型、用量）没有发现跨账号越权读取。
- 密码/口令全部 PBKDF2 哈希 + 随机盐；Cookie HttpOnly/SameSite/Secure；改密使旧票失效。
- API Key 加密存库（Fernet）+ 掩码 + 错误脱敏，前端与接口不回显密钥。
- 无域名条件下 HTTPS 已启用，公网仅暴露 8443；SSH 生效配置已加固；容器非 root 且只绑定回环。
- 自动化安全测试覆盖了主要越权与认证场景（`test_auth.py` 3 + `test_admin.py` 2 + `test_tenancy.py` 11 = 16 个用例，其中 4 个为本次审计/修复新增：登录锁定、跨用户改题、备份接口权限、全局词书加词）。

### 12.2 已处理与仍待处理

1. ✅ **（已修复并部署，2026-12-16）备份接口加 `tenancy.require_admin()`**，补回归测试，部署前已做一致性快照，线上验证普通账号 401/403 符合预期，数据无变化（见 §4.2）。
2. ✅ **（已修复并部署，2026-12-16）`POST /api/vocab/words`、`POST /api/vocab/import/commit` 加 `require_shared_owner(book)`**，补测试，线上验证 403（见 §4.3）。
3. ⏳ **仍待处理**：收紧线上文件权限——`chmod 600 /opt/zb2027/data/app.db`、`data/` 改 750、把 644 的手工备份 `pre-accounts-20261216-161909.db.gz` 改为 600（需所有者确认后执行，本次未改动线上文件权限）。
4. ⏳ 其他中低风险项（开放注册限流、会话吊销、移除旧 PIN 兼容、移除生产 CORS 本地源等）见 §0 与 §12.3。

### 12.3 后续加固路线（规划）

- 注册限流 / 关闭自助注册 / 邀请制；管理员界面支持禁用账号；
- 服务端会话吊销（改密、踢下线、会话列表）；
- 移除旧 PIN 兼容路径；
- Nginx 增加 CSP、可评估 HSTS；如换域名改用 ACME 证书；
- 移除生产 CORS 本地开发源；`/api/system/lan`、`/qr`、`/api/config/ai/probe` 限制为管理员；
- 上传解压体积上限、上传接口限流；
- 定期（每月）执行一次依赖漏洞扫描与备份恢复演练。

---

## 附：本次审计实际执行的验证命令（摘要）

```bash
# 本地：普通账号能否访问备份接口（临时库，只读探测，修复前）
#   normal GET /api/system/backups -> 200（列出备份 3 个）
#   normal GET /api/system/backups/not-exists.db -> 404（无 403 管理员拦截）
# 本地：db.get 作用域验证（临时库）—— u2 对 u1 的 Plan/PlanTask：select 0 条、get None

# 修复后（2026-12-16，本地 + 线上验证）：
#   pytest tests/test_tenancy.py -> 11 passed（含备份接口、全局词书加词两个新用例）
#   线上未登录 GET /api/system/backups -> 401
#   线上临时普通账号 GET/POST /api/system/backups* -> 403
#   线上临时普通账号向全局词书 1 加词 -> 403；验证后临时账号已删除（users 仍为 3）

# 线上（只读）：
sshd -T | grep -E "^(permitrootlogin|passwordauthentication|pubkeyauthentication) "
stat -c "%a %U:%G %n" /opt/zb2027/backend/.env /opt/zb2027/data/app.db /opt/zb2027/backups/*.gz
ufw status
openssl x509 -in deploy/certs/server.crt -noout -dates
# 只读查询：pin enabled / admin configured / AUTH_DISABLED
```


## 6.3 历年真题资料库（阶段三 + 阶段五）

- `/api/exam-bank/*` 全部 `require_admin()`：匿名 401、普通账号 403；`POST /retrieve` 的 `include_pilot` 也仅管理员可调用，结果单列标记不混入普通检索。
- 转正/发布安全门槛：版权状态为 `unknown`/`restricted` 时拒绝转正与发布（409 `copyright_blocked`）；`answer_origin='inferred'` 的 AI 推测答案必须人工核定后才能转正；`official` 答案必须带齐文件/页码/原文且与留档原文一致；近似重复需显式 `force+reason` 才可通过（精确重复不可 force，防止重复入库与误覆盖）。
- 发布隔离：转正题 `is_active` 严格跟随试卷 `publish_status`（默认 `pilot` → `False`），普通用户题库/练习/组卷/统计均只读 `is_active=True`；发布/取消发布/归档/软删均写 `candidate_revisions` 与审计日志。
- 官方统计与检索只读已发布 official 卷且答案已审题，排除试点卷/mock/ai_generated/存量未标注/归档/软删/inferred；避免未审定或未授权内容进入对用户展示的统计口径。
- 溯源与核验记录只增不删：`candidate_revisions` / `parse_quality_reviews` 无更新/删除接口，抽样结论提交后不可修改；核验提交、抽样、发布/取消发布均写审计。
- 考纲上传：仅管理员；`copyright_status='authorized'` 必须填写权利人；存储仍走 `services/storage.py`（本地 600/700）并写审计。
- 前端 `readError` 支持结构化 `detail`（如 `copyright_blocked`、`similar_exists`），不泄露服务器路径/堆栈。
