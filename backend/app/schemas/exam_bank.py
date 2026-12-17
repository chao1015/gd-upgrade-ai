"""历年真题资料库（阶段一/阶段二）请求/响应模型。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PaperKind = Literal["official", "mock", "ai_generated"]
CopyrightStatus = Literal["public_domain", "authorized", "internal_use", "unknown", "restricted"]
FileRole = Literal["paper", "answer"]

PAPER_KINDS = ("official", "mock", "ai_generated")
COPYRIGHT_STATUSES = ("public_domain", "authorized", "internal_use", "unknown", "restricted")
# 允许转正（进入正式题库）的版权状态（阶段三开始使用）
COPYRIGHT_ALLOWED_FOR_APPROVAL = ("public_domain", "authorized", "internal_use")


def _strip(v: str | None) -> str | None:
    if v is None:
        return None
    s = v.strip()
    return s or None


class PaperMetaIn(BaseModel):
    """上传/新建试卷时的必填与可选元数据（multipart 表单字段经此校验）。"""

    model_config = ConfigDict(extra="forbid")

    subject_id: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    year: int | None = Field(default=None, ge=1990, le=2100)
    paper_kind: PaperKind
    exam_name: str | None = Field(default=None, max_length=120)
    province: str = Field(default="广东", max_length=32)
    source_note: str = Field(min_length=1)
    source_url: str | None = Field(default=None, max_length=500)
    source_org: str | None = Field(default=None, max_length=120)
    obtained_at: date | None = None
    obtained_via: str | None = Field(default=None, max_length=64)
    copyright_status: CopyrightStatus
    rights_holder: str | None = Field(default=None, max_length=200)
    license_note: str | None = None
    total_score: float | None = Field(default=None, ge=0)
    duration_min: int | None = Field(default=None, ge=1, le=600)

    @field_validator("title", "source_note", "province")
    @classmethod
    def _required_text(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            raise ValueError("不能为空")
        return s

    @field_validator("exam_name", "source_url", "source_org", "obtained_via", "rights_holder", "license_note")
    @classmethod
    def _optional_text(cls, v: str | None) -> str | None:
        return _strip(v)

    @field_validator("source_url")
    @classmethod
    def _url_scheme(cls, v: str | None) -> str | None:
        if v is None:
            return None
        parsed = urlparse(v)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("来源链接只允许 http/https 地址")
        return v

    @model_validator(mode="after")
    def _copyright_rules(self) -> "PaperMetaIn":
        if self.copyright_status == "authorized" and not (self.rights_holder or "").strip():
            raise ValueError("版权状态为 authorized 时必须填写权利人 rights_holder")
        return self


class PaperUpdate(BaseModel):
    """编辑试卷元数据；修改 paper_kind 需显式 confirm=true。"""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    year: int | None = Field(default=None, ge=1990, le=2100)
    paper_kind: PaperKind | None = None
    confirm: bool = False
    exam_name: str | None = Field(default=None, max_length=120)
    province: str | None = Field(default=None, max_length=32)
    source_note: str | None = Field(default=None, min_length=1)
    source_url: str | None = Field(default=None, max_length=500)
    source_org: str | None = Field(default=None, max_length=120)
    obtained_at: date | None = None
    obtained_via: str | None = Field(default=None, max_length=64)
    copyright_status: CopyrightStatus | None = None
    rights_holder: str | None = Field(default=None, max_length=200)
    license_note: str | None = None
    total_score: float | None = Field(default=None, ge=0)
    duration_min: int | None = Field(default=None, ge=1, le=600)

    @field_validator("title", "province", "source_note")
    @classmethod
    def _no_blank(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            raise ValueError("不能为空")
        return s

    @field_validator("exam_name", "source_url", "source_org", "obtained_via", "rights_holder", "license_note")
    @classmethod
    def _optional_text(cls, v: str | None) -> str | None:
        return _strip(v)

    @field_validator("source_url")
    @classmethod
    def _url_scheme(cls, v: str | None) -> str | None:
        if v is None:
            return None
        parsed = urlparse(v)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("来源链接只允许 http/https 地址")
        return v


class PaperFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    paper_id: int
    role: str
    file_kind: str
    filename: str
    mime: str | None = None
    size: int = 0
    sha256: str
    page_count: int = 0
    sort_order: int = 0
    storage_backend: str = "local"
    storage_key: str
    created_at: datetime | None = None


class PaperOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    subject_id: int
    subject_name: str | None = None
    title: str
    year: int | None = None
    paper_kind: str
    exam_name: str | None = None
    province: str = "广东"
    source_note: str
    source_url: str | None = None
    source_org: str | None = None
    obtained_at: date | None = None
    obtained_via: str | None = None
    copyright_status: str
    rights_holder: str | None = None
    license_note: str | None = None
    status: str
    publish_status: str
    published_at: datetime | None = None
    published_by: int | None = None
    current_batch_id: int | None = None
    parse_meta: dict | None = None
    question_count: int = 0
    approved_count: int = 0
    total_score: float | None = None
    duration_min: int | None = None
    created_by: int | None = None
    deleted_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    file_count: int = 0
    candidate_count: int = 0
    batch_count: int = 0
    files: list[PaperFileOut] | None = None


class PaperListOut(BaseModel):
    total: int
    page: int
    size: int
    items: list[PaperOut]


class UploadResult(BaseModel):
    paper: PaperOut
    files: list[PaperFileOut]
    warnings: list[str] = Field(default_factory=list)


class FilesUploadOut(BaseModel):
    paper_id: int
    files: list[PaperFileOut]
    warnings: list[str] = Field(default_factory=list)


class PaperPageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    paper_id: int
    file_id: int
    page_no: int
    text_content: str | None = None
    extract_method: str
    ocr_confidence: float | None = None
    char_count: int = 0
    created_at: datetime | None = None


class PagesOut(BaseModel):
    paper_id: int
    total: int
    items: list[PaperPageOut]


class AuditOut(BaseModel):
    paper_id: int
    total: int
    events: list[dict]


class StorageOut(BaseModel):
    backend: str
    storage_usage_bytes: int
    quota_bytes: int
    quota_exceeded: bool
    paper_count: int
    file_count: int


class DeleteOut(BaseModel):
    deleted: bool
    soft_deleted: bool


# ---------------------------------------------------------------------------
# 阶段二：解析批次 / 候选题 / 审核
# ---------------------------------------------------------------------------

CandidateStatus = Literal[
    "pending", "needs_review", "approved", "rejected", "duplicate", "superseded"
]
QuestionType = Literal["single", "multiple", "judge", "fill", "code", "subjective", "unknown"]


class ParseIn(BaseModel):
    """触发解析：首次 initial；失败后 retry；已有成功批次必须 reparse + reason。"""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["initial", "retry", "reparse"] | None = None
    reason: str | None = Field(default=None, max_length=1000)
    model_id: str | None = Field(default=None, max_length=80)
    prompt_version: str | None = Field(default=None, max_length=16)


class BatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    paper_id: int
    batch_no: int
    purpose: str
    status: str
    is_current: bool
    model_id: str | None = None
    model_name: str | None = None
    prompt_version: str
    schema_version: str
    parent_batch_id: int | None = None
    trigger_reason: str | None = None
    triggered_by: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    stats: dict[str, Any] | None = None
    created_at: datetime | None = None


class ParseStartOut(BaseModel):
    batch: BatchOut
    message: str = "解析任务已创建，正在后台执行"


class ParseStatusOut(BaseModel):
    paper_id: int
    paper_status: str
    current_batch_id: int | None = None
    running: bool
    current_batch: BatchOut | None = None
    latest_batch: BatchOut | None = None


class BatchListOut(BaseModel):
    paper_id: int
    total: int
    items: list[BatchOut]


class OptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=8)
    text: str = Field(default="", max_length=2000)

    @field_validator("key")
    @classmethod
    def _key_upper(cls, v: str) -> str:
        s = (v or "").strip().upper()
        if not s:
            raise ValueError("选项 key 不能为空")
        return s

    @field_validator("text")
    @classmethod
    def _text_strip(cls, v: str) -> str:
        return (v or "").strip()


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    paper_id: int
    batch_id: int
    batch_no: int
    seq: str | None = None
    section: str | None = None
    subject_id: int | None = None
    question_type: str = "unknown"
    stem: str
    options: list[dict[str, str]] | None = None
    answer: str | None = None
    answer_origin: str = "missing"
    ai_suggested_answer: str | None = None
    analysis: str | None = None
    analysis_origin: str | None = None
    score: float | None = None
    difficulty: int | None = None
    node_ids: list[int] | None = None
    confidence: str = "low"
    review_flags: list[str] | None = None
    status: str = "pending"
    stem_file_id: int | None = None
    stem_page_no: int | None = None
    answer_file_id: int | None = None
    answer_page_no: int | None = None
    answer_seq: str | None = None
    raw_text: str | None = None
    answer_raw_text: str | None = None
    norm_hash: str | None = None
    superseded_by_batch_id: int | None = None
    reviewed_by: int | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    batch_is_current: bool = False


class CandidateDetailOut(CandidateOut):
    parsed_snapshot: dict[str, Any] | None = None
    revisions: list[dict[str, Any]] = Field(default_factory=list)


class CandidateListOut(BaseModel):
    total: int
    page: int
    size: int
    batch_id: int | None = None
    items: list[CandidateOut]


class CandidateUpdate(BaseModel):
    """管理员编辑候选题字段；答案/答案来源不在此接口修改（阶段三核定答案）。"""

    model_config = ConfigDict(extra="forbid")

    seq: str | None = Field(default=None, max_length=16)
    section: str | None = Field(default=None, max_length=120)
    question_type: QuestionType | None = None
    stem: str | None = Field(default=None, min_length=1)
    options: list[OptionIn] | None = None
    analysis: str | None = None
    score: float | None = Field(default=None, ge=0)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    node_ids: list[int] | None = None


class CandidateRejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)
