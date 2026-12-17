# 2027 广东专升本 AI 智能备考系统

个人向备考工作台：科目 → 知识点 → 题库 → 刷题判分 → 错题本 → 复习队列 → 学习计划 → 模拟考试 → 数据看板，外加 **AI 智能解题 / 连续追问 / 错题分析 / 图片识题 / 多模型** 与 **英语单词学习**。

支持**多账号数据隔离**（每人独立设置日期/任务、独立导入题目与词汇，互不影响），管理员统一维护的内容所有账号共享。已上线公网，支持 PWA 安装到手机。

---

## 📚 文档导航（AI Agent 接手请从这里开始）

| 文档 | 内容 | 适合谁 |
|---|---|---|
| **[docs/AGENT_GUIDE.md](docs/AGENT_GUIDE.md)** | **AI Agent 接手工作流（11 步）、红线、禁止事项、交付清单** | 所有接手者先读 |
| **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** | 架构、技术栈、目录结构、前后端与数据库关系、请求链路、多租户设计 | 所有接手者必读 |
| **[docs/DATABASE.md](docs/DATABASE.md)** | 33 张表结构、数据关系、归属模型、迁移机制、备份恢复 | 改数据层前必读 |
| **[docs/API.md](docs/API.md)** | 139 个接口的路径、方法、用途、鉴权约定 | 改前后端接口时查阅 |
| **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)** | Docker 配置、服务器部署/更新/回滚、环境变量、自动备份与恢复演练、证书 | 运维与上线 |
| **[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)** | 本地开发、测试、编码约定、已实现/未实现功能、已知问题 | 日常开发 |
| **[docs/TESTING.md](docs/TESTING.md)** | 测试框架、命令、覆盖范围、未覆盖清单、提交前检查清单 | 改代码前后 |
| **[docs/SECURITY.md](docs/SECURITY.md)** | 权限边界、多租户隔离、密钥保护、越权检查、生产加固、审计结论 | 涉及权限/安全必读 |
| **[docs/AI_COST_MANAGEMENT.md](docs/AI_COST_MANAGEMENT.md)** | 模型与单价、token 成本核算、用户消费口径、计费规划（未实现）、换供应商 | 改 AI / 计费 |
| **[docs/CHANGELOG.md](docs/CHANGELOG.md)** | 版本演进历史 | 了解来龙去脉 |

> **版本管理现状**：项目已使用 Git（`main` 分支，`core.autocrlf=false`），`v0.3.0` 为业务基线 tag，最新维护版本 `v0.3.1`。`.env`、`data/`、`logs/`、`backups/`、`certs/`、`dist/` 等已由 `.gitignore` 排除。远程 `origin` 已配置为 GitHub 私有仓库地址，需仓库创建后执行 `git push -u origin main --tags`。提交前请阅读 [AGENT_GUIDE.md](docs/AGENT_GUIDE.md)。

历史专题文档在 `docs/` 下（`00`~`12`，如 `07-AI智能解题模块.md`、`11-阿里云ECS部署完成报告.md`、`12-多租户账号体系上线报告.md`），可作补充参考。

---

## ⚙️ 一、环境要求

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | 3.11+ | 已在 3.13（本地）/ 3.12（Docker）验证 |
| Node.js | 18+ | 仅构建前端时需要 |
| gcc | 任意 | 编程题判分需要；无 gcc 时其它功能不受影响 |
| SQLite | 3 | Python 自带 |

## 🚀 二、快速启动（本地）

**Windows**：双击 `start.bat`　　**macOS / Linux**：`bash start.sh`

首次启动自动装依赖 + 构建前端（约 2 分钟），之后约 2 秒。

- 本机：<http://127.0.0.1:8000>　·　接口文档：<http://127.0.0.1:8000/docs>
- 手机（同一 WiFi）：`http://<电脑局域网IP>:8000`，启动脚本会打印 IP
- 外网：`share.bat` 开临时隧道，详见 [docs/03-外网访问与安全.md](docs/03-外网访问与安全.md)

**开发模式**（前端热更新，两个终端）：

```bash
cd backend  && python -m uvicorn app.main:app --reload --port 8000   # 终端 1
cd frontend && npm run dev                                            # 终端 2 → localhost:5173
```

首次打开显示「创建管理员账号」——**第一个注册的账号是管理员**。

## 🤖 三、AI 配置

- **网页导入（推荐）**：设置 → 导入自己的 API，填「接口地址 + 模型名 + API Key」。密钥由后端加密落库，前端只显示掩码，与 `.env` 里的模型平权。内置 DeepSeek / 通义 / Kimi / 智谱 / 硅基流动 / OpenAI / Claude / Ollama 预设。
- **环境变量**：复制 `backend/.env.example` 为 `backend/.env`，填 `AI_API_KEY` 或用 `AI_MODELS` JSON 配多模型。改完重启。

> **安全**：密钥只存在后端，任何接口不返回明文，日志自动脱敏。真实 `.env` 不入库、不入源码包。**严禁**在文档/提交中写入真实密钥或密码。

## 💾 四、数据与备份

- 数据库：`backend/data/app.db`（SQLite，WAL 模式）；应用每次启动自动拍照（一天一份），设置页可手动备份/下载。
- 生产服务器另有 cron 每日 `deploy/backup.sh` 快照（保留 30 天）+ 周日打包上传资料。
- 导出：`GET /api/questions/export/all?subject_id=1`；导入模板：`GET /api/questions/template.csv`。
- 恢复与部署细节见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

## 🌐 五、线上环境（当前）

- 访问：**https://<服务器公网IP>:8443**（自签证书，设备需先装根证书）
- 部署：阿里云 ECS（Ubuntu 24.04，2 核 2GB），宿主 Nginx + app 容器。详见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

## ❓ 六、常见问题

- **手机打不开**：外网必须用 `https://` 完整地址并安装根证书；同一 WiFi 用局域网 IP；Windows 首次运行放行防火墙"专用网络"。
- **编程题报"未找到 gcc"**：把 gcc 目录加进 PATH 后重启；设置页可查看检测状态。
- **端口被占用**：`python -m uvicorn app.main:app --port 8001`。
- **想重置数据**：删除 `backend/data/app.db*` 后重启（科目会自动重建）。⚠️ 生产环境勿用。

## 📷 七、界面截图

`docs/screenshots/` 下 `01`~`28`，覆盖仪表盘、知识树、刷题、错题、复习、计划、模拟考试、备份、手机/平板适配。自拍：`python tools/shot.py <url> <out.png> <宽度px> 2 mobile 3`。

---

> 本 README 是文档入口。接手开发请先读 `docs/AGENT_GUIDE.md` 的工作流与红线，再从 `docs/ARCHITECTURE.md` 起手，配合 `docs/DEVELOPMENT.md` 了解功能边界与已知问题。
