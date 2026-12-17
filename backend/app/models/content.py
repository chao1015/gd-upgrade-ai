from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Table,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.time import now_utc
from app.db.base import Base, SharedMixin
from app.db.types import UTCDateTime

question_nodes = Table(
    "question_nodes",
    Base.metadata,
    Column("question_id", ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True),
    Column("node_id", ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), primary_key=True),
)


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    code: Mapped[str | None] = mapped_column(String(32))
    color: Mapped[str] = mapped_column(String(16), default="blue")
    exam_weight: Mapped[float] = mapped_column(Float, default=1.0)
    full_score: Mapped[float] = mapped_column(Float, default=100)
    target_score: Mapped[float] = mapped_column(Float, default=0)
    exam_duration_min: Mapped[int] = mapped_column(Integer, default=120)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    nodes: Mapped[list[KnowledgeNode]] = relationship(
        back_populates="subject", cascade="all, delete-orphan", passive_deletes=True
    )


class KnowledgeNode(Base):
    """三级知识树：level 1 模块 / 2 章节 / 3 知识点。"""

    __tablename__ = "knowledge_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE")
    )
    level: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(200))
    code: Mapped[str | None] = mapped_column(String(64))
    importance: Mapped[int] = mapped_column(Integer, default=3)
    mastery: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(16), default="未学习")
    summary: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    subject: Mapped[Subject] = relationship(back_populates="nodes")
    children: Mapped[list[KnowledgeNode]] = relationship(
        back_populates="parent", cascade="all, delete-orphan", passive_deletes=True
    )
    parent: Mapped[KnowledgeNode | None] = relationship(
        back_populates="children", remote_side="KnowledgeNode.id"
    )
    questions: Mapped[list[Question]] = relationship(
        secondary=question_nodes, back_populates="nodes"
    )

    __table_args__ = (
        Index("idx_kp_subject", "subject_id", "level", "sort_order"),
        Index("idx_kp_parent", "parent_id"),
    )


class Question(SharedMixin, Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(16), default="single")
    stem: Mapped[str] = mapped_column(Text)
    options: Mapped[list | None] = mapped_column(JSON)
    answer: Mapped[str] = mapped_column(Text, default="")
    answer_alt: Mapped[str | None] = mapped_column(Text)
    analysis: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(128))
    difficulty: Mapped[int] = mapped_column(Integer, default=3)
    score: Mapped[float] = mapped_column(Float, default=2.0)
    tags: Mapped[list | None] = mapped_column(JSON)
    stem_hash: Mapped[str | None] = mapped_column(String(64))
    # 历年真题资料库（v3）：来源区分与相似度查重字段，全部可空；
    # 历史存量题保持 NULL（未标注），不会被误标为官方真题。
    source_type: Mapped[str | None] = mapped_column(String(16))
    paper_id: Mapped[int | None] = mapped_column(Integer)
    source_year: Mapped[int | None] = mapped_column(Integer)
    norm_hash: Mapped[str | None] = mapped_column(String(64))
    simhash: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    nodes: Mapped[list[KnowledgeNode]] = relationship(
        secondary=question_nodes, back_populates="questions"
    )

    __table_args__ = (
        Index("idx_q_subject", "subject_id", "type", "difficulty"),
        Index("idx_q_hash", "stem_hash"),
        Index("idx_q_source", "source_type", "source_year"),
        Index("idx_q_paper", "paper_id"),
        Index("idx_q_normhash", "norm_hash"),
        Index("idx_q_simhash", "simhash"),
    )


class StudyMaterial(SharedMixin, Base):
    """网盘资料（网盘链接）：管理员维护的全局资料，所有登录账号可读并跳转。

    owner_id 为空 = 管理员创建的全局资料；写接口统一走 require_admin()，
    普通账号只能浏览，不能新增/修改/删除。链接只允许 http/https。
    """

    __tablename__ = "study_materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="其他网盘")
    category: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (Index("idx_material_sort", "sort_order", "id"),)
