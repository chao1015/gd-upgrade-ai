"""英语阅读训练：文章 / 目标词 / 文章单词出现 / 用户阅读进度。

只新增 reading_* 表，不修改 vocab_words / vocab_progress / vocab_mistakes 等任何现有表。
- reading_articles：共享内容（SharedMixin），管理员导入的全局文章所有账号可见。
- reading_article_targets：阶段 2 新增，本篇目标词表（来自训练册 03 节），只存关联与展示信息，
  不复制释义到词库；word_id 指向现有 vocab_words.id（未收录则为空）。
- reading_word_occurrences：文章从属表，通过 article_id 受文章可见性约束，不带归属列。
  word_id 指向现有 vocab_words.id，绝不复制单词/释义。未匹配词 word_id 为空，仅存归一化词形供审核。
- reading_user_progress：个人阅读状态（OwnedMixin），按账号隔离。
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


class ReadingArticle(SharedMixin, Base):
    """阅读文章：正文为 JSON 段落数组，翻译/题目/答案/解析为预留 JSON 字段。"""

    __tablename__ = "reading_articles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    no: Mapped[str | None] = mapped_column(String(32))  # 编号（来自原始资料）
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    topic: Mapped[str | None] = mapped_column(String(120))  # 主题
    difficulty: Mapped[str | None] = mapped_column(String(24))  # 难/中/易
    book_id: Mapped[int] = mapped_column(
        ForeignKey("vocab_books.id", ondelete="RESTRICT"), nullable=False
    )  # 阶段 1 固定绑定考纲词书
    paragraphs_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # 预留只读展示字段：原始资料没有就为空数组/空字符串，系统不生成
    translation_json: Mapped[list | None] = mapped_column(JSON)
    questions_json: Mapped[list | None] = mapped_column(JSON)
    answer_json: Mapped[list | None] = mapped_column(JSON)
    analysis_json: Mapped[list | None] = mapped_column(JSON)
    content_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)  # 查重指纹
    publish_status: Mapped[str] = mapped_column(
        String(16), default="draft"
    )  # draft / published / unpublished
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (
        UniqueConstraint("content_fingerprint", name="uq_reading_article_fingerprint"),
        Index("idx_reading_article_book", "book_id", "publish_status"),
    )


class ReadingArticleTarget(Base):
    """本篇目标词（阶段 2 B+）：用于区分「目标词高亮」与「其他考纲词可点击查词」。

    只存目标词原形、词性、训练册释义与词库关联；不写入 vocab_words。
    """

    __tablename__ = "reading_article_targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("reading_articles.id", ondelete="CASCADE"), nullable=False
    )
    word_id: Mapped[int | None] = mapped_column(
        ForeignKey("vocab_words.id", ondelete="SET NULL"), nullable=True
    )
    word: Mapped[str] = mapped_column(String(120), nullable=False)  # 目标词原形（来自训练册）
    surface_norm: Mapped[str] = mapped_column(String(120), nullable=False)  # 归一化目标词（小写）
    pos: Mapped[str | None] = mapped_column(String(32))  # 词性（训练册）
    meaning: Mapped[str | None] = mapped_column(Text)  # 释义（训练册，只读展示）
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        UniqueConstraint("article_id", "surface_norm", name="uq_reading_target_article_norm"),
        Index("idx_reading_target_article", "article_id"),
        Index("idx_reading_target_word", "word_id"),
    )


class ReadingWordOccurrence(Base):
    """一次单词出现 = 一条记录；同一单词多次出现共享同一个 word_id。

    高亮定位：para_index + start_offset + end_offset（字符级，Python 切片语义）。
    surface_form 是文中实际词形；surface_norm 是归一化词形（未匹配词仅用于后台聚合/审核）。
    word_id 为空表示未匹配或已拒绝关联，前端不高亮。
    """

    __tablename__ = "reading_word_occurrences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("reading_articles.id", ondelete="CASCADE"), nullable=False
    )
    word_id: Mapped[int | None] = mapped_column(
        ForeignKey("vocab_words.id", ondelete="SET NULL"), nullable=True
    )
    surface_form: Mapped[str] = mapped_column(String(120), nullable=False)
    surface_norm: Mapped[str] = mapped_column(String(120), nullable=False)  # 归一化词形（仅聚合/审核）
    para_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    sentence_context: Mapped[str | None] = mapped_column(Text)
    match_method: Mapped[str] = mapped_column(
        String(24), default="none"
    )  # exact / rule / irregular / none（未匹配） / manual（人工确认）
    confidence: Mapped[float] = mapped_column(Float, default=0.0)  # 0~1
    review_status: Mapped[str] = mapped_column(
        String(16), default="auto"
    )  # auto / confirmed / pending / rejected
    candidates_json: Mapped[list | None] = mapped_column(JSON)  # 低置信候选 word_id，供审核
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        Index("idx_reading_occ_article", "article_id", "para_index", "start_offset"),
        Index("idx_reading_occ_word", "word_id"),
        Index("idx_reading_occ_review", "article_id", "review_status"),
    )


class ReadingUserProgress(OwnedMixin, Base):
    """用户阅读状态：每账号每篇文章一条。"""

    __tablename__ = "reading_user_progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("reading_articles.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default="unread"
    )  # unread / reading / read
    last_read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (
        UniqueConstraint("user_id", "article_id", name="uq_reading_progress_user_article"),
        Index("idx_reading_progress_article", "article_id"),
    )
