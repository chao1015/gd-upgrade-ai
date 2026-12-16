"""访问口令（PIN）与签名会话。

设计取舍：
- PIN 只存 PBKDF2 哈希 + 随机盐，不存明文；库里被人翻到也拿不到口令。
- 会话用 HMAC 签名的过期时间戳，服务端不存 session 表，重启不掉线。
- 一旦启用口令，所有 /api/* 都要验证（白名单只有 status / login / health）。
  不做"本机免口令"——走 cloudflared 时请求源就是 127.0.0.1，那种豁免等于没门。
  忘记口令用 scripts/reset_pin.py 清掉。
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import AppConfig

SECTION = "security"
COOKIE_NAME = "zb_session"
SESSION_DAYS = 30
PBKDF2_ROUNDS = 120_000
PIN_MIN_LEN = 4


@dataclass(frozen=True)
class PinState:
    enabled: bool = False
    salt: str = ""
    pin_hash: str = ""


_state = PinState()


def load_state(db: Session) -> PinState:
    """启动时读一次；之后只通过 set_pin / reset_pin 更新，避免每请求打库。"""
    global _state
    row = db.get(AppConfig, SECTION)
    value = row.value if row and isinstance(row.value, dict) else {}
    salt = str(value.get("salt") or "")
    pin_hash = str(value.get("pin_hash") or "")
    _state = PinState(enabled=bool(pin_hash and salt), salt=salt, pin_hash=pin_hash)
    return _state


def state() -> PinState:
    return _state


def enabled() -> bool:
    return _state.enabled


def _hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ROUNDS).hex()


def _save(db: Session, salt: str, pin_hash: str) -> None:
    payload = {"salt": salt, "pin_hash": pin_hash}
    row = db.get(AppConfig, SECTION)
    if row:
        row.value = payload
    else:
        db.add(AppConfig(key=SECTION, value=payload))
    db.commit()


def set_pin(db: Session, pin: str) -> None:
    global _state
    pin = pin.strip()
    if len(pin) < PIN_MIN_LEN:
        raise ValueError(f"口令至少 {PIN_MIN_LEN} 位")
    salt = secrets.token_hex(16)
    digest = _hash_pin(pin, salt)
    _save(db, salt, digest)
    _state = PinState(enabled=True, salt=salt, pin_hash=digest)


def clear_pin(db: Session) -> None:
    global _state
    _save(db, "", "")
    _state = PinState()


def verify_pin(pin: str) -> bool:
    if not _state.enabled:
        return True
    got = _hash_pin(pin.strip(), _state.salt)
    return hmac.compare_digest(got, _state.pin_hash)


# ---------- 管理员账号（独立的用户名 + 密码，与访问口令互不影响） ----------
# 存 AppConfig(key="admin")，同样是 PBKDF2 哈希 + 随机盐，不存明文。
# 每次登录直接读库（登录是低频操作），所以在服务器上跑脚本改完密码立刻生效。

ADMIN_SECTION = "admin"
ADMIN_COOKIE_NAME = "zb_admin"
ADMIN_SESSION_DAYS = 7
ADMIN_PWD_MIN_LEN = 8
_ADMIN_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,32}$")


def get_admin(db: Session) -> tuple[str, str, str]:
    """返回 (username, salt, pwd_hash)；未设置时后两项为空串。"""
    row = db.get(AppConfig, ADMIN_SECTION)
    value = row.value if row and isinstance(row.value, dict) else {}
    return (
        str(value.get("username") or ""),
        str(value.get("salt") or ""),
        str(value.get("pwd_hash") or ""),
    )


def admin_configured(db: Session) -> bool:
    username, salt, pwd_hash = get_admin(db)
    return bool(username and salt and pwd_hash)


def set_admin(db: Session, username: str, password: str) -> None:
    username = (username or "").strip()
    if not _ADMIN_USERNAME_RE.match(username):
        raise ValueError("管理员账号只能包含字母、数字、_ . -，长度 2～32 位")
    if len(password or "") < ADMIN_PWD_MIN_LEN:
        raise ValueError(f"管理员密码至少 {ADMIN_PWD_MIN_LEN} 位")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ROUNDS
    ).hex()
    payload = {"username": username, "salt": salt, "pwd_hash": digest}
    row = db.get(AppConfig, ADMIN_SECTION)
    if row:
        row.value = payload
    else:
        db.add(AppConfig(key=ADMIN_SECTION, value=payload))
    db.commit()


def clear_admin(db: Session) -> None:
    row = db.get(AppConfig, ADMIN_SECTION)
    if row:
        db.delete(row)
        db.commit()


def verify_admin(db: Session, username: str, password: str) -> bool:
    stored_user, salt, pwd_hash = get_admin(db)
    if not pwd_hash:
        return False
    got = hashlib.pbkdf2_hmac(
        "sha256", (password or "").encode("utf-8"), salt.encode("utf-8"), PBKDF2_ROUNDS
    ).hex()
    # 两个比较都做，避免通过响应差异枚举账号
    return hmac.compare_digest(got, pwd_hash) & hmac.compare_digest(
        (username or "").strip(), stored_user
    )


def _sign_admin(payload: str, pwd_hash: str) -> str:
    """管理员票据用「SECRET_KEY + 当前密码哈希」签名：改密后旧票据自动作废。"""
    key = f"{settings.secret_key}:{pwd_hash}".encode("utf-8")
    return hmac.new(key, f"admin:{payload}".encode("utf-8"), hashlib.sha256).hexdigest()


def issue_admin_token(db: Session, days: int = ADMIN_SESSION_DAYS) -> str:
    _, _, pwd_hash = get_admin(db)
    expires = str(int(time.time()) + days * 86400)
    return f"{expires}.{_sign_admin(expires, pwd_hash)}"


def verify_admin_token(db: Session, token: str | None) -> bool:
    _, _, pwd_hash = get_admin(db)
    if not pwd_hash or not token or "." not in token:
        return False
    expires, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(sig, _sign_admin(expires, pwd_hash)):
        return False
    try:
        return int(expires) > time.time()
    except ValueError:
        return False


# ---------- 会话 token ----------

def _sign(payload: str) -> str:
    return hmac.new(settings.secret_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_token(days: int = SESSION_DAYS) -> str:
    expires = str(int(time.time()) + days * 86400)
    return f"{expires}.{_sign(expires)}"


def verify_token(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    expires, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(sig, _sign(expires)):
        return False
    try:
        return int(expires) > time.time()
    except ValueError:
        return False


# ---------- 登录限流（内存态，重启清零） ----------
# 隧道场景下所有请求同源，所以阈值不能太紧，锁太久会把自己关在门外。

MAX_FAILS = 8
LOCK_SECONDS = 300
_fails: dict[str, list[float]] = {}


def client_key(ip: str | None) -> str:
    return ip or "unknown"


def lock_remaining(key: str) -> int:
    now = time.time()
    hits = [t for t in _fails.get(key, []) if now - t < LOCK_SECONDS]
    _fails[key] = hits
    if len(hits) >= MAX_FAILS:
        return int(LOCK_SECONDS - (now - hits[0])) + 1
    return 0


def record_fail(key: str) -> int:
    """记录一次失败，返回剩余可试次数。"""
    now = time.time()
    hits = [t for t in _fails.get(key, []) if now - t < LOCK_SECONDS]
    hits.append(now)
    _fails[key] = hits
    return max(0, MAX_FAILS - len(hits))


def clear_fails(key: str) -> None:
    _fails.pop(key, None)
