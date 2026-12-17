# 变更历史

> 记录项目从零到当前的主要演进节点，帮助接手者理解"为什么是这样"。
> 时间基于项目文档与交付记录整理；版本号为内部标识（曾多次以源码 zip 交付）。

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
