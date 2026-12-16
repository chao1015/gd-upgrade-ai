from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

WORD_FIELDS = (
    "word",
    "phonetic",
    "meaning",
    "definition",
    "part_of_speech",
    "example",
    "example_translation",
    "synonyms",
    "antonyms",
    "audio_url",
)

AI_KINDS = ("roots", "mnemonic", "synonyms", "confused", "examples", "quiz", "reinforce")
STUDY_MODES = ("en2zh", "zh2en", "spell", "listen", "card", "random", "mistake")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- 词书 ----------
class BookCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    color: str = "blue"
    source: str | None = None
    sort_order: int = 0


class BookUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    color: str | None = None
    source: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class BookOut(ORMModel):
    id: int
    name: str
    description: str | None = None
    color: str = "blue"
    source: str | None = None
    sort_order: int = 0
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None
    word_count: int = 0
    learned_count: int = 0
    mastered_count: int = 0
    unmastered_count: int = 0
    learning_count: int = 0
    due_count: int = 0
    progress: float = 0.0
    today_new: int = 0
    today_review: int = 0


# ---------- 单词 ----------
class WordCreate(BaseModel):
    book_id: int
    word: str = Field(min_length=1, max_length=120)
    phonetic: str | None = None
    meaning: str | None = None
    definition: str | None = None
    part_of_speech: str | None = None
    example: str | None = None
    example_translation: str | None = None
    synonyms: str | None = None
    antonyms: str | None = None
    audio_url: str | None = None


class WordUpdate(BaseModel):
    word: str | None = Field(default=None, min_length=1, max_length=120)
    phonetic: str | None = None
    meaning: str | None = None
    definition: str | None = None
    part_of_speech: str | None = None
    example: str | None = None
    example_translation: str | None = None
    synonyms: str | None = None
    antonyms: str | None = None
    audio_url: str | None = None


class ProgressOut(ORMModel):
    state: str = "new"
    ease: float = 2.5
    interval_days: float = 0.0
    reps: int = 0
    lapses: int = 0
    correct_count: int = 0
    wrong_count: int = 0
    last_rating: int | None = None
    is_favorite: bool = False
    due_at: datetime | None = None
    last_reviewed_at: datetime | None = None
    mastered_at: datetime | None = None


class WordOut(ORMModel):
    id: int
    book_id: int
    word: str
    word_norm: str = ""
    phonetic: str | None = None
    meaning: str | None = None
    definition: str | None = None
    part_of_speech: str | None = None
    example: str | None = None
    example_translation: str | None = None
    synonyms: str | None = None
    antonyms: str | None = None
    audio_url: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    progress: ProgressOut | None = None
    mistake_count: int = 0


class FavoriteIn(BaseModel):
    is_favorite: bool = True


# ---------- 导入 ----------
class ImportCommitIn(BaseModel):
    token: str
    book_id: int
    mapping: dict[str, Any] = Field(default_factory=dict)
    dedupe: Literal["skip", "update"] = "skip"
    has_header: bool = True


# ---------- 学习 ----------
class StudyQueueIn(BaseModel):
    book_id: int | None = None
    book_ids: list[int] = []
    mode: str = "en2zh"
    count: int = Field(default=20, ge=1, le=200)
    scope: Literal["smart", "review", "new", "all"] = "smart"
    word_ids: list[int] = []


class StudyAnswerIn(BaseModel):
    word_id: int
    mode: str = "en2zh"
    rating: int | None = Field(default=None, ge=0, le=3)
    is_correct: bool | None = None
    user_answer: str | None = None
    response_ms: int = Field(default=0, ge=0)


# ---------- 错词本 ----------
class MistakeCreateIn(BaseModel):
    book_id: int
    word_id: int | None = None
    word: str | None = None
    meaning: str | None = None
    phonetic: str | None = None
    note: str | None = None


class MistakeUpdateIn(BaseModel):
    status: Literal["open", "mastered"] | None = None
    note: str | None = None


class MistakeRetestIn(BaseModel):
    ids: list[int] = []
    word_ids: list[int] = []
    book_id: int | None = None
    count: int = Field(default=20, ge=1, le=200)


# ---------- 设置与 AI ----------
class VocabSettingsIn(BaseModel):
    daily_new: int | None = Field(default=None, ge=0, le=500)
    daily_review: int | None = Field(default=None, ge=0, le=2000)


class AiGenerateIn(BaseModel):
    instruction: str | None = None


class AiNoteCreateIn(BaseModel):
    kind: str = "mnemonic"
    content_md: str = ""


class AiNoteUpdateIn(BaseModel):
    content_md: str
    kind: str | None = None
