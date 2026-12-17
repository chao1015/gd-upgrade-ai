# API 接口清单

> 全部接口挂 `/api` 前缀下（FastAPI `include_router(api_router, prefix="/api")`），共 **191 个端点**（openapi 实测），分 19 个模块（含真题资料库、英语阅读训练阶段 1）。
> 本地开发文档：`http://127.0.0.1:8000/docs`（FastAPI 自动生成 Swagger）。
> 配套：[ARCHITECTURE.md](ARCHITECTURE.md)、[DATABASE.md](DATABASE.md)。

---

## 0. 通用约定

- **协议**：HTTP JSON；请求头 `Content-Type: application/json`（上传接口为 `multipart/form-data`）。
- **鉴权**：除白名单外，所有 `/api/*` 需要登录 Cookie `zb_session`。未登录返回 `401 {"detail":"请先登录"}`。
  - 白名单：`/api/health`、`/api/auth/status`、`/api/auth/login`、`/api/auth/register`、`/api/auth/switch`、`/api/auth/forget`（后两个只认本机已签名的 `zb_accounts` Cookie，不泄露任何业务数据）。
  - `/api/admin/*` 用独立 Cookie `zb_admin` 校验（管理后台）。
- **多租户**：普通账号自动只访问自己的个人数据 + 管理员全局内容；管理员看全部（无需在接口传 user id）。
- **错误**：`4xx` 时响应体 `{"detail": "..."}`，前端 `client.ts` 统一解析成中文提示。
- **权限标记**：下文个别接口标注「管理员」表示普通账号调用会被拒（403）。

---

## 1. 认证与账号 `/api/auth`（12）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/auth/status` | 获取当前登录态：`{mode,enabled,authed,user,accounts,has_users,pin_min_len}`；`accounts` 为本机登录过、可免密切换的账号列表（仅有效票据，最近登录在前）；前端门禁据此渲染 |
| POST | `/auth/register` | 注册；首个账号自动成为管理员。body `{username,password,nickname?}` |
| POST | `/auth/login` | 登录。body `{username,password}`；兼容旧 `{pin}` |
| POST | `/auth/logout` | 退出当前会话（清除 `zb_session` / 旧 PIN Cookie）；本机账号列表 `zb_accounts` 保留，可在登录页一键切回或单独移除 |
| POST | `/auth/switch` | 切换本机已登录过的账号 `{user_id}`：校验 `zb_accounts` 中该账号的票据仍有效（未过期/未改密/未停用）后换发 `zb_session`，无需密码；失效返回 401，且公开白名单内（登录页可直接切回） |
| POST | `/auth/forget` | 从本机账号列表移除指定账号 `{user_id}`（清除其 `zb_accounts` 项；移除当前账号时同时退出登录） |
| GET | `/auth/me` | 当前用户信息 `{id,username,nickname,role}` |
| POST | `/auth/password` | 修改密码 `{current_password,new_password}`；改后旧票失效，并自动刷新本机账号列表里的该账号票据 |
| POST | `/auth/pin` | 【兼容】设置/修改旧 PIN |
| DELETE | `/auth/pin` | 【兼容】关闭旧 PIN |
| GET | `/auth/users` | 【仅管理员】注册账号列表 `{users:[{id,username,nickname,role,is_active,created_at,last_login_at}],total}`；绝不含密码/哈希/盐；普通账号 403 |
| POST | `/auth/users/{id}/reset-password` | 【仅管理员】重置指定账号密码 `{new_password}`（≥8 位）；对方旧会话立即失效；不能重置自己（400）；普通账号 403 |

## 2. 管理后台 `/api/admin`（5，独立 `zb_admin`）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/admin/status` | 管理后台登录态 |
| POST | `/admin/login` | 管理员登录（访问统计页专用，独立于用户账号） |
| POST | `/admin/logout` | 管理员退出 |
| POST | `/admin/password` | 修改管理员密码 |
| GET | `/admin/overview` | 访问统计总览：在线/今日设备/请求数、按天趋势、设备列表（按「IP + 设备型号」合并，同一设备不同浏览器算 1 台；每项含 `label`、`browsers` 等） |

## 3. 系统 `/api`（9，无模块前缀）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/health` | 健康检查（状态/DB/版本/gcc/前端构建/AI 配置） |
| GET | `/system/lan` | 局域网访问地址与二维码链接信息 |
| GET | `/system/qr` | 把任意 URL 画成 SVG 二维码（`?text=`） |
| GET | `/config` | 读取配置（考试/目标/判分/AI，按账号合并） |
| PUT | `/config` | 修改配置；`exam`/`goal` 按账号，`grading` 仅管理员，`ai` 段拒绝（走 .env） |
| POST | `/config/ai/probe` | AI 连通性探活 |
| GET | `/system/backups` | 备份文件列表 |
| POST | `/system/backup` | 立即生成快照 |
| GET | `/system/backups/{name}` | 下载指定备份 |

## 4. 科目 `/api/subjects`（5）

| 方法 | 路径 | 用途 | 备注 |
|---|---|---|---|
| GET | `/subjects` | 科目列表（含掌握度聚合） | |
| POST | `/subjects` | 新建科目 | 管理员 |
| PATCH | `/subjects/{id}` | 修改科目 | 管理员 |
| DELETE | `/subjects/{id}` | 删除科目 | 管理员 |
| GET | `/subjects/{id}/tree` | 该科目的完整知识点树（带个人掌握度叠加） | |

## 5. 知识点 `/api/knowledge`（5）

| 方法 | 路径 | 用途 | 备注 |
|---|---|---|---|
| GET | `/knowledge` | 知识点列表（`?subject_id=&level=`） | |
| POST | `/knowledge` | 新建知识点 | 管理员 |
| PATCH | `/knowledge/{id}` | 修改；普通账号仅可改 `mastery`/`status` | |
| DELETE | `/knowledge/{id}` | 删除知识点 | 管理员 |
| POST | `/knowledge/reorder` | 重排知识点顺序 | 管理员 |

## 6. 题库 `/api/questions`（9）

| 方法 | 路径 | 用途 | 备注 |
|---|---|---|---|
| GET | `/questions` | 分页列表/筛选（`?subject_id=&type=&keyword=&page=&size=`） | |
| POST | `/questions` | 新建题目（个人私有） | |
| GET | `/questions/template.csv` | 下载导入模板 | |
| POST | `/questions/import-file` | 上传 CSV/Excel 导入 | multipart |
| GET | `/questions/{id}` | 题目详情 | |
| PATCH | `/questions/{id}` | 修改题目 | 仅本人/管理员 |
| DELETE | `/questions/{id}` | 删除题目 | 仅本人/管理员 |
| POST | `/questions/import` | 文本批量导入 | |
| GET | `/questions/export/all` | 导出（`?subject_id=`） | |

## 7. 刷题 `/api/practice`（7）

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/practice/sessions` | 发起练习会话（按科目/题型/数量组卷） |
| GET | `/practice/sessions` | 会话列表 |
| GET | `/practice/sessions/{id}` | 会话详情（含题目） |
| POST | `/practice/sessions/{id}/answer` | 提交单题作答（自动判分） |
| POST | `/practice/sessions/{id}/self-rating` | 主观题自评 |
| POST | `/practice/sessions/{id}/finish` | 结束会话（汇总成绩） |
| POST | `/practice/code/run` | 运行编程题代码（gcc 判分） |

## 8. 错题本 `/api/mistakes`（5）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/mistakes` | 错题列表/筛选 |
| POST | `/mistakes` | 加入错题 |
| PATCH | `/mistakes/{id}` | 更新错题（状态/备注/原因） |
| DELETE | `/mistakes/{id}` | 删除错题 |
| GET | `/mistakes/stats/by-node` | 按知识点统计错题分布 |

## 9. 复习 `/api/review`（4）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/review/due` | 今日到期复习项 |
| GET | `/review/count` | 到期数量 |
| POST | `/review/{id}/rate` | 评分复习（SM-2 更新间隔/简易度） |
| POST | `/review/enqueue` | 手动加入复习队列 |

## 10. 学习计划 `/api/plans`（11）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/plans/today` | 今日任务 |
| GET | `/plans/week` | 一周任务（日历） |
| GET | `/plans/monthly` | 月度视图 |
| POST | `/plans/generate` | 按目标/掌握度自动生成计划 |
| POST | `/plans/tasks` | 手动新建任务 |
| PATCH | `/plans/tasks/{id}` | 修改任务 |
| POST | `/plans/tasks/{id}/timer/start` | 开始任务计时 |
| POST | `/plans/tasks/{id}/timer/stop` | 停止计时（累加实际时长） |
| POST | `/plans/tasks/{id}/complete` | 完成任务（推进知识点掌握度） |
| POST | `/plans/tasks/{id}/skip` | 跳过任务 |
| DELETE | `/plans/tasks/{id}` | 删除任务 |

## 11. 模拟考试 `/api/exams`（10）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/exams/suggest` | 智能组卷建议（按科目/分值/时长） |
| POST | `/exams` | 创建考试 |
| GET | `/exams` | 考试列表 |
| GET | `/exams/{id}` | 考试详情 |
| POST | `/exams/{id}/start` | 开始考试 |
| POST | `/exams/{id}/answer` | 作答 |
| POST | `/exams/{id}/submit` | 交卷（自动判客观题、生成报告） |
| POST | `/exams/{id}/abandon` | 弃考 |
| POST | `/exams/{id}/subjective` | 主观题人工评分 |
| DELETE | `/exams/{id}` | 删除考试 |

## 12. 学习记录 `/api/study`（4）

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/study/sessions` | 记录一段学习时长 |
| GET | `/study/sessions` | 学习记录列表 |
| DELETE | `/study/sessions/{id}` | 删除记录 |
| GET | `/study/summary` | 学习时长汇总 |

## 13. 统计 `/api/stats`（2）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/stats/dashboard` | 仪表盘数据（倒计时、今日任务、学习趋势、薄弱知识点等） |
| GET | `/stats/overview` | 统计数据（`?days=7~180`） |

## 14. AI 智能学习与解题 `/api/ai`（15）

| 方法 | 路径 | 用途 | 备注 |
|---|---|---|---|
| GET | `/ai/models` | 当前可用模型清单（掩码，不含密钥） | |
| GET | `/ai/custom-models` | 已导入模型列表 + 服务商/预设项 | |
| POST | `/ai/custom-models` | 导入一个 API（密钥加密落库） | |
| PATCH | `/ai/custom-models/{id}` | 修改导入模型 | 仅本人/管理员 |
| DELETE | `/ai/custom-models/{id}` | 删除模型 | 仅本人/管理员 |
| POST | `/ai/custom-models/{id}/probe` | 用已存密钥探活 | |
| PUT | `/ai/settings` | 全局默认/备用/视觉模型、每日额度、思考快慢（`thinking_level` + `model_thinking_levels`：off/fast/standard/deep） | 管理员 |
| GET | `/ai/usage` | 用量与费用统计（`?days=`） | |
| POST | `/ai/solve` | 智能解题（题目或临时题） | |
| POST | `/ai/threads/{id}/messages` | 会话内连续追问 | |
| GET | `/ai/threads` | 对话会话列表 | |
| GET | `/ai/threads/{id}` | 会话详情（含消息） | |
| DELETE | `/ai/threads/{id}` | 删除会话 | |
| POST | `/ai/mistake-analysis` | 错题智能分析 | |
| POST | `/ai/ocr` | 图片识题（OCR + AI） | multipart |

## 15. 英语单词 `/api/vocab`（33，最大模块）

**词书与单词**
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/vocab/books` | 词书列表 |
| POST | `/vocab/books` | 新建词书（个人私有） |
| GET | `/vocab/books/{id}` | 词书详情 |
| PATCH | `/vocab/books/{id}` | 修改词书 |
| DELETE | `/vocab/books/{id}` | 删除词书 |
| GET | `/vocab/books/{id}/words` | 单词列表 |
| POST | `/vocab/words` | 新增单词 |
| PATCH | `/vocab/words/{id}` | 修改单词 |
| DELETE | `/vocab/words/{id}` | 删除单词 |
| GET | `/vocab/words/{id}` | 只读查词（阅读弹窗用，复用词库+当前进度，不建进度） |
| POST | `/vocab/words/{id}/favorite` | 收藏/取消收藏 |

**导入导出**
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/vocab/import/template` | 导入模板 |
| POST | `/vocab/import/preview` | 预览解析结果 |
| POST | `/vocab/import/commit` | 确认导入 |
| GET | `/vocab/books/{id}/export` | 导出词书（`?format=csv/json/...`） |

**学习与复习**
| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/vocab/study/queue` | 生成今日背词队列 |
| GET | `/vocab/study/plan` | 学习计划 |
| POST | `/vocab/study/answer` | 背词作答（SM-2 更新进度） |

**错词本**
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/vocab/mistakes` | 错词列表 |
| POST | `/vocab/mistakes/{id}/master` | 标记掌握 |
| PATCH | `/vocab/mistakes/{id}` | 修改错词 |
| DELETE | `/vocab/mistakes/{id}` | 删除错词 |
| POST | `/vocab/mistakes/retest` | 错词重测 |

**设置 / AI / 统计**
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/vocab/settings` | 背词设置（每日新词/复习上限） |
| PUT | `/vocab/settings` | 修改背词设置 |
| POST | `/vocab/words/{id}/ai/{kind}` | 生成单词 AI 笔记（助记/例句等） |
| GET | `/vocab/words/{id}/ai-notes` | 单词 AI 笔记列表 |
| POST | `/vocab/words/{id}/ai-notes` | 手动新增笔记 |
| PUT | `/vocab/ai-notes/{id}` | 修改笔记 |
| DELETE | `/vocab/ai-notes/{id}` | 删除笔记 |
| GET | `/vocab/stats/overview` | 背词统计总览 |
| GET | `/vocab/stats/daily` | 每日背词趋势 |

> 以上 32 个路径与 `api/v1/vocab.py` 的路由装饰器逐一对应。接口若有增删，以源码为准：
> `grep -nE "@router\.(get|post|put|patch|delete)" backend/app/api/v1/vocab.py`。

---

## 16. 网盘资料 `/api/materials`（4）

管理员维护的网盘资料（夸克 / 百度 / 阿里云盘等），所有登录账号可查看并点击跳转；普通账号只读。

| 方法 | 路径 | 用途 | 备注 |
|---|---|---|---|
| GET | `/materials` | 已上架资料列表（按 `sort_order`、`id` 排序） | 管理员可带 `?include_inactive=true` 查看已下架资料；普通账号强制只返回上架项 |
| POST | `/materials` | 新增资料 | 管理员；body `{title,url,provider?,category?,description?,sort_order?,is_active?}` |
| PATCH | `/materials/{id}` | 修改资料 | 管理员；只更新传入字段；改链接且未指定 `provider` 时自动重新识别网盘类型 |
| DELETE | `/materials/{id}` | 删除资料 | 管理员 |

- 归属：`study_materials`（`SharedMixin`，管理员创建的记录 `owner_id=NULL` 全局共享）；写接口统一 `tenancy.require_admin()`，普通账号 403、未登录 401。
- 校验：`url` 只接受 `http://` 或 `https://` 开头（拒绝 `javascript:` 等协议）；`provider` 未传时按域名自动识别（夸克/百度/阿里云盘/天翼云盘/123云盘/蓝奏云/其他网盘）。
- 响应白名单：不含 `owner_id` / `user_id` 等归属字段。

## 17. 真题资料库 `/api/exam-bank`（阶段一 11 + 阶段二 7，共 18）

历年真题资料库：仅业务管理员可访问（全部接口先 `tenancy.require_admin()`，普通账号 403、未登录 401）。
- 阶段一：上传底座（试卷元数据、来源/版权、原始文件校验与鉴权读取、存储抽象、审计、归档/软删）。
- 阶段二：原文提取 + AI 拆题 + 独立答案卷匹配 + 候选题审核（待审池，**不自动写入正式题库**）。查重、答案核定、转正、发布、统计在阶段三及以后。

| 方法 | 路径 | 用途 | 备注 |
|---|---|---|---|
| POST | `/exam-bank/papers` | 新建试卷并上传文件 | `multipart/form-data`：表单 `subject_id,title,paper_kind,source_note,copyright_status` 必填（`title/source_note` 非空、`paper_kind ∈ official/mock/ai_generated`、`copyright_status ∈ public_domain/authorized/internal_use/unknown/restricted`；`authorized` 必须给 `rights_holder`）；可选 `year(1990–2100),exam_name,province,source_url(http/https),source_org,obtained_at,obtained_via,license_note,total_score,duration_min`；文件字段 `files`（题目卷，可多次）与 `answer_files`（答案卷，可多次）。返回 `{paper, files, warnings}`；`publish_status` 固定初始 `pilot` |
| GET | `/exam-bank/papers` | 试卷列表（分页） | 筛选 `subject_id,year,paper_kind,status,copyright_status,publish_status,q,include_deleted`；默认隐藏软删（`deleted_at IS NOT NULL`）；返回 `{total,page,size,items}` |
| GET | `/exam-bank/papers/{id}` | 试卷详情 | 含 `files`（文件列表）、文件/候选/批次计数、发布与版权信息；软删后 404 |
| PATCH | `/exam-bank/papers/{id}` | 修改元数据/版权/来源 | JSON；改 `paper_kind` 必须带 `confirm=true`，否则 400；合并后 `copyright_status='authorized'` 但 `rights_holder` 为空返回 422；写审计 |
| POST | `/exam-bank/papers/{id}/archive` | 归档（下架） | 置 `status='archived'`，同步把该卷已转正题 `is_active=False`；保留文件与记录；写审计 |
| DELETE | `/exam-bank/papers/{id}` | 软删除 | 仅零候选、零批次、零修订/审核、零抽样核验、零转正题的干净卷允许；否则 409 只能归档。只置 `deleted_at/deleted_by`，无硬删除；写审计 |
| POST | `/exam-bank/papers/{id}/files` | 追加文件 | 表单 `role ∈ paper/answer` + `files`；归档卷 409、同卷 sha256 重复 409；写审计 |
| GET | `/exam-bank/files/{file_id}` | 鉴权流式读取原始文件 | `?inline=1` 预览（`inline`）否则附件下载；`X-Content-Type-Options: nosniff`、`Cache-Control: private, no-store`；每次访问记录审计（`preview`/`download`，含操作人、IP、file_id）；所属试卷软删后 404 |
| GET | `/exam-bank/papers/{id}/pages` | 原文分页 | 阶段二起由解析提取写入 `exam_paper_pages`（按文件幂等、只增不改）：PDF 文本层 `text` / DOCX `docx` / 扫描页与图片 `vision_ocr` / 未提取到文字 `none` |
| POST | `/exam-bank/papers/{id}/parse` | 触发解析（后台任务） | JSON `{mode?, reason?, model_id?, prompt_version?}`，202 返回批次。首次 `initial`；上次失败默认/`retry` 新建下一批次；已有成功批次必须 `mode=reparse` + 非空 `reason`，改模型/提示词自动记 `purpose=model_change/prompt_change`。同卷同时只允许一个 `queued/running` 批次（否则 409/唯一索引兜底）；归档/`restricted` 卷 409；`model_id` 必须在已配置 AI 模型中、`prompt_version` 只接受已发布常量（否则 422） |
| GET | `/exam-bank/papers/{id}/parse-status` | 解析状态 | `{paper_id,paper_status,current_batch_id,running,current_batch,latest_batch}`（`running` 含 queued/running；失败原因在 `latest_batch.error`） |
| GET | `/exam-bank/papers/{id}/batches` | 批次列表（倒序） | 每次解析/重解析的模型、提示词版本、状态、错误、统计与触发原因 |
| GET | `/exam-bank/candidates` | 候选题列表 | 筛选 `paper_id, batch_id, include_history, status, flag, q, page, size`；默认只返回当前生效批次；`include_history=true` 或指定 `batch_id` 可只读查看历史批次；`flag` 为中文标记精确匹配 |
| GET | `/exam-bank/candidates/{id}` | 候选题详情 | 含 `parsed_snapshot`（AI 原始输出，永不被编辑覆盖）与 `revisions`（只增审计） |
| PATCH | `/exam-bank/candidates/{id}` | 编辑候选题 | 可改 `seq,section,question_type,stem,options,analysis,score,difficulty,node_ids`；**不含答案/答案来源/快照**（多余字段 422）；实际变化写 `candidate_revisions(action='edit')` 含 before/after diff；改题干同步刷新 `norm_hash/simhash/stem_hash`；按字段重算 `选项缺失/分值缺失/难度未标注/知识点未标注/低置信/题型未识别`；`superseded/rejected` 409、解析运行中 409、`node_ids` 非本科目 400 |
| POST | `/exam-bank/candidates/{id}/reject` | 忽略候选题 | `{reason?}`；状态改 `rejected`（不删除、审计保留），重复忽略幂等；`superseded/approved` 409、解析运行中 409 |
| GET | `/exam-bank/papers/{id}/audit` | 按卷审计时间线 | 返回 `{paper_id,total,events}`，事件含 `upload/upload_files/preview/download/update/archive/soft_delete` |
| GET | `/exam-bank/storage` | 存储用量与配额 | `{backend,storage_usage_bytes,quota_bytes,quota_exceeded,paper_count,file_count}`；不返回服务器绝对路径 |
| GET | `/exam-bank/candidates/{id}/similar` | 相似/重复题列表 | 返回 `{candidate_id, exact[], similar[], thresholds}`；精确重复（`norm_hash` 相同）与近似重复（SimHash 汉明 ≤阈值 且 3-gram Jaccard ≥阈值）分列，含来源试卷/页码/相似度 |
| POST | `/exam-bank/candidates/{id}/resolve-answer` | 核定答案 | `{answer?, note*, answer_file_id?, answer_page_no?, answer_raw_text?}`；`answer_origin='manual'`，必须填核定依据；答案须在选项字母内；标注出处须在留档原文可查；写 `resolve_answer` 修订 |
| POST | `/exam-bank/candidates/{id}/approve` | 审核通过 → 转正 | `{force?, reason?, no_official_answer?, note?}`；校验版权门槛（`unknown/restricted` 409 `copyright_blocked`）、当前生效批次、答案门槛（`inferred` 409 需先核定；`official` 须带齐出处且原文可查；无标答仅主观/编程/填空可显式勾选）、精确重复 409、近似重复 409 `similar_exists`（`force=true+reason` 才继续）；幂等；`is_active=(paper.publish_status=='published')`；返回 `{candidate_id,question_id,created,is_active}` |
| POST | `/exam-bank/papers/{id}/approve-clean` | 批量通过干净题 | 仅当前批次 `pending`、无复核标记、非重复、`answer_origin∈{official,manual}` 且答案/题干完整的候选；返回 `{approved_count,skipped_count,question_ids,skipped[]}` |
| POST | `/exam-bank/papers/{id}/publish` | 发布整卷 | `{confirm:true}`（未确认 422）；仅 `pilot`、未归档、版权允许且存在已通过题；同事务置 `publish_status='published'` 并把该卷转正题 `is_active=True`，逐题写 `publish` 修订与审计 |
| POST | `/exam-bank/papers/{id}/unpublish` | 取消发布 | 置回 `pilot` 并批量 `is_active=False`（不删题、不回退审核状态）；写 `unpublish` 修订与审计 |
| GET | `/exam-bank/trace/candidate/{id}` | 候选溯源 | `{paper,subject,batch,candidate,stem_evidence,answer_evidence,snapshot,timeline,reviews}`；题面/答案证据分列（文件、页码、原文片段、提取方式、sha256） |
| GET | `/exam-bank/trace/question/{id}` | 题目溯源 | 同上 + `question`；非真题库来源题 404 |
| POST | `/exam-bank/papers/{id}/sample` | 发起抽样核验 | `{ratio?, n?}`（默认 `max(5, 10%)`）；仅当前批次已通过候选；生成 `sample_batch_no` 与 `parse_quality_reviews(status=pending)`，候选 `verify_status='sampled'` |
| GET | `/exam-bank/quality/reviews` | 抽样核验列表 | 筛选 `status=pending/done, paper_id, sample_batch_no` |
| POST | `/exam-bank/quality/reviews/{id}` | 提交核验结论 | `{stem*, options?, answer*, note?}`，取值 `correct/partial/wrong/na`（`options=na` 仅无选项题允许，`stem/answer` 不可 na）；提交后 `status='done'` 不可改，候选 `verify_status='verified'` |
| GET | `/exam-bank/quality/stats` | AI 解析质量统计（双口径） | 筛选 `subject_id,paper_id,paper_kind,model,prompt_version,batch_no,date_from,date_to`；返回汇总、`revision`（修订率+Wilson/准确率，AI 有输出/被改/缺失）、`sampling`（分字段 `counts`/`strict_accuracy`+Wilson/`weighted_score` 仅 `{n,score}` 无区间/`all_correct_rate`+Wilson）、`groups{papers,batches,models,prompt_versions,months}`、`confidence`（校准）、`flags`、`definitions` |
| GET | `/exam-bank/stats/overview` | 官方真题总览 | 官方口径题量/总分/平均难度/覆盖年份 + `definitions`；筛选 `subject_id,year_from,year_to` |
| GET | `/exam-bank/stats/nodes` | 考点频率 | 3 级知识点次数/分值/占比 + 章节/模块聚合（按题去重）；口径说明见 `definition` |
| GET | `/exam-bank/stats/types` | 题型分布 | `type × 年份` 题量与分值 |
| GET | `/exam-bank/stats/difficulty` | 难度分布 | 1–5 级题量与占比、年份趋势 |
| GET | `/exam-bank/stats/trend` | 年份趋势 | 每年题量/总分/题型构成 |
| GET | `/exam-bank/stats/sources` | 来源对比 | 官方/模拟/AI 生成/存量未标注 4 组各自独立计算，不并入官方口径 |
| GET | `/exam-bank/stats/pilot` | 试点数据单列 | `caliber='pilot_not_counted'`，标注未发布不计入官方统计；按卷列出已审通过/已转正数 |
| POST | `/exam-bank/retrieve` | 真题检索 | `{subject_id*, year_from?, year_to?, years?, node_ids?, types?, difficulty_min?, difficulty_max?, source_type?, keyword?, exclude_ids?, include_pilot?(默认 false), limit≤100}`；默认仅返回 `is_active=1` 且所属卷 `publish_status='published'`、未归档未软删；`include_pilot=true` 返回试点并标记 `publish_status='pilot'` |
| POST | `/exam-bank/syllabus` | 上传考纲 | multipart：`subject_id*, title*, year?, source_note?, source_org?, copyright_status?, rights_holder?, license_note?, file?`；PDF/DOCX/TXT 尽力提取纯文本存 `content_md`；`authorized` 时 `rights_holder` 必填（422） |
| GET | `/exam-bank/syllabus` | 考纲列表 | 可选 `subject_id` |

**上传与配额约定（阶段一）**

- 扩展名白名单 `.pdf/.docx/.png/.jpg/.jpeg/.webp/.bmp` + magic 字节校验（`%PDF-`、`PK\x03\x04`、图片头）；文件名仅清洗后回显，落盘用随机 `uuid + 原扩展名`，是否匹配由 `file_kind`/`mime` 决定；单文件默认 50MB、单卷 30 个文件 / 200MB、全库 5GB 配额（`EXAM_*` 环境变量可调）；超限 413、类型/魔数不符 400。
- 同一试卷内 `sha256` 重复（含同一次上传的多份相同文件）返回 409；与**其他试卷**的文件 sha256 相同不拦截，在 `warnings` 中提示。
- 文件落盘经存储抽象层 `services/storage.py`：`storage_backend` 默认 `local`（根目录 `UPLOAD_DIR`，文件 600、目录 700）；`s3` 为预留骨架（未装 `boto3` 时明确报 503，不影响 local）。对象存储密钥只读 `.env`，不入库、不下发前端。
- 全部 HTTP 写入（上传/编辑/归档/软删）与文件读取（预览/下载）写应用审计日志 `data/logs/exam_bank_audit.jsonl`（JSON Lines，只追加；`GET /papers/{id}/audit` 逐行读取）。
- 试卷 `publish_status` 默认 `pilot`；阶段三起可通过 `POST /papers/{id}/publish` 发布（`pilot` 卷转正题写 `is_active=False`，普通用户不可见）。

**解析与候选约定（阶段二）**

- 解析批次：`POST /parse` 立即返回 202，后台线程执行「提取原文 → AI 拆题 → 确定性校验 → 单事务写候选/切换批次」。失败时整批不落候选（`status='failed'`、`error` 入库），旧生效批次与旧候选零变动；提取出的原文页保留复用。
- 提取：PDF（PyMuPDF 文本层；文本 <20 字的页视为扫描页，渲染 144dpi JPEG 交视觉模型逐页转写）、DOCX（python-docx）、图片（视觉模型）；视觉模型未配置时扫描页记 `extract_method='none'`，全部无文字则批次失败并提示配置视觉模型；视觉调用失败不写残缺页面，可重试。原文按 `(file_id,page_no)` 幂等，重解析复用原文。
- AI 调用复用 `services/ai.py::complete`（`purpose=exam_ocr/exam_parse/exam_answer`，自动记录用量与额度）；题目卷/答案卷分别提示词，输出严格 JSON 并经 Pydantic 校验，格式异常整批失败，不做猜测性容错。
- 答案与出处：选择题答案必须在选项字母内（否则清空并标 `答案不在选项内`，单选多字母标 `答案格式异常`）；答案原文片段必须在该页 `text_content` 中可查且包含答案文本，否则答案不写入 `answer`，移入 `ai_suggested_answer` 并标 `answer_origin='inferred'` + `答案未在原文找到`；独立答案卷按归一化题号匹配，未命中/多值冲突 → `answer_origin='missing'` + `答案匹配不确定`；无答案卷且题库无答案 → `missing` + `答案卷未上传`；题目卷自带答案优先，与答案卷不一致标 `答案卷与题目卷不一致`。`parsed_snapshot` 保存当题 AI 原始输出与答案证据（file_id/page_no/raw_text）。
- 同批次内同题号（或同题干）重复只保留首条并标 `重复输出`；`review_flags` 非空或 `confidence='low'` → `needs_review`，否则 `pending`。
- 重解析：旧生效批次中非 `approved` 候选 → `superseded`（只读，`superseded_by_batch_id` 指向新批次，写 `supersede` 修订），旧快照/原文/人工编辑/审计保持原样；已 `approved` 候选与已转正题目不撤销、不改动。
- 解析运行期间（同卷存在 `queued/running` 批次）该卷候选编辑/忽略返回 409 冻结；批次失败后自动解冻。
- 审计：解析触发、候选编辑、候选忽略另写 `exam_bank_audit.jsonl`（动作 `parse_start/candidate_edit/candidate_reject`）；每次候选编辑/忽略/解析写入 `candidate_revisions`（只增、无删除接口）。
- 候选永不自动进入 `questions`：只有管理员 `POST /candidates/{id}/approve`（或 `approve-clean`）通过后才转正，写 `candidate_revisions(action='approve')` 与审计；转正题 `is_active` 由试卷 `publish_status` 决定（`pilot` 卷为 `False`）。

**查重/转正/发布/质量/统计约定（阶段三 + 阶段五）**

- 查重：解析入库后自动打标（精确 → `duplicate` + `重复题`；近似 → `similarity_score` + `疑似重复`）；转正时强制再查一次。近似重复需 `force=true` + 非空 `reason`，记入 `dup_override_reason` 与 `approve` 修订 diff。
- 转正门槛：`copyright_status ∈ {public_domain, authorized, internal_use}`；答案来源必须为 `official`/`manual`（`inferred` 拒绝，提示先核定）；`official` 答案必须带齐 `answer_file_id/answer_page_no/answer_raw_text` 且原文可查；主观/编程/填空无标答需显式 `no_official_answer=true` + `note`。
- 发布/取消发布：以卷为单位；发布批量置 `is_active=True`（曾在题库手工停用的题会被重新启用，界面已提示），取消发布批量置 `False` 且不回退审核状态；归档/软删/版权受限/解析中均阻止发布。
- 质量统计口径：严格正确率与题级全对率是二项比例（Wilson 95%，样本 <30 标注仅供参考）；加权得分 `(correct+0.5×partial)/denom` 只报点估计 `{n,score}`，**不配区间**、不与严格正确率混算；修订率只统计 AI 有输出的题，缺失单列。
- 官方统计口径（`official_stats_query`）：`questions.paper_id` 非空、`source_type='official'`、`is_active=1`、`owner_id IS NULL`、试卷 `paper_kind='official'` + `publish_status='published'` + 未归档未软删 + 版权允许、且存在 `approved` 候选（`answer_origin ∈ {official, manual}`）；试点卷、mock/ai_generated 卷、存量未标注题、`inferred` 全部排除。

## 18. 英语阅读训练 `/api/reading`（阶段 1 十一端点 + 阶段 2 B+ 字段扩展）

**用户端**
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/reading/articles` | 已发布文章列表（编号/标题/主题/难度/目标词命中/考纲词数/出现数/阅读状态） |
| GET | `/reading/articles/{id}` | 文章详情：段落 + 高亮（仅 auto/confirmed，含 `is_target` 分层）+ 目标词表 `targets[]`（含 `hit`）+ 翻译/题目/答案/解析（只读）+ 阅读状态 |
| POST | `/reading/articles/{id}/read-status` | 标记阅读状态（unread/reading/read） |

**管理端（需管理员）**
| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/reading/admin/preview` | 导入预览：归一化 + 本地目标词/词形匹配 + 查重报告（不写库） |
| POST | `/reading/admin/import` | 确认导入：只写 reading_* 4 张表；重复指纹跳过；返回 `target_inflection_count` |
| GET | `/reading/admin/articles` | 全部文章（含草稿/下架） |
| POST | `/reading/admin/articles/{id}/publish` | 发布（用户端可见） |
| POST | `/reading/admin/articles/{id}/unpublish` | 下架 |
| GET | `/reading/admin/reviews` | 待审核出现记录（`?status=pending/none/auto&article_id=&match_method=target_inflection`；阶段 2 支持目标词变形待确认过滤并返回关联 `word`） |
| GET | `/reading/admin/unmatched-highfreq` | 未匹配词按归一化词形聚合（仅审核，不存释义） |
| POST | `/reading/admin/occurrences/{id}/review` | 审核出现：`confirm`/`reject`/`link`（link 需 word_id；`target_inflection` 确认后保留 `match_method` 留痕） |

- 匹配只用本地规则（归一化 + 复数/时态/不规则 + 派生词低置信），不调 AI；按 `(book_id, word_norm)` 查词库，不强绑派生词。
- 阶段 2 B+ 目标词：详情返回 `target_count / targets / target_hit_count`。命中口径=目标词词条已确认关联，或已确认出现的词形等于目标词/其保守屈折变形（不规则、复数、`-ing/-ed`、最高级 `-est`；排除 `-er/-ly` 派生与物主代词）。屈折覆盖记录 `match_method=target_inflection`，由「目标词变形」页签一键确认或忽略。
- 覆盖考纲词数=已确认关联的去重 `word_id`；总出现数=已确认出现记录数；未匹配/待审核单列。
- 高亮仅 `word_id` 非空且 `review_status ∈ {auto, confirmed}`；pending/rejected/none 不高亮。前端仅对 `is_target=true` 加淡色高亮样式，其他考纲词无静态样式但可点击查词（无目标词表的文章全部 `is_target=true`）。
- 点击查词走 `GET /vocab/words/{id}`；弹窗复用收藏/错词本/立即练三个现有接口，错词本只传 `book_id`+`word_id`。

## 19. 接口核对方法

文档可能随版本演进滞后，接手者应随时以源码为权威来源核对：

```bash
# 列出所有路由（方法 + 路径）
cd backend
grep -rnE "@router\.(get|post|put|patch|delete)\(" app/api/v1/*.py

# 启动后在 Swagger UI 交互查看
# http://127.0.0.1:8000/docs
```
