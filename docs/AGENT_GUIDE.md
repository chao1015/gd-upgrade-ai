# AI Agent 开发规范

> 面向未来接手本项目的任何 AI Agent（Codex / Claude Code / Cursor / WorkBuddy 等）与人类开发者。
> 本文定义**必须遵守**的工作流程与红线，目标：不破坏数据、不泄露密钥、不弄坏线上服务、每次变更可追溯可回滚。

配套文档：[../README.md](../README.md)（入口）· [ARCHITECTURE.md](ARCHITECTURE.md) · [DATABASE.md](DATABASE.md) · [API.md](API.md) · [DEPLOYMENT.md](DEPLOYMENT.md) · [DEVELOPMENT.md](DEVELOPMENT.md) · [TESTING.md](TESTING.md) · [SECURITY.md](SECURITY.md) · [AI_COST_MANAGEMENT.md](AI_COST_MANAGEMENT.md) · [CHANGELOG.md](CHANGELOG.md)

---

## 0. 一分钟速览（接手第一件事）

```bash
# 1) 看状态，别急着改
git log --oneline -5
git status --short
git tag --list

# 2) 跑测试确认基线是绿的
cd backend && python -m pytest -q          # 当前基线：89 passed

# 3) 读文档：至少读 ARCHITECTURE → DEVELOPMENT → 与任务相关的专题文档
```

**三条绝对红线**（任何时候不可违反）：
1. **不暴露任何真实密钥**：`.env`、API Key、数据库密码、私钥、会话票据、真实用户密码，一律不得写入代码、文档、提交、日志、聊天回复或截图。
2. **不擅自改动生产环境**：任何影响线上数据库、用户数据、线上服务的操作（部署、迁移、改配置、删文件、改权限）必须先向用户说明影响与回滚方案，**获得明确确认后**再执行。
3. **不擅自删除用户数据**：包括但不限于 `users` / `questions` / `mistakes` / `vocab_*` / `ai_*` / `plans`，以及备份文件。确需清理时先备份、先列出清单、先确认。

---

## 1. 标准工作流程（11 步）

### 第 1 步：开发前阅读项目文档

按任务类型选择**至少**必读文档：

| 任务类型 | 必读 |
|---|---|
| 任何任务 | `README.md`、`ARCHITECTURE.md`、`DEVELOPMENT.md`（功能边界与已知问题） |
| 改数据模型 / 迁移 | `DATABASE.md`（归属模型、迁移机制）、`SECURITY.md` §2 |
| 改接口 / 前端联调 | `API.md`、`ARCHITECTURE.md` §请求链路 |
| 多租户相关 | `SECURITY.md` §1~§2（含已知限制）、`TESTING.md` §4 |
| 改 AI / 计费 | `AI_COST_MANAGEMENT.md`（区分「已实现」与「规划」） |
| 部署 / 运维 | `DEPLOYMENT.md`（含备份恢复）、`SECURITY.md` §生产配置 |

不确定当前实现是什么，**以代码为准**，并把文档与代码的差异当作需要修复的问题记下来。

### 第 2 步：检查当前 Git 分支和项目状态

```bash
git status --short        # 是否有未提交改动（不要覆盖别人的工作）
git branch --show-current # 正常应在 main
git log --oneline -10     # 最近提交，理解上下文
git tag --list            # 最新版本标签（当前 v0.3.0）
```

- 工作区有未提交改动且与本任务无关时，**先询问用户**，不要 `git checkout --` / `reset --hard` 丢弃。
- 新建分支建议：`feat/<简述>`、`fix/<简述>`、`docs/<简述>`；合并回 `main` 前跑全量测试。
- **禁止**把 `.env`、`data/`、`logs/`、`backups/`、`certs/`、`*.key`、`*.pem`、`frontend/dist/` 加入版本控制（`.gitignore` 已排除，不要用 `git add -f` 绕过）。

### 第 3 步：明确修改范围

动手前先写下（对用户可见）：
- 要改哪些文件（后端/前端/测试/文档）；
- 不改什么（明确不触碰的模块）；
- 是否涉及数据库结构、接口契约、权限边界；
- 验证方式（跑哪些测试、是否需要手工验证）。

原则：**最小改动**。用户没要求的重构、升级依赖、改目录结构、改 UI 风格，不做。发现相邻 bug 先报告，不顺手扩大修改面。

### 第 4 步：开发前备份重要数据

只要任务可能触及数据层（模型、迁移、批量脚本、导入导出），**先备份**：

```bash
# 本地：一致性快照（不能用 cp！WAL 模式下会拿到损坏副本）
sqlite3 backend/data/app.db ".backup 'backups/db-$(date +%Y%m%d-%H%M%S).db'"

# 生产：强制用 .backup + 校验，详见 DEPLOYMENT.md §8.4
```

- 备份后必须校验：`gzip -t`（若压缩）+ `PRAGMA integrity_check;` 返回 `ok`。
- 备份文件权限 `chmod 600`，不要提交到 Git，不要外传。
- 涉及 schema 变更的，见 `DATABASE.md` §6.3 迁移前备份要求。

### 第 5 步：不允许未经授权修改生产环境

生产环境 = 阿里云 ECS 上的 `/opt/zb2027`、运行中的容器、宿主 Nginx、cron、UFW、证书、线上数据库与备份。

- 任何部署、重建容器、改 `.env`、改 Nginx/证书、跑迁移、改文件权限、重启服务，**先向用户说明**：做什么、影响什么、预期停机时间、如何回滚、如何验证；**得到确认**后才执行。
- 生产操作前必须已有可用备份（第 4 步）。
- 生产排查默认**只读**：`docker compose ps`、`docker compose logs`、`sqlite3` 只读查询、`curl` 健康检查。
- **禁止**在生产库上做破坏性测试、试跑迁移、执行 `DELETE`/`UPDATE`/`DROP` 调试语句。
- 部署步骤见 `DEPLOYMENT.md` §6；回滚见 §7。

### 第 6 步：不允许擅自删除用户数据

- 任何删除用户数据的需求（清理测试账号、腾空间、重置演示数据），**先列出清单 → 备份 → 用户确认 → 小批量执行 → 逐批校验**。
- 优先软清理或事务内可回滚操作；生产删除前必须备份。
- 禁止 `rm -rf`、`DELETE FROM ...`（无 WHERE）、`DROP TABLE` 这类不可逆操作。
- 备份文件、日志同样属于需要保护的运行数据；清理时遵守 `DEPLOYMENT.md` §8.2 的保留周期，不手工乱删。
- 修改 `tenancy` 相关逻辑时牢记：**个人表 `user_id`、共享表 `owner_id`**，删除共享对象要先检查引用（如词书下的单词）。

### 第 7 步：不允许暴露 API Key

- 真实密钥只存在于：本地/服务器 `backend/.env`（`chmod 600`，不入 Git）、或数据库 `ai_custom_models.api_key_enc`（Fernet 加密）。
- 文档、注释、测试夹具、提交信息、issue、聊天回复中**一律用占位符**（如 `sk-xxxx`、`<your-api-key>`）。
- 日志与错误信息走 `_scrub` / `_scrub_all` 脱敏；新增可能与上游交互的代码，必须保证异常信息不泄露 `Authorization` 头与密钥。
- 接口只返回掩码 `key_masked`，**任何 API 不得返回密钥明文**（含管理员接口）。
- 提交前必查：
  ```bash
  git diff --cached | grep -inE "sk-[a-z0-9]{10,}|api[_-]?key\s*[:=]\s*['\"][^'\"]{8,}|password\s*[:=]\s*['\"][^'\"]{4,}" || echo "no secret pattern"
  ```
- 怀疑密钥已泄露：**立即告知用户**，建议在上游控制台吊销并轮换，再排查泄露范围；不要在会话里回显密钥本身。

### 第 8 步：修改后执行测试

```bash
# 后端全量（必须）
cd backend && python -m pytest -q            # 当前基线 89 passed

# 针对性
python -m pytest tests/test_tenancy.py -q    # 多租户 / 权限
python -m pytest tests/test_migration.py -q  # 旧库升级无损

# 前端（改前端必须）
cd frontend && npm run typecheck && npm run build
```

- 新增功能 / 修 bug **必须补测试**；安全相关改动优先补权限与越权测试（参考 `TESTING.md` §3~§5）。
- 测试未实际运行就不要写「已通过」；无法验证的项明确标记「未验证」及原因。
- 不得为了让测试变绿而删测试、跳过断言、放宽业务校验；若测试本身有误，说明理由后再改测试。
- AI 相关测试用 `monkeypatch` mock 上游，**禁止在测试里发真实请求消耗额度**。

### 第 9 步：更新相关技术文档

改动与文档的对应关系（**同一提交内完成**，不要留「以后再补」）：

| 改动内容 | 需同步更新 |
|---|---|
| 新增/修改/删除接口 | `docs/API.md` |
| 表结构、字段、约束、迁移逻辑 | `docs/DATABASE.md` |
| 目录结构、模块职责、请求链路、技术栈 | `docs/ARCHITECTURE.md` |
| 部署步骤、环境变量、备份/恢复/回滚 | `docs/DEPLOYMENT.md` |
| 开发命令、功能状态（已实现/未实现/已知问题） | `docs/DEVELOPMENT.md` |
| 测试框架、用例、覆盖范围、命令 | `docs/TESTING.md` |
| 权限、密钥、隔离、生产安全配置 | `docs/SECURITY.md` |
| 模型、单价、计费口径、成本核算 | `docs/AI_COST_MANAGEMENT.md` |
| 文档入口与导航 | `README.md` |

硬性要求：
- **区分「已实现」与「规划/未实现」**，不要把计划写成现状；未验证的标注「未验证」。
- 文档里的命令必须与项目实际一致（路径、参数、脚本名），不确定就实跑一遍再写。
- 涉及真实密钥、真实用户数据的示例必须脱敏。

### 第 10 步：更新 CHANGELOG

在 `docs/CHANGELOG.md` 顶部新增/补充本次条目，写清：
- 版本/日期、目标一句话；
- 后端 / 前端 / 文档各改了什么；
- 验证结果（实际测试数字、是否部署、线上验证结论）；
- 若为修复，写明原问题与影响范围（便于后人理解「为什么这样改」）。

提交信息用约定式前缀：`feat:` / `fix:` / `docs:` / `test:` / `chore:` / `refactor:`，正文说明动机与影响面；**禁止**包含密钥、真实账号密码、服务器口令。

### 第 11 步：交付说明（修改文件清单 / 测试结果 / 回滚方案）

每次交付给用户的最终回复，必须包含：

1. **修改文件清单**：新增/修改/删除的文件及各自作用（业务代码 / 测试 / 文档）。
2. **测试结果**：实际执行的命令与输出摘要（如 `89 passed`、`npm run build` 成功），未执行的明确写「未验证」。
3. **影响范围**：是否涉及数据库迁移、接口契约变更、权限调整；是否已部署及线上验证结果。
4. **回滚方案**：
   - 代码：`git revert <commit>` 或切回上一 tag（如 `v0.3.0`）后按 `DEPLOYMENT.md` §6/§7 重新部署；
   - 数据：用第 4 步的备份按 `DEPLOYMENT.md` §8.5 恢复（先校验 `gzip -t` + `integrity_check`）；
   - 前端：回退 `frontend/dist` 到上一版构建产物。
5. **遗留风险 / 待确认事项**：明确列出需要用户决策的点（如权限收紧、远程仓库创建、上线窗口）。

---

## 2. 多租户开发专项注意（本项目最高风险区）

1. **所有新表必须先定归属**：个人数据用 `OwnedMixin`（`user_id`），共享内容用 `SharedMixin`（`owner_id`，NULL = 全局）；不要新增无归属的表。
2. **查询不要绕开作用域**：用 ORM `select` / `db.get`（自动过滤）；禁止对 Owned/Shared 表写裸 `db.execute(update/delete(...))` 或 `text()` 原生 SQL 查租户数据（见 `SECURITY.md` §2.4）。
3. **写入必须有守卫**：管理员操作 `require_admin()`；改删共享对象 `require_shared_owner(obj)`；使用共享对象 `require_can_use_shared(obj)`；个人对象 `require_owner(obj)`。只读共享内容时普通账号可读，**不可写**。
4. **不要信任客户端传入的 `user_id` / `owner_id`**：Schema 不应暴露归属字段；如必须接收，服务端强制覆盖并校验。
5. **每加一个跨用户场景就加一个测试**：至少覆盖「A 拿不到 B 的」「B 改不了 A 的」「普通账号改不了全局的」。示例见 `tests/test_tenancy.py`。
6. **ContextVar 陷阱**：线程池 / 后台任务中必须 `copy_context()` 传递租户上下文；闭包捕获 `uid`，**不要用默认参数**（历史串号 bug 根因）；配置/模型缓存按 uid 分桶。

---

## 3. 安全与密钥速查

```bash
# 生产只读体检（示例，具体地址/凭据见 DEPLOYMENT.md §2，不得写入文档）
# 1) 服务与健康
curl -sk https://<host>:8443/api/health
# 2) 未登录必须 401/403
curl -sk -o /dev/null -w '%{http_code}\n' https://<host>:8443/api/auth/me
# 3) 备份接口未授权不可达
curl -sk -o /dev/null -w '%{http_code}\n' https://<host>:8443/api/system/backups
# 4) 文件权限（.env / app.db / 备份应为 600）
```

- 发现越权/泄露类缺陷：先写复现与影响 → 告知用户 → 获授权后修复 + 补测试 + 备份 → 部署 → 线上验证 → 清理测试数据 → 更新 `SECURITY.md` 与 `CHANGELOG.md`。
- 管理后台两套身份不可混用：`zb_session`（业务账号，`users.role`）与 `zb_admin`（`/admin` 后台）。新增管理接口先确认属于哪一套。

---

## 4. 禁止事项清单（Do Not）

- ❌ 把 `.env`、密钥、证书私钥、数据库文件、备份、用户上传资料提交到 Git 或上传到任何远程。
- ❌ 未经确认部署 / 重启生产 / 改生产配置 / 改服务器文件权限。
- ❌ 在生产库执行迁移、测试、清理、`DROP`、无 `WHERE` 的 `UPDATE/DELETE`。
- ❌ 删除或覆盖用户数据、备份文件。
- ❌ 伪造测试结果，或把未实现/未验证的功能写成已实现。
- ❌ 绕过 `tenancy` 守卫、关闭租户作用域、在日志/响应返回密钥明文或密码哈希。
- ❌ 擅自大规模重构、升级主依赖、改目录结构或接口契约（超出任务范围）。
- ❌ 直接 `git push --force` 到 `main` 或改写已发布历史（除非用户明确要求且已知风险）。

---

## 5. 常见任务执行清单

### 5.1 修 Bug
读相关文档 → 写复现（最好先写失败测试）→ 最小修复 → 全量测试 → 补/更新文档与 CHANGELOG → 提交 → 交付说明。

### 5.2 加接口 / 改接口
确认归属与权限守卫 → 实现 + Schema → `API.md` 同步 → 补测试（含越权）→ 前端联调（如涉及）→ 全量测试 + `npm run build` → CHANGELOG。

### 5.3 改数据模型
先备份 → 改模型 → 在 `ensure_schema` 补「只增不改」的升级逻辑（补列/索引/事务内重建约束）→ 用真实库副本跑迁移验证零丢失 → 补 `test_migration.py` → `DATABASE.md` 同步 → 获确认后部署（部署前再备份一次）。

### 5.4 上线发布
确认范围与授权 → 生产备份并校验 → 上传代码/构建产物 → `docker compose up -d --build` → 健康检查 → 只读数与接口验证 → 观察日志 → 记录到 `CHANGELOG.md` / `DEPLOYMENT.md`（若流程有变化）→ 向用户汇报结果与回滚方式。

---

## 6. 快速索引

| 我要…… | 看这里 |
|---|---|
| 了解系统怎么搭的 | `ARCHITECTURE.md` |
| 查某个接口 | `API.md` |
| 查表结构 / 归属 | `DATABASE.md` |
| 本地跑起来 / 跑测试 | `README.md`、`TESTING.md` |
| 部署 / 回滚 / 备份恢复 | `DEPLOYMENT.md` §6~§8 |
| 权限与密钥红线 | `SECURITY.md` |
| AI 成本 / 计费边界 | `AI_COST_MANAGEMENT.md` |
| 当前功能到哪一步 | `DEVELOPMENT.md`、`CHANGELOG.md` |
