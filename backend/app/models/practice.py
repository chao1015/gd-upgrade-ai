from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.time import now_utc
from app.db.base import Base, OwnedMixin
from app.db.types import UTCDateTime


class PracticeSession(OwnedMixin, Base):
    """一次刷题 / 一次考试都是一个 session，靠 mode 区分。"""

    __tablename__ = "practice_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(24), default="practice")
    title: Mapped[str | None] = mapped_column(String(120))
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="SET NULL"))
    config: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="ongoing")
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    correct_count: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[float] = mapped_column(Float, default=0)
    duration_sec: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    items: Mapped[list[PracticeItem]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )


class PracticeItem(OwnedMixin, Base):
    __tablename__ = "practice_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("practice_sessions.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    user_answer: Mapped[str | None] = mapped_column(Text)
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    score_awarded: Mapped[float] = mapped_column(Float, default=0)
    time_spent_ms: Mapped[int] = mapped_column(Integer, default=0)
    answered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ai_comment: Mapped[str | None] = mapped_column(Text)

    session: Mapped[PracticeSession] = relationship(back_populates="items")
    question: Mapped["Question"] = relationship()  # noqa: F821
    code_submission: Mapped[CodeSubmission | None] = relationship(
        back_populates="item", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        Index("idx_pi_session", "session_id", "order_index"),
        Index("idx_pi_question", "question_id"),
    )


class CodeSubmission(OwnedMixin, Base):
    __tablename__ = "code_submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("practice_items.id", ondelete="CASCADE"), nullable=False
    )
    language: Mapped[str] = mapped_column(String(16), default="c")
    code: Mapped[str] = mapped_column(Text, default="")
    compile_ok: Mapped[bool | None] = mapped_column(Boolean)
    compile_output: Mapped[str | None] = mapped_column(Text)
    run_output: Mapped[str | None] = mapped_column(Text)
    cases_result: Mapped[list | None] = mapped_column(JSON)
    passed_count: Mapped[int] = mapped_column(Integer, default=0)
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    item: Mapped[PracticeItem] = relationship(back_populates="code_submission")


class Mistake(OwnedMixin, Base):
    __tablename__ = "mistakes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 多租户：去掉全局 unique，改为 (user_id, question_id) 复合唯一（见 __table_args__）
    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), nullable=False
    )
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_nodes.id", ondelete="SET NULL"))
    last_wrong_answer: Mapped[str | None] = mapped_column(Text)
    error_reason: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="open")
    wrong_count: Mapped[int] = mapped_column(Integer, default=1)
    first_wrong_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    last_wrong_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    note: Mapped[str | None] = mapped_column(Text)

    question: Mapped["Question"] = relationship()  # noqa: F821

    __table_args__ = (
        # 同一道共享题，不同账号各有一条错题记录
        UniqueConstraint("user_id", "question_id", name="uq_mistake_user_question"),
        Index("idx_mistake_status", "status", "subject_id", "last_wrong_at"),
    )


class Exam(OwnedMixin, Base):
    __tablename__ = "exams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    subject_id: Mapped[int | None] = mapped_column(
        ForeignKey("subjects.id", ondelete="SET NULL")
    )
    config: Mapped[dict | None] = mapped_column(JSON)
    total_score: Mapped[float] = mapped_column(Float, default=0)
    duration_min: Mapped[int] = mapped_column(Integer, default=120)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    session_id: Mapped[int | None] = mapped_column(
        ForeignKey("practice_sessions.id", ondelete="SET NULL")
    )
    score: Mapped[float] = mapped_column(Float, default=0)
    report: Mapped[dict | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    questions: Mapped[list[ExamQuestion]] = relationship(
        back_populates="exam", cascade="all, delete-orphan", passive_deletes=True
    )


class ExamQuestion(OwnedMixin, Base):
    __tablename__ = "exam_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exam_id: Mapped[int] = mapped_column(
        ForeignKey("exams.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), nullable=False)
    section: Mapped[str | None] = mapped_column(String(64))
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[float] = mapped_column(Float, default=0)
    user_answer: Mapped[str | None] = mapped_column(Text)
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    score_awarded: Mapped[float] = mapped_column(Float, default=0)

    exam: Mapped[Exam] = relationship(back_populates="questions")
    question: Mapped["Question"] = relationship()  # noqa: F821

    __table_args__ = (Index("idx_eq_exam", "exam_id", "order_index"),)
