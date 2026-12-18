# 测试体系说明

> 最后更新：2026-12-16
> 实测环境：Windows / Python 3.13.12 / pytest 8.x（测试结果来自实际执行，非估算）

本文档描述项目当前的自动化测试、测试命令、覆盖范围以及**尚未覆盖**的部分。接手开发前先读本文档，再读 [DEVELOPMENT.md](DEVELOPMENT.md) 和 [AGENT_GUIDE.md](AGENT_GUIDE.md)。

---

## 1. 测试框架与测试命令

| 项目 | 说明 |
|---|---|
| 测试框架 | pytest（`requirements.txt` 中 `pytest>=8.2.0`）+ httpx（`httpx>=0.27.0`） |
| HTTP 客户端 | FastAPI / Starlette `TestClient`（同步、进程内，不启动真实服务器） |
| 浏览器/E2E | **未引入** Playwright、Selenium 等浏览器自动化 |
| 测试目录 | `backend/tests/` |
| 测试配置 | 无独立 `pytest.ini` / `pyproject.toml`；配置在 `backend/tests/conftest.py` |
| 测试数据库 | 会话启动时 `conftest.py` 把 `DATABASE_URL` 指到 `tempfile.mkdtemp()` 下的临时 `test.db`，**与 `backend/data/app.db` 完全隔离** |
| 运行前提 | 不需要外网、不需要真实 API Key；AI 上游调用被 monkeypatch 替换 |

### 常用命令

```bash
cd backend

# 全量后端测试（推荐每次改动后执行）
python -m pytest -q

# 只跑某个文件
python -m pytest tests/test_tenancy.py -q

# 按关键字筛选
python -m pytest -k "login or tenancy" -q

# 只收集用例、不执行
python -m pytest --collect-only -q
```

**最近一次实测结果（2026-12-18）**：`139 passed, 1 warning in 26.59s`
（1 条 warning 来自 Starlette 对 httpx 的弃用提示，不影响结果。）

### 前端检查

前端没有单元测试框架；提交前用构建做类型检查和打包验证：

```bash
cd frontend
npm run build
```

`npm run build` 会先执行 `tsc` 类型检查，再由 Vite 打包，并运行 `scripts/build-sw.mjs` 生成 Service Worker。

### 测试执行注意事项

- `test_z_ai.py` 和 `test_zz_ai_import.py` 的文件名前缀 `z` / `zz` 是为了让它们**最后运行**，避免污染共享测试库里的模型清单状态。
- `test_tenancy.py` 有 `autouse` fixture，每个用例前后清空账号和个人数据；新增涉及账号的测试请放在该文件或自行清理，否则会让后续测试全部 401。
- 不要在正式库（`backend/data/app.db`）上跑任何破坏性测试；本测试体系全部使用临时库。

---

## 2. 测试文件与覆盖主题

| 文件 | 用例数 | 覆盖主题 |
|---|---:|---|
| `tests/test_flow.py` | 8 | S1 主链路：健康检查、种子科目、知识点树、题库与练习、重复导入跳过、学习日志与仪表盘、统计、跨午夜计时归属 |
| `tests/test_import.py` | 10 | 题库 CSV/XLSX 导入：UTF-8/GBK、坏行不回滚好行、重复行跳过、选项挤一格、字段内引号不错列、坏文件拒绝、模板下载、数据库快照与路径穿越防护 |
| `tests/test_plans.py` | 15 | 学习计划：预算与任务上限、弱科多排任务、已掌握科目不排、完成任务写复习、到期复习优先、已有任务不自动重建、结转与过期、跳过/手动编辑、周视图、考试日后无任务、真实计时、月视图 |
| `tests/test_exam.py` | 3 | 模考：组卷→开考→作答（不下发答案）→交卷判分→报告→统计入账；超量拒答；放弃考试 |
| `tests/test_vocab.py` | 4 | 词书/单词 CRUD、CSV/XLSX/TXT/APKG 四格式导入、背单词与 SM-2、错词本、词汇统计与 AI 笔记 |
| `tests/test_reading.py` | 13 | 英语阅读训练：词形归一化/规则变形（含弯引号、单音节 CVC、-ves/-ies/-es）、派生词不强绑、连字符/点号/多词词条整词匹配、偏移定位、只读查词、预览不写库→导入→高亮→审核→发布/下架、link/reject 审核；**阶段 2 B+**：目标词屈折覆盖（found/left/lay/toughest）与派生排除（teacher/owner/poster/feed）、歧义或词库未收录不覆盖、目标词分层 `is_target` + 管理端「目标词变形」确认/忽略、无目标词表回退、普通账号 403/匿名 401 越权 |
| `tests/test_reading_docx.py` | 2 | 训练册 DOCX 解析适配：固定六节映射、目标词汇表双空格词条/无词性词条、8 条语境讲解、5 题×A–D 与答案解析、附录截断、`to_article` 输出、非训练册文档拒绝 |
| `tests/test_auth.py` | 3 | 旧 PIN 门禁兼容路径：未持票拿不到数据、短口令拒绝、局域网地址与二维码 |
| `tests/test_admin.py` | 2 | Admin UA 解析（Windows/Android/iOS/微信/脚本）、管理员登录/统计/改密/登出、票据隔离（zb_admin 与旧 PIN 票互不通用） |
| `tests/test_tenancy.py` | 14 | **多租户核心**：账号隔离、全局题共享、私有题隔离、错误密码/伪造 Cookie、改密失效、掌握度隔离、自定义模型隔离、全局设置权限、登录锁定、跨用户越权写入、备份接口仅管理员、全局词书写入守卫、管理员用户管理、网盘资料管理员写/普通账号只读、本机账号免密切换（详见第 3/4 节） |
| `tests/test_z_ai.py` | 18 | AI 解题：模型清单隐藏密钥、未配置返回 503、设置校验、解题落库与用量、无题库直接解题、分科提示词、备用模型降级与错误脱敏、每日额度、连续追问、会话列表/删除、错题分析关联知识点、图片识题（视觉/本地 OCR 降级/非法上传）、OpenAI/Anthropic 适配、消息转换、token 估算 |
| `tests/test_zz_ai_import.py` | 14 | 自导入 API：密钥加密落库、前端不可见明文、非法输入拒绝、导入模型进入清单并可设默认/视觉、更新删除、404、实际调用上游（mock）、探活不泄露密钥、secret_store 往返与掩码 |
| `tests/test_migration.py` | 1 | 数据库迁移 `ensure_schema`：临时旧库补归属列/索引、旧全局唯一约束无损重建为按用户复合唯一、数据不丢、幂等、新约束生效 |

| `tests/test_exam_bank_stage2.py` | 9 | 历年真题资料库阶段二：解析权限（匿名 401/普通 403/管理员 200）、AI 拆题与确定性校验（原文答案 official、编造答案转 `inferred` + `ai_suggested_answer`、答案不在选项内清空、`needs_review` 与 flag 筛选）、候选生成不写正式题库、编辑 diff/快照不变/flag 重算/禁止改答案 422/无效知识点 400/忽略幂等/只读 409、AI 格式异常整批失败且失败后 retry 批次递进、独立答案卷匹配与同题号冲突、重解析新批次 superseded 旧候选只读且快照不变、换模型 purpose=model_change、解析运行冻结 409、归档/restricted 禁止解析、图片视觉转写（`vision_ocr`）、无视觉模型与视觉调用失败（不落残缺页） |
| `tests/test_exam_bank.py` | 10 | 历年真题资料库阶段一：权限（匿名 401/普通 403/管理员 200）、归一化查重与 SimHash（10 种变体同指纹）、上传元数据/来源/版权校验（422）、扩展名与 magic 校验（400）、无文件/配额/大小/文件数限制（413/400）、同卷 sha256 重复（409）与跨卷重复提示（warnings）、流式下载/预览与审计时间线、PATCH 来源类型二次确认与授权必填、归档下架题目、软删干净卷与列表隐藏、有批次/转正题时 409 + 数据库 `ON DELETE RESTRICT`（`IntegrityError`）、存储抽象层与路径穿越防护、S3 骨架报错、迁移补列/补索引/指纹回填幂等、存量列保持 NULL、新增/导入题目同步写入 `norm_hash/simhash` |

合计 **134 个用例**（与最近一次实测一致，含阶段三/五新增 7 个、答案截断降级拆分 1 个、阅读训练阶段 1 新增 6 个、真实语料匹配规则与短语词条 2 个、DOCX 训练册解析 2 个、阅读训练阶段 2 B+ 新增 5 个）。

---

## 3. 用户注册、登录与权限测试

| 场景 | 用例 | 关键断言 |
|---|---|---|
| 首个注册者自动成为管理员 | `test_tenancy.py::test_two_accounts_isolated` | 第一个注册 `role == "admin"`，后续为 `user` |
| 错误密码 / 伪造 Cookie | `test_wrong_password_and_tampered_cookie` | 错密码 401；伪造 `zb_session` 访问业务接口 401 |
| 退出登录后失效 | `test_wrong_password_and_tampered_cookie` | `POST /api/auth/logout` 后访问 `/api/plans/week` 返回 401 |
| 改密使旧密码与旧会话失效 | `test_change_password_invalidates_old_session` | 改密后用旧密码登录 401、新密码 200 |
| 登录失败锁定（**新增**） | `test_login_lockout_after_repeated_failures` | 连续 `MAX_FAILS=8` 次错误后返回 429；锁定期内正确密码也返回 429 |
| 普通账号不可改全局配置 | `test_global_settings_admin_only_personal_config_isolated` | 改 `grading` 403；改 `/api/ai/settings` 403 |
| 个人配置按账号隔离 | 同上 | alice 改考试日期后 bob 不受影响、alice 自己可见 |
| 管理员全局配置对所有账号生效 | 同上 | 管理员改判分策略后 alice/bob 都读到新值 |
| 管理员端未授权不可读 | `test_admin.py::test_admin_flow` | 未配置/未登录访问 `/api/admin/overview` 401；错密码 401 |
| 管理员票据与 PIN 票互不通用 | `test_admin.py::test_admin_flow` | 仅带 `zb_admin` 访问业务接口 401；仅带会话票访问 `/api/admin/overview` 401 |
| 管理员改密/登出后旧票失效 | `test_admin.py::test_admin_flow` | 旧 `zb_admin` 票 401；登出后 401 |

> 密码至少 8 位、账号格式校验由 `services/accounts.py` 实现；测试断言的是主要路径，**未逐一覆盖所有输入边界**。

---

## 4. 多租户数据隔离测试

核心文件：`backend/tests/test_tenancy.py`（走真实 HTTP `TestClient`，验证 `main.py` 中间件写入的 `ContextVar` 能传到 ORM 作用域）。

| 用例 | 隔离维度 | 断言 |
|---|---|---|
| `test_two_accounts_isolated` | 任务（按 `user_id`） | alice 有任务、bob 看不到、管理员看全部、未登录 401 |
| `test_global_questions_shared_private_import_isolated` | 题目（`owner_id`） | 全局题两个账号都可见；alice 私有题仅 alice + 管理员可见，bob 看不到 |
| `test_mastery_is_per_user` | 知识点掌握度（`node_progress`） | alice 答题后掌握度上升，bob 仍为 0 |
| `test_custom_ai_models_isolated_and_admin_global_readonly` | AI 自定义模型 | 全局模型对普通账号只读（改/删 403）；私有模型只有本人和管理员可见；bob 改 alice 的模型 403/404 |
| `test_global_settings_admin_only_personal_config_isolated` | 配置 | 全局配置仅管理员可改；考试日期按账号隔离 |
| `test_cross_user_write_is_forbidden`（**新增**） | 题目写入越权 | 普通账号改/删管理员全局题 403；bob 改/删 alice 私有题 403/404；alice 可改自己的；全局题仍对 bob 可见 |
| `test_backup_endpoints_admin_only`（**新增**） | 全库备份访问控制 | 普通账号列出/创建/下载备份均 403；管理员可列出备份清单（只读） |
| `test_user_cannot_add_words_to_admin_global_book`（**新增**） | 全局词书写入越权 | 全局词书对普通账号可见；普通账号加词 403、改词书 403、导入提交 403；管理员可正常加词 |

**机制说明**：普通账号请求时 `current_uid=user.id`，`tenancy.py` 通过 SQLAlchemy `with_loader_criteria` 自动给所有查询加归属条件（个人表 `user_id == uid`，共享表 `owner_id IS NULL OR owner_id == uid`）；写入由 `before_flush` 自动盖 `user_id` / `owner_id`。管理员上下文 `current_uid=None`，不加过滤，因此能看全部。

---

## 5. API 接口测试

- 业务接口通过上述文件覆盖了**核心主链路和关键业务断言**：科目/知识点/题库/练习/导入/计划/模考/词汇/AI/统计/管理员。
- 全部走真实 HTTP 路由（`TestClient`），校验状态码与响应字段，而不只是“返回 200”。
- 当前 API 总数为 **139 个端点**（见 [API.md](API.md)）。测试并未逐个端点覆盖，以下常见未覆盖项：
  - 大部分 404 / 参数校验边界（如分页越界、非法枚举值）；
  - 导出类接口的响应文件内容细节；
  - 权限守卫对词书、单词、知识点的全部越权组合（题目和 AI 模型已有越权用例，词书/知识点**未单独建自动化用例**）。

---

## 6. AI 调用测试

- **全部使用 monkeypatch 替换上游调用**：`tests/test_z_ai.py` 用 `patch_models` 替换 `get_models` / `effective_config`，用 `patch_provider` 替换 `_call_openai_compatible`。测试过程**不会访问真实 AI 服务，也不产生费用**。
- 覆盖要点：密钥字段不出现在公开模型清单与接口响应中；主模型失败自动降级备用模型且错误信息会脱敏（`_scrub`）；每日 token/费用额度超限返回 429；连续追问保留上下文；图片识题优先视觉模型、无视觉模型时降级本地 OCR；OpenAI 与 Anthropic 消息格式转换；导入自定义模型的密钥经 `secret_store`（Fernet）加密，探活不回显明文。
- **未覆盖 / 未验证**：真实供应商（DeepSeek、通义、Anthropic 等）的实际连通性与计费差异；测试中 token 数为 mock 值，真实 token 以调用方返回的 `usage` 为准。线上真实调用以历史部署验证为准，不属于自动化测试范畴。

---

## 7. 数据库迁移测试

- **自动化**：`backend/tests/test_migration.py`（2026-12-16 新增）在临时 SQLite 文件上构造旧版表结构，验证：
  - `ensure_schema()` 补齐 `questions.owner_id`、`mistakes.user_id`、`review_items.user_id`、`plan_tasks.completed_at` 等列；
  - 旧 `UNIQUE (question_id)` 与 `uq_review_ref` 被无损重建为 `UNIQUE (user_id, question_id)` / `UNIQUE (user_id, item_type, ref_id)`；
  - 迁移后数据行/字段值不变；重复执行幂等；新约束对不同用户允许重复收藏、对同一用户禁止重复。
  - 只使用 `tmp_path` 临时库，不触碰正式库。
- **手工验证（非自动化）**：
  - 2026-12-16 在多账号改造上线前，已在**生产库副本**上执行过迁移验证（`questions=2333`、`knowledge_nodes=85`、`plans=3` 等行数迁移前后一致，历史题目 `owner_id IS NULL`）；
  - 线上部署前用 `sqlite3 .backup` 生成快照 `backups/pre-accounts-*.db.gz`，容器重启后自动迁移，核对数据完好。
  - 这些是人工操作记录，**不是自动化测试**。

---

## 8. 并发请求测试

- **现状：尚未实现自动化并发测试（未验证）。** 当前所有用例都是顺序请求，没有多线程/多连接压测脚本。
- **已做过的相关验证（非并发压测）**：线上以单 worker 运行；常规多设备访问未出现异常；登录限流与数据库唯一约束有顺序用例覆盖。
- **风险提示**：
  - SQLite 写并发下可能出现 `database is locked`；
  - `docker-compose.yml` 限制 app 容器为单 worker，并发能力有限，属于已知架构取舍。
- **建议后续补充**（尚未执行）：
  1. 用 `concurrent.futures.ThreadPoolExecutor` 或 `httpx.AsyncClient` 并发请求 `GET /api/questions` 与任务创建，断言无 500、无跨账号串数据；
  2. 并发写同一表，观察锁等待与重试；
  3. 压测放在独立临时库/测试环境，禁止在生产库执行。

---

## 9. 手机端和电脑端测试

| 范围 | 现状 |
|---|---|
| UA 解析（Windows / Android / iOS / 微信 / 脚本） | 有自动化单测：`test_admin.py::test_parse_ua_labels` |
| 手机 HTTPS 访问、自签 CA 安装 | 手工验证（历史记录见 `docs/11-阿里云ECS部署完成报告.md`）；**无自动化** |
| PWA 安装引导（安卓 Chrome / iOS Safari / 微信内置浏览器） | 组件已实现；**无自动化 E2E**，未在 CI 验证 |
| 电脑端多浏览器兼容 | 仅按历史手工访问验证；**无自动化** |
| 响应式布局/触控操作 | **未覆盖** |

**结论**：端侧质量目前依赖手工检查 + `npm run build` 编译校验，尚未接入 Playwright 等浏览器自动化。

---

## 10. 覆盖范围总结与未覆盖清单

### 已覆盖
- 账号注册/登录/退出/改密；首账号管理员；登录失败锁定；伪造 Cookie 拒绝。
- 多租户隔离：任务、题目（全局/私有）、掌握度、AI 自定义模型、考试日期、判分/AI 全局配置权限、跨用户越权写。
- 管理员专属接口：备份列出/创建/下载（普通账号 403）；词书全局内容写入守卫（普通账号加词/导入 403）。
- 管理员端：登录、未授权 401、票据隔离、改密/登出失效。
- 核心业务：题库导入（含格式/编码/坏行）、计划、模考、词汇、统计。
- AI 调用层（mock 上游）：降级、额度、密钥不外泄、追问、OCR、消息转换、自导入模型加密。
- 数据库迁移：补列、唯一约束无损重建、幂等。
- 文件与路径安全：备份文件名路径穿越拒绝、上传类型/图片非法输入拒绝（部分）。

### 未覆盖 / 未验证
- 并发请求与压测（见第 8 节）。
- 真实 AI 供应商联调与真实 token 计费。
- 真机 / 浏览器 E2E、PWA 安装与离线流程自动化。
- 完整 API 边界用例（177 个端点未逐一覆盖；词书/知识点越权组合未单测）。
- 词书/单词的其他越权组合：普通账号向管理员全局词书加词/导入、改词书已覆盖；他人私有词书/单词的改删越权仍未单独建用例（由 ORM 作用域 + `require_shared_owner` 保证）。
- 上传文件的内容级安全（如超大文件、压缩炸弹、恶意文件名）；目前仅校验类型/大小/格式，未做病毒扫描（项目也无该能力）。
- Nginx 层的限流、TLS 配置本身（配置存在，但自动化测试环境不经过 Nginx）。


## 12. 历年真题资料库测试（阶段一–阶段五）

- `tests/test_exam_bank.py`（10 用例）：权限三态、归一化/SimHash、上传校验、审计、归档/软删与 RESTRICT、存储抽象、迁移回填。
- `tests/test_exam_bank_stage2.py`（9 用例）：解析批次规则、AI 输出严格校验、答案与答案卷出处、重解析 `superseded`、编辑/忽略、解析冻结、扫描页视觉转写、格式异常整批失败、题目/答案整卷输出被截断成非法 JSON 时按页对半拆分降级重试（`test_truncated_json_falls_back_to_page_level_chunks`）。
- `tests/test_exam_bank_stage3.py`（7 用例）：阶段三/五权限门禁；核定答案（依据必填/选项校验）与转正（`inferred` 拒绝、幂等、pilot 不可见、编辑同步正式题）；发布/取消发布与可见性、检索 `include_pilot`；精确重复不可 force、近似重复需 `force+理由`；批量通过与版权门槛；抽样核验与双口径质量统计（修订率、严格正确率+Wilson、加权得分无区间、题级全对率、按批次/模型分组）；官方统计口径排除试点/mock/存量/归档/inferred 与来源对比；考纲上传。
- 合计后端 **139 passed**；前端 `npm run typecheck && npm run build` 通过（AI 思考快慢 + 阅读训练阶段 2 B+ 产物 `index-C89yajWx.js` / `index-BSl5n9eP.css`；2026-12-18 修复阅读详情页 hooks 顺序后产物为 `index-n8aEJMvr.js` / `index-BSl5n9eP.css`）。

---

## 11. 提交前检查清单（建议每个 PR / 交付都跑）

```bash
cd backend && python -m pytest -q          # 最近实测：139 passed
cd ../frontend && npm run build            # 类型检查 + 构建 + 生成 SW
git status --short                          # 确认无 .env / *.db / 日志 / 上传文件被追踪
```

新增测试时请在本文档第 2 节表格同步更新用例数；若新增功能涉及权限/隔离，必须同时新增对应的负向用例（越权必须被拒绝）。
