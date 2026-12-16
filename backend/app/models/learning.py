from __future__ import annotations

from datetime import datetime

from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.time import now_utc
from app.db.base import Base, OwnedMixin
from app.db.types import UTCDateTime


class ReviewItem(OwnedMixin, Base):
    """间隔重复队列。item_type=kp 指向知识点，=mistake 指向错题。"""

    __tablename__ = "review_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_type: Mapped[str] = mapped_column(String(12), nullable=False)
    ref_id: Mapped[int] = mapped_column(Integer, nullable=False)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False
    )
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    interval_days: Mapped[float] = mapped_column(Float, default=0)
    reps: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    last_rating: Mapped[int | None] = mapped_column(Integer)
    last_reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    state: Mapped[str] = mapped_column(String(16), default="new")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (
        # 多租户：同一知识点/错题，不同账号各有一条复习项
        UniqueConstraint("user_id", "item_type", "ref_id", name="uq_review_ref"),
        Index("idx_review_due", "due_at", "subject_id"),
    )


class ReviewLog(OwnedMixin, Base):
    __tablename__ = "review_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_item_id: Mapped[int] = mapped_column(
        ForeignKey("review_items.id", ondelete="CASCADE"), nullable=False
    )
    rating: Mapped[int] = mapped_column(Integer, default=2)
    prev_interval: Mapped[float] = mapped_column(Float, default=0)
    new_interval: Mapped[float] = mapped_column(Float, default=0)
    prev_ease: Mapped[float] = mapped_column(Float, default=2.5)
    new_ease: Mapped[float] = mapped_column(Float, default=2.5)
    reviewed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (Index("idx_reviewlog_item", "review_item_id", "reviewed_at"),)


class StudySession(OwnedMixin, Base):
    """学习时长唯一来源。source=manual 视为补记，统计时可区分。"""

    __tablename__ = "study_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="SET NULL"))
    node_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_nodes.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(16), default="timer")
    duration_sec: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    ended_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("idx_study_started", "started_at", "subject_id"),
        Index("idx_study_ended", "ended_at", "subject_id"),
    )


class Plan(OwnedMixin, Base):
    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    period_type: Mapped[str] = mapped_column(String(12), default="week")
    start_date: Mapped[str] = mapped_column(String(10))
    end_date: Mapped[str] = mapped_column(String(10))
    generated_by: Mapped[str] = mapped_column(String(12), default="auto")
    algo_version: Mapped[str | None] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    tasks: Mapped[list[PlanTask]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", passive_deletes=True
    )


class PlanTask(OwnedMixin, Base):
    __tablename__ = "plan_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"))
    plan_date: Mapped[str] = mapped_column(String(10))
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="SET NULL"))
    node_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_nodes.id", ondelete="SET NULL"))
    task_type: Mapped[str] = mapped_column(String(16), default="learn")
    title: Mapped[str] = mapped_column(String(200), default="")
    target_minutes: Mapped[int] = mapped_column(Integer, default=0)
    target_count: Mapped[int] = mapped_column(Integer, default=0)
    actual_minutes: Mapped[int] = mapped_column(Integer, default=0)
    actual_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    priority: Mapped[float] = mapped_column(Float, default=0)
    carry_over_from: Mapped[str | None] = mapped_column(String(10))
    note: Mapped[str | None] = mapped_column(Text)
    # 点了"开始"就有值，完成时按真实耗时结算，而不是拿预计时长糊弄统计
    timer_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    plan: Mapped[Plan | None] = relationship(back_populates="tasks")

    __table_args__ = (Index("idx_task_date", "plan_date", "status"),)


class NodeProgress(OwnedMixin, Base):
    """按账号隔离的知识点掌握度。

    知识点树本身是管理员维护的全局内容，但"我掌握到什么程度"是个人数据，
    不能写回全局节点（否则一个用户答题会改变另一个用户的进度）。
    """

    __tablename__ = "node_progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False
    )
    mastery: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(16), default="未学习")

    __table_args__ = (
        UniqueConstraint("user_id", "node_id", name="uq_node_progress_user_node"),
        Index("idx_node_progress_user", "user_id"),
    )
