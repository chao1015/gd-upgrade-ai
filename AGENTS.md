# AGENTS.md — 接手本项目的 AI Agent 必读

本文件是给所有 AI Coding Agent（Codex / Claude Code / Cursor / WorkBuddy 等）的强制入口。
**开始任何操作前，先读完本文件，再按 `docs/AGENT_GUIDE.md` 的 11 步工作流执行。**

## 项目一句话

2027 广东专升本 AI 智能备考系统：FastAPI + React 18 + TypeScript + SQLite（WAL）单体同源应用，多租户数据隔离，已上线公网（自签 HTTPS + PWA）。当前版本 `v0.3.1`。

## 必读文档（按顺序）

1. `docs/AGENT_GUIDE.md` — 工作流、红线、禁止事项、交付格式（**最高优先级**）
2. `docs/ARCHITECTURE.md` — 架构、目录、请求链路、多租户设计
3. `docs/DEVELOPMENT.md` — 开发命令、功能边界、已知问题
4. 按任务查阅：`docs/API.md` / `docs/DATABASE.md` / `docs/DEPLOYMENT.md` / `docs/TESTING.md` / `docs/SECURITY.md` / `docs/AI_COST_MANAGEMENT.md`

## 三条绝对红线

1. **不暴露密钥**：真实 API Key、密码、私钥、会话票据、`.env` 内容一律不得写入代码/文档/提交/日志/回复。仓库是公开的。
2. **不擅自改生产环境**：仓库内**不含**服务器地址与登录凭据。任何部署、迁移、改线上配置都需用户明确提供授权与方式后才做。
3. **不擅自删除用户数据**：涉及删除先列清单、先备份、先确认。SQLite 备份必须用 `sqlite3 .backup`/`Connection.backup()`，禁止 `cp`。

## 快速基线（每次改动前先确认是绿的）

```bash
cd backend && python -m pytest -q        # 预期：89 passed
cd frontend && npm run typecheck && npm run build
```

- 本地运行：`bash start.sh`（Windows `start.bat`）；开发模式见 `docs/DEVELOPMENT.md`。
- `backend/.env` 需自行从 `.env.example` 创建（不入库）。AI 密钥可在网页「设置 → 导入自己的 API」配置。

## 改动规则（摘要）

- 最小改动，不重构、不升级主依赖、不改接口契约（除非任务要求）。
- 改数据层必须：模型 + `app/db/migrate.py` 登记 + `test_migration.py` + `DATABASE.md` 同步；涉及线上先备份。
- 多租户：新表必须归属（`OwnedMixin`/`SharedMixin`）；写入加守卫（`require_admin`/`require_shared_owner`/`require_owner`）；新增跨用户场景补越权测试（`backend/tests/test_tenancy.py`）。
- 每次提交同一批完成：代码 + 测试 + 对应文档 + `docs/CHANGELOG.md`。
- 提交信息用 `feat:/fix:/docs:/test:/chore:` 前缀；不要 `push --force` 到 `main`。
- 测试未实际执行不得写「已通过」；未实现/未验证的功能必须标注。

## 交付给用户时必须包含

修改文件清单 · 实际测试命令与结果 · 影响范围（迁移/接口/权限）· 回滚方案 · 遗留风险或待确认项。

> 完整规则与模板见 `docs/AGENT_GUIDE.md`。若本文与 AGENT_GUIDE 冲突，以 AGENT_GUIDE 为准。
