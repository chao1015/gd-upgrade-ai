from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ConfigOut(BaseModel):
    exam: dict[str, Any] = {}
    goal: dict[str, Any] = {}
    grading: dict[str, Any] = {}
    ai: dict[str, Any] = {}


class ConfigUpdate(BaseModel):
    exam: dict[str, Any] | None = None
    goal: dict[str, Any] | None = None
    grading: dict[str, Any] | None = None
    ai: dict[str, Any] | None = None


class AIProbeOut(BaseModel):
    ok: bool
    model: str
    latency_ms: int
    message: str


class SubjectProgress(BaseModel):
    subject_id: int
    name: str
    color: str
    node_total: int = 0
    node_mastered: int = 0
    mastery_ratio: float = 0
    minutes_7d: int = 0
    questions_7d: int = 0
    accuracy_7d: float | None = None


class DashboardOut(BaseModel):
    exam_date: str
    days_left: int
    today_minutes: int = 0
    today_goal_minutes: int = 0
    week_minutes: int = 0
    week_goal_minutes: int = 0
    today_questions: int = 0
    today_correct: int = 0
    today_accuracy: float | None = None
    review_due: int = 0
    mistake_open: int = 0
    total_questions: int = 0
    streak_days: int = 0
    has_data: bool = False
    subject_progress: list[SubjectProgress] = []
    recent_mistakes: list[dict[str, Any]] = []
    due_reviews: list[dict[str, Any]] = []
    today_tasks: list[dict[str, Any]] = []
    plan_summary: dict[str, Any] = {}


class TrendPoint(BaseModel):
    date: str
    minutes: int = 0
    questions: int = 0
    correct: int = 0


class StatsOut(BaseModel):
    range_days: int
    trend: list[TrendPoint] = []
    subject_minutes: list[dict[str, Any]] = []
    subject_accuracy: list[dict[str, Any]] = []
    mastery_distribution: list[dict[str, Any]] = []
    mistake_trend: list[TrendPoint] = []
    exam_trend: list[dict[str, Any]] = []
    weak_nodes: list[dict[str, Any]] = []
    repeated_mistake_nodes: list[dict[str, Any]] = []
