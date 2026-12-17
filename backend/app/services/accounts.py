"""账号注册 / 登录 / 会话。

- 密码只存 PBKDF2(salt) 哈希，绝不存明文；
- 会话票据 HMAC 签名，混入 uid + role + 密码哈希，改密后旧票自动失效；
- 管理员（role=admin）只是 users 表里的一条记录，权限在 tenancy 层体现（看见全部）。

与旧的 PIN / admin 独立体系并存：旧的 /api/admin/* 仍用 zb_admin，
普通业务接口改用账号票据 zb_session。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import now_utc
from app.models import User

COOKIE_NAME = "zb_session"
RING_COOKIE_NAME = "zb_accounts"
RING_MAX = 5
SESSION_DAYS = 30
PBKDF2_ROUNDS = 120_000
PWD_MIN_LEN = 8
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,32}$")

MAX_FAILS = 8
LOCK_SECONDS = 300
_fails: dict[str, list[float]] = {}


class AccountError(ValueError):
    """可显示给用户的注册/改密错误。"""


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ROUNDS
    ).hex()


def validate_username(username: str) -> str:
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise AccountError("账号只能包含字母、数字、_ . -，长度 2～32 位")
    return username


def validate_password(password: str) -> str:
    if len(password or "") < PWD_MIN_LEN:
        raise AccountError(f"密码至少 {PWD_MIN_LEN} 位")
    return password


def get_by_username(db: Session, username: str) -> User | None:
    return db.scalar(select(User).where(User.username == username.strip()))


def get_by_id(db: Session, uid: int) -> User | None:
    return db.get(User, uid)


def create_user(
    db: Session, username: str, password: str, *, role: str = "user", nickname: str = ""
) -> User:
    username = validate_username(username)
    validate_password(password)
    if role not in ("user", "admin"):
        raise AccountError("角色非法")
    if get_by_username(db, username):
        raise AccountError("该账号已被注册")
    salt = secrets.token_hex(16)
    user = User(
        username=username,
        salt=salt,
        pwd_hash=_hash(password, salt),
        role=role,
        nickname=(nickname or username).strip()[:64],
        is_active=True,
        created_at=now_utc(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def verify(db: Session, username: str, password: str) -> User | None:
    user = get_by_username(db, username)
    # 账号不存在时也走一次等成本哈希，避免通过响应耗时枚举用户名
    salt = user.salt if user and user.salt else "0" * 32
    got = _hash(password or "", salt)
    if not user or not user.is_active or not user.pwd_hash:
        return None
    return user if hmac.compare_digest(got, user.pwd_hash) else None


def change_password(db: Session, user: User, current: str, new: str) -> None:
    if not hmac.compare_digest(_hash(current or "", user.salt), user.pwd_hash):
        raise AccountError("当前密码不正确")
    validate_password(new)
    salt = secrets.token_hex(16)
    user.salt = salt
    user.pwd_hash = _hash(new, salt)
    db.commit()


def set_password(db: Session, user: User, new: str) -> None:
    """管理员/脚本直接重置，不校验旧密码。"""
    validate_password(new)
    salt = secrets.token_hex(16)
    user.salt = salt
    user.pwd_hash = _hash(new, salt)
    db.commit()


def touch_login(db: Session, user: User) -> None:
    user.last_login_at = now_utc()
    db.commit()


def _sign(payload: str, pwd_hash: str) -> str:
    key = f"{settings.secret_key}:{pwd_hash}".encode("utf-8")
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_token(user: User, days: int = SESSION_DAYS) -> str:
    expires = str(int(time.time()) + days * 86400)
    payload = f"{user.id}.{expires}"
    return f"{payload}.{_sign(payload, user.pwd_hash)}"


def verify_token(db: Session, token: str | None) -> User | None:
    if not token or token.count(".") != 2:
        return None
    uid, expires, sig = token.split(".")
    if not hmac.compare_digest(sig, _sign(f"{uid}.{expires}", _token_pwd_hash(db, uid))):
        return None
    try:
        if int(expires) <= time.time():
            return None
        uid_int = int(uid)
    except ValueError:
        return None
    user = get_by_id(db, uid_int)
    if not user or not user.is_active:
        return None
    return user


def _token_pwd_hash(db: Session, uid: str) -> str:
    """票据签名混入密码哈希：改密后旧票立刻失效。"""
    try:
        user = get_by_id(db, int(uid))
    except ValueError:
        return ""
    return user.pwd_hash if user else ""


# ---------- 本机账号切换列表（zb_accounts Cookie） ----------
# 把本机登录过的账号票据放进一个 HttpOnly + HMAC 签名的 Cookie 列表里：
# 前端 JS 拿不到票据，只能由服务端校验后换票，切换账号无需重新输入密码。
# 列表里只存票据本身，不存密码；票据签名混入密码哈希，改密 / 被重置 / 停用后
# 旧票自动失效，切换时会被剔除并要求重新登录。

def token_uid(token: str | None) -> int | None:
    """从账号票据里取出 uid（不验签，仅用于去重/匹配）。"""
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        return int(parts[0])
    except ValueError:
        return None


def _sign_ring(payload: str) -> str:
    key = f"{settings.secret_key}:accounts".encode("utf-8")
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def encode_ring(tokens: list[str]) -> str:
    tokens = [t for t in tokens if token_uid(t) is not None][:RING_MAX]
    if not tokens:
        return ""
    raw = json.dumps(tokens, separators=(",", ":")).encode("utf-8")
    payload = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"v1.{payload}.{_sign_ring(payload)}"


def decode_ring(raw: str | None) -> list[str]:
    if not raw or not raw.startswith("v1."):
        return []
    parts = raw.split(".")
    if len(parts) != 3:
        return []
    _, payload, sig = parts
    if not hmac.compare_digest(sig, _sign_ring(payload)):
        return []
    try:
        padded = payload + "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:  # noqa: BLE001 - 坏 Cookie 直接当空列表
        return []
    if not isinstance(data, list):
        return []
    return [t for t in data if isinstance(t, str) and token_uid(t) is not None][:RING_MAX]


def ring_add(tokens: list[str], token: str) -> list[str]:
    """新票据放最前，同一账号的旧票据顶掉，最多保留 RING_MAX 个。"""
    uid = token_uid(token)
    rest = [t for t in tokens if token_uid(t) != uid]
    return [token] + rest


def ring_remove(tokens: list[str], uid: int | None) -> list[str]:
    if uid is None:
        return tokens
    return [t for t in tokens if token_uid(t) != uid]


# ---------- 登录限流 ----------

def client_key(ip: str | None) -> str:
    return f"account:{ip or 'unknown'}"


def lock_remaining(key: str) -> int:
    now = time.time()
    hits = [t for t in _fails.get(key, []) if now - t < LOCK_SECONDS]
    _fails[key] = hits
    if len(hits) >= MAX_FAILS:
        return int(LOCK_SECONDS - (now - hits[0])) + 1
    return 0


def record_fail(key: str) -> int:
    now = time.time()
    hits = [t for t in _fails.get(key, []) if now - t < LOCK_SECONDS]
    hits.append(now)
    _fails[key] = hits
    return max(0, MAX_FAILS - len(hits))


def clear_fails(key: str) -> None:
    _fails.pop(key, None)


def users_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0
