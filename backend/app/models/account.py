"""账号与多租户配置。

设计要点：
- PIN 已被账号密码取代；账号存在 users 表，密码只存 PBKDF2 哈希 + 随机盐。
- role=admin 的账号是超级管理员：可见并可维护全部数据（含全局共享内容）。
- 各账号的考试日期 / 每日目标存在 user_configs，避免改动全局 app_config。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import now_utc
from app.db.base import Base
from app.db.types import UTCDateTime


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    pwd_hash: Mapped[str] = mapped_column(String(128), default="")
    salt: Mapped[str] = mapped_column(String(64), default="")
    role: Mapped[str] = mapped_column(String(16), default="user")  # admin / user
    nickname: Mapped[str] = mapped_column(String(64), default="")
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class UserConfig(Base):
    """按账号隔离的偏好设置：exam / goal 等。键与全局 AppConfig 同名。"""

    __tablename__ = "user_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    key: Mapped[str] = mapped_column(String(64))
    value: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_user_config"),)
