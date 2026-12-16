from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.content import ORMModel, QuestionPublic


class PracticeStartIn(BaseModel):
    mode: str = "practice"
    title: str | None = None
    subject_id: int | None = None
    node_ids: list[int] = []
    types: list[str] = []
    difficulty: list[int] = []
    count: int = Field(default=20, ge=1, le=200)
    limit_min: int | None = None
    only_mistakes: bool = False
    question_ids: list[int] = []
    order: Literal["random", "sequence"] = "random"


class SessionItemOut(ORMModel):
    id: int
    order_index: int
    question: QuestionPublic
    user_answer: str | None = None
    is_correct: bool | None = None
    score_awarded: float = 0
    time_spent_ms: int = 0


class SessionOut(ORMModel):
    id: int
    mode: str
    title: str | None = None
    subject_id: int | None = None
    status: str = "ongoing"
    total_count: int = 0
    correct_count: int = 0
    score: float = 0
    duration_sec: int = 0
    started_at: datetime | None = None
    ended_at: datetime | None = None
    limit_min: int | None = None


class SessionDetail(SessionOut):
    items: list[SessionItemOut] = []


class AnswerIn(BaseModel):
    item_id: int
    answer: str = ""
    time_spent_ms: int = Field(default=0, ge=0)


class AnswerOut(BaseModel):
    item_id: int
    is_correct: bool | None = None
    correct_answer: str
    analysis: str | None = None
    score_awarded: float = 0
    mastery_delta: float = 0
    mistake_created: bool = False
    pending_self_review: bool = False
    # 答错时对应的错题本记录 id，供「AI 错因分析」入口使用
    mistake_id: int | None = None


class SelfRatingIn(BaseModel):
    item_id: int
    rating: int = Field(ge=0, le=2, description="0 不会 / 1 半会 / 2 会")


class MistakeOut(ORMModel):
    id: int
    question_id: int
    subject_id: int
    node_id: int | None = None
    last_wrong_answer: str | None = None
    error_reason: str | None = None
    status: str = "open"
    wrong_count: int = 1
    first_wrong_at: datetime | None = None
    last_wrong_at: datetime | None = None
    note: str | None = None
    question: QuestionPublic | None = None


class MistakeCreate(BaseModel):
    question_id: int
    error_reason: str | None = None
    note: str | None = None


class MistakeUpdate(BaseModel):
    error_reason: str | None = None
    note: str | None = None
    status: Literal["open", "resolved", "ignored"] | None = None


class StudySessionIn(BaseModel):
    subject_id: int | None = None
    node_id: int | None = None
    duration_sec: int = Field(ge=1)
    started_at: datetime | None = None
    ended_at: datetime | None = None
    note: str | None = None
    source: Literal["timer", "manual"] = "timer"


class StudySessionOut(ORMModel):
    id: int
    subject_id: int | None = None
    node_id: int | None = None
    source: str = "timer"
    duration_sec: int = 0
    started_at: datetime | None = None
    ended_at: datetime | None = None
    note: str | None = None


class ReviewItemOut(ORMModel):
    id: int
    item_type: str
    ref_id: int
    subject_id: int
    due_at: datetime
    state: str = "new"
    interval_days: float = 0
    reps: int = 0
    lapses: int = 0
    title: str = ""
    subtitle: str = ""


class ReviewAnswerIn(BaseModel):
    rating: int = Field(ge=0, le=3)
    time_spent_ms: int = 0
