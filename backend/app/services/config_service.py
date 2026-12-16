from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import tenancy
from app.models import AppConfig, UserConfig

DEFAULTS: dict[str, dict[str, Any]] = {
    "exam": {"date": "2027-03-27", "name": "2027 年广东省普通专升本", "total_score": 500},
    "goal": {"daily_minutes_weekday": 180, "daily_minutes_weekend": 300, "target_school": ""},
    "grading": {"multiple_mode": "strict", "fill_ignore_case": True, "fill_ignore_space": True},
}

# 这些段落按账号隔离（考试日期、每日目标）；其余（判分策略、计划算法、AI）全局。
PER_USER_SECTIONS = frozenset({"exam", "goal"})


def _scope(db: Session, key: str) -> tuple[str, int | None]:
    """返回 (存储类型, uid)。普通账号的 exam/goal 走 user_configs。"""
    uid = tenancy.current_uid.get()
    if key in PER_USER_SECTIONS and uid is not None:
        return "user", uid
    return "global", None


def get_section(db: Session, key: str) -> dict[str, Any]:
    scope, uid = _scope(db, key)
    merged = dict(DEFAULTS.get(key, {}))
    # 全局值作为个人初始值：管理员改了全局，没单独设过的新账号会跟随
    grow = db.get(AppConfig, key)
    if grow and isinstance(grow.value, dict):
        merged.update(grow.value)
    if scope == "user":
        row = db.scalar(
            select(UserConfig).where(UserConfig.user_id == uid, UserConfig.key == key)
        )
        if row and isinstance(row.value, dict):
            merged.update(row.value)
    return merged


def update_section(db: Session, key: str, patch: dict[str, Any] | None) -> dict[str, Any]:
    if not patch:
        return get_section(db, key)
    current = get_section(db, key)
    current.update(patch)
    scope, uid = _scope(db, key)
    if scope == "user":
        row = db.scalar(
            select(UserConfig).where(UserConfig.user_id == uid, UserConfig.key == key)
        )
        if row:
            row.value = current
        else:
            db.add(UserConfig(user_id=uid, key=key, value=current))
    else:
        row = db.get(AppConfig, key)
        if row:
            row.value = current
        else:
            db.add(AppConfig(key=key, value=current))
    db.commit()
    return current


def exam_date(db: Session) -> date:
    raw = get_section(db, "exam").get("date") or "2027-03-27"
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return date(2027, 3, 27)


def exam_days_left(db: Session) -> int:
    return (exam_date(db) - datetime.now().date()).days


def daily_goal_minutes(db: Session) -> int:
    goal = get_section(db, "goal")
    is_weekend = datetime.now().weekday() >= 5
    key = "daily_minutes_weekend" if is_weekend else "daily_minutes_weekday"
    try:
        return int(goal.get(key, 180))
    except (TypeError, ValueError):
        return 180
