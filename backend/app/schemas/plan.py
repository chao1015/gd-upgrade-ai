from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.content import ORMModel

TaskType = Literal["learn", "review", "mistake", "practice"]
TaskStatus = Literal["pending", "done", "done_late", "skipped", "dropped"]


class TaskOut(ORMModel):
    id: int
    plan_date: str
    subject_id: int | None = None
    node_id: int | None = None
    task_type: str
    title: str
    target_minutes: int = 0
    target_count: int = 0
    actual_minutes: int = 0
    actual_count: int = 0
    status: str = "pending"
    priority: float = 0
    carry_over_from: str | None = None
    note: str | None = None
    completed_at: datetime | None = None
    timer_started_at: datetime | None = None
    # 由 planner.decorate 注入，模型上本没有这两个属性
    subject_name: str | None = None
    subject_color: str | None = None
    node_title: str | None = None
    timer_elapsed_sec: int = 0


class TaskCreate(BaseModel):
    plan_date: date
    subject_id: int | None = None
    node_id: int | None = None
    task_type: TaskType = "learn"
    title: str = Field(min_length=1, max_length=200)
    target_minutes: int = Field(default=20, ge=5, le=600)
    target_count: int = Field(default=0, ge=0, le=500)
    note: str | None = None


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    plan_date: date | None = None
    target_minutes: int | None = Field(default=None, ge=5, le=600)
    target_count: int | None = Field(default=None, ge=0, le=500)
    status: TaskStatus | None = None
    note: str | None = None


class CompleteIn(BaseModel):
    minutes: int | None = Field(default=None, ge=0, le=720)
    count: int | None = Field(default=None, ge=0, le=500)


class DaySummary(BaseModel):
    total: int
    done: int
    total_minutes: int
    done_minutes: int
    progress: float


class DayOut(BaseModel):
    date: str
    tasks: list[TaskOut]
    summary: DaySummary
    advice: str = ""


class WeekOut(BaseModel):
    start: str
    days: list[DayOut]
    total_minutes: int = 0
    done_minutes: int = 0


class GenerateIn(BaseModel):
    start: date | None = None
    days: int = Field(default=1, ge=1, le=14)
    rebuild: bool = True
