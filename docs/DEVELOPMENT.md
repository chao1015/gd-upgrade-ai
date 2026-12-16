# 开发指南与功能状态

> 面向接手者。涵盖本地开发、测试、编码约定、**已实现 / 未实现 / 已知问题**。
> 配套：[ARCHITECTURE.md](ARCHITECTURE.md)、[API.md](API.md)、[CHANGELOG.md](CHANGELOG.md)。

---

## 1. 本地开发

### 1.1 环境准备

```bash
# 后端（建议在虚拟环境）
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # 填入自己的 AI 密钥（可选，不配也能跑非 AI 功能）

# 前端
cd frontend && npm install
```

### 1.2 启动

```bash
# 方式 A：一键脚本（装依赖 + 构建 + 起服务）
bash start.sh               # Windows: start.bat

# 方式 B：开发模式（前端热更新，两个终端）
cd backend && python -m uvicorn app.main:app --reload --port 8000
cd frontend && npm run dev  # http://localhost:5173，Vite 反代 /api 到 8000
```

### 1.3 常用命令

```bash
# 后端测试
cd backend && python -m pytest -q           # 89 个用例
python -m pytest tests/test_tenancy.py -q   # 只跑多租户隔离

# 前端
cd frontend
npm run dev          # 开发
npm run build        # 构建（含 sw.js 生成）
npm run typecheck    # TypeScript 类型检查
```

---

## 2. 测试体系

| 文件 | 覆盖 |
|---|---|
| `test_auth.py` | 注册/登录/改密/登出 |
| `test_admin.py` | 管理后台登录与统计 |
| `test_tenancy.py` | **多租户端到端**：账号隔离、全局共享、掌握度隔离、AI 模型隔离、配置权限 |
| `test_flow.py` | 科目→知识点→题库→刷题→错题→复习主流程 |
| `test_import.py` | CSV/XLSX 导入、引号转义列对齐回归 |
| `test_plans.py` | 计划生成、任务计时 |
| `test_exam.py` | 模拟考试组卷/作答/交卷 |
| `test_vocab.py` | 词书/背词/SM-2/错词 |
| `test_z_ai.py` / `test_zz_ai_import.py` | AI 模块与自定义模型导入 |
| `test_migration.py` | 旧库升级：补列、复合唯一约束无损重建、幂等、新约束生效 |

- 测试用独立临时库（`tests/conftest.py`），不污染生产数据。
- 测试用 `TestClient` 走真实 HTTP，验证中间件 ContextVar 是否传到 ORM（多租户的关键风险点）。
- 当前基线：**89 passed**（2026-12-16，v0.3.1 安全修复后）。更详细的框架、覆盖范围与未覆盖项见 [TESTING.md](TESTING.md)。

---

## 3. 编码约定与关键陷阱

### 3.1 后端

- **新表**：在 `models/` 定义 `Mapped` 字段，并在 `models/__init__.py` 导入（否则 `create_all` 看不到）。
- **新列/索引**：旧库不会自动补，必须在 `db/migrate.py` 的 `ADDED_COLUMNS` / `ADDED_INDEXES` 登记（见 DATABASE.md §5）。新列须可空或有默认值。
- **归属**：个人数据继承 `OwnedMixin`，可共享内容继承 `SharedMixin`。新增归属表时同步更新 `core/tenancy.py` 的 `_owned_models()` / `_shared_models()`。
- **多租户 lambda 陷阱（务必牢记）**：`with_loader_criteria` 的 lambda 必须闭包捕获 uid，**不能**用默认参数 `lambda cls, uid=uid`——SQLAlchemy 会把它当常量缓存，导致串号。见 DATABASE.md §2.2。
- **全局写操作**：改全局内容（科目/知识点结构/判分策略/AI 设置）时调用 `tenancy.require_admin()` 等守卫。
- **AI 缓存**：自定义模型缓存按 uid 分桶（`services/ai.py`），写入后 `invalidate_custom_cache()`；db 传入时跳过缓存直接查库。
- **密钥**：只经 `secret_store` 加密落库；接口返回 `key_masked`；日志用 `_scrub` 脱敏。

### 3.2 前端

- API 统一走 `api/client.ts`（自动加 `/api`、解析错误、401 派发 `zb:unauthorized`）。
- 账号状态变更调用 `notifyAuthChanged()`（Gate.tsx 导出）触发全局刷新。
- 路由：`/admin` 独立于 Gate；其余页面包在 `Gate` + `Layout` 内。
- 构建会自动生成 `sw.js`（`scripts/build-sw.mjs`），新增静态资源会被纳入预缓存。

### 3.3 通用

- 所有反馈与注释用**中文**（用户明确要求）。
- 不改现有业务功能、不删数据、不擅自重构——这是贯穿全项目的约束。

---

## 4. 功能状态

### 4.1 已实现 ✅

**基础学习闭环**
- 仪表盘：倒计时、今日/本周时长、正确率、各科掌握率、待复习、最近错题、连续天数
- 知识点：三级树（模块→章节→知识点）、重要度、掌握度、五状态、Markdown 笔记
- 题库：六种题型（单选/多选/判断/填空/编程/主观）、批量导入、CSV/XLSX 上传、导出、知识点关联导入去重
- 刷题：按科目/知识点/题型/难度组卷、限时、只刷错题、即时判分、解析、中断恢复
- 编程题：调用本机 gcc 真编译真跑，按测试用例比对 stdout（超时 2s）
- 错题本：自动收录、错因标注、按知识点聚合、批量重做、标记解决
- 间隔重复：SM-2 变体，答错当天重排、答对拉长间隔，临考压缩间隔
- 学习计划：按「掌握度缺口 × 考试权重」排任务、临考转向复习、任务计时、顺延与逾期放弃、月度里程碑
- 数据看板：时长趋势、题量/正确率、科目占比、掌握分布、薄弱知识点、反复出错排行

**模拟考试**
- 按题库实际存量推荐卷面结构（明写"非官方结构"）、考试中不判分（作答只存）、交卷一次性判分、报告（得分率/题型得分/薄弱点/错题清单/对比上次）、主观题自评

**英语单词**
- 词书/单词管理、四种格式导入导出、SM-2 背词、错词本、AI 单词助手、背词统计

**AI 智能学习与解题**
- AI 帮我分析（带题干/选项/答案/作答/科目/知识点上下文）、八项结构化输出、分科解析（数学/英语/政治/C 语言）、连续追问、错题智能分析、图片识题（可人工校正）、多模型与备用降级、视觉模型、每日 token/费用额度与统计、网页导入自有 API（加密落库）
- 不编造：条件不足/图片模糊/答案争议会点名说明；不谎称"属于 2027 考纲"

**多账号与运维**
- 注册/登录/改密/账号菜单、首个账号自动管理员、个人数据全隔离、全局内容共享、管理员看全部
- 管理后台 `/admin`：在线设备/今日请求/按天柱状图/设备列表/改密
- PWA：manifest、图标、Service Worker、安装引导（安卓弹按钮、iOS 引导、微信提示换浏览器）
- 自动/手动备份、深色模式、手机/平板适配、公网 HTTPS 部署

### 4.2 尚未实现 / 明确边界 ⛔

- **AI 效果评测**：S3 链路用本地假模型跑通（10/10），真实模型分析质量**未系统评测**（生产已配 DeepSeek 并真实调用过一次，但未做质量基准）。
- **主观题 AI 批改**：目前只能自评。
- **组卷去重**：不排除"上次考过的题"，连考可能大量重复。
- **题库导入格式**：仅 CSV/XLSX，不支持 Word/PDF（PDF 表格版面差异大，准确率差）。
- **AI 出题 / 自动生成知识点**：未实现。
- **社交 / 排行榜 / 云同步账号体系**：无（数据隔离在本地/单机库，多设备通过公网访问同一服务器实现"同步"，非账号云同步）。

### 4.3 已知问题 / 注意事项 ⚠️

| 项 | 说明 |
|---|---|
| 用 Git | 已初始化 `main` 分支并打 `v0.3.0` 基线 tag，远程仓库待创建 |
| 前端单包 1.8MB | 未做路由级 code-split；gzip 后约 600KB，可用但偏大 |
| 备份无一键回滚 | WAL 下直接替换正在使用的文件不稳；需按 DEPLOYMENT.md §7.1 手动停服恢复 |
| `frontend_built:false` | `/api/health` 显示此项为 false 是**预期**（容器内无 dist，静态由宿主 Nginx 提供），不影响使用 |
| 内置口令接口 | `/api/auth/pin*` 为历史兼容保留，前端已改用账号体系；新代码不要依赖它做主登录 |
| 两套管理员 | `/admin` 后台账号（zb_admin）与用户系统管理员（users.role=admin）**互不相通**，别混淆 |
| 自签证书 | 手机必须装根证书且用 `https://` 完整地址；用 `http://` 会被 Nginx 400 拒绝 |
| `.env.example` 陈旧 | 模板里"访问口令"注释是旧 PIN 时代的，实际登录已改为账号密码；以本交接文档为准 |

---

## 5. 版本管理（Git）

项目已使用 Git 管理（`main` 分支，`core.autocrlf=false`）：

```bash
git status --short          # 当前改动
git log --oneline -10       # 最近提交
git tag --list              # v0.3.0（业务基线）、v0.3.1（维护加固）
git push -u origin main --tags   # 需先在 GitHub 创建私有仓库（origin 已配置地址）
```

- `.gitignore` 已排除 `.env`、`backend/data`、`backend/logs`、`backups`、`certs`、`node_modules`、`frontend/dist`、`*.pem`、`*.key`、`*.sqlite*`、`*.zip` 等；**不要用 `git add -f` 绕过**。
- 后续每次改动先提交再部署，配合 `docs/CHANGELOG.md` 记录版本；接手流程与红线见 [AGENT_GUIDE.md](AGENT_GUIDE.md)。
- 远程 `origin` 指向私有仓库，**严禁**把仓库改为公开或推送任何密钥 / 用户数据。

---

## 6. 接手速查：我该改哪里？

| 需求 | 去哪里 |
|---|---|
| 加一个 API | `backend/app/api/v1/` 对应模块 + `schemas/` + 必要时 `services/` |
| 改数据库字段 | `models/` + `db/migrate.py` 登记（DATABASE.md §5） |
| 改 AI Prompt | `services/ai_prompts.py` |
| 改判分逻辑 | `services/grading.py`（刷题）/ `services/exam_service.py`（考试）/ `utils/code_runner.py`（编程题） |
| 改复习算法 | `services/vocab_srs.py`（单词）/ `services/review.py`（知识点） |
| 改计划算法 | `services/planner.py` |
| 改多租户隔离 | `core/tenancy.py`（⚠️ 高风险，见 §3.1 陷阱） |
| 加页面 | `frontend/src/pages/` + `App.tsx` 路由 + `components/Layout.tsx` 导航 |
| 改部署/证书/备份 | `deploy/` + `docker-compose.yml` + DEPLOYMENT.md |
