from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.content import QuestionPublic


class BlueprintItem(BaseModel):
    type: str
    count: int = Field(ge=1, le=200)
    per_score: float = Field(gt=0, le=50)


class ExamCreateIn(BaseModel):
    subject_id: int
    title: str | None = None
    duration_min: int = Field(default=120, ge=5, le=300)
    blueprint: list[BlueprintItem]
    shuffle: bool = True


class BlueprintSuggest(BaseModel):
    """建议蓝本。说明文字直接告诉用户这是按题库分布推的，不是官方卷面结构。"""

    subject_id: int
    subject_name: str
    subject_full_score: float
    duration_min: int
    items: list[dict] = []
    raw_total: float = 0
    notes: list[str] = []


class ExamItemOut(BaseModel):
    question_id: int
    order_index: int
    section: str | None = None
    score: float
    question: QuestionPublic | None = None
    user_answer: str | None = None


class ExamOut(BaseModel):
    id: int
    title: str
    subject_id: int
    status: str
    total_score: float
    duration_min: int
    score: float
    question_count: int = 0
    answered_count: int = 0
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    created_at: datetime | None = None
    seconds_left: int | None = None


class ExamPaper(ExamOut):
    items: list[ExamItemOut] = []


class ExamAnswerIn(BaseModel):
    question_id: int
    answer: str = ""


class ExamAnswerOut(BaseModel):
    saved: bool
    answered_count: int
    question_count: int


class SubjectiveRateIn(BaseModel):
    question_id: int
    rating: int = Field(ge=0, le=2, description="0 不会 / 1 半会 / 2 会")


class ExamDetail(ExamOut):
    report: dict | None = None
    items: list[ExamItemOut] = []
    reveal: list[dict] | None = None
