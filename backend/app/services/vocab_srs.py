"""单词记忆间隔重复算法（SM-2 改良版）。

评分四档（与前端按钮一致）：
  0 不认识：重新学习，间隔归零，几分钟后再见；ease 下调、lapses+1
  1 模糊：缩短间隔，较短时间后再次复习
  2 记住：按 ease 正常放大间隔（首次 1 天，第二次 3 天）
  3 简单：ease 上调，间隔额外放大

字段与 FSRS 的 Difficulty/Stability 可平滑替换：以后要换成 FSRS 只需改本模块，
数据库表结构（ease / interval_days / reps / lapses / due_at）无需变动。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

MIN_EASE = 1.3
MAX_EASE = 3.2
RELEARN_MINUTES = 5
HARD_MINUTES = 30
MASTER_INTERVAL = 21.0


@dataclass(frozen=True)
class ScheduleOutcome:
    state: str
    ease: float
    interval_days: float
    reps: int
    lapses: int
    due_at: datetime
    mastered: bool
    last_rating: int


def _clamp_ease(value: float) -> float:
    return round(max(MIN_EASE, min(MAX_EASE, value)), 2)


def schedule(
    *,
    state: str,
    ease: float,
    interval_days: float,
    reps: int,
    lapses: int,
    rating: int,
    now: datetime,
) -> ScheduleOutcome:
    rating = max(0, min(3, int(rating)))
    ease = _clamp_ease(float(ease or 2.5))
    interval = float(interval_days or 0)
    reps = int(reps or 0)
    lapses = int(lapses or 0)

    if rating == 0:  # 不认识 → 重新学习
        ease = _clamp_ease(ease - 0.2)
        lapses += 1
        reps = 0
        interval = 0.0
        due_at = now + timedelta(minutes=RELEARN_MINUTES)
        return ScheduleOutcome("learning", ease, interval, reps, lapses, due_at, False, rating)

    if rating == 1:  # 模糊 / 困难 → 更短间隔
        ease = _clamp_ease(ease - 0.15)
        if interval <= 0:
            due_at = now + timedelta(minutes=HARD_MINUTES)
            interval = 0.0
            state_out = "learning"
        else:
            interval = max(0.5, round(interval * 0.6, 2))
            due_at = now + timedelta(days=interval)
            state_out = "review" if interval >= 1 else "learning"
        reps += 1
        return ScheduleOutcome(state_out, ease, interval, reps, lapses, due_at, False, rating)

    if rating == 2:  # 记住 → 正常间隔
        if reps == 0 or interval <= 0:
            interval = 1.0
        elif reps == 1:
            interval = 3.0
        else:
            interval = max(1.0, float(round(interval * ease, 1)))
        reps += 1
    else:  # 简单 → 延长间隔
        ease = _clamp_ease(ease + 0.15)
        if reps == 0 or interval <= 0:
            interval = 3.0
        elif reps == 1:
            interval = 6.0
        else:
            interval = max(round(interval * ease * 1.3, 1), round(interval + 1, 1))
        reps += 1

    mastered = interval >= MASTER_INTERVAL
    state_out = "mastered" if mastered else "review"
    due_at = now + timedelta(days=interval)
    return ScheduleOutcome(state_out, ease, interval, reps, lapses, due_at, mastered, rating)


def mark_mastered_manually(*, ease: float, interval_days: float, now: datetime) -> tuple[float, datetime]:
    """用户在错词本里手动标记「已掌握」：保持已有间隔，至少排到 21 天后。"""
    interval = max(float(interval_days or 0), MASTER_INTERVAL)
    return interval, now + timedelta(days=interval)
