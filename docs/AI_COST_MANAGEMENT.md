# AI 成本管理

> 最后更新：2026-12-16
> 本文只描述**当前代码与线上配置中真实存在的实现**；尚未开发的计费能力一律标注为「规划（未实现）」，不要当作已有功能。
> 核查方式：读取本地 `backend/.env`、`backend/app/services/ai.py`、以及线上（只读）`ai_custom_models` / `app_config` 表。

---

## 1. 当前所有 AI 模型与供应商

系统支持两类模型来源，合并成同一份模型清单（`services/ai.py::get_models()`）：

| 来源 | 配置位置 | 密钥存放 | 谁可用 |
|---|---|---|---|
| `.env` 模型 | `.env` 的 `AI_MODELS`（多模型 JSON）或旧单模型配置（`AI_MODEL`/`AI_BASE_URL`/`AI_API_KEY`） | 环境变量（文件权限保护，不入库） | 所有账号 |
| 网页导入的自定义模型 | 数据库 `ai_custom_models` 表（网页「设置 → 导入自己的 API」） | `api_key_enc` 密文（Fernet，主密钥由 `SECRET_KEY` 派生） | 管理员导入（`owner_id=NULL`）：所有账号；普通账号导入（`owner_id=用户id`）：仅本人 |

支持的 `provider` 取值：`openai_compatible`（任何 `/chat/completions` 兼容接口，如 DeepSeek、通义、Kimi、智谱、OpenAI 等）与 `anthropic`（Anthropic Messages API）。

### 1.1 线上实际配置（2026-12-16 只读核对）

| 项目 | 实际值 | 说明 |
|---|---|---|
| `.env` 单模型 | `AI_PROVIDER=openai_compatible`<br>`AI_BASE_URL=https://api.deepseek.com/v1`<br>`AI_MODEL=deepseek-chat` | 供应商 **DeepSeek（深度求索）**，模型 `deepseek-chat`；来源标记 `legacy`；代码默认 `vision=false`、`price_in=0`、`price_out=0` |
| `.env` 的 `AI_MODELS` | 未配置 | 因此当前走单模型旧配置 |
| 网页导入的自定义模型（`ai_custom_models`） | 共 **2 条**，均为管理员全局（`owner_id=NULL`）：<br>1) `label=DeepSeek`，`provider=openai_compatible`，`model=deepseek-chat`，`vision=false`，`price_in=0`，`price_out=0`，`enabled=true`，密钥已设置<br>2) `label=DeepSeek`，`provider=openai_compatible`，`model=deepseek-chat`，`vision=true`，`price_in=0`，`price_out=0`，`enabled=true`，密钥已设置 | 两条均由管理员通过网页导入；第二条的 `vision=true` 是导入时手动勾选的字段（系统不会探测模型是否真的支持图片） |
| 运行时覆盖（`app_config.ai`） | `{}`（空） | 默认模型、视觉模型、备用模型、每日限额均未覆盖 |
| 每日额度（`AI_DAILY_TOKEN_LIMIT` / `AI_DAILY_COST_LIMIT`） | 未设置 → `0`（不限制） | 见第 5 节 |

> 结论：**当前线上只有 DeepSeek 一个供应商（`deepseek-chat`），共有 3 个可用模型入口（.env 的 1 个 + 网页导入的 2 个，后两者同模型不同 vision 标记）。**以上不包含任何密钥值；密钥只存在 `.env` 或数据库密文中。

---

## 2. 输入 / 输出 Token 价格配置位置

价格是**元 / 千 tokens**，分输入价 `price_in` 与输出价 `price_out`，两处可配置：

| 位置 | 配置项 | 生效方式 | 说明 |
|---|---|---|---|
| `.env` → `AI_MODELS` JSON 数组的每一项 | `"price_in": 0.001, "price_out": 0.002` | 修改后需重建容器重读环境变量 | 仅 `.env` 多模型模式支持；旧的单模型配置（`AI_MODEL`）**没有价格字段** |
| 数据库 `ai_custom_models` 表（网页「设置 → 导入自己的 API」里新增/编辑模型） | `price_in` / `price_out` | 保存后即时生效（写入时 `invalidate_custom_cache()`） | 管理员导入的全局模型对所有账号生效；普通账号可导入自己的私有模型（仅本人可用） |

相关代码位置：

- 单价字段读取：`services/ai.py` 的 `_spec_from_dict()`（`.env`）与 `_row_to_spec()`（自定义模型）。
- 费用计算公式（**唯一一处**）：

  ```python
  # backend/app/services/ai.py · complete()
  cost = round(out["tokens_in"] / 1000 * spec.price_in
               + out["tokens_out"] / 1000 * spec.price_out, 6)
  ```

- 旧单模型默认值：`_legacy_spec()` 中 `price_in=0.0`、`price_out=0.0`。

> ⚠️ **重要现状**：2026-12-16 核对时，线上 `.env` 单模型与 2 条自定义模型的单价**全部为 0**。因此系统目前虽然会记录 token 用量，但记录的 `cost` 恒为 0，**不能反映真实费用**。要让费用估算有意义，必须在「设置 → 导入自己的 API」中编辑模型填入真实单价（或改用带价格的 `AI_MODELS`），并且单价需要管理员**手工维护**——系统不内置价目表、也不会自动同步供应商价格。

---

## 3. 图片识别等额外费用的计算方式

| 项 | 当前实现 |
|---|---|
| 视觉模型识题（`POST /api/ai/ocr` 等） | 走与文本相同的 `complete(..., require_vision=True)` 调用链路，**按同一 token 公式计费**（`tokens_in`/`tokens_out` × 单价）。**不按图片张数单独计价** |
| 图片 token 的计入方式 | 若供应商返回 `usage`（OpenAI 兼容的 `prompt_tokens` / Anthropic 的 `input_tokens`），则直接采用供应商返回值（其中是否包含图片 token 取决于该供应商）；若未返回 `usage`，系统用本地估算：文本部分按规则估算，**每个图片部分固定按 300 tokens 估算**（`_estimate_messages_tokens()`） |
| 本地 OCR 兜底（`rapidocr`） | **免费、不调用 AI、不产生 token 与费用**；仅在无可用的视觉模型或视觉调用失败时作为文字提取兜底 |
| 未实现 | 按图片尺寸/张数/分辨率单独计费；区分「文本 token」与「图片 token」的供应商差异；图片压缩后体积对计费的影响核算 |

---

## 4. 每次调用的实际成本统计方式

### 4.1 流水记录

每次调用尝试（成功、失败、降级尝试）都写入 `ai_usage_logs` 表（`OwnedMixin`，按 `user_id` 隔离），实现位于 `services/ai.py::complete()` 与 `_log_usage()`：

| 字段 | 含义 |
|---|---|
| `purpose` | 用途（`chat` / `solve` / `followup` / `ocr` 等） |
| `provider` / `model_id` / `model` | 供应商 / 模型清单 id / 实际模型名 |
| `status` | `ok` / `error` |
| `tokens_in` / `tokens_out` | 输入 / 输出 token |
| `latency_ms` | 耗时 |
| `cost` | 按第 2 节公式估算的费用（元） |
| `error` | 错误信息（已脱敏，不包含密钥） |
| `created_at` | 时间 |

要点：

- **token 来源**：优先取供应商返回的 `usage`；取不到时用本地估算（`estimate_tokens`：CJK 约 1 字/token，其他字符约 3.5 字符/token；图片部分 300 tokens/张）。估算值仅用于兜底，可能与账单有偏差。
- **失败尝试**：记录 `status=error`、`tokens_in=tokens_out=0`、`cost=0`。**若供应商在失败/超时时已经计费，系统不会计入这笔成本**（当前未实现）。
- **降级尝试**：主模型失败后依次尝试备用模型，每次尝试各写一条流水（失败一条 + 成功一条）。
- 记账失败不会影响正常回答（`_log_usage` 内部吞掉异常）。

### 4.2 用量查询接口

`GET /api/ai/usage?days=7`（`days` 范围 1–90），返回：

- `today`：今日调用次数、总 token、估算费用、错误数；
- `trend`：按天趋势；
- `breakdown`：按 `purpose` 和按 `model_id` 聚合的调用数/token/费用/错误数；
- `limits`：当前每日 token / 费用上限；
- `note`：`"费用按 AI_MODELS 中配置的单价（元/千 tokens）估算，实际以服务商账单为准。"`

统计按**当前账号**隔离：普通账号只看到自己的用量；管理员（`current_uid=None`）看到全部账号汇总（`ai_usage_logs` 是 `OwnedMixin`）。按服务器本地时区切日。

---

## 5. 用户消费与 API 成本的核算方式

### 5.1 已实现

| 能力 | 现状 |
|---|---|
| 按账号隔离的用量统计 | `ai_usage_logs.user_id` + ORM 自动作用域；普通账号只能看到自己的记录，管理员看全部 |
| 每日 token 上限 `daily_token_limit` | `.env` 的 `AI_DAILY_TOKEN_LIMIT`（默认 0=不限），或管理员在网页「设置 → AI」通过 `PUT /api/ai/settings` 覆盖（存 `app_config.ai`）。普通账号无权修改（403） |
| 每日费用上限 `daily_cost_limit` | 同上（元）；当前线上未设置（0） |
| 额度检查 | `complete()` 中 `_check_quota(db, cfg)`：在每次调用前读取当日用量，若 `tokens >= token_limit` 或 `cost >= cost_limit` 则抛 `AIQuotaExceeded`（接口返回 429，提示明天再来或调高额度） |
| 单次输出上限 | `AI_MAX_OUTPUT_TOKENS`（默认 1800）或模型自身的 `max_output_tokens` |
| 思考快慢与推理成本 | `thinking_level`（off/fast/standard/deep）与 `model_thinking_levels`（按模型覆盖），存 `app_config.ai`；模型级覆盖优先，仅对智谱 GLM / DeepSeek 写入 `reasoning_effort` 或 `thinking.type` 参数，快速档可显著降低延迟与思考 token 消耗 |
| 追问上下文预算 | `AI_CONTEXT_CHARS`（默认 12000 字符），防止历史消息无限增长 |
| 多模型与降级 | 主模型失败按 `fallback_models` 顺序重试，可在设置里指定低成本模型为默认 |

**核算口径的注意点（当前真实行为）**：

1. 限额是**全局同一组阈值**，但 `today_usage(db)` 按当前账号隔离——所以每个普通账号各自用自己的当日用量与阈值比较，**不是全站共享一个总预算**；管理员看到的是全部用量。
2. 额度只在调用链开始前检查一次；如果一次请求触发降级、连续调用多个模型，可能小幅超出上限。
3. 费用 `cost` 是**估算值**（依赖手动配置单价 + 供应商返回的 token），不是供应商账单；如果单价为 0（当前线上现状），费用统计恒为 0。
4. 当前**没有**把多个账号的用量汇总为全站预算，也**没有**用户级余额/欠费概念。

### 5.2 规划（未实现，代码中不存在）

以下均为**规划功能**，尚未开发，请在对外说明时明确标注：

- 用户余额账户（`balance`）、充值（在线支付/兑换码/管理员调账）；
- 按调用扣费（预扣 → 结算 → 退还差额）、扣费流水与余额快照；
- 退款（原路退回/人工审核/冲正）；
- 套餐、限额包、并发限制、发票；
- 管理员账单报表、对账系统（与供应商账单核对）、导出；
- 支付渠道接入（微信/支付宝/Stripe 等）。

---

## 6. 未来用户余额、充值、扣费、退款的设计要求（规划）

> 状态：**规划（未实现）**。以下是给后续开发者/Agent 的设计约束，不是现状描述。

1. **价格表版本化**：`ai_price_versions(id, model_key, provider, price_in, price_out, currency=CNY, unit='per_1k_tokens', effective_from, created_at, note)`。调用记账时关联价格版本 id，避免后续调价影响历史对账。
2. **余额与冻结**：`user_wallet(user_id PK, balance, frozen, updated_at)`；调用前按 `max_output_tokens` 预扣（`frozen += 预扣`），结算按实际 `cost` 扣减多退少补。
3. **流水账本（只追加、不可改）**：`wallet_ledger(id, user_id, type=recharge|consume|refund|freeze|unfreeze|adjust, amount, balance_after, ref_type, ref_id, idempotency_key UNIQUE, operator_id, created_at, note)`。任何变动都要能从流水重算出余额。
4. **幂等与并发**：预扣、结算、回调都必须带幂等键；并发扣费用事务 + 行锁/乐观版本号，防止超扣。
5. **扣费依据**：以 `ai_usage_logs` 的 `cost` 为准，但必须与价格版本绑定；失败/超时是否扣费需要明确产品规则（建议：上游返回 token 即成本已发生，需有 "cost_actual" 字段记录真实 provider 用量，估算值仅作预扣）。
6. **退款规则**：支持管理员人工退款、订单撤销退款；退款写 `refund` 流水并记录原因、操作人；不得直接改余额字段而不写流水。
7. **余额与每日限额双闸**：余额 ≤ 0 拒绝调用；每日 token/费用上限继续保留；管理员可对单用户单独设限。
8. **用户可见的消费明细**：个人页可查余额、充值记录、消费明细（按次或按日汇总），并展示「估算费用仅供参考，以实际服务商账单为准」的说明。
9. **对账**：定期把 `ai_usage_logs` 汇总与供应商控制台账单/余额比对；在线支付需有订单表与第三方对账。
10. **合规**：退款/充值留审计日志、操作人可追溯；金额统一用整数分存储或 `Decimal`，禁止 float 直接入账。

---

## 7. 如何更换 AI 模型供应商

### 方式 A：网页导入（推荐，无需重启、即时生效）

1. 登录后进入「设置 → 导入自己的 API」；
2. 新增模型：填写 `label`、`provider`（`openai_compatible` 或 `anthropic`）、`base_url`、`model`、`api_key`、`vision`（是否支持图片）、`price_in` / `price_out`（元/千 tokens）；
3. 保存后点「探活」验证连通性（探活使用已存密钥，页面只显示掩码，不回显明文）；
4. 到「设置 → AI 模型」把新模型设为默认模型 / 视觉模型 / 备用模型；
5. 停用或删除旧模型；
6. 用一两条请求验证 `GET /api/ai/usage` 是否记录了新的 `model_id` 与用量。

说明：

- 管理员导入的模型为全局共享（`owner_id=NULL`），所有账号可用；普通账号导入的模型仅本人可用（`owner_id=uid`），不能改/删管理员的全局模型（403）。
- 自定义模型密钥用 `secret_store`（Fernet）加密存库，主密钥由 `SECRET_KEY` 派生；**更换 `SECRET_KEY` 会导致已存密钥无法解密，需要重新导入**（`.env` 里的密钥不受影响）。
- 自定义模型与 `.env` 模型在调用层平权。

### 方式 B：修改 `.env`（适合多模型集中配置，需重建容器）

1. 备份当前配置：`cp backend/.env backend/.env.bak-$(date +%Y%m%d-%H%M%S)`（生产服务器 `/opt/zb2027/backend/.env`）；
2. 编辑 `.env`：
   - 写法一（多模型）：设置 `AI_MODELS=[{...}, {...}]`，每项包含 `id/label/provider/base_url/model/api_key_env/vision/price_in/price_out`；把真实密钥放在 `.env` 的对应环境变量（如 `DEEPSEEK_API_KEY`），`api_key_env` 引用变量名而不是写密钥；
   - 可选：`AI_DEFAULT_MODEL`、`AI_VISION_MODEL`、`AI_FALLBACK_MODELS`；
   - 若配置了 `AI_MODELS`，旧的单模型字段（`AI_MODEL`/`AI_API_KEY` 等）被忽略；
3. 让新环境变量生效（仅 `restart` 不会重读 `env_file`）：

   ```bash
   cd /opt/zb2027 && docker compose up -d --force-recreate
   ```

4. 验证：`curl -s http://127.0.0.1:8000/api/ai/models`（看模型清单与 `configured` 状态，密钥不会返回）；发起一条测试请求；看 `GET /api/ai/usage`；
5. 回滚：恢复 `.env.bak-*` 后 `docker compose up -d --force-recreate`。

> ⚠️ `.env` 必须 `chmod 600`，禁止提交 Git；`.env.example` 只放占位符。更换供应商前先确认新接口是 `openai_compatible` 还是 `anthropic`，并填对 `base_url` 与模型名。

---

## 8. 如何防止模型价格变化导致系统亏损

### 8.1 现在已有的防线（已实现）

- 记录每次调用的 token 与估算费用（`ai_usage_logs`）；
- 可设置每日 token / 费用上限（`daily_token_limit` / `daily_cost_limit`），超限拒绝调用（429）；
- 可对模型单独配置输入/输出单价，支持多模型与备用降级；
- 限制单次最大输出（`AI_MAX_OUTPUT_TOKENS`）与追问上下文长度（`AI_CONTEXT_CHARS`）；
- 全局 AI 设置仅管理员可改（普通账号 403）；
- 视觉模型不可用时降级本地免费 OCR，避免无谓调用。

### 8.2 当前风险（必须知道的现实）

1. **线上所有模型单价都是 0**（2026-12-16 核对）→ 费用记录恒为 0，无法发现成本上升；
2. **每日限额未启用**（值为 0 = 不限制），且限额是"每个账号各自用量对比同一阈值"，不是全站总预算；
3. 费用是**估算**：取供应商返回的 token（没有时用本地估算），不是供应商账单；
4. 失败的调用不记录 token/费用，若供应商在失败时扣费，系统看不到；
5. 无供应商余额告警、无自动调价、无对账；
6. 目前系统**没有向用户收费**（无余额/充值/扣费/退款功能，均为规划），因此"亏损"仅指运营者自己垫付的 API 成本。

### 8.3 建议措施

**立即可做（配置层面，不涉及代码改动）**：

- 在「设置 → 导入自己的 API」给每个模型填上供应商官网当前单价（元/千 tokens），并定期（建议每月/每次供应商调价公告后）复核；
- 给管理员自己的 `.env` 或设置页启用 `daily_token_limit` 与 `daily_cost_limit`（设置页目前仅管理员可改），留出 20%–30% 安全余量；
- 控制默认模型：日常用低价模型，复杂/视觉任务才用高成本模型；备用模型也填对价格；
- 定期查看 `/api/ai/usage`（及设置页用量区）与供应商后台账单，人工对账。

**商业化前需开发（规划，尚未实现）**：

- 价格版本表 + 用户余额/预扣结算/退款/流水账本（见第 6 节设计）；
- 全站级成本预算与告警（按日/月汇总所有账号，超过阈值暂停非管理员调用或通知管理员）；
- 供应商账单对账任务与异常告警（成本突增、token 异常）；
- 定价留出毛利缓冲（覆盖价格上调、汇率、退款、失败重试成本），并在服务条款中保留调价与限额调整权利；
- 高成本能力（视觉识题、长上下文、编程题）单独限额或分层权限；
- 使用缓存/缩短上下文/限制输出长度进一步降低成本。

---

## 9. 已实现 vs 规划（速查）

| 能力 | 状态 |
|---|---|
| 多供应商模型清单（openai_compatible / anthropic） | ✅ 已实现 |
| 网页导入自定义 API、密钥加密存库、掩码展示、探活 | ✅ 已实现 |
| `.env` 的 `AI_MODELS` 多模型 + 默认/备用/视觉模型 | ✅ 已实现 |
| 每次调用写 `ai_usage_logs`、token/费用/耗时/错误记录 | ✅ 已实现 |
| 按账号用量统计、`GET /api/ai/usage` | ✅ 已实现 |
| 每日 token / 费用上限（管理员设置，超限 429） | ✅ 已实现 |
| 模型单价手工配置（`price_in`/`price_out`，元/千 tokens） | ✅ 已实现 |
| 线上模型的单价是否已填 | ⚠️ 当前全部为 0（需管理员补填） |
| 图片识别按张/按尺寸单独计价 | ❌ 未实现（按 token 公式估算） |
| 本地 OCR 兜底（免费） | ✅ 已实现 |
| 用户余额 / 充值 / 扣费 / 退款 / 支付 | ❌ 规划（未实现） |
| 全站成本预算、供应商账单对账、自动告警 | ❌ 规划（未实现） |
| 自动同步供应商价格 | ❌ 未实现（价格只能手工维护） |
