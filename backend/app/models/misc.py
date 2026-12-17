from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.time import now_utc
from app.db.base import Base, OwnedMixin, SharedMixin
from app.db.types import UTCDateTime


class AppConfig(Base):
    """全局键值配置：考试日期、每日目标、判分策略等。"""

    __tablename__ = "app_config"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)


class Note(OwnedMixin, Base):
    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="SET NULL"))
    node_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_nodes.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200), default="")
    content_md: Mapped[str] = mapped_column(Text, default="")
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (Index("idx_note_node", "node_id"),)


class AICustomModel(SharedMixin, Base):
    """用户在「设置 → 导入自己的 API」里添加的模型配置。

    密钥不存明文：`api_key_enc` 存的是 secret_store 加密后的信封
    （enc:v1:...），主密钥由 SECRET_KEY 派生，不入库、不下发前端。
    """

    __tablename__ = "ai_custom_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 自定义 id（user-xxxx），用于在模型清单里与 .env 中的 id 区分
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(120), default="")
    provider: Mapped[str] = mapped_column(String(32), default="openai_compatible")
    base_url: Mapped[str] = mapped_column(String(300), default="")
    model: Mapped[str] = mapped_column(String(160), default="")
    api_key_enc: Mapped[str] = mapped_column(Text, default="")
    # 前端展示用的掩码（如 sk-1***abcd），由后端生成，不含明文
    key_masked: Mapped[str] = mapped_column(String(64), default="")
    vision: Mapped[bool] = mapped_column(Boolean, default=False)
    price_in: Mapped[float] = mapped_column(Float, default=0.0)
    price_out: Mapped[float] = mapped_column(Float, default=0.0)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=1800)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    __table_args__ = (Index("idx_ai_custom_slug", "slug"),)


class Attachment(OwnedMixin, Base):
    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(16), default="node")
    owner_id: Mapped[int] = mapped_column(Integer, default=0)
    filename: Mapped[str] = mapped_column(String(200))
    stored_path: Mapped[str] = mapped_column(String(300))
    mime: Mapped[str | None] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (Index("idx_attach_owner", "owner_type", "owner_id"),)


class AIThread(OwnedMixin, Base):
    __tablename__ = "ai_threads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="新对话")
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="SET NULL"))
    node_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_nodes.id", ondelete="SET NULL"))
    context_type: Mapped[str | None] = mapped_column(String(24))
    # 智能解题 / 错题分析 / 图片识题 / 普通对话
    kind: Mapped[str] = mapped_column(String(16), default="solve")
    question_id: Mapped[int | None] = mapped_column(Integer)
    mistake_id: Mapped[int | None] = mapped_column(Integer)
    model_id: Mapped[str | None] = mapped_column(String(64))
    # 题目快照（题干/选项/答案/用户作答/知识点），题目被删也能回溯与继续追问
    context: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, onupdate=now_utc)

    messages: Mapped[list[AIMessage]] = relationship(
        back_populates="thread", cascade="all, delete-orphan", passive_deletes=True
    )


class AIMessage(OwnedMixin, Base):
    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    thread_id: Mapped[int] = mapped_column(
        ForeignKey("ai_threads.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(12), default="user")
    content_md: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str | None] = mapped_column(String(64))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    # 结构化摘要（解析出的 JSON、用量、命中的模型、校验结果等）
    meta: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    thread: Mapped[AIThread] = relationship(back_populates="messages")

    __table_args__ = (Index("idx_msg_thread", "thread_id", "created_at"),)


class AIUsageLog(OwnedMixin, Base):
    """每一次模型调用（含失败与降级尝试）的流水，用于额度控制与费用统计。"""

    __tablename__ = "ai_usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    thread_id: Mapped[int | None] = mapped_column(Integer)
    purpose: Mapped[str] = mapped_column(String(24), default="chat")
    provider: Mapped[str] = mapped_column(String(32), default="")
    model_id: Mapped[str] = mapped_column(String(64), default="")
    model: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(12), default="ok")
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc)

    __table_args__ = (Index("idx_ai_usage_created", "created_at", "purpose"),)


class AccessLog(Base):
    """设备访问流水（只给管理员端的「访问统计」用）。

    只记录识别设备所需的最小信息：时间、设备指纹（IP + 设备签名（OS/机型，不含浏览器）的哈希）、IP、
    User-Agent、接口路径与状态码。不记请求体、回答、口令或任何密钥。
    """

    __tablename__ = "access_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=now_utc, index=True)
    device_id: Mapped[str] = mapped_column(String(16), default="", index=True)
    ip: Mapped[str] = mapped_column(String(64), default="")
    ua: Mapped[str] = mapped_column(String(400), default="")
    path: Mapped[str] = mapped_column(String(160), default="")
    status: Mapped[int] = mapped_column(Integer, default=200)

    __table_args__ = (Index("idx_access_ts_device", "ts", "device_id"),)
