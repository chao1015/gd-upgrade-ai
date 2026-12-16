from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class QuestionDraftIn(BaseModel):
    """图片识题 / 临时题目的题面快照（不强制入库）。"""

    type: str = "single"
    stem: str = Field(min_length=1, max_length=6000)
    options: list[dict[str, Any]] | None = None
    answer: str | None = Field(default=None, max_length=2000)
    analysis: str | None = Field(default=None, max_length=8000)
    source: str | None = Field(default=None, max_length=128)
    subject_id: int | None = None
    node_ids: list[int] | None = None


class SolveIn(BaseModel):
    question_id: int | None = None
    question: QuestionDraftIn | None = None
    subject_id: int | None = None
    user_answer: str | None = Field(default=None, max_length=4000)
    model: str | None = Field(default=None, max_length=64)


class AskIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    model: str | None = Field(default=None, max_length=64)


class MistakeAnalysisIn(BaseModel):
    mistake_id: int
    model: str | None = Field(default=None, max_length=64)


class AISettingsIn(BaseModel):
    default_model: str | None = None
    fallback_models: list[str] | None = None
    vision_model: str | None = None
    daily_token_limit: int | None = Field(default=None, ge=0, le=100_000_000)
    daily_cost_limit: float | None = Field(default=None, ge=0, le=1_000_000)


class CustomModelIn(BaseModel):
    """用户在网页里自行导入的 API 配置。"""

    label: str = Field(default="", max_length=120)
    provider: str = Field(default="openai_compatible", max_length=32)
    base_url: str = Field(min_length=1, max_length=300)
    model: str = Field(min_length=1, max_length=160)
    api_key: str = Field(min_length=1, max_length=400)
    vision: bool = False
    price_in: float = Field(default=0, ge=0, le=1000)
    price_out: float = Field(default=0, ge=0, le=1000)
    max_output_tokens: int | None = Field(default=None, ge=256, le=100_000)


class CustomModelPatch(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    provider: str | None = Field(default=None, max_length=32)
    base_url: str | None = Field(default=None, max_length=300)
    model: str | None = Field(default=None, max_length=160)
    api_key: str | None = Field(default=None, max_length=400)
    vision: bool | None = None
    price_in: float | None = Field(default=None, ge=0, le=1000)
    price_out: float | None = Field(default=None, ge=0, le=1000)
    max_output_tokens: int | None = Field(default=None, ge=256, le=100_000)
    enabled: bool | None = None


class OCRDraft(BaseModel):
    stem: str = ""
    type: str = "unknown"
    options: list[dict[str, Any]] = []
    answer: str | None = None
    analysis: str | None = None
    subject_guess: str = "unknown"
    raw_text: str = ""
    confidence: Literal["high", "medium", "low"] = "low"
    caveats: list[str] = []
