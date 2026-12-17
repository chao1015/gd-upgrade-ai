"""历年真题资料库（阶段一：底座表结构）。

设计约定（与 docs/13-历年真题资料库方案.md v3 对齐）：
- 审计/留档类外键全部 `ON DELETE RESTRICT`，配合 `PRAGMA foreign_keys=ON`
  在数据库层阻止级联删除；模型层不使用 `delete-orphan`。
- 这些表不进入多租户自动作用域（不是 OwnedMixin/SharedMixin），只通过
  `require_admin()` 的管理员接口访问；转正后的题目才写入全局 `questions`。
- 不建硬删除接口：试卷只允许软删（`deleted_at`）或归档；候选/批次/审计只增。
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import now_utc
from app.db.base import Base
from app.db.types import UTCDateTime


class ExamPaper(Base):
    """试卷/资料元数据（含来源、版权、发布状态与软删除）。"""

    __tablename__ = "exam_papers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer)
    paper_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    exam_name: Mapped[str | None] = mapped_column(String(120))
    province: Mapped[str] = mapped_column(String(32), default="广东")
    source_note: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(500))
    source_org: Mapped[str | None] = mapped_column(String(120))
    obtained_at: Mapped[date | None] = mapped_column(Date)
    obtained_via: Mapped[str | None] = mapped_column(String(64))
    copyright_status: Mapped[str] = mapped_column(String(16), nullable=False)
    rights_holder: Mapped[str | None] = mapped_column(String(200))
    license_note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="uploaded")
    publish_status: Mapped[str] = mapped_column(String(12), nullable=False, default="pilot")
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    published_by: Mapped[int | None] = mapped_column(Integer)
    current_batch_id: Mapped[int | None] = mapped_column(Integer)
    parse_meta: Mapped[dict | None] = mapped_column(JSON)
    question_count: Mapped[int] = mapped_column(Integer, default=0)
    approved_count: Mapped[int] = mapped_column(Integer, default=0)
    total_score: Mapped[float | None] = mapped_column(Float)
    duration_min: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[int | None] = mapped_column(Integer)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    deleted_by: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (
        Index("idx_ep_subject_year", "subject_id", "year"),
        Index("idx_ep_kind", "paper_kind"),
        Index("idx_ep_status", "status"),
        Index("idx_ep_copyright", "copyright_status"),
        Index("idx_ep_publish", "publish_status"),
        Index("idx_ep_deleted", "deleted_at"),
    )


class ExamPaperFile(Base):
    """原始文件（题目卷 / 答案卷）：仅存 storage_key + storage_backend，不存绝对路径。"""

    __tablename__ = "exam_paper_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(
        ForeignKey("exam_papers.id", ondelete="RESTRICT"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(12), default="paper")
    file_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(8), nullable=False, default="local")
    storage_key: Mapped[str] = mapped_column(String(400), nullable=False)
    mime: Mapped[str | None] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        Index("idx_epf_paper", "paper_id"),
        Index("idx_epf_sha", "sha256"),
    )


class ExamPaperPage(Base):
    """分页原文留档（题目卷与答案卷都在此表，只增不改）。"""

    __tablename__ = "exam_paper_pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(
        ForeignKey("exam_papers.id", ondelete="RESTRICT"), nullable=False
    )
    file_id: Mapped[int] = mapped_column(
        ForeignKey("exam_paper_files.id", ondelete="RESTRICT"), nullable=False
    )
    page_no: Mapped[int] = mapped_column(Integer, nullable=False)
    text_content: Mapped[str | None] = mapped_column(Text)
    extract_method: Mapped[str] = mapped_column(String(16), nullable=False)
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        UniqueConstraint("file_id", "page_no", name="uq_epp_file_page"),
        Index("idx_epp_paper", "paper_id"),
    )


class ParseBatch(Base):
    """解析批次/版本：重跑、重新解析、换模型都新建批次，旧批次保留。"""

    __tablename__ = "parse_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(
        ForeignKey("exam_papers.id", ondelete="RESTRICT"), nullable=False
    )
    batch_no: Mapped[int] = mapped_column(Integer, nullable=False)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="queued")
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    model_id: Mapped[str | None] = mapped_column(String(80))
    model_name: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str] = mapped_column(String(16), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    config: Mapped[dict | None] = mapped_column(JSON)
    parent_batch_id: Mapped[int | None] = mapped_column(Integer)
    trigger_reason: Mapped[str | None] = mapped_column(Text)
    triggered_by: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    error: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        UniqueConstraint("paper_id", "batch_no", name="uq_pb_paper_no"),
        # 同一试卷最多一个当前生效批次（SQLite 部分唯一索引）
        Index(
            "uq_pb_current",
            "paper_id",
            unique=True,
            sqlite_where=text("is_current = 1"),
        ),
        Index("idx_pb_paper", "paper_id", "batch_no"),
    )


class QuestionCandidate(Base):
    """候选题（待审）：永不自动进入 questions，只有审核通过才转正。"""

    __tablename__ = "question_candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(
        ForeignKey("exam_papers.id", ondelete="RESTRICT"), nullable=False
    )
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("parse_batches.id", ondelete="RESTRICT"), nullable=False
    )
    batch_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 题面来源
    stem_file_id: Mapped[int | None] = mapped_column(Integer)
    stem_page_no: Mapped[int | None] = mapped_column(Integer)
    # 答案来源（可指向独立答案卷或题目卷答案区）
    answer_file_id: Mapped[int | None] = mapped_column(Integer)
    answer_page_no: Mapped[int | None] = mapped_column(Integer)
    answer_seq: Mapped[str | None] = mapped_column(String(16))
    seq: Mapped[str | None] = mapped_column(String(16))
    subject_id: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(120))
    question_type: Mapped[str] = mapped_column(String(16), default="unknown")
    stem: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[list | None] = mapped_column(JSON)
    answer: Mapped[str | None] = mapped_column(Text)
    answer_origin: Mapped[str] = mapped_column(String(12), default="missing")
    ai_suggested_answer: Mapped[str | None] = mapped_column(Text)
    analysis: Mapped[str | None] = mapped_column(Text)
    analysis_origin: Mapped[str | None] = mapped_column(String(12))
    score: Mapped[float | None] = mapped_column(Float)
    difficulty: Mapped[int | None] = mapped_column(Integer)
    node_ids: Mapped[list | None] = mapped_column(JSON)
    confidence: Mapped[str] = mapped_column(String(8), default="low")
    review_flags: Mapped[list | None] = mapped_column(JSON)
    parsed_snapshot: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    norm_hash: Mapped[str | None] = mapped_column(String(64))
    simhash: Mapped[int | None] = mapped_column(Integer)
    similarity_score: Mapped[float | None] = mapped_column(Float)
    duplicate_question_id: Mapped[int | None] = mapped_column(Integer)
    duplicate_candidate_id: Mapped[int | None] = mapped_column(Integer)
    dup_override_reason: Mapped[str | None] = mapped_column(Text)
    stem_hash: Mapped[str | None] = mapped_column(String(64))
    raw_text: Mapped[str | None] = mapped_column(Text)
    answer_raw_text: Mapped[str | None] = mapped_column(Text)
    approved_question_id: Mapped[int | None] = mapped_column(Integer)
    superseded_by_batch_id: Mapped[int | None] = mapped_column(Integer)
    superseded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    verify_status: Mapped[str] = mapped_column(String(12), default="none")
    reviewed_by: Mapped[int | None] = mapped_column(Integer)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (
        Index("idx_qc_paper", "paper_id", "status"),
        Index("idx_qc_batch", "batch_id", "status"),
        Index("idx_qc_status", "status"),
        Index("idx_qc_hash", "norm_hash"),
        Index("idx_qc_simhash", "simhash"),
        Index("idx_qc_subject", "subject_id"),
        Index("idx_qc_stemhash", "stem_hash"),
        Index("idx_qc_answer_file", "answer_file_id"),
    )


class CandidateRevision(Base):
    """候选题修订/审核审计日志：只增不改、无删除接口。"""

    __tablename__ = "candidate_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey("question_candidates.id", ondelete="RESTRICT"), nullable=False
    )
    paper_id: Mapped[int] = mapped_column(Integer, nullable=False)
    batch_id: Mapped[int | None] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(Integer)
    actor_name: Mapped[str | None] = mapped_column(String(64))
    diff: Mapped[dict | None] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        Index("idx_cr_candidate", "candidate_id", "id"),
        Index("idx_cr_paper", "paper_id"),
        Index("idx_cr_batch", "batch_id"),
    )


class ParseQualityReview(Base):
    """AI 解析抽样核验记录：只增不删。"""

    __tablename__ = "parse_quality_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(Integer, nullable=False)
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey("question_candidates.id", ondelete="RESTRICT"), nullable=False
    )
    question_id: Mapped[int | None] = mapped_column(Integer)
    sample_batch_no: Mapped[str] = mapped_column(String(24), nullable=False)
    sampled_by: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    verdict: Mapped[dict | None] = mapped_column(JSON)
    verifier_id: Mapped[int | None] = mapped_column(Integer)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        UniqueConstraint("candidate_id", "sample_batch_no", name="uq_pqr_candidate_sample"),
        Index("idx_pqr_paper", "paper_id", "status"),
        Index("idx_pqr_candidate", "candidate_id"),
    )


class SyllabusDocument(Base):
    """考试大纲/官方资料（阶段一先建表，上传与提取接口后续阶段提供）。"""

    __tablename__ = "syllabus_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False
    )
    year: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(255))
    storage_backend: Mapped[str] = mapped_column(String(8), default="local")
    storage_key: Mapped[str | None] = mapped_column(String(400))
    mime: Mapped[str | None] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64))
    source_note: Mapped[str | None] = mapped_column(Text)
    source_org: Mapped[str | None] = mapped_column(String(120))
    copyright_status: Mapped[str] = mapped_column(String(16), default="unknown")
    rights_holder: Mapped[str | None] = mapped_column(String(200))
    license_note: Mapped[str | None] = mapped_column(Text)
    content_md: Mapped[str | None] = mapped_column(Text)
    entries: Mapped[list | None] = mapped_column(JSON)
    created_by: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (Index("idx_sd_subject_year", "subject_id", "year"),)
