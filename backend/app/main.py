from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1 import api_router
from app.core import security, tenancy
from app.core.config import FRONTEND_DIST, settings
from app.db.session import SessionLocal
from app.seed import init_db
from app.services import access_stats, accounts, backup

# 口令启用后仍然公开的路径：前端要靠 status 判断显不显示门禁页，
# login 是唯一入口，health 给部署探活用，都不含学习数据。
# /api/admin/* 单独由 admin 路由校验管理员票据（与 PIN 相互独立）。
PUBLIC_PATHS = {
    "/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/register",
    "/api/auth/switch", "/api/auth/forget",
}
ADMIN_PREFIX = "/api/admin/"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    tenancy.install()  # 安装多租户自动作用域（幂等）
    with SessionLocal() as db:
        security.load_state(db)
    # 访问流水只留 180 天，启动时清一次过期数据
    try:
        access_stats.purge_old()
    except Exception as exc:  # noqa: BLE001
        print(f"[access] 清理过期访问记录失败：{exc}")
    # 每天一份快照。失败只打日志，绝不能让服务起不来
    snapshot = backup.maybe_auto()
    if snapshot:
        print(f"[backup] 已生成快照 {snapshot['name']}（{snapshot['size'] // 1024} KB）")
    yield


app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def account_guard(request: Request, call_next):
    """账号门禁 + 多租户上下文注入。

    - 静态资源放行：前端要先加载出来才能渲染登录页，里面没有学习数据。
    - /api/admin/* 由 admin 路由自己校验 zb_admin，这里放行（管理员上下文=看全部）。
    - 账号票据 zb_session 决定当前 user_id；旧 PIN 票据视为管理员（看全部），兼容升级期。
    - 系统还没建任何账号、也没设 PIN 时放行（首次部署去注册管理员）。
    """
    path = request.url.path
    token_uid: int | None = None
    role = "admin"

    if (
        not settings.auth_disabled
        and path.startswith("/api")
        and path not in PUBLIC_PATHS
        and not path.startswith(ADMIN_PREFIX)
    ):
        with SessionLocal() as db:
            user = accounts.verify_token(db, request.cookies.get(accounts.COOKIE_NAME))
            has_users = accounts.users_count(db) > 0
        if user:
            token_uid, role = user.id, user.role
        elif security.enabled() and security.verify_token(request.cookies.get(security.COOKIE_NAME)):
            # 旧 PIN 票：等同管理员，看见全部
            role = "admin"
        elif has_users or security.enabled():
            return JSONResponse({"detail": "请先登录"}, status_code=401)
        # 既没账号也没 PIN：放行，等首个用户注册（管理员上下文）

    # 普通账号 -> 自己的 uid；管理员 -> None（不加过滤，看全部）
    current_uid = token_uid if role != "admin" else None

    t1 = tenancy.current_uid.set(current_uid)
    t2 = tenancy.current_role.set(role)
    try:
        return await call_next(request)
    finally:
        tenancy.current_uid.reset(t1)
        tenancy.current_role.reset(t2)


@app.middleware("http")
async def access_logger(request: Request, call_next):
    """记录 /api 访问流水，供管理员端统计设备数。写库失败绝不影响正常请求。"""
    response = await call_next(request)
    try:
        path = request.url.path
        if path.startswith("/api") and path != "/api/health":
            access_stats.record(
                path=path,
                status=response.status_code,
                ip=access_stats.ip_of(request),
                ua=request.headers.get("user-agent", ""),
            )
    except Exception:  # noqa: BLE001
        pass
    return response


app.include_router(api_router, prefix="/api")


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(404)
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
