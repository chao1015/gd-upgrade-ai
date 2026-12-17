from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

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
    source_type: str | None = None
    paper_id: int | None = None
    source_year: int | None = None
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


# ---------- 网盘资料（网盘链接） ----------
# 按域名后缀自动识别网盘类型，管理员也可以手动填写。
_MATERIAL_PROVIDERS: tuple[tuple[str, str], ...] = (
    ("quark.cn", "夸克网盘"),
    ("baidu.com", "百度网盘"),
    ("aliyundrive.com", "阿里云盘"),
    ("alipan.com", "阿里云盘"),
    ("cloud.189.cn", "天翼云盘"),
    ("123pan.com", "123云盘"),
    ("123684.com", "123云盘"),
    ("123865.com", "123云盘"),
    ("lanzn.com", "蓝奏云"),
)


def detect_provider(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for suffix, label in _MATERIAL_PROVIDERS:
        if host == suffix or host.endswith("." + suffix):
            return label
    if "lanzou" in host:
        return "蓝奏云"
    return "其他网盘"


def normalize_material_url(raw: str) -> str:
    """只允许 http/https 链接，避免 javascript: / data: 等协议被放进 href。"""
    url = (raw or "").strip()
    if not url:
        raise ValueError("链接不能为空")
    if len(url) > 1000:
        raise ValueError("链接过长（最多 1000 字符）")
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("链接必须以 http:// 或 https:// 开头")
    return url


class MaterialCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=1000)
    provider: str | None = Field(default=None, max_length=32)
    category: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=1000)
    sort_order: int = 0
    is_active: bool = True

    @field_validator("title")
    @classmethod
    def _check_title(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("标题不能为空")
        return v

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return normalize_material_url(v)


class MaterialUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, max_length=1000)
    provider: str | None = Field(default=None, max_length=32)
    category: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=1000)
    sort_order: int | None = None
    is_active: bool | None = None

    @field_validator("title")
    @classmethod
    def _check_title(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("标题不能为空")
        return v

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return normalize_material_url(v)


class MaterialOut(ORMModel):
    """响应白名单：不暴露 owner_id / user_id 等归属字段。"""

    id: int
    title: str
    url: str
    provider: str
    category: str | None = None
    description: str | None = None
    sort_order: int = 0
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None
