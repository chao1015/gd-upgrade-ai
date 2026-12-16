from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

QuestionType = Literal["single", "multiple", "judge", "fill", "code", "subjective"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- 科目 ----------
class SubjectBase(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    code: str | None = None
    color: str = "blue"
    exam_weight: float = 1.0
    full_score: float = 100
    target_score: float = 0
    exam_duration_min: int = 120
    sort_order: int = 0
    note: str | None = None


class SubjectCreate(SubjectBase):
    pass


class SubjectUpdate(BaseModel):
    name: str | None = None
    code: str | None = None
    color: str | None = None
    exam_weight: float | None = None
    full_score: float | None = None
    target_score: float | None = None
    exam_duration_min: int | None = None
    sort_order: int | None = None
    note: str | None = None
    is_active: bool | None = None


class SubjectOut(ORMModel, SubjectBase):
    id: int
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None
    node_count: int = 0
    question_count: int = 0
    mastered_ratio: float = 0.0


# ---------- 知识点 ----------
class NodeBase(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    parent_id: int | None = None
    code: str | None = None
    importance: int = Field(default=3, ge=1, le=5)
    summary: str | None = None
    sort_order: int = 0


class NodeCreate(NodeBase):
    subject_id: int


class NodeUpdate(BaseModel):
    title: str | None = None
    parent_id: int | None = None
    code: str | None = None
    importance: int | None = Field(default=None, ge=1, le=5)
    summary: str | None = None
    sort_order: int | None = None
    status: Literal["未学习", "学习中", "基本掌握", "熟练掌握", "需要复习"] | None = None
    mastery: float | None = Field(default=None, ge=0, le=4)


class NodeOut(ORMModel, NodeBase):
    id: int
    subject_id: int
    level: int = 1
    mastery: float = 0
    status: str = "未学习"
    created_at: datetime | None = None
    updated_at: datetime | None = None
    question_count: int = 0
    child_count: int = 0
    children: list[NodeOut] = []


# ---------- 题目 ----------
class QuestionBase(BaseModel):
    subject_id: int
    type: QuestionType = "single"
    stem: str = Field(min_length=1)
    options: Any = None
    answer: str = ""
    answer_alt: str | None = None
    analysis: str | None = None
    source: str | None = None
    difficulty: int = Field(default=3, ge=1, le=5)
    score: float = 2.0
    tags: list[str] | None = None
    node_ids: list[int] = []


class QuestionCreate(QuestionBase):
    pass


class QuestionUpdate(BaseModel):
    subject_id: int | None = None
    type: QuestionType | None = None
    stem: str | None = None
    options: Any = None
    answer: str | None = None
    answer_alt: str | None = None
    analysis: str | None = None
    source: str | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    score: float | None = None
    tags: list[str] | None = None
    node_ids: list[int] | None = None
    is_active: bool | None = None


class QuestionPublic(ORMModel):
    """作答时下发的题面，故意不含 answer / analysis。"""

    id: int
    subject_id: int
    type: str
    stem: str
    options: Any = None
    difficulty: int = 3
    score: float = 0
    source: str | None = None
    tags: list[str] | None = None


class QuestionOut(ORMModel, QuestionBase):
    id: int
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None


class QuestionBrief(ORMModel):
    id: int
    subject_id: int
    type: str
    stem: str
    difficulty: int = 3


class QuestionPage(BaseModel):
    total: int
    page: int
    size: int
    items: list[QuestionOut]


class ImportResult(BaseModel):
    created: int = 0
    skipped: int = 0
    failed: int = 0
    messages: list[str] = []
