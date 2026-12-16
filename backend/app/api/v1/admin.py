"""管理员接口：账号登录与设备访问统计。

与访问口令（PIN）完全独立：
- PIN 管的是「能不能用备考系统」；管理员账号管的是「能不能看访问统计/改管理员设置」。
- 管理员票据放在单独的 Cookie（zb_admin）里，不能当 PIN 票用，反之亦然。
- pin_guard 已放行 /api/admin/*，本路由内每个非公开接口都要求管理员票据。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import security
from app.db.session import get_db
from app.services import access_stats

router = APIRouter(prefix="/admin", tags=["admin"])


def _client_ip(request: Request) -> str:
    for header in ("cf-connecting-ip", "x-real-ip"):
        value = request.headers.get(header)
        if value:
            return value.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _scheme(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-proto")
    if forwarded:
        return forwarded.split(",")[0].strip().lower()
    return request.url.scheme


def _set_cookie(response: Response, request: Request, db: Session) -> None:
    response.set_cookie(
        key=security.ADMIN_COOKIE_NAME,
        value=security.issue_admin_token(db),
        max_age=security.ADMIN_SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        path="/",
        secure=_scheme(request) == "https",
    )


def require_admin(request: Request, db: Session = Depends(get_db)) -> str:
    """校验管理员票据，返回管理员账号名；未登录一律 401。"""
    if security.verify_admin_token(db, request.cookies.get(security.ADMIN_COOKIE_NAME)):
        username, _, _ = security.get_admin(db)
        return username
    raise HTTPException(401, "请先登录管理员账号")


class AdminLoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)


class AdminPasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=security.ADMIN_PWD_MIN_LEN, max_length=128)


@router.get("/status")
def status(request: Request, db: Session = Depends(get_db)) -> dict:
    authed = security.verify_admin_token(db, request.cookies.get(security.ADMIN_COOKIE_NAME))
    username, _, _ = security.get_admin(db)
    return {
        "configured": security.admin_configured(db),
        "authed": authed,
        "username": username if authed else None,
    }


@router.post("/login")
def login(payload: AdminLoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    if not security.admin_configured(db):
        raise HTTPException(
            400, "还没有设置管理员账号：请在服务器上运行 python scripts/set_admin.py <账号> 创建"
        )

    key = f"admin:{_client_ip(request)}"
    remaining = security.lock_remaining(key)
    if remaining > 0:
        raise HTTPException(429, f"尝试次数过多，请 {remaining} 秒后再试")

    if not security.verify_admin(db, payload.username, payload.password):
        left = security.record_fail(key)
        if left <= 0:
            raise HTTPException(
                429, f"登录失败次数过多，请 {security.LOCK_SECONDS // 60} 分钟后再试"
            )
        raise HTTPException(401, f"账号或密码不对，还可再试 {left} 次")

    security.clear_fails(key)
    _set_cookie(response, request, db)
    username, _, _ = security.get_admin(db)
    return {"ok": True, "username": username}


@router.post("/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(security.ADMIN_COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/password")
def change_password(
    payload: AdminPasswordIn,
    request: Request,
    response: Response,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if not security.verify_admin(db, admin, payload.current_password):
        raise HTTPException(403, "当前密码不正确")
    try:
        security.set_admin(db, admin, payload.new_password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    # 改密后旧票据全部作废（签名依赖密码哈希），给当前会话换一张新票
    _set_cookie(response, request, db)
    return {"ok": True}


@router.get("/overview")
def overview(
    days: int = Query(7, ge=1, le=31),
    _admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return access_stats.overview(db, days=days)
