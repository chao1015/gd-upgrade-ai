# 变更历史

> 记录项目从零到当前的主要演进节点，帮助接手者理解"为什么是这样"。
> 时间基于项目文档与交付记录整理；版本号为内部标识（曾多次以源码 zip 交付）。

---

## 修复：阅读训练详情页打开白屏（2026-12-18，已上线）

- 现象：阅读训练列表正常，点进文章后白屏/无法打开；后端 `/api/reading/articles/{id}` 返回 200
- 根因：`frontend/src/pages/Reading.tsx` 的 `ArticleDetailView` 把 `useMemo` 放在 `if (error) return` / `if (!data) return <Loader />` 之后；首次渲染 data 为空时未调用该 hook，数据到达后调用，触发 React「Rendered more hooks than during the previous render」崩溃
- 修复：把 `useMemo` 移到所有条件 `return` 之前，空数据时返回空 Map，保证 hooks 调用顺序稳定
- 上线：先备份 `frontend/dist` 到 `/opt/zb2027/backups/pre-reading-hooks-fix-20261218-104413/`，同步新前端产物 `index-n8aEJMvr.js` / `index-BSl5n9eP.css`；后端、数据库未改动
- 验证：`npm run typecheck && npm run build` 通过；线上入口 HTML 已引用新 JS，资源返回 200

---

## AI 思考快慢可选 + reasoning_content 兼容 + 智谱切快速档（2026-12-18，已上线）

- 背景：智谱 GLM-5.3-Flash 强制思考且默认 `reasoning_effort=max`，实测约 55–65 tokens/s，且约 70% 调用返回空 `content`（内容实际在 `reasoning_content`）；DeepSeek-Flash 约 200–260 tokens/s。两端网络握手均约 0.1 秒，瓶颈在模型档位与空内容兜底
- 兼容 `reasoning_content`：`_call_openai_compatible` 在 `message.content` 为空时回退读取 `message.reasoning_content`，仍为空才报「AI 返回内容为空」
- 思考快慢档位（`off/fast/standard/deep`）：新增 `ModelSpec.thinking_level`、`_apply_thinking_payload`、`_thinking_level_for`。智谱 GLM-5.3/5.4 强制思考，映射 `reasoning_effort` 为 low/high/max；其余 GLM 与 DeepSeek 用 `thinking.type` 开关；其他厂商不发送未知字段
- 设置页与接口：`PUT /ai/settings` 新增 `thinking_level`（全局默认）与 `model_thinking_levels`（按模型覆盖），存 `app_config.ai`（不新增表/列）；`GET /ai/models` 返回两字段与 `runtime_overrides`；非管理员 403，非法档位 / 不在清单中的模型返回 400；设置页模型表新增「思考快慢」下拉（跟随全局/关闭/快速/标准/深度）+ 全局下拉
- 预设与线上配置：`ai_custom.py` 智谱预设模型改为 `glm-5.3-flash`（原 `glm-4-flash`）；线上两个智谱自定义模型保持 `glm-5.3-flash`，全局思考快慢设 `fast`（模型级同为 `fast`），实际请求发送 `reasoning_effort=low`（密钥不动）。实测 `glm-5.3-flashx` 在该账号返回 429「余额不足或无可用资源包」，暂未采用；充值后可在设置里改用 FlashX（官方 200 tokens/s）
- 上线验证：`user-glm` → `glm-5.3-flash` 以 `fast` 档调用成功，`latency_ms=833`、返回 `OK`、无降级（升级前同模型成功 14.9–50.2 秒、并有 32–47 秒空内容失败）
- 测试：后端新增 5 用例共 **139 passed**；前端 `typecheck + build` 通过（产物 `index-C89yajWx.js` / `index-BSl5n9eP.css`）

---

## 英语阅读训练 · 阶段 2 B+ 目标词高亮分层（2026-12-18，已部署上线，01–03 试点发布）

- 按用户确认的 B+ 方案：正文只对「本篇目标词」加淡色高亮，其他考纲词无静态样式、悬停浅底、仍可点击查词；新增第 4 张表 `reading_article_targets`（`id/article_id/word_id/word/surface_norm/pos/meaning/created_at`，`UNIQUE(article_id, surface_norm)`），只新增不改现有表
- 目标词命中：`reading_match.py` 新增 `normalize_target_word / inflection_bases / is_inflection_of / apply_target_matches`；`match_occurrences(..., targets=)` 返回目标词命中统计与 `target_inflection_count`。保守屈折规则只收不规则/复数/`-ing/-ed`/最高级 `-est`（found→find、left→leave、lay→lie、toughest→tough、missing→miss、saying→say、used→use）；明确排除 `-er/-ly` 派生（teacher/owner/poster 不再误绑）与 `feed→fee` 伪还原、`hers/ours/yours/theirs` 物主代词（加入非复数 -s 词表）。仅唯一目标词候选才覆盖并留 `match_method=target_inflection`，多目标歧义/已拒绝/词库未收录不覆盖；第 33 篇 `left/lay` 同时是目标词时保留 surface 命中，`leave/lie` 按屈折覆盖计命中
- 导入/预览/统计：`reading_docx.to_article` 输出 `targets`；`reading_service` 归一化 targets、导入写入 `reading_article_targets`（不新建词/不改词库）、`article_stats` 新增 `target_count/target_hit_count`（命中口径=目标词条已确认关联或已确认词形等于目标词/其保守屈折原形）；无目标词表的通用 JSON 文章退化为全部确认词高亮（保持原体验）
- 接口：详情 `highlights[].is_target`、`targets[]`（含 `hit`）、`target_count/target_hit_count`；列表项新增目标词统计；`GET /reading/admin/reviews` 支持 `match_method=target_inflection` 过滤并返回关联 `word`；审核 `confirm` 对 `target_inflection` 保留 `match_method` 留痕；导入确认返回 `target_inflection_count`
- 前端：列表新增「目标词」列；详情顶部目标词命中统计 + 「查看本篇目标词」面板；正文分层 `.reading-word`（淡黄底+细虚线，适配深浅主题）与 `.reading-gloss`（无样式/悬停浅底/可点击查词）；管理后台新增「目标词变形」页签（逐条确认/忽略）；导入预览显示目标词命中与屈折待确认数
- 只读全册报告（隔离库副本，词书 3003 词）：60 篇 0 错误 0 重复；目标词命中 **3003/3003**，每篇 50/50 或 51/51；屈折变形覆盖 9 次出现/去重 7 个词形（found、left×2、lay×2、missing、saying、toughest、used）；目标词出现 3541 次占词元 17.2%（篇区间 14.6%–31.1%），全部考纲词确认出现 19372 次（93.9%，仅可点击查词）；待审 113、未匹配 1150
- 隔离库验证（生产快照副本）：41 表→45 表仅新增 4 张 `reading_*`，现有表 DDL/数据 0 变化；全册 60 篇导入后 `reading_article_targets=3003`、每篇目标词命中满额、`vocab_words=3003/vocab_progress=2/vocab_mistakes=0/users=3` 不变、`integrity_check=ok`；接口核对第 21/33/51 篇与审核确认流程通过；测试手动验证 `found/left/lay/missing/saying/toughest/used` 9 条待确认可逐条确认
- 测试与构建：后端新增 5 用例共 **134 passed**；前端 `typecheck + build` 通过（`index-DzPcRMke.js` / `index-BWf38Tcy.css`）
- 报告：`docs/18-英语阅读训练-阶段2B+目标词高亮分层与匹配报告.md`；已按方案 A 备份生产库并上线（4 张新表、旧表 DDL 不变、01–03 已发布试点待核对，剩余 57 篇待导入）

---

## 英语阅读训练 · 真实训练册 DOCX 适配与只读匹配报告（2026-12-18，本地完成，未部署）

- 接入用户提供的真实样本《广东专升本考纲词汇阅读训练册.docx》（60 篇 / 300 题 / 3003 目标词）：新增 `backend/app/services/reading_docx.py` 纯本地解析适配，把固定六节（英文原文 / 中文翻译 / 目标词汇表 / 语境讲解 / 阅读理解 / 答案解析）映射为 `reading_service` 原始文章结构；书末 `APPENDIX/附录` 自动截断；目标词汇表与语境讲解仅随解析结果返回用于交叉核验，不入库
- 结构化展示：`questions_json` 存 `{no, stem, options:{A..D}}`、`answer_json` 存 `{no, answer}`、`analysis_json` 存 `{no, text}`；前端 `Reading.tsx` 新增只读结构化渲染（兼容旧字符串数据）
- 真实语料试跑修正匹配规则缺口（仍不调 AI、不新建词、派生不强绑）：`-ves` 增加“原形+s”候选（gloves→glove、relatives→relative；leaves 保留 leaf/leave 歧义）；`-ies` 增加 `-ie` 候选（calories→calorie、lies→lie）；一般 `-es` 优先“原形+s”（notes→note，不再被 not 干扰，bus/go 等咝音/o 词干仍可去 es）；单音节 CVC 消除 stared/starred、hated/hatted、hoping/hopping 假歧义；补 40 组常见不规则变化（became/held/hung/flew/woke 等）；词库 12 个连字符/点号/多词词条（co-worker、a.m.、information technology、x-ray 等）整词短语预匹配并跳过内部单令牌；切词与归一化兼容弯引号 `’`
- `scripts/reading_import_preview.py` 支持 `.docx` 输入、`--only` 篇号筛选、`--md` 摘要输出，报告增加目标词交叉核验、结构提示、全册未匹配/低置信聚合；低置信清单改为按 `surface_norm` 聚合（附候选 word_id）
- 只读预览结果（隔离库副本 `local_copy.db`，词书 book_id=1 共 3003 词，预览前后 reading_*=0 未写入）：60 篇 0 错误 0 重复；20,635 词元，确认关联 10,847 词（各篇去重求和）/ 19,371 次出现，待审 114 次/53 词形，未匹配 1,150 次/294 词形，平均覆盖率 94.7%，平均高亮密度 93.9%；目标词 2,999/3,003 自动命中（4 条为 found/left/lay 同形词精确命中自身词条 + toughest 低置信待审）；前 3 篇试点 150/150 目标词自动高亮；结构提示仅第 24、32 篇中英文段落数不一致（译文合段/拆段）
- 隔离库演练（另一副本 `local_import_test.db`）：01–03 草稿→发布，1,037 条出现记录、948 条确认高亮，高亮切片 `paragraph[start:end]==surface_form` 0 错误，`vocab_words/vocab_progress/vocab_mistakes` 行数不变，重复导入跳过
- 测试与构建：新增 `tests/test_reading.py` 2 个规则/短语用例、`tests/test_reading_docx.py` 2 个解析用例，后端 **129 passed**；前端 `npm run typecheck && npm run build` 通过（`index-BDEeNezr.js` / `index-CF3_PHVg.css`）
- 报告：`docs/17-英语阅读训练-真实样本解析与匹配报告.md`（含完整未匹配/低置信清单、目标词核验、高亮密度问题与 A/B/C 方案、生产导入前确认步骤）；**生产库未建表/未导入、未部署、未推 GitHub**

---

## 英语阅读训练 · 阶段 1 MVP（2026-12-17，本地完成，未部署）

- 新子模块：在「AI 英语单词」下新增「阅读训练」标签页（`/vocab/reading`），含文章列表、文章详情、考纲词高亮、点击查词、已读状态、管理端导入预览/确认/发布/下架/匹配审核
- 新增 3 张表（只新增，不改任何现有表）：`reading_articles`（正文 JSON 段落数组 + 翻译/题目/答案/解析预留 JSON + 内容指纹查重 + 发布状态）、`reading_word_occurrences`（每条出现含 `para_index/start_offset/end_offset/surface_form/surface_norm/sentence_context/word_id/match_method/confidence/review_status/candidates_json`）、`reading_user_progress`（按账号隔离的阅读状态）；已注册多租户作用域（文章 Shared、阅读进度 Owned）
- 只读查词接口 `GET /api/vocab/words/{word_id}`：复用 `_word_dict` 与当前账号进度，不复制释义、不新建词、不建进度
- 本地词形匹配引擎 `services/reading_match.py`（不调 AI）：归一化（大小写/标点/所有格/缩写）+ 规则变形（复数/时态/不规则动词/比较级）+ 派生词低置信不强绑（able 不关联 ability）；固定按 `(book_id, word_norm)` 查词库；命中唯一候选=auto 高置信，多候选/派生=pending 待审（不高亮），未匹配=none；`reading_import_preview.py` 只读预览脚本输出预览与匹配报告，不写库
- 复用三个现有学习动作（弹窗）：收藏 `POST /vocab/words/{id}/favorite {is_favorite:true}`、错词本 `POST /vocab/mistakes {book_id,word_id}`（严禁传自由文本，防自动建词）、立即练 `POST /vocab/study/queue {word_ids:[id]}` 并跳转背词页（学习页新增 `?words=` 入口）
- 统计口径：覆盖考纲词数=已确认关联的去重 `word_id`（auto/confirmed）；总出现次数=已确认出现记录数；未匹配与待审核单列，不计入覆盖率；前端仅高亮 `word_id` 非空且 `review_status ∈ {auto,confirmed}` 的出现位置
- 数据库备份：按方案 A（不停机 `sqlite3 .backup`）完成，回滚点 `/opt/zb2027/backups/pre-reading-stage1-20261217-232945/`（含合并 WAL 的 app.db、gz、verify.txt、行数校验，integrity=ok、COUNTS_MATCH）
- 验证：后端 `125 passed`（新增 `tests/test_reading.py` 6 用例）；前端 `npm run typecheck && npm run build` 通过（产物 `index-BhvLoDCg.js` / `index-Dz78wsOD.css`）；只读预览脚本在隔离库实测确认 0 写入（reading_articles=0、occurrences=0）
- 待办：等用户提供 2～3 篇真实样本做导入适配与准确率验证 → 阶段 2 批量导入 → 生产建表与导入前再次确认（当前未部署、未推 GitHub）

---

## 背单词 · 打乱单词顺序选项（2026-12-17，已部署上线并推送 GitHub）

- 背词准备页「选择学习方式」新增「打乱单词顺序」复选框：默认关闭（保持后端原有顺序，例如智能模式按到期时间、错词专项按错误次数排序），开启后本轮按随机顺序显示；偏好以 `localStorage` 键 `zb:vocab:shuffle` 跨轮次保留，隐私模式不可写时仅本页生效
- 实现位于前端：`frontend/src/api/vocab.ts` 新增 `shuffleQueue`（按 `word_id` 去重保留首次 + Fisher-Yates 洗牌，纯函数不修改原数组）；`VocabStudy.tsx` 在 `begin()` 中仅在开关开启时调用它，学习页顶部显示「已打乱顺序」标识
- 边界：同一轮每个单词只出现一次且全部覆盖；只重排显示顺序，队列仍一次性生成，答题仍按 `word_id` 提交 `/vocab/study/answer`，复习间隔、错词本、统计与进度记录均不受影响；错词本「重测」入口同样遵循该偏好；后端接口、schema 与数据结构无变化
- 验证：后端 `119 passed`；前端 `npm run typecheck && npm run build` 通过（产物 `index-34N_WbyS.js`）；`shuffleQueue` 运行时校验通过（6 词洗牌后长度/唯一数均为 6、全覆盖、顺序改变、原数组不变；含重复输入去重为 3 个唯一词；30 次洗牌得到 30 种不同顺序）
- 部署与推送：仅同步前端静态产物到宿主 Nginx 目录（本次后端未改动，无需重建镜像），线上备份 `/opt/zb2027/backups/pre-vocab-shuffle-20261217-222745/`；验证 `index-34N_WbyS.js` 经 8443 返回 200、产物含「打乱单词顺序」文案、容器 healthy、`/api/health` ok；本地提交 `8d69a78` 已推送 `origin/main`

---

## 历年真题资料库 · 阶段四试点 + 上线（2026-12-17，已部署上线）

- **部署上线**：阶段三/五（`8c541e3`）打包 `backend/app` + `frontend/dist` 上传 `/opt/zb2027`，线上备份 `backups/pre-exambank-20261217-205502/`（backend app、frontend dist、db 备份）→ `docker compose up -d --build` → 线上验证通过（容器 healthy；openapi exam-bank 35 个路径含 20 个新端点；8 张新表与 `questions` 5 列存在；行数不变 users=3 / questions=2333 / vocab_words=3003 / study_materials=7 / exam_papers=0；`index-nn4KxhVB.js` 200；匿名 exam-bank 接口 401；前端含「质量与核验」「核定答案」「真题分析」）
- **试点暴露并修复：线上镜像缺 Pillow**：`ocr_local.prepare_image` 依赖 Pillow 但 `requirements.txt` 漏项（本地恰好装有未暴露），扫描答案卷视觉转写报「服务端缺少图片处理库（Pillow）」；补 `pillow>=10.0.0`（`17bbf7e`）、重建镜像上线并验证 `PIL 13.0.0`
- **试点暴露并修复：答案卷输出截断导致整卷失败**：2025 答案卷 4 页整卷送模型，输出撞 4000 tokens 上限成非法 JSON；新增 `exam_answer_chunk_chars: int = 2800`（答案卷分块小于题目卷 6000）、题目/答案抽取遇格式异常按页对半拆分降级重试（单页仍失败才抛错）；强化答案提示词（逐题覆盖含填空/计算/证明、`answer` 取原文最终结果逐字片段并含于 `raw_text`）；修复前 2024 仅抽到 5 条选择题答案，修复后 2024 20/20、2025 20/20；新增回归测试 `test_truncated_json_falls_back_to_page_level_chunks`，后端 **119 passed**
- **阶段四试点（隔离库副本，不动生产）**：在生产机隔离试点库 `/opt/zb2027/data/pilot/app.db`（生产库 `.backup` 副本 + `UPLOAD_ROOT`/`EXAM_AUDIT_LOG` 覆盖）跑 2024、2025 广东专升本高等数学各 20 题；详细结果见 `docs/14-真题资料库试点报告.md`：2/2 卷成功，扫描答案卷 8 页全部 `vision_ocr`；官方答案匹配 39/40（97.5%，2024 100% / 2025 95%，1 题 inferred 未转正）；39 题转正但全部 `is_active=0`（pilot）；抽样 10 条待人工核验；普通用户题库不含试点题、检索/质量接口 403；官方统计 0 题、`/stats/pilot` 单列 39 题；单卷约 44s、约 2.25 万 tokens，费用 0（模型单价未配置）
- **试点结论**：达到「小批量试点可继续」但**未达直接批量导入标准**——前置项：补建高等数学知识点树（线上科目 3 节点数为 0，40 候选 100% 带「知识点未标注」、`approve-clean` 通过 0 题）、人工提交 10 条抽样核验、配置模型单价并确认版权授权；隔离试点目录 `/opt/zb2027/data/pilot/` 保留供复核，生产库未写入试点数据

---

## 历年真题资料库 · 阶段三 + 阶段五（2026-12-17，已部署上线）

- 按 `docs/13-历年真题资料库方案.md` v3 完成「查重 + 核定答案 + 转正 + 发布 + 溯源 + 抽样核验 + 双口径质量统计」与「官方口径统计 + 检索 + 考纲」，仍不修改存量 2333 题与用户/学习记录；试卷默认 `pilot`（转正题 `is_active=False`，普通用户不可见）
- 查重 `services/exam_dedupe.py`：两级判定（`norm_hash` 精确重复不可 force；SimHash 汉明距离 ≤3 且 3-gram Jaccard ≥0.82 近似重复需 `force+理由`）；范围 = 全库全局题（含本卷已转正题）+ 其他试卷当前生效批次候选，排除本卷历史批次与 `superseded/rejected`；解析落库后自动打标（精确 → `duplicate` + `重复题`，近似 → `similarity_score` + `疑似重复`），转正时强制再查一次；新增 `GET /candidates/{id}/similar`
- 核定答案 `POST /candidates/{id}/resolve-answer`：必填 `note` 核定依据；答案必须在选项字母内（单选仅 1 个）；可附 `answer_file_id/answer_page_no/answer_raw_text` 并校验原文可查；置 `answer_origin='manual'`、清除答案类 flag、写 `resolve_answer` 修订
- 审核通过 `POST /candidates/{id}/approve`：版权门槛（`unknown/restricted` 409 `copyright_blocked`）、当前批次校验、答案门槛（`inferred` 409 需先核定；`official` 必须带齐且原文可查；主观/编程/填空无标答需显式 `no_official_answer+note`）、精确重复 409、近似重复 409 `similar_exists`（`force=true+reason` 才通过并记 `dup_override_reason`）、幂等返回已有 `question_id`；转正写 `Question`（`owner_id=NULL`、`is_active=(publish_status=='published')`、`source_type/paper_id/source_year/norm_hash/simhash/stem_hash/tags`），`difficulty/score` 为空默认 3/2.0 并在审计留痕
- 批量通过 `POST /papers/{id}/approve-clean`（仅当前批次 `pending`、无 flag、非重复、答案完整）；已转正候选题编辑同步更新正式题目（`sync_question` 审计）
- 发布/取消发布 `POST /papers/{id}/publish`（`confirm=true`；仅 pilot、未归档、版权允许且有待转正题；批量置 `is_active=True`、逐题写 `publish` 修订）与 `/unpublish`（回到 pilot、批量 `is_active=False`，不删题、不回退审核）；发布/取消发布均需无解析中批次
- 溯源 `GET /trace/question/{id}`、`GET /trace/candidate/{id}`：分 `stem_evidence` / `answer_evidence`（含文件、页码、原文、提取方式、AI 解析证据）、`batch`、`snapshot`、`timeline`（`parse/edit/resolve_answer/approve/reject/supersede/publish/unpublish/sample/verify`）、`reviews`、版权与发布状态
- 抽样核验：`POST /papers/{id}/sample`（默认 10% 至少 5 题或指定 `n`，仅当前批次已通过候选，随机生成 `sample_batch_no` 与待核验记录、`verify_status='sampled'`）；`GET /quality/reviews`；`POST /quality/reviews/{id}`（题干/选项/答案三分类 `correct/partial/wrong/na`，已提交不可改，`verify_status='verified'`）
- 质量统计 `GET /quality/stats`：口径 A 审核修订率（比较 `parsed_snapshot` 与最终字段，归一化忽略空白/标点/选项顺序，仅统计 AI 有输出题，含 `missing`、Wilson 95% 区间与样本<30 提示）；口径 B 抽样核验分字段输出 `counts{correct,partial,wrong,na}`、`strict_accuracy`（二项比例 + Wilson）、`weighted_score`（仅点估计 `{n,score}`，**不配区间**）、`all_correct_rate`（二项比例 + Wilson）；按试卷/批次（paper_id+batch_no）/模型/prompt 版本/月份分组、置信度校准、flag 分布、`definitions` 口径说明
- 官方统计口径 `services/exam_stats.py::official_stats_query`（硬约束）：`paper_id` 非空、`source_type='official'`、`is_active=1`、`owner_id IS NULL`、试卷 `paper_kind='official'` + `publish_status='published'` + 未归档未软删 + 版权允许、存在 `approved` 候选且 `answer_origin∈{official,manual}`；接口 `GET /stats/overview|nodes|types|difficulty|trend|sources|pilot`；`/stats/sources` 各来源独立、不并入官方；`/stats/pilot` 单列试点并标注未发布
- 检索 `POST /retrieve`：默认只返回已发布且启用题（试点卷排除）；`include_pilot=true`（仅管理员）返回试点并单列 `publish_status='pilot'`；支持年份/知识点/题型/难度/来源/关键词/`exclude_ids`/`limit≤100`
- 考纲 `POST /syllabus`（multipart 上传 PDF/DOCX/TXT 尽力提取纯文本、校验版权 `authorized` 权利人必填）、`GET /syllabus`
- 题库接口：`GET /api/questions` 新增可选 `source_type/source_year/paper_id` 过滤（向后兼容），`QuestionOut` 增加 `source_type/paper_id/source_year`
- 前端：审核工作台新增核定答案/通过（相似重复 force+理由、主观题无标答勾选）/相似题对比/溯源面板/批量通过/抽样核验；新增 `/exam-bank/quality` 质量与核验页（双口径卡片、待核验表单、按批次模型对比）与 `/exam-bank/stats` 真题分析页（官方口径、来源对比、试点单列）；资料库列表新增发布/取消发布与质量/分析入口；侧栏管理员导航新增「真题质量核验」「真题分析」
- 测试：新增 `tests/test_exam_bank_stage3.py` 7 个用例（权限、核定/转正/幂等/发布可见性/取消发布、精确与近似查重与 force、批量通过与版权门槛、抽样与双口径统计、官方口径排除试点/mock/存量/归档/inferred、检索、考纲上传）；后端 **118 passed**；前端 `npm run typecheck && npm run build` 通过（产物 `index-nn4KxhVB.js`）
- 同步文档：`API.md`（18 模块 / 177 端点，exam-bank 38 个）、`SECURITY.md`、`TESTING.md`、`ARCHITECTURE.md`、方案文档状态行；数据库结构无变化（沿用阶段一 41 张表 / 5 列）
- 待办：阶段四 2–3 份真实试卷试点（先 `pilot` 不可见态，含视觉转写扫描答案卷，产出试点报告）→ 全量上线与线上验证（已完成，见上方「阶段四试点 + 上线」）

---

## 历年真题资料库 · 阶段二（2026-12-17，本地完成，未部署）

- 按 `docs/13-历年真题资料库方案.md` v3 完成「原文提取 + AI 拆题 + 独立答案卷匹配 + 人工审核工作台」，**仍未接转正/查重/发布/统计**（阶段三及以后），不破坏现有 2333 道存量题、用户与学习记录
- 原始提取 `services/exam_extract.py`：PDF 用 PyMuPDF 文本层（文本过少的扫描页渲染 144dpi JPEG 交视觉模型逐页转写）、DOCX 用 python-docx、图片直接视觉转写；按 `(file_id,page_no)` 幂等写入 `exam_paper_pages`（原文只增不改），视觉模型未配置记 `extract_method='none'`，临时调用失败不落残缺页可重试；补 `pymupdf>=1.24.0`、`python-docx>=1.1.0` 依赖
- 解析批次 `services/exam_parse.py`：`POST /papers/{id}/parse` 后台执行（initial/retry/reparse 规则、同卷单运行批次、`purpose` 自动区分 model_change/prompt_change）；提示词版本 v1 / schema v1；AI 输出严格 JSON + Pydantic 校验，格式异常整批失败不落候选；页码标签与原文片段定位；同批次题号去重标 `重复输出`
- 确定性校验：选择题答案字母必须在选项内（否则清空并标 `答案不在选项内/答案格式异常`）；答案必须能在对应页原文/答案片段中查证，否则移入 `ai_suggested_answer`、`answer_origin='inferred'` + `答案未在原文找到`；独立答案卷按归一化题号建立索引，唯一命中才写 `answer` + `answer_file_id/answer_page_no/answer_seq/answer_raw_text`；未命中/冲突 `答案匹配不确定`；题目卷自带答案优先并交叉核对答案卷差异；`parsed_snapshot` 保存原始输出与答案证据；候选只写 `question_candidates`（待审池），不写 `questions`
- 重解析与批次切换：新批次成功后旧生效批次 `is_current=0`，旧批次非 approved 候选置 `superseded`（只读，保留快照/原文/编辑与审计，写 `supersede` 修订），新批次设为当前并更新 `paper.current_batch_id/question_count/parse_meta`；失败时旧批次与旧候选零变动、自动解冻
- 新增接口 7 个（`/api/exam-bank` 共 18 个，全部管理员）：`POST /papers/{id}/parse`、`GET /papers/{id}/parse-status`、`GET /papers/{id}/batches`、`GET /candidates`、`GET/PATCH /candidates/{id}`、`POST /candidates/{id}/reject`；`/pages` 返回提取后的原文
- 候选审核：编辑题干/选项/解析/题型/分值/难度/知识点/题号（不含答案与快照）写 `candidate_revisions(action='edit')` diff 审计、刷新题干指纹与字段类 flag；忽略写 `reject` 审计（不删除、幂等）；解析运行期间冻结 409；`superseded/rejected` 只读
- 前端：新增 `/exam-bank/papers/:id/review` 审核工作台（原文页/文件切换与原始文件预览、解析/重新解析（必填原因）与失败/重试提示、运行中轮询、候选题列表与状态筛选、AI 推测答案与原文答案醒目标色、原文片段/页码证据、编辑弹窗与修订记录、忽略弹窗）；资料库列表新增「审核工作台」入口
- 测试：新增 `tests/test_exam_bank_stage2.py` 8 个用例；后端 **111 passed**；前端 `npm run typecheck && npm run build` 通过（产物 `index-B86174r6.js`）
- 同步文档：`API.md`（17 模块 / 157 端点）、`SECURITY.md`（阶段二解析安全）、`TESTING.md`（111 用例）、`CHANGELOG.md`；数据库结构无新增（阶段一已建 41 张表/5 列）
- 待办：阶段三（相似度查重、核定答案、转正、溯源、质量与抽样核验）→ 阶段四（2–3 份真实试卷试点，建议先测试环境/`pilot` 不可见态，含视觉转写扫描答案卷）→ 阶段五（真题统计、检索、批量导入、发布与上线）

---

## 历年真题资料库 · 阶段一（2026-12-17，本地完成，未部署）

- 按 `docs/13-历年真题资料库方案.md` **v3** 开工，完成「数据库 + 文件上传 + 权限 + 原始文件安全」底座（仅管理员可用，不动现有业务与存量数据）
- 数据库：新增 8 张表（第 34–41 张，`DATABASE.md` 33 → 41）`exam_papers`（来源/版权/`publish_status` 默认 `pilot`/软删标记）、`exam_paper_files`（`storage_key + storage_backend`，不存绝对路径）、`exam_paper_pages`、`parse_batches`、`question_candidates`（含题面与答案来源字段）、`candidate_revisions`、`parse_quality_reviews`、`syllabus_documents`；`questions` 仅增 5 个可空列 `source_type/paper_id/source_year/norm_hash/simhash`（存量题保持 NULL）；表间外键全部 `ON DELETE RESTRICT`；`migrate.py` 补列/补索引，启动对存量题幂等回填归一化指纹（不阻塞启动；附 `scripts/backfill_question_hashes.py` 手工补跑）
- 存储：新增 `services/storage.py`（`LocalStorage` 完整 + `S3Storage` 预留骨架 + `get_storage()` 工厂）；本地文件 600/目录 700、key 路径穿越校验；对象存储密钥只读 `.env`
- 查重指纹：新增 `services/question_dedupe.py`（NFKC/去 Markdown/去题号/去空白与中英标点归一化 + `norm_hash` + 64-bit SimHash + 汉明距离 + 3-gram Jaccard）；新增/导入/改题干同步写入 `questions.norm_hash/simhash`
- 接口：新增 `/api/exam-bank` 模块 11 个端点（`POST/GET /papers`、`GET/PATCH/DELETE /papers/{id}`、`POST /papers/{id}/archive`、`POST /papers/{id}/files`、`GET /files/{id}` 流式读取、`GET /papers/{id}/pages`、`GET /papers/{id}/audit`、`GET /storage`），全部 `require_admin()`；上传校验扩展名白名单 + magic + 50MB/30 个/200MB/5GB 配额；同卷 sha256 重复 409、跨卷重复只提示；归档下架该卷题目；仅干净卷可软删（有候选/批次/审计/转正题返回 409）；审计日志 `data/logs/exam_bank_audit.jsonl` 记录上传/编辑/归档/软删/预览/下载
- 前端：新增 `/exam-bank`「真题资料库」管理员页面（筛选、存储用量、上传弹窗含题目卷/答案卷与来源版权字段、文件预览入口、归档/软删/审计时间线）；侧栏导航按管理员角色显示入口；新增 `api/examBank.ts`
- 测试：新增 `tests/test_exam_bank.py` 10 个用例；后端 **103 passed**；前端 `npm run typecheck && npm run build` 通过（产物 `index-DnWbr-ij.js`）
- 同步文档：`API.md`（17 模块 / 150 端点）、`DATABASE.md`（41 张表）、`SECURITY.md`（§6.1）、`TESTING.md`（103 用例）、`CHANGELOG.md`
- 待办（后续阶段）：原文提取/AI 拆题/审核工作台（阶段二）、查重/答案核定/转正/溯源/质量统计（阶段三）、2–3 份真实试卷试点（阶段四）、发布/统计/检索/批量导入与上线（阶段五）
- 试点资料已核对（`G:/专升本资料`）：2024、2025 高数题目卷为有文本层的 PDF（带公众号水印），两份答案卷为 CamScanner 扫描图片（无文本层，需视觉模型或人工录入），来源为公众号渠道，版权状态需按实际选择（`unknown` 不可转正 / `internal_use` 需确认授权）

---

## 界面微调：切换账号弹窗位置 + 「复习资料」更名「网盘资料」（2026-12-17，未发布）

- 「切换账号」弹窗从屏幕正中改为**右上角浮层**（`Modal` 新增 `placement="top-right"` 属性）：不再遮挡页面中间的练习设置，打开后一眼可见；其余弹窗仍保持居中不变
- 「复习资料」统一更名为「网盘资料」：侧栏导航、页面标题、空状态文案、文档与后端注释同步；路由 `/materials` 与接口 `/api/materials` 保持兼容不变
- 前端 `npm run typecheck` 与 `npm run build` 通过；后端 **93 passed**（仅文案/注释改动，无接口行为变化）

---

## 本机账号免密切换（2026-12-17，已上线）

- 新增「切换账号」：同一设备上登录过的账号可互相切换，无需重新输入密码。入口有两处：① 侧栏底部账号菜单新增「切换账号」，弹窗列出本机登录过的账号（当前账号有标记），点「切换」即可换号；② 退出登录后登录页顶部会显示「本机登录过的账号」，点击直接进入，右侧 × 可从本机移除该账号
- 后端：`services/accounts.py` 新增本机账号列表 `zb_accounts` Cookie（最多 5 个账号票据，`SECRET_KEY` HMAC-SHA256 签名，`HttpOnly`/`SameSite=Lax`/`Secure`，前端 JS 读不到票据）；新增接口 `POST /api/auth/switch`（凭列表内仍有效的票据换发 `zb_session`）、`POST /api/auth/forget`（从本机列表移除账号，移除当前账号时同时登出）；`/auth/status` 返回 `accounts` 列表；登录/注册/改密自动把新票据记入列表；**退出登录只清当前会话、保留本机账号列表**；票据仍混入密码哈希，改密 / 被管理员重置 / 停用后旧票自动失效并从列表剔除；两个新接口加入 `PUBLIC_PATHS`（只操作签名 Cookie，不返回业务数据；伪造 Cookie 401）
- 前端：`UserMenu.tsx` 新增「切换账号」菜单项与账号切换弹窗（含「登录其他账号」）；`Gate.tsx` 登录页新增本机账号一键进入与移除；`api/auth.ts` 增加 `accounts`、`switchAccount`、`forgetAccount`；切换成功后整页刷新以清掉上一个账号的页面状态
- 安全提示：共用设备上「退出登录」后本机仍记住该账号（为免密切换），不再使用时请在登录页点 × 移除
- 测试：`test_tenancy.py` 新增 `test_account_switch_ring_flow`（Cookie HttpOnly、免密切换、公开白名单切换、退出保留列表、伪造/篡改 Cookie 401、被重置密码账号自动剔除、移除账号与登出）；后端 **93 passed**；前端 `npm run typecheck` 与 `npm run build` 通过
- 同步文档：`API.md`（139 个端点 / 16 个模块）、`SECURITY.md`、`TESTING.md`、`README.md`、`ARCHITECTURE.md`
- 已部署上线（2026-12-17 17:33，与复习资料功能同批发布）：上线前备份代码 `/opt/zb2027/backups/pre-materials-switch-20261217-173208/`、数据库 `backups/db-20261217-173206.db.gz`（600）；重建镜像并健康检查通过（容器 healthy）；线上验证已注册 `/api/auth/switch`、`/api/auth/forget`、`/api/materials`，新前端 `index-cepJOyba.js` 200（含「切换账号」「复习资料」），未登录访问 `/api/materials` 401、匿名 `/api/auth/switch` 401，启动自动创建 `study_materials` 表，数据量不变（users=3、questions=2333、vocab_words=3003）

---

## 复习资料（网盘链接）（2026-12-17，已上线）

- 新增「复习资料」功能：管理员在左侧导航「复习资料」页放入夸克 / 百度 / 阿里云盘等网盘链接（标题、链接、分类、说明、排序、是否上架），所有登录用户可浏览并点击「打开资料」在新标签页直接跳转
- 后端：新增共享表 `study_materials`（`SharedMixin`，管理员创建记录 `owner_id=NULL` 全局共享，第 33 张表）与 `/api/materials` 模块 4 个接口：`GET /api/materials`（普通账号仅上架资料；管理员可 `include_inactive=true` 看下架项）、`POST` / `PATCH` / `DELETE`（仅管理员，`require_admin()` + `require_shared_owner()`）；`url` 仅允许 `http://`/`https://`，`provider` 未填时按域名自动识别（夸克/百度/阿里云盘/天翼云盘/123云盘/蓝奏云/其他网盘）；响应白名单不含归属字段
- 前端：新增 `/materials` 页面（搜索 + 网盘类型筛选 + 卡片列表 + 管理员新增/编辑/删除弹窗），导航新增「复习资料」，路由注册 `/materials`
- 测试：`test_tenancy.py` 新增 `test_materials_admin_write_users_read_only`（普通账号写 403、未登录 401、非法协议 422、自动识别网盘、下架可见性、管理员增删改）；后端 **92 passed**；前端 `npm run typecheck` 与 `npm run build` 通过
- 同步文档：`API.md`（137 个端点 / 16 个模块）、`DATABASE.md`（33 张表）、`SECURITY.md`、`TESTING.md`、`README.md`、`ARCHITECTURE.md`
- 已部署上线（2026-12-17 17:33，与账号切换功能同批发布）：同见上条部署记录；`study_materials` 表已创建且为空表

---

## 未发布 — 管理员用户管理（2026-12-17）

- 新增业务管理员专属「用户管理」：`GET /api/auth/users` 查看注册账号列表（用户名、昵称、角色、状态、注册时间、最近登录时间），`POST /api/auth/users/{id}/reset-password` 重置他人密码；均走 `tenancy.require_admin()`，普通账号 403、未登录 401
- 安全口径：列表接口不返回 `pwd_hash`/`salt`，密码仍只存 PBKDF2 加盐哈希，管理员无法查看明文，只能重置；禁止通过该接口改自己密码；重置后对方旧会话立即失效
- 设置页对管理员展示「用户管理」卡片（列表 + 行内重置密码）
- 测试：`test_tenancy.py` 新增 `test_user_list_and_reset_password_admin_only`（越权、字段白名单、重置后旧会话失效）；后端 **91 passed**
- 同步文档：`API.md`、`SECURITY.md`
- 已部署上线（2026-12-17 16:50）：上线前备份代码 `/opt/zb2027/backups/pre-usermgmt-20261217-165016/`、数据库 `backups/db-20261217-165016.db.gz`（600）；重建镜像并健康检查通过；线上验证容器已注册 `/api/auth/users` 与 `/api/auth/users/{user_id}/reset-password`、未登录访问 401、页面资源 `index-Comft2Yn.js` 200，数据量不变（users=3、questions=2333、vocab_words=3003）

---

## 访问统计按设备合并浏览器（2026-12-17，已上线）

- **设备统计口径调整**：设备指纹由「IP + UA」改为「IP + 设备签名（OS/机型，不含浏览器）」，同一台设备用 Chrome / Edge / 微信内置浏览器访问合并为 1 台访客；历史访问流水在聚合时按新口径重新归并，无需迁移旧数据。换网络（IP 变化）仍算不同设备，属无登录体系固有限制
- `services/access_stats.py`：新增 `device_signature()` / `device_label()`；`overview()` 设备项 `label` 不再带浏览器，新增 `browsers` 列表（`browser` 字段改为多浏览器拼接）
- 管理后台 `/admin`：设备列表展示该设备用过的浏览器，页脚口径说明同步更新
- 测试：`test_admin.py` 新增 `test_device_fingerprint_merges_browsers`，并覆盖同一 IP 下多浏览器合并；后端 **90 passed**
- 同步文档：`API.md`、`SECURITY.md`
- 已部署上线（2026-12-17 16:41）：上线前备份代码 `/opt/zb2027/backups/pre-device-merge-20261217-164131/`、数据库 `backups/db-20261217-164130.db.gz`（600）；重建镜像并健康检查通过；线上验证新逻辑 `device_id` 合并 Firefox/Edge、页面资源 `index-B8l4ZxT4.js` 200、未授权 `/api/admin/overview` 401，数据量不变（users=3、questions=2333、vocab_words=3003）

---

## v0.3.1 — 维护体系加固与安全修复（2026-12-16）

> 第二轮优化：不重构业务，补齐版本管理、测试、备份恢复、成本管理、安全审计与 Agent 协作规范。主版本号仍以 v0.3.0 为业务基线，本条目为维护性版本。

**版本管理与协作**
- 初始化 Git 仓库（`main`，`core.autocrlf=false`），建立 `v0.3.0` 基线提交；配置远程 `origin`（私有仓库需用户手动创建后推送）
- 完善 `.gitignore`：补齐 `.env.*`、`*.pem`、`*.key`、`*.sqlite*`、`frontend/dist/` 等；核查确认 `.env`、`data/`、`logs/`、`backups/`、`certs/` 均未入库
- 新增 `docs/AGENT_GUIDE.md`：AI Agent 接手工作流 11 步、三大红线、多租户专项注意、禁止事项、交付清单
- 新增 `docs/TESTING.md`：测试框架与命令、11 个测试文件覆盖主题、注册登录/权限、多租户隔离、API、AI mock、迁移、并发（未实现，未验证）、手机/电脑端、未覆盖清单
- 新增 `docs/AI_COST_MANAGEMENT.md`：当前模型与单价配置、token 成本公式与统计、用户消费核算、**规划中的**余额/充值/扣费/退款设计要求（明确标注未实现）、更换供应商与防亏损
- 新增 `docs/SECURITY.md`：权限边界、多租户隔离实测、API Key 保护、跨用户越权专项、上传/接口/登录/日志/HTTPS/生产配置审计结论与遗留建议
- `docs/DATABASE.md`、`docs/DEPLOYMENT.md` 备份恢复章节重写：两层自动备份机制、保留周期表、迁移前强制备份、恢复 4 步与失败处理表、**已实际执行的恢复演练记录**（副本解压校验 + `integrity_check`，未触碰正式库）

**安全修复（已部署上线并验证）**
- 🔴 修复备份接口越权：`GET /api/system/backups`、`GET /api/system/backups/{name}`、`POST /api/system/backup` 原先任意登录账号可列出/下载全库备份；现统一 `tenancy.require_admin()`，设置页备份卡片仅管理员可见
- 🟠 修复全局词书写入缺口：`POST /api/vocab/words`、`POST /api/vocab/import/commit` 增加 `tenancy.require_shared_owner(book)`，普通账号只能读管理员的全局词书，不能写入
- 线上验证：未登录 401、临时普通账号访问备份接口 401/403、对全局词书加词 403；临时验证账号已删除，数据量无变化（`questions=2333`、`users=3`、`vocab_words=3003`）

**测试**
- 新增 `tests/test_migration.py`：旧版唯一约束库升级无损、补列、幂等、新约束生效
- `tests/test_tenancy.py` 由 7 个扩至 11 个：登录失败锁定、跨用户改题越权、备份接口仅管理员、全局词书写入守卫
- 全量后端测试：**89 passed**（2026-12-16）；前端 `npm run build` 通过
- 未覆盖：并发请求测试（未实现，已在 `TESTING.md` 标注未验证）

**上线与运维**
- 修复代码部署到 ECS：部署前 `sqlite3 .backup` + gzip 校验（`pre-secfix-20261216-214030.db.gz`，600），健康检查通过，前端产物更新为 `assets/index-CMF8j0F9.js`
- 只读核对线上：cron 备份每日 03:30、SSH 已禁用密码登录、UFW 仅 22/8443、证书有效
- 待办（需用户确认）：GitHub 私有远程仓库创建与推送、`app.db`/手工备份权限收紧为 600

---

## v0.3.0 — 多账号隔离体系（2026-12-16）

**目标**：每个账号独立设置日期/任务、独立导入题目与词汇，互不影响；管理员维护的内容所有账号共享。

**后端**
- 新增用户账号体系：`users` / `user_configs` 表，PBKDF2 加盐哈希、HMAC 签名票据（Cookie `zb_session`）
- 首个注册账号自动成为管理员；保留旧 PIN 接口兼容
- 新增 `core/tenancy.py`：ORM 自动作用域（SELECT 过滤 + INSERT 盖章），32 张表按 `user_id`/`owner_id` 归属
- 新增写权限守卫 `require_admin/require_owner/require_shared_owner/require_can_use_shared`
- 新增 `node_progress` 表，掌握度改为按账号隔离；`mistakes`、`review_items` 唯一约束改为按用户复合唯一（事务内无损重建）
- 配置分层：考试日期/每日目标按账号存 `user_configs`，判分策略/AI 设置仍全局
- AI 自定义模型按 `owner_id` 隔离，缓存按 uid 分桶防串号，线程池调用传递 ContextVar
- 修复多租户 lambda 默认参数导致的账号串号问题

**前端**
- 门禁页从 PIN 改为账号登录/注册；新增用户菜单（退出/改密/管理后台）
- 设置页「访问口令」改为「账号与安全」

**验证**：84 个测试全过（后在 v0.3.1 扩充至 89）；生产库副本迁移零丢失（2333 题不变）；线上端到端验证通过；已部署 ECS。

---

## v0.2.0 — 功能扩展期（2026-12-14 ~ 12-16）

按阶段交付（详见 `docs/00`~`08`）：

- **S1 基础**：科目 / 三级知识点树 / 题库 / 刷题判分 / 错题本 / SM-2 复习队列 / 学习计时 / 统计
- **S2 计划与数据**：学习计划生成（缺口 × 权重）、任务计时、月度里程碑、数据看板、自动备份
- **S4 模拟考试**：组卷建议、作答只存不判、交卷判分、考试报告、主观题自评、防作弊常数
- **S5 计算机题库**：1294 道带答案题入库（题本 OCR + 答案书相似度对齐），三次教材分章
- **S3 AI 模块**：智能解题、分科解析、连续追问、错题分析、图片识题、多模型与额度、网页导入自有 API（Fernet 加密）
- **英语单词系统**：词书/单词、四格式导入导出、SM-2 背词、错词本、AI 助手、统计
- **管理员与访问统计**：`zb_admin` 独立账号、`/admin` 页面（设备统计）
- 修复 CSV 导入引号转义列错位 bug（回归测试）
- Windows 计划任务守护本地服务（解决控制台关闭崩溃）

---

## v0.1.0 — 初始版本

- FastAPI + React + SQLite 单体骨架
- 本地优先，数据只存本机；预置 4 科目与考试日期 2027-03-27（依粤招办普〔2026〕48号）
- **明确不内置考纲内容**，知识树由用户自建

---

## 部署演进

| 时间 | 事件 |
|---|---|
| 2026-12-14~16 | 本地开发，Windows 计划任务守护 |
| 2026-12-16 | 评估腾讯云 CloudBase（免费体验），结论：无环境、方案单镜像+MySQL，最终未采用（见 docs/09） |
| 2026-12-16 | 转阿里云 ECS（2核2GB），五阶段部署完成：Docker + 宿主 Nginx + 自签 HTTPS(8443) + PWA + UFW + cron 备份（见 docs/10、11） |
| 2026-12-16 | 多租户账号体系上线（见 docs/12） |
| 2026-12-16 | 维护体系加固（v0.3.1）：Git 基线、测试/成本/安全/Agent 文档、备份恢复演练、备份接口越权与全局词书缺口修复上线（见 docs/TESTING、SECURITY、AI_COST_MANAGEMENT、AGENT_GUIDE） |

---

## 文档约定

本交接文档体系于 2026-12-16 建立（v0.3.1 扩充为 10 份核心文档），目的是让任何 AI Agent 仅凭代码与文档即可接手。接手规范见 [AGENT_GUIDE.md](AGENT_GUIDE.md)。后续功能变更请同步更新对应文档与本文。
