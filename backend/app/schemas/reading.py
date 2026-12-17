from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ArticleListItem(BaseModel):
    id: int
    no: str | None = None
    title: str
    topic: str | None = None
    difficulty: str | None = None
    confirmed_word_count: int = 0
    occurrence_count: int = 0
    pending_count: int = 0
    unmatched_count: int = 0
    read_status: str = "unread"
    publish_status: str = "draft"


class OccurrenceOut(BaseModel):
    id: int
    word_id: int | None = None
    surface_form: str
    surface_norm: str
    para_index: int
    start_offset: int
    end_offset: int
    sentence_context: str | None = None
    match_method: str
    confidence: float
    review_status: str


class ArticleDetail(BaseModel):
    id: int
    no: str | None = None
    title: str
    topic: str | None = None
    difficulty: str | None = None
    book_id: int
    paragraphs: list[str]
    translation: list[Any] = []
    questions: list[Any] = []
    answer: list[Any] = []
    analysis: list[Any] = []
    # 高亮数据：仅 auto/confirmed 且 word_id 非空
    highlights: list[OccurrenceOut]
    confirmed_word_count: int = 0
    occurrence_count: int = 0
    pending_count: int = 0
    unmatched_count: int = 0
    read_status: str = "unread"
    publish_status: str = "draft"


class ReadStatusIn(BaseModel):
    status: Literal["unread", "reading", "read"]


class ReviewIn(BaseModel):
    action: Literal["confirm", "reject", "link"]  # link=把未匹配词关联到指定 word_id
    word_id: int | None = None


class ImportPreviewIn(BaseModel):
    """导入预览入参：直接传结构化文章，或传原始 JSON 由服务端归一化。"""

    book_id: int | None = None  # 不传则自动取"广东专升本考纲词汇"
    articles: list[dict[str, Any]] = Field(default_factory=list)


class ImportCommitIn(BaseModel):
    """确认导入：articles 为已预览的结构化文章；只写新表，不改现有表。"""

    book_id: int | None = None
    articles: list[dict[str, Any]] = Field(default_factory=list)
    publish: bool = False


class ReviewListOut(BaseModel):
    items: list[dict[str, Any]]
    total: int
    page: int = 1
    size: int = 20
