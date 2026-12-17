from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security, tenancy
from app.db.session import get_db
from app.models import User
from app.services import accounts

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    """隧道场景下真实来源在这些头里；取不到就退回 socket 地址。"""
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


def _set_account_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=accounts.COOKIE_NAME,
        value=token,
        max_age=accounts.SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        path="/",
        secure=_scheme(request) == "https",
    )


def _set_pin_cookie(response: Response, request: Request) -> None:
    response.set_cookie(
        key=security.COOKIE_NAME,
        value=security.issue_token(),
        max_age=security.SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        path="/",
        secure=_scheme(request) == "https",
    )


def _user_out(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "nickname": user.nickname or user.username,
        "role": user.role,
    }


class RegisterIn(BaseModel):
    username: str = Field(min_length=2, max_length=32)
    password: str = Field(min_length=accounts.PWD_MIN_LEN, max_length=128)
    nickname: str | None = Field(default=None, max_length=64)


class LoginIn(BaseModel):
    username: str = Field(default="", max_length=64)
    password: str = Field(default="", max_length=128)
    # 兼容旧 PIN 客户端：只传 pin 时走旧路径
    pin: str | None = Field(default=None, max_length=64)


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=accounts.PWD_MIN_LEN, max_length=128)


class PinIn(BaseModel):
    new_pin: str = Field(min_length=security.PIN_MIN_LEN, max_length=64)
    current_pin: str | None = None


class ResetPasswordIn(BaseModel):
    new_password: str = Field(min_length=accounts.PWD_MIN_LEN, max_length=128)


def _admin_user_out(user: User) -> dict:
    """给管理员看的账号列表项：只含基本资料与时间，绝不含密码哈希 / 盐。"""
    return {
        "id": user.id,
        "username": user.username,
        "nickname": user.nickname or user.username,
        "role": user.role,
        "is_active": bool(user.is_active),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


@router.get("/status")
def status(request: Request, db: Session = Depends(get_db)) -> dict:
    user = accounts.verify_token(db, request.cookies.get(accounts.COOKIE_NAME))
    pin_ok = security.enabled() and security.verify_token(request.cookies.get(security.COOKIE_NAME))
    has_users = accounts.users_count(db) > 0
    authed = bool(user) or pin_ok or (not has_users and not security.enabled())
    return {
        "mode": "account",
        "enabled": security.enabled() or has_users,
        "authed": authed,
        "user": _user_out(user) if user else None,
        "has_users": has_users,
        "pin_min_len": security.PIN_MIN_LEN,
    }


@router.post("/register", status_code=201)
def register(payload: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    # 第一个注册的人自动成为超级管理员：系统装好后总得有人管全局内容
    role = "admin" if accounts.users_count(db) == 0 else "user"
    try:
        user = accounts.create_user(
            db, payload.username, payload.password, role=role, nickname=payload.nickname or ""
        )
    except accounts.AccountError as exc:
        raise HTTPException(400, str(exc)) from exc
    _set_account_cookie(response, request, accounts.issue_token(user))
    return {"ok": True, "user": _user_out(user)}


@router.post("/login")
def login(payload: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    # 旧客户端只发 pin 字段：继续走 PIN 路径
    if payload.pin and not (payload.username or payload.password):
        if not security.enabled():
            _set_pin_cookie(response, request)
            return {"ok": True, "mode": "pin"}
        key = security.client_key(_client_ip(request))
        if security.lock_remaining(key) > 0:
            raise HTTPException(429, "尝试次数过多，请稍后再试")
        if not security.verify_pin(payload.pin):
            left = security.record_fail(key)
            raise HTTPException(401, f"口令不对，还可再试 {left} 次")
        security.clear_fails(key)
        _set_pin_cookie(response, request)
        return {"ok": True, "mode": "pin"}

    key = accounts.client_key(_client_ip(request))
    remaining = accounts.lock_remaining(key)
    if remaining > 0:
        raise HTTPException(429, f"尝试次数过多，请 {remaining} 秒后再试")

    user = accounts.verify(db, payload.username, payload.password)
    if not user:
        left = accounts.record_fail(key)
        if left <= 0:
            raise HTTPException(429, f"登录失败次数过多，请 {accounts.LOCK_SECONDS // 60} 分钟后再试")
        raise HTTPException(401, f"账号或密码不对，还可再试 {left} 次")
    accounts.clear_fails(key)
    accounts.touch_login(db, user)
    _set_account_cookie(response, request, accounts.issue_token(user))
    return {"ok": True, "mode": "account", "user": _user_out(user)}


@router.post("/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(accounts.COOKIE_NAME, path="/")
    response.delete_cookie(security.COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def me(request: Request, db: Session = Depends(get_db)) -> dict:
    user = accounts.verify_token(db, request.cookies.get(accounts.COOKIE_NAME))
    if not user:
        raise HTTPException(401, "请先登录")
    return _user_out(user)


@router.get("/users")
def list_users(db: Session = Depends(get_db)) -> dict:
    """管理员查看注册账号列表；密码只存加盐哈希，这里不提供也不可能有明文。"""
    tenancy.require_admin()
    users = db.scalars(select(User).order_by(User.id)).all()
    return {"users": [_admin_user_out(u) for u in users], "total": len(users)}


@router.post("/users/{user_id}/reset-password")
def admin_reset_password(
    user_id: int,
    payload: ResetPasswordIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    """管理员重置指定账号的密码（不校验旧密码）；对方旧会话会随改密立即失效。"""
    tenancy.require_admin()
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "账号不存在")
    me = accounts.verify_token(db, request.cookies.get(accounts.COOKIE_NAME))
    if me and me.id == target.id:
        raise HTTPException(400, "修改自己的密码请使用「修改密码」")
    try:
        accounts.set_password(db, target, payload.new_password)
    except accounts.AccountError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@router.post("/password")
def change_password(
    payload: PasswordIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict:
    user = accounts.verify_token(db, request.cookies.get(accounts.COOKIE_NAME))
    if not user:
        raise HTTPException(401, "请先登录")
    try:
        accounts.change_password(db, user, payload.current_password, payload.new_password)
    except accounts.AccountError as exc:
        raise HTTPException(400, str(exc)) from exc
    # 票据混入密码哈希：改完换票，旧票全部作废
    _set_account_cookie(response, request, accounts.issue_token(user))
    return {"ok": True}


# ---------------- 兼容旧 PIN 接口（前端已不再使用，仅保留给历史脚本） ----------------

@router.post("/pin")
def change_pin(payload: PinIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    if security.enabled() and not security.verify_pin(payload.current_pin or ""):
        raise HTTPException(403, "当前口令不正确")
    try:
        security.set_pin(db, payload.new_pin)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _set_pin_cookie(response, request)
    return {"ok": True, "enabled": True}


@router.delete("/pin")
def remove_pin(current_pin: str | None = None, db: Session = Depends(get_db)) -> dict:
    if security.enabled() and not security.verify_pin(current_pin or ""):
        raise HTTPException(403, "当前口令不正确")
    security.clear_pin(db)
    return {"ok": True, "enabled": False}
