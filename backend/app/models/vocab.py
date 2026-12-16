"""英语单词学习系统：词书、单词、学习进度、答题日志、错词本、AI 笔记。

与题库数据完全分离：不引用 subjects / questions / mistakes 等任何原有表。
同一英文单词可以存在于不同词书中（按 book_id 隔离），学习记录按词书独立。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import now_utc
from app.db.base import Base, OwnedMixin, SharedMixin
from app.db.types import UTCDateTime


class VocabBook(SharedMixin, Base):
    __tablename__ = "vocab_books"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    color: Mapped[str] = mapped_column(String(16), default="blue")
    source: Mapped[str | None] = mapped_column(String(128))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)


class VocabWord(SharedMixin, Base):
    """单词数据：一条记录只属于一本词书，UNIQUE(book_id, word_norm) 防重复。"""

    __tablename__ = "vocab_words"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_books.id", ondelete="CASCADE"), nullable=False
    )
    word: Mapped[str] = mapped_column(String(120), nullable=False)
    word_norm: Mapped[str] = mapped_column(String(120), nullable=False)
    phonetic: Mapped[str | None] = mapped_column(String(120))
    meaning: Mapped[str | None] = mapped_column(Text)
    definition: Mapped[str | None] = mapped_column(Text)
    part_of_speech: Mapped[str | None] = mapped_column(String(64))
    example: Mapped[str | None] = mapped_column(Text)
    example_translation: Mapped[str | None] = mapped_column(Text)
    synonyms: Mapped[str | None] = mapped_column(Text)
    antonyms: Mapped[str | None] = mapped_column(Text)
    audio_url: Mapped[str | None] = mapped_column(String(300))
    extra: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (
        UniqueConstraint("book_id", "word_norm", name="uq_vocab_book_word"),
        Index("idx_vocab_word_book", "book_id", "id"),
    )


class VocabProgress(OwnedMixin, Base):
    """每本词书内每个单词的 SRS 状态（持久化的复习计划）。"""

    __tablename__ = "vocab_progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_books.id", ondelete="CASCADE"), nullable=False
    )
    word_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_words.id", ondelete="CASCADE"), nullable=False
    )
    state: Mapped[str] = mapped_column(String(16), default="new")  # new/learning/review/mastered
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    interval_days: Mapped[float] = mapped_column(Float, default=0.0)
    reps: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    correct_count: Mapped[int] = mapped_column(Integer, default=0)
    wrong_count: Mapped[int] = mapped_column(Integer, default=0)
    last_rating: Mapped[int | None] = mapped_column(Integer)
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    mastered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (
        UniqueConstraint("book_id", "word_id", name="uq_vocab_progress_word"),
        Index("idx_vocab_progress_due", "book_id", "due_at"),
    )


class VocabReviewLog(OwnedMixin, Base):
    """每次答题的原始记录：统计、连续天数、错词历史的唯一数据源。"""

    __tablename__ = "vocab_review_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_books.id", ondelete="CASCADE"), nullable=False
    )
    word_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_words.id", ondelete="CASCADE"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(24), default="en2zh")
    rating: Mapped[int] = mapped_column(Integer, default=2)
    is_correct: Mapped[bool] = mapped_column(Boolean, default=True)
    user_answer: Mapped[str | None] = mapped_column(Text)
    response_ms: Mapped[int] = mapped_column(Integer, default=0)
    is_new: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        Index("idx_vocab_log_book_time", "book_id", "reviewed_at"),
        Index("idx_vocab_log_word_time", "word_id", "reviewed_at"),
    )


class VocabMistake(OwnedMixin, Base):
    """独立单词错词本：与题库 mistakes 表无关。"""

    __tablename__ = "vocab_mistakes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_books.id", ondelete="CASCADE"), nullable=False
    )
    word_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_words.id", ondelete="CASCADE"), nullable=False
    )
    wrong_count: Mapped[int] = mapped_column(Integer, default=1)
    first_wrong_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    last_wrong_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    source: Mapped[str] = mapped_column(String(16), default="auto")  # auto/manual
    status: Mapped[str] = mapped_column(String(16), default="open")  # open/mastered
    mastered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("book_id", "word_id", name="uq_vocab_mistake_word"),
        Index("idx_vocab_mistake_status", "status", "book_id", "wrong_count"),
    )


class VocabAiNote(OwnedMixin, Base):
    """AI 生成的单词辅助内容，可人工修改后保存。"""

    __tablename__ = "vocab_ai_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    word_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_words.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(24), default="mnemonic")
    content_md: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str | None] = mapped_column(String(64))
    is_edited: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (Index("idx_vocab_ai_word", "word_id", "kind"),)
