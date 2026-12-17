# 数据库结构与数据关系

> 面向接手者。本文描述 SQLite 库 `app.db` 的全部表、字段、关系、归属模型与迁移机制。
> 配套：[ARCHITECTURE.md](ARCHITECTURE.md)、[API.md](API.md)、[DEPLOYMENT.md](DEPLOYMENT.md)（备份恢复）。

---

## 1. 基本信息

| 项 | 值 |
|---|---|
| 类型 | SQLite 3，单文件 |
| 路径 | 本地 `backend/data/app.db`；生产 `/opt/zb2027/data/app.db`（Docker 卷挂载） |
| 模式 | WAL（读写并发更好，产生 `-wal` / `-shm` 伴随文件） |
| 表数量 | 41 张（含 1 张多对多关联表 `question_nodes`；2026-12-17 真题资料库阶段一新增 8 张） |
| 建表方式 | SQLAlchemy `Base.metadata.create_all()` + 自研轻量迁移 `ensure_schema()` |
| 当前数据规模 | 题库 2333 题、知识点 85、科目 4、词书 1（生产，2026-12-16） |

**所有表清单**（按域）：

| 域 | 表 |
|---|---|
| 账号与配置 | `users`、`user_configs`、`app_config` |
| 内容 | `subjects`、`knowledge_nodes`、`questions`、`question_nodes`（关联表）、`study_materials` |
| 学习 | `review_items`、`review_logs`、`study_sessions`、`plans`、`plan_tasks`、`node_progress` |
| 练习与考试 | `practice_sessions`、`practice_items`、`code_submissions`、`mistakes`、`exams`、`exam_questions` |
| 单词 | `vocab_books`、`vocab_words`、`vocab_progress`、`vocab_review_logs`、`vocab_mistakes`、`vocab_ai_notes` |
| 杂项/AI/运维 | `notes`、`attachments`、`ai_custom_models`、`ai_threads`、`ai_messages`、`ai_usage_logs`、`access_logs` |
| 历年真题资料库（阶段一建表，阶段二起写入） | `exam_papers`、`exam_paper_files`、`exam_paper_pages`、`parse_batches`、`question_candidates`、`candidate_revisions`、`parse_quality_reviews`、`syllabus_documents`（详见 `docs/13-历年真题资料库方案.md` §5；阶段二仅写入 `exam_paper_pages` / `parse_batches` / `question_candidates` / `candidate_revisions`，无结构变更） |

---

## 2. 多租户归属模型（最重要的设计）

系统用**两个可空归属列**实现「个人数据隔离 + 全局内容共享」，由 `app/core/tenancy.py` 的两个 ORM 钩子自动维护：

| Mixin | 归属列 | 列为空（NULL）的含义 | 列非空的含义 |
|---|---|---|---|
| `OwnedMixin` | `user_id` | 管理员/历史数据；**普通账号看不到** | 属于某账号的个人数据 |
| `SharedMixin` | `owner_id` | **管理员导入的全局内容，所有账号可见** | 某账号自己导入的私有内容，仅本人可见 |

### 2.1 归属分类（哪些表用哪种）

**个人表（`user_id`，OwnedMixin）** —— 每个账号独立：
```
review_items, review_logs, study_sessions, plans, plan_tasks, node_progress,
notes, attachments, ai_threads, ai_messages, ai_usage_logs,
practice_sessions, practice_items, code_submissions, mistakes, exams, exam_questions,
vocab_progress, vocab_review_logs, vocab_mistakes, vocab_ai_notes
```

**共享表（`owner_id`，SharedMixin）** —— 全局 + 私有两层：
```
questions, vocab_books, vocab_words, ai_custom_models, study_materials
```

**无归属列（全局）**：
```
users, user_configs（用 user_id 列直接关联，但不走 Mixin）, app_config,
subjects, knowledge_nodes, access_logs, question_nodes
```

**无归属列（真题资料库，仅管理员接口）**：
```
exam_papers, exam_paper_files, exam_paper_pages, parse_batches,
question_candidates, candidate_revisions, parse_quality_reviews, syllabus_documents
```
这些表不进入多租户自动作用域，接口一律 `tenancy.require_admin()`；表间外键统一 `ON DELETE RESTRICT`（配合 `PRAGMA foreign_keys=ON` 阻止级联删除），候选题无删除接口（只 `rejected`/`superseded`），试卷只允许「干净卷软删除（`deleted_at`）」或「归档」；审计/留档表只增不删。

> 说明：`subjects` 和 `knowledge_nodes` 是管理员统一维护的结构，所有账号共享；普通账号只能改自己的掌握度（写在 `node_progress`），不能改知识点结构。

### 2.2 两个 ORM 钩子如何工作

1. **SELECT 自动作用域**（`do_orm_execute`）：
   - 普通账号（`current_uid = 具体 id`）：`OwnedMixin` 表追加 `WHERE user_id = uid`；`SharedMixin` 表追加 `WHERE owner_id IS NULL OR owner_id = uid`。
   - 管理员（`current_uid = None`）：不加过滤，看见全部。
   - 通过 `with_loader_criteria` 实现，对关联懒加载、聚合子查询同样生效。

2. **INSERT 自动盖章**（`before_flush`）：
   - 新建 `OwnedMixin` 记录时，若 `user_id` 为空 → 自动填当前账号 id。
   - 新建 `SharedMixin` 记录时，若 `owner_id` 为空 → 自动填当前账号 id（管理员为 NULL，即全局）。

> **重要陷阱（已修复，勿回退）**：作用域里的 lambda 必须**闭包捕获** `uid`（`lambda cls: cls.user_id == uid`），不能用默认参数 `lambda cls, uid=uid`。SQLAlchemy 对 lambda 做缓存键分析时只提取闭包变量，默认参数会被当成常量固化，导致第二个账号复用第一个账号编译好的语句、看到别人的数据。

### 2.3 写权限守卫

`core/tenancy.py` 提供显式守卫函数，路由在修改全局内容时调用：

| 函数 | 用途 |
|---|---|
| `require_admin()` | 只允许管理员（个人数据以外的全局设置，如判分策略、知识点结构、科目） |
| `require_owner(obj)` | 只允许对象本人修改（个人数据） |
| `require_shared_owner(obj)` | 共享内容：全局的只有管理员能改；私有的只有本人能改 |
| `require_can_use_shared(obj)` | 使用（非修改）共享内容：全局的所有账号可用；私有的只有本人可用 |

---

## 3. 表结构详解

> 字段类型简写：`int`=Integer、`str`=String、`float`=Float、`bool`=Boolean、`dict`=JSON、`list`=JSON、`datetime`=UTCDateTime（存 UTC）。
> 每张表默认有 `id: int PK`（`app_config` 例外，主键是 `key`）。
> 下列「归属」列见 §2；未标注归属的表无 `user_id`/`owner_id`。

### 3.1 账号与配置

**`users`（归属：无）** — 用户账号
| 字段 | 类型 | 说明 |
|---|---|---|
| id | int PK | |
| username | str | 唯一，登录名 |
| pwd_hash | str | PBKDF2 哈希（不含盐） |
| salt | str | 随机盐 |
| role | str | `admin` / `user` |
| nickname | str | 显示名 |
| is_active | bool | 是否启用 |
| created_at / last_login_at | datetime | 创建 / 最后登录 |

**`user_configs`（归属：user_id 列）** — 按账号隔离的偏好
| 字段 | 类型 | 说明 |
|---|---|---|
| user_id | int | 关联 users.id |
| key | str | 配置段名，如 `exam` / `goal` |
| value | dict | JSON 配置内容 |
| updated_at | datetime | |
| 约束 | | `UNIQUE(user_id, key)` |

**`app_config`（归属：无）** — 全局配置，key-value
| 字段 | 类型 | 说明 |
|---|---|---|
| key | str PK | 配置段名，如 `grading` / `ai` / `exam`（全局默认）|
| value | dict | JSON 内容 |
| updated_at | datetime | |

> 配置读取逻辑：`config_service.get_section()` 先取全局默认，普通账号再用 `user_configs` 覆盖 `exam`/`goal` 段。即管理员改全局考试日期后，未单独设置过的账号会跟随全局值。

### 3.2 内容（科目 / 知识点 / 题库）

**`subjects`（归属：无）** — 科目
| 字段 | 类型 | 说明 |
|---|---|---|
| name | str | 唯一，如「政治理论」 |
| code / color | str | 英文代号 / 主题色 |
| exam_weight / full_score / target_score | float | 权重 / 卷面满分 / 目标分 |
| exam_duration_min | int | 考试时长 |
| is_active / sort_order | bool / int | 启用 / 排序 |

**`knowledge_nodes`（归属：无）** — 三级知识树（level 1 模块 / 2 章节 / 3 知识点）
| 字段 | 类型 | 说明 |
|---|---|---|
| subject_id | int FK→subjects.id | 所属科目 |
| parent_id | int FK→knowledge_nodes.id | 父节点（自关联） |
| level | int | 层级 1/2/3 |
| title / code | str | 名称 / 编码 |
| importance | int | 重要度 |
| mastery / status | float / str | **管理员视角**的掌握度与状态（普通账号的实际进度在 `node_progress`） |
| summary / sort_order | str / int | 摘要 / 排序 |

**`questions`（归属：owner_id，共享表）** — 题库
| 字段 | 类型 | 说明 |
|---|---|---|
| subject_id | int FK→subjects.id | 所属科目 |
| type | str | 题型：single/multiple/fill/judge/short/program 等 |
| stem / options / answer / answer_alt | str / list / str / str | 题干 / 选项 / 答案 / 备选答案 |
| analysis / source | str | 解析 / 来源 |
| difficulty / score | int / float | 难度 / 分值 |
| tags | list | 标签 |
| stem_hash | str | 题干哈希（导入去重） |
| is_active | bool | 是否启用（真题 `pilot` 卷转正时为 `False`，发布后才 `True`） |
| source_type | str \| null | 2026-12-17 新增：`official/mock/ai_generated`；存量 2333 题为 `NULL`（未标注） |
| paper_id | int \| null | 新增：来源试卷 `exam_papers.id`（旧库 ADD COLUMN 无 FK） |
| source_year | int \| null | 新增：来源年份 |
| norm_hash | str \| null | 新增：归一化题干 SHA-256（启动回填存量、幂等；新增/导入题目时同步写入） |
| simhash | int \| null | 新增：归一化题干 64-bit SimHash（有符号存储；近似查重） |

**`question_nodes`（关联表，无归属）** — 题目 ↔ 知识点多对多
| 字段 | 说明 |
|---|---|
| question_id | FK→questions.id，CASCADE |
| node_id | FK→knowledge_nodes.id，CASCADE |

**`study_materials`（归属：owner_id，共享表）** — 网盘资料（网盘链接）
| 字段 | 类型 | 说明 |
|---|---|---|
| title | str | 资料名称（≤120） |
| url | str | 网盘链接（≤1000，仅 http/https） |
| provider | str | 网盘类型：夸克网盘 / 百度网盘 / 阿里云盘 / 天翼云盘 / 123云盘 / 蓝奏云 / 其他网盘（未填时按域名自动识别） |
| category | str | 分类标签（如 政治 / 英语，可空） |
| description | text | 说明（可空） |
| sort_order / is_active | int / bool | 排序 / 是否上架 |
| created_at / updated_at | datetime | 创建 / 更新时间 |
> 管理员创建的资料 `owner_id=NULL`（全局共享）；写接口仅管理员可用（`require_admin()`），普通账号只读。下架后普通账号不可见，管理员仍可通过 `include_inactive=true` 管理。

### 3.3 学习（复习 / 学习记录 / 计划 / 掌握度）

**`review_items`（归属：user_id）** — SM-2 复习项
| 字段 | 说明 |
|---|---|
| item_type / ref_id | 复习对象类型（知识点/题/单词等）与引用 id |
| subject_id | 所属科目 |
| ease / interval_days / reps / lapses | SM-2 参数：简易度 / 间隔 / 复习次数 / 遗忘次数 |
| due_at | 下次到期时间 |
| last_rating / last_reviewed_at / state | 上次评分 / 上次复习 / 状态 |
| 约束 | `UNIQUE(user_id, item_type, ref_id)` |

**`review_logs`（归属：user_id）** — 复习历史
| 字段 | 说明 |
|---|---|
| review_item_id | 关联复习项 |
| rating / prev_interval / new_interval / prev_ease / new_ease | 评分与 SM-2 参数变化 |
| reviewed_at | 复习时间 |

**`study_sessions`（归属：user_id）** — 学习计时记录
| 字段 | 说明 |
|---|---|
| subject_id / node_id | 关联科目 / 知识点（可空） |
| source | 来源 |
| duration_sec | 时长（秒） |
| started_at / ended_at / note | 起止时间 / 备注 |

**`plans`（归属：user_id）** — 计划
| 字段 | 说明 |
|---|---|
| period_type | 周期类型 |
| start_date / end_date | 起止日期 |
| generated_by / algo_version / note | 生成方式 / 算法版本 / 备注 |

**`plan_tasks`（归属：user_id）** — 计划任务
| 字段 | 说明 |
|---|---|
| plan_id | FK→plans.id（可空） |
| plan_date | 任务日期 |
| subject_id / node_id | 关联科目 / 知识点 |
| task_type / title | 类型 / 标题 |
| target_minutes / target_count | 目标时长 / 题数 |
| actual_minutes / actual_count | 实际完成 |
| status / priority | 状态 / 优先级 |
| carry_over_from / note | 顺延来源 / 备注 |
| timer_started_at / completed_at | 计时开始 / 完成时间 |

**`node_progress`（归属：user_id）** — 普通账号的知识点掌握度
| 字段 | 说明 |
|---|---|
| node_id | 知识点 id |
| mastery / status | 掌握度 / 状态 |
| 约束 | `UNIQUE(user_id, node_id)` |

> 读路径用 `services/review.py` 的 `mastery_of()` / `mastery_expr()` / `overlay_mastery()` 把个人进度叠加到知识点上；管理员直接写 `knowledge_nodes.mastery/status`。

### 3.4 练习与考试

**`practice_sessions`（归属：user_id）** — 练习会话
`mode / title / subject_id / config(JSON) / status / total_count / correct_count / score / duration_sec / started_at / ended_at`

**`practice_items`（归属：user_id）** — 会话中的每道题
`session_id / question_id(FK) / order_index / user_answer / is_correct / score_awarded / time_spent_ms / answered_at / ai_comment`

**`code_submissions`（归属：user_id）** — 编程题提交
`item_id / language / code / compile_ok / compile_output / run_output / cases_result(JSON) / passed_count / total_count`

**`mistakes`（归属：user_id）** — 错题本
`question_id / subject_id / node_id(FK) / last_wrong_answer / error_reason / status / wrong_count / first_wrong_at / last_wrong_at / resolved_at / note`
> 约束 `UNIQUE(user_id, question_id)`：多账号可各自收藏同一道全局题。

**`exams`（归属：user_id）** — 模拟考试
`title / subject_id / config(JSON) / total_score / duration_min / status / session_id / score / report(JSON) / started_at / submitted_at / created_at`

**`exam_questions`（归属：user_id）** — 考试中的每道题
`exam_id / question_id(FK) / section / order_index / score / user_answer / is_correct / score_awarded`

### 3.5 英语单词

**`vocab_books`（归属：owner_id，共享表）** — 词书
`name / description / color / source / sort_order / is_active / created_at / updated_at`

**`vocab_words`（归属：owner_id，共享表）** — 单词
`book_id / word / word_norm / phonetic / meaning / definition / part_of_speech / example / example_translation / synonyms / antonyms / audio_url / extra(JSON)`

**`vocab_progress`（归属：user_id）** — 个人背词进度（SM-2）
`book_id / word_id / state / ease / interval_days / reps / lapses / correct_count / wrong_count / last_rating / is_favorite / due_at / last_reviewed_at / mastered_at`

**`vocab_review_logs`（归属：user_id）** — 背词历史
`book_id / word_id / mode / rating / is_correct / user_answer / response_ms / is_new / reviewed_at`

**`vocab_mistakes`（归属：user_id）** — 错词本
`book_id / word_id / wrong_count / first_wrong_at / last_wrong_at / source / status / mastered_at / note`

**`vocab_ai_notes`（归属：user_id）** — AI 生成的单词笔记
`word_id / kind / content_md / model / is_edited`

### 3.6 杂项 / AI / 运维

**`notes`（归属：user_id）** — 笔记
`subject_id / node_id / title / content_md / is_pinned`

**`attachments`（归属：user_id）** — 上传附件
`owner_type / owner_id / filename / stored_path / mime / size`

**`ai_custom_models`（归属：owner_id，共享表）** — 用户导入的 AI 模型
`slug / label / provider / base_url / model / api_key_enc（加密密钥）/ key_masked / vision / price_in / price_out / max_output_tokens / enabled`
> 密钥由 `secret_store` 用 Fernet 加密（主密钥由 `SECRET_KEY` 经 HKDF 派生），任何接口只返回 `key_masked`。

**`ai_threads`（归属：user_id）** — AI 对话会话
`title / subject_id / node_id / context_type / kind / question_id / mistake_id / model_id / context(JSON)`

**`ai_messages`（归属：user_id）** — 对话消息
`thread_id / role / content_md / model / tokens_in / tokens_out / latency_ms / error / meta(JSON)`

**`ai_usage_logs`（归属：user_id）** — AI 调用流水（额度/费用统计）
`thread_id / purpose / provider / model_id / model / status / tokens_in / tokens_out / latency_ms / cost / error / created_at`

**`access_logs`（归属：无）** — 设备访问流水（管理后台统计）
`ts / device_id / ip / ua / path / status`

---

## 4. 核心数据关系图

```
subjects 1───* knowledge_nodes（自关联三级树）
    │              │
    │              *───* questions      （经 question_nodes）
    │                     │
    └──* questions        ├──* practice_items ───* practice_sessions
                          ├──* mistakes
                          ├──* exam_questions ───* exams
                          └──* ai_threads(question_id)

users 1───* user_configs（exam/goal 各一行）
users 1───* [几乎所有 OwnedMixin 表，通过 user_id]

vocab_books 1───* vocab_words
    vocab_words 1───* vocab_progress / vocab_review_logs / vocab_mistakes / vocab_ai_notes

ai_threads 1───* ai_messages
ai_threads / ai_messages ─── ai_usage_logs（调用流水，独立记录）
```

---

## 5. 迁移机制（`app/db/migrate.py`）

**原则：只增不改。** 不删列、不改类型、不删索引，因此永远不会因迁移丢数据。

- `create_all()` 只创建新表，不给已有表补列。
- `ensure_schema(engine)` 在每次启动（`seed.init_db()`）执行：
  - 缺失的列 → `ALTER TABLE ADD COLUMN`（归属列一律可空）；
  - 缺失的索引 → `CREATE INDEX IF NOT EXISTS`；
  - 旧库唯一约束重建（见下）。

**多租户唯一约束重建**（`_rebuild_multi_tenant_uniques`）：
旧库的 `mistakes.question_id` 与 `review_items(item_type, ref_id)` 是全局唯一，导致两个账号无法收藏同一道共享题。迁移时检测旧 DDL 标记，在**事务内**建新表 → 拷贝全列 → 换名 → 恢复索引，全程失败即回滚，不丢一行。SQLite 不能 `ALTER` 删约束，只能这样重建。

> 新增字段必须遵循：模型里声明为可空或有默认值，并在 `ADDED_COLUMNS` / `ADDED_INDEXES` 登记，旧库才能平滑升级。

---

## 6. 备份与恢复

> 完整操作手册（备份机制、保留周期、恢复步骤、演练记录、失败处理）见 [DEPLOYMENT.md §8](DEPLOYMENT.md)。这里只列与数据相关的要点。

### 6.1 备份对象

| 对象 | 本地开发路径 | 生产路径 | 说明 |
|---|---|---|---|
| SQLite 数据库 | `backend/data/app.db` | `/opt/zb2027/data/app.db`（容器内 `/app/data/app.db`） | WAL 模式，伴随 `app.db-wal` / `app.db-shm` |
| 上传资料 | `backend/data/uploads/` | `/opt/zb2027/data/uploads/` | 应用文件，系统层每周日归档 |
| 应用层快照 | `backend/data/backups/app-*.db` | `/opt/zb2027/data/backups/app-*.db` | 应用自动/手动快照 |
| 系统层快照 | — | `/opt/zb2027/backups/db-*.db.gz` | cron 每日备份 |

**关键规则**：WAL 模式下不要用 `cp app.db` 备份或恢复，会拿到不一致数据。必须用 `sqlite3 .backup` / SQLite `Connection.backup()`（`app/services/backup.py` 与 `deploy/backup.sh` 都已这样实现）。恢复时还必须删除旧的 `-wal` / `-shm` 文件。

### 6.2 自动备份与保留周期

| 层 | 触发方式 | 命名 | 保留 |
|---|---|---|---|
| 应用层（`services/backup.py`） | 服务启动时 `maybe_auto()`：距上次自动快照超过 24 小时补一份；设置页可手动「立即备份」 | `data/backups/app-YYYYmmdd-HHMMSS-auto.db` / `-manual.db` | 自动 7 份、手动 20 份（`KEEP_AUTO=7` / `KEEP_MANUAL=20`，超出自动清理） |
| 系统层（`deploy/backup.sh`） | cron `/etc/cron.d/zb2027-backup` 每天 **03:30**（日志 `/opt/zb2027/logs/backup.log`） | `backups/db-YYYYmmdd-HHMMSS.db.gz`（`chmod 600`） | **30 天**（`find -mtime +30 -delete`） |
| 系统层 · 上传资料 | 每周日且 `uploads/` 非空 | `backups/uploads-YYYYmmdd-HHMMSS.tar.gz` | **8 周**（56 天） |

> 手动命名的快照（如迁移前的 `pre-accounts-20261216-161909.db.gz`）**不匹配自动清理规则**，需要人工按需清理。

### 6.3 迁移前备份（强制）

任何升级/迁移（含启动时 `ensure_schema()` 自动补列、唯一约束重建）前先做一份快照，并校验通过后再继续。2026-12-16 多租户上线前已在生产生成 `backups/pre-accounts-20261216-161909.db.gz`。命令见 `DEPLOYMENT.md §8.4`。

### 6.4 恢复与失败处理

**恢复摘要**（完整步骤见 `DEPLOYMENT.md §8.5`）：

1. 先在 `/tmp` 解压快照，确认 `gzip -t` 与 `PRAGMA integrity_check` 为 `ok`——**不在正式库上试**；
2. 停服务 `docker compose stop app`；把现有 `app.db` 与 `-wal`/`-shm` 以时间戳备份保留（故障现场）；
3. 解压快照覆盖 `app.db` → 删除旧 `-wal`/`-shm` → `chown 1000:1000 data/app.db`；
4. 启动服务，核对 `/api/health`、日志与关键表行数（`users`、`questions`、`knowledge_nodes`）；
5. 恢复失败（快照损坏 / 恢复后起不来 / 数据不对）→ 换上一份快照，或把 `before-restore-*` 换回原位先回到恢复前状态，再排查。详见 `DEPLOYMENT.md §8.7`。

**恢复演练记录（2026-12-16）**：在线上服务器 `/tmp/zb_restore_drill` 解压 `pre-accounts-20261216-161909.db.gz` 副本验证：`gzip -t` ok、`PRAGMA integrity_check` ok、29 张表、`questions=2333`、`knowledge_nodes=85`、`subjects=4`；演练后已清理临时文件。**这是副本演练，未对正式库做任何破坏性操作。**

### 6.5 英语阅读训练新增表（阶段 1 三表 + 阶段 2 B+ 目标词表）

- 阶段 1 只新增 3 张表，不修改 `vocab_words / vocab_progress / vocab_mistakes` 等任何现有表结构；阶段 2 B+ 再新增第 4 张表 `reading_article_targets`，同样不改动任何现有表（含前 3 张 `reading_*`）。均由 `Base.metadata.create_all` 自动建表（旧库启动即补建），`migrate.py` 无需改动。
  - `reading_articles`：`id / no / title / topic / difficulty / book_id / paragraphs_json / translation_json / questions_json / answer_json / analysis_json / content_fingerprint(UNIQUE) / publish_status / word_count / owner_id / 时间戳`。
  - `reading_article_targets`（阶段 2）：`id / article_id(FK CASCADE) / word_id(可空, FK vocab_words SET NULL) / word / surface_norm / pos / meaning / created_at`，`UNIQUE(article_id, surface_norm)`，索引 `article_id`、`word_id`。存本篇目标词原形、词性与训练册释义（只读展示），不在词库新建词、不复制释义进 `vocab_words`。
  - `reading_word_occurrences`：`id / article_id / word_id(可空, FK vocab_words SET NULL) / surface_form / surface_norm / para_index / start_offset / end_offset / sentence_context / match_method / confidence / review_status / candidates_json / created_at`。`word_id` 指向现有词库，绝不复制释义；未匹配仅存归一化词形供审核。`match_method` 取值 `exact/rule/target_inflection/manual/none`，其中 `target_inflection` 为目标词屈折变形覆盖（待管理员确认，确认后保留留痕）。
  - `reading_user_progress`：`id / user_id / article_id (UNIQUE(user_id,article_id)) / status / last_read_at / updated_at`。
- 多租户：文章为 Shared（`owner_id` NULL=管理员全局可见），阅读进度为 Owned（`user_id` 按账号隔离），出现记录与目标词表从属于文章、通过文章可见性间接约束。
- 备份：阶段 1 编码前已用 `sqlite3 .backup`（不停机、含 WAL）生成回滚点 `backups/pre-reading-stage1-20261217-232945/`，`PRAGMA integrity_check=ok` 且行数一致。
- 阶段 2 隔离库验证（生产快照副本）：41 表 → 45 表，仅新增 4 张 `reading_*`，现有表 DDL 与数据行数 0 变化；详见 `docs/18-英语阅读训练-阶段2B+目标词高亮分层与匹配报告.md`。
