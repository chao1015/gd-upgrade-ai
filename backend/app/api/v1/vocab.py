"""英语单词智能学习系统：词书 / 单词 / 导入导出 / 背单词 / 错词本 / AI 助手 / 统计。"""

from __future__ import annotations

import random
import secrets
import time as time_module
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import now_utc
from app.core import tenancy
from app.db.session import get_db
from app.models import (
    AppConfig,
    VocabAiNote,
    VocabBook,
    VocabMistake,
    VocabProgress,
    VocabReviewLog,
    VocabWord,
)
from app.schemas.vocab import (
    AI_KINDS,
    STUDY_MODES,
    AiGenerateIn,
    AiNoteCreateIn,
    AiNoteUpdateIn,
    BookCreate,
    BookUpdate,
    FavoriteIn,
    ImportCommitIn,
    MistakeCreateIn,
    MistakeRetestIn,
    MistakeUpdateIn,
    StudyAnswerIn,
    StudyQueueIn,
    VocabSettingsIn,
    WordCreate,
    WordUpdate,
)
from app.services import ai as ai_service
from app.services import vocab_import as vimp
from app.services import vocab_srs as srs

router = APIRouter(prefix="/vocab", tags=["vocab"])

DEFAULT_SETTINGS = {"daily_new": 20, "daily_review": 50}
AUTO_MODES = ("en2zh", "zh2en", "spell", "listen")
MAX_PREVIEW_ROWS = 100000
PREVIEW_TTL_SEC = 1800
_PREVIEWS: dict[str, dict[str, Any]] = {}


# ================================================================ 时间与公共工具


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _local_day_start(day: date | None = None) -> datetime:
    d = day or datetime.now().date()
    return datetime.combine(d, time.min).astimezone().astimezone(timezone.utc)


def _local_today() -> date:
    return datetime.now().date()


def _get_settings(db: Session) -> dict[str, int]:
    row = db.get(AppConfig, "vocab")
    val = row.value if row and isinstance(row.value, dict) else {}
    try:
        daily_new = int(val.get("daily_new", DEFAULT_SETTINGS["daily_new"]))
    except (TypeError, ValueError):
        daily_new = DEFAULT_SETTINGS["daily_new"]
    try:
        daily_review = int(val.get("daily_review", DEFAULT_SETTINGS["daily_review"]))
    except (TypeError, ValueError):
        daily_review = DEFAULT_SETTINGS["daily_review"]
    return {"daily_new": max(0, daily_new), "daily_review": max(0, daily_review)}


def _save_settings(db: Session, patch: VocabSettingsIn) -> dict[str, int]:
    current = _get_settings(db)
    if patch.daily_new is not None:
        current["daily_new"] = int(patch.daily_new)
    if patch.daily_review is not None:
        current["daily_review"] = int(patch.daily_review)
    row = db.get(AppConfig, "vocab")
    if row:
        row.value = current
    else:
        db.add(AppConfig(key="vocab", value=current))
    db.commit()
    return current


def _book_or_404(db: Session, book_id: int) -> VocabBook:
    book = db.get(VocabBook, book_id)
    if not book:
        raise HTTPException(404, "词书不存在")
    return book


def _word_or_404(db: Session, word_id: int) -> VocabWord:
    word = db.get(VocabWord, word_id)
    if not word:
        raise HTTPException(404, "单词不存在")
    return word


def _progress_dict(p: VocabProgress | None) -> dict[str, Any]:
    if p is None:
        return {
            "state": "new",
            "ease": 2.5,
            "interval_days": 0.0,
            "reps": 0,
            "lapses": 0,
            "correct_count": 0,
            "wrong_count": 0,
            "last_rating": None,
            "is_favorite": False,
            "due_at": None,
            "last_reviewed_at": None,
            "mastered_at": None,
        }
    return {
        "state": p.state,
        "ease": p.ease,
        "interval_days": p.interval_days,
        "reps": p.reps,
        "lapses": p.lapses,
        "correct_count": p.correct_count,
        "wrong_count": p.wrong_count,
        "last_rating": p.last_rating,
        "is_favorite": p.is_favorite,
        "due_at": _iso(p.due_at),
        "last_reviewed_at": _iso(p.last_reviewed_at),
        "mastered_at": _iso(p.mastered_at),
    }


def _word_dict(
    w: VocabWord,
    progress: VocabProgress | None = None,
    mistake_count: int = 0,
    book_name: str | None = None,
) -> dict[str, Any]:
    return {
        "id": w.id,
        "book_id": w.book_id,
        "book_name": book_name,
        "word": w.word,
        "word_norm": w.word_norm,
        "phonetic": w.phonetic,
        "meaning": w.meaning,
        "definition": w.definition,
        "part_of_speech": w.part_of_speech,
        "example": w.example,
        "example_translation": w.example_translation,
        "synonyms": w.synonyms,
        "antonyms": w.antonyms,
        "audio_url": w.audio_url,
        "created_at": _iso(w.created_at),
        "updated_at": _iso(w.updated_at),
        "progress": _progress_dict(progress),
        "mistake_count": int(mistake_count or 0),
    }


def _ensure_progress(db: Session, word: VocabWord) -> VocabProgress:
    p = db.scalar(
        select(VocabProgress).where(
            VocabProgress.book_id == word.book_id, VocabProgress.word_id == word.id
        )
    )
    if p is None:
        p = VocabProgress(book_id=word.book_id, word_id=word.id)
        db.add(p)
        db.flush()
    return p


def _today_counts(db: Session, book_ids: list[int] | None = None) -> tuple[int, int]:
    """全天新学 / 复习数（按本地日界）。book_ids 为空表示全库。"""
    start = _local_day_start()
    stmt = select(
        func.coalesce(func.sum(case((VocabReviewLog.is_new.is_(True), 1), else_=0)), 0),
        func.coalesce(func.sum(case((VocabReviewLog.is_new.is_(False), 1), else_=0)), 0),
    ).where(VocabReviewLog.reviewed_at >= start)
    if book_ids:
        stmt = stmt.where(VocabReviewLog.book_id.in_(book_ids))
    new_cnt, review_cnt = db.execute(stmt).one()
    return int(new_cnt or 0), int(review_cnt or 0)


def _resolve_book_ids(
    db: Session, book_id: int | None = None, book_ids: list[int] | None = None
) -> list[int]:
    if book_ids:
        ids = sorted({int(x) for x in book_ids if x})
        if ids:
            return ids
    if book_id:
        return [int(book_id)]
    return [int(x) for x in db.scalars(select(VocabBook.id).order_by(VocabBook.id)).all()]


def _book_stats(db: Session, books: list[VocabBook]) -> list[dict[str, Any]]:
    if not books:
        return []
    ids = [b.id for b in books]
    now = now_utc()
    word_counts = dict(
        db.execute(
            select(VocabWord.book_id, func.count())
            .where(VocabWord.book_id.in_(ids))
            .group_by(VocabWord.book_id)
        ).all()
    )
    prog_rows = db.execute(
        select(
            VocabProgress.book_id,
            func.count(),
            func.coalesce(
                func.sum(case((VocabProgress.last_reviewed_at.is_not(None), 1), else_=0)), 0
            ),
            func.coalesce(func.sum(case((VocabProgress.state == "mastered", 1), else_=0)), 0),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (VocabProgress.last_reviewed_at.is_not(None))
                            & (VocabProgress.due_at.is_not(None))
                            & (VocabProgress.due_at <= now),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
        )
        .where(VocabProgress.book_id.in_(ids))
        .group_by(VocabProgress.book_id)
    ).all()
    prog_map = {
        r[0]: {"learned": int(r[2] or 0), "mastered": int(r[3] or 0), "due": int(r[4] or 0)}
        for r in prog_rows
    }
    today_start = _local_day_start()
    today_rows = db.execute(
        select(
            VocabReviewLog.book_id,
            func.coalesce(func.sum(case((VocabReviewLog.is_new.is_(True), 1), else_=0)), 0),
            func.coalesce(func.sum(case((VocabReviewLog.is_new.is_(False), 1), else_=0)), 0),
        )
        .where(VocabReviewLog.reviewed_at >= today_start, VocabReviewLog.book_id.in_(ids))
        .group_by(VocabReviewLog.book_id)
    ).all()
    today_map = {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in today_rows}

    out = []
    for b in books:
        wc = int(word_counts.get(b.id, 0))
        ps = prog_map.get(b.id, {"learned": 0, "mastered": 0, "due": 0})
        tn, tr = today_map.get(b.id, (0, 0))
        out.append(
            {
                "id": b.id,
                "name": b.name,
                "description": b.description,
                "color": b.color,
                "source": b.source,
                "sort_order": b.sort_order,
                "is_active": b.is_active,
                "created_at": _iso(b.created_at),
                "updated_at": _iso(b.updated_at),
                "word_count": wc,
                "learned_count": ps["learned"],
                "mastered_count": ps["mastered"],
                "unmastered_count": max(0, wc - ps["mastered"]),
                "learning_count": max(0, ps["learned"] - ps["mastered"]),
                "due_count": ps["due"],
                "progress": round(ps["mastered"] / wc, 4) if wc else 0.0,
                "today_new": tn,
                "today_review": tr,
            }
        )
    return out


# ================================================================ 词书


@router.get("/books")
def list_books(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    books = list(
        db.scalars(select(VocabBook).order_by(VocabBook.sort_order, VocabBook.id)).all()
    )
    return _book_stats(db, books)


@router.post("/books", status_code=201)
def create_book(payload: BookCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(400, "词书名称不能为空")
    dup = db.scalar(select(VocabBook).where(func.lower(VocabBook.name) == name.lower()))
    if dup:
        raise HTTPException(409, "已存在同名词书")
    book = VocabBook(
        name=name,
        description=(payload.description or "").strip() or None,
        color=payload.color or "blue",
        source=(payload.source or "").strip() or None,
        sort_order=payload.sort_order,
    )
    db.add(book)
    db.commit()
    db.refresh(book)
    return _book_stats(db, [book])[0]


@router.get("/books/{book_id}")
def get_book(book_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    book = _book_or_404(db, book_id)
    return _book_stats(db, [book])[0]


@router.patch("/books/{book_id}")
def update_book(book_id: int, payload: BookUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    book = _book_or_404(db, book_id)
    tenancy.require_shared_owner(book)
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        name = str(data["name"]).strip()
        if not name:
            raise HTTPException(400, "词书名称不能为空")
        dup = db.scalar(
            select(VocabBook).where(
                func.lower(VocabBook.name) == name.lower(), VocabBook.id != book.id
            )
        )
        if dup:
            raise HTTPException(409, "已存在同名词书")
        book.name = name
    for key in ("description", "color", "source", "sort_order", "is_active"):
        if key in data:
            val = data[key]
            if key in ("description", "source") and isinstance(val, str):
                val = val.strip() or None
            setattr(book, key, val)
    db.commit()
    db.refresh(book)
    return _book_stats(db, [book])[0]


@router.delete("/books/{book_id}")
def delete_book(book_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    book = _book_or_404(db, book_id)
    tenancy.require_shared_owner(book)
    # 显式逐表删除，避免依赖不同 SQLite 连接是否开启外键级联
    word_ids = select(VocabWord.id).where(VocabWord.book_id == book_id).scalar_subquery()
    db.execute(VocabAiNote.__table__.delete().where(VocabAiNote.word_id.in_(word_ids)))
    db.execute(VocabReviewLog.__table__.delete().where(VocabReviewLog.book_id == book_id))
    db.execute(VocabMistake.__table__.delete().where(VocabMistake.book_id == book_id))
    db.execute(VocabProgress.__table__.delete().where(VocabProgress.book_id == book_id))
    db.execute(VocabWord.__table__.delete().where(VocabWord.book_id == book_id))
    db.delete(book)
    db.commit()
    return {"deleted": True}


# ================================================================ 单词


@router.get("/books/{book_id}/words")
def list_words(
    book_id: int,
    keyword: str | None = None,
    status: str | None = Query("all"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    sort: str = Query("added"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _book_or_404(db, book_id)
    now = now_utc()
    stmt = (
        select(VocabWord, VocabProgress)
        .outerjoin(
            VocabProgress,
            (VocabProgress.word_id == VocabWord.id) & (VocabProgress.book_id == VocabWord.book_id),
        )
        .where(VocabWord.book_id == book_id)
    )
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(
            or_(
                VocabWord.word.ilike(kw),
                func.coalesce(VocabWord.meaning, "").ilike(kw),
                func.coalesce(VocabWord.definition, "").ilike(kw),
            )
        )
    if status == "new":
        stmt = stmt.where(VocabProgress.last_reviewed_at.is_(None))
    elif status == "learning":
        stmt = stmt.where(VocabProgress.state == "learning")
    elif status == "review":
        stmt = stmt.where(VocabProgress.state == "review")
    elif status == "mastered":
        stmt = stmt.where(VocabProgress.state == "mastered")
    elif status == "learned":
        stmt = stmt.where(VocabProgress.last_reviewed_at.is_not(None))
    elif status == "due":
        stmt = stmt.where(
            VocabProgress.last_reviewed_at.is_not(None),
            VocabProgress.due_at.is_not(None),
            VocabProgress.due_at <= now,
        )
    elif status == "favorite":
        stmt = stmt.where(VocabProgress.is_favorite.is_(True))

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    if sort == "alphabet":
        stmt = stmt.order_by(VocabWord.word_norm.asc(), VocabWord.id.asc())
    elif sort == "due":
        stmt = stmt.order_by(VocabProgress.due_at.asc().nulls_last(), VocabWord.id.asc())
    else:
        stmt = stmt.order_by(VocabWord.id.asc())
    rows = db.execute(stmt.offset((page - 1) * size).limit(size)).all()
    word_ids = [w.id for w, _ in rows]
    mistake_map: dict[int, int] = {}
    if word_ids:
        mistake_map = dict(
            db.execute(
                select(VocabMistake.word_id, VocabMistake.wrong_count).where(
                    VocabMistake.word_id.in_(word_ids)
                )
            ).all()
        )
    items = [
        _word_dict(w, p, mistake_map.get(w.id, 0)) for w, p in rows
    ]
    return {"total": total, "page": page, "size": size, "items": items}


@router.get("/words/{word_id}")
def get_word(word_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """只读查词：复用词库数据与当前账号进度，供阅读弹窗点击查词。不复制释义、不新建词、不建进度。"""
    w = _word_or_404(db, word_id)
    progress = db.scalar(
        select(VocabProgress).where(
            VocabProgress.word_id == word_id, VocabProgress.book_id == w.book_id
        )
    )
    book = db.get(VocabBook, w.book_id)
    mistake_count = int(
        db.scalar(
            select(func.count()).select_from(VocabMistake).where(VocabMistake.word_id == word_id)
        )
        or 0
    )
    return _word_dict(w, progress, mistake_count, book.name if book else None)


@router.post("/words", status_code=201)
def create_word(payload: WordCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    book = _book_or_404(db, payload.book_id)
    tenancy.require_shared_owner(book)  # 管理员的全局词书普通账号只能读，不能往里加词
    word_text = " ".join(payload.word.split())
    if not word_text or len(word_text) > 120:
        raise HTTPException(400, "单词不能为空且不超过 120 字符")
    norm = vimp.normalize_word(word_text)
    dup = db.scalar(
        select(VocabWord).where(
            VocabWord.book_id == payload.book_id, VocabWord.word_norm == norm
        )
    )
    if dup:
        raise HTTPException(409, f"该词书中已存在单词「{word_text}」")
    w = VocabWord(
        book_id=payload.book_id,
        word=word_text,
        word_norm=norm,
        phonetic=(payload.phonetic or "").strip() or None,
        meaning=(payload.meaning or "").strip() or None,
        definition=(payload.definition or "").strip() or None,
        part_of_speech=(payload.part_of_speech or "").strip() or None,
        example=(payload.example or "").strip() or None,
        example_translation=(payload.example_translation or "").strip() or None,
        synonyms=(payload.synonyms or "").strip() or None,
        antonyms=(payload.antonyms or "").strip() or None,
        audio_url=(payload.audio_url or "").strip() or None,
    )
    db.add(w)
    db.commit()
    db.refresh(w)
    return _word_dict(w)


@router.patch("/words/{word_id}")
def update_word(word_id: int, payload: WordUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    w = _word_or_404(db, word_id)
    tenancy.require_shared_owner(w)
    data = payload.model_dump(exclude_unset=True)
    if "word" in data and data["word"] is not None:
        word_text = " ".join(str(data["word"]).split())
        if not word_text or len(word_text) > 120:
            raise HTTPException(400, "单词不能为空且不超过 120 字符")
        norm = vimp.normalize_word(word_text)
        dup = db.scalar(
            select(VocabWord).where(
                VocabWord.book_id == w.book_id,
                VocabWord.word_norm == norm,
                VocabWord.id != w.id,
            )
        )
        if dup:
            raise HTTPException(409, f"该词书中已存在单词「{word_text}」")
        w.word = word_text
        w.word_norm = norm
    for key in (
        "phonetic", "meaning", "definition", "part_of_speech", "example",
        "example_translation", "synonyms", "antonyms", "audio_url",
    ):
        if key in data:
            val = data[key]
            setattr(w, key, (str(val).strip() or None) if val is not None else None)
    db.commit()
    db.refresh(w)
    p = db.scalar(select(VocabProgress).where(VocabProgress.word_id == w.id))
    return _word_dict(w, p)


@router.delete("/words/{word_id}")
def delete_word(word_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    w = _word_or_404(db, word_id)
    tenancy.require_shared_owner(w)
    db.execute(VocabAiNote.__table__.delete().where(VocabAiNote.word_id == word_id))
    db.execute(VocabReviewLog.__table__.delete().where(VocabReviewLog.word_id == word_id))
    db.execute(VocabMistake.__table__.delete().where(VocabMistake.word_id == word_id))
    db.execute(VocabProgress.__table__.delete().where(VocabProgress.word_id == word_id))
    db.delete(w)
    db.commit()
    return {"deleted": True}


@router.post("/words/{word_id}/favorite")
def toggle_favorite(word_id: int, payload: FavoriteIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    w = _word_or_404(db, word_id)
    p = _ensure_progress(db, w)
    p.is_favorite = bool(payload.is_favorite)
    db.commit()
    db.refresh(p)
    return _progress_dict(p)


# ================================================================ 导入 / 导出


def _purge_previews() -> None:
    cutoff = time_module.time() - PREVIEW_TTL_SEC
    stale = [k for k, v in _PREVIEWS.items() if v["created_at"] < cutoff]
    for k in stale:
        _PREVIEWS.pop(k, None)
    while len(_PREVIEWS) > 30:
        oldest = min(_PREVIEWS, key=lambda k: _PREVIEWS[k]["created_at"])
        _PREVIEWS.pop(oldest, None)


@router.get("/import/template")
def import_template(format: str = Query("csv")) -> Response:
    fmt = format.lower()
    if fmt not in ("csv", "xlsx"):
        raise HTTPException(400, "模板只支持 csv 或 xlsx")
    content, media, filename = vimp.build_template(fmt)
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/import/preview")
async def import_preview(
    file: UploadFile = File(...),
    book_id: int | None = Query(None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if book_id:
        _book_or_404(db, book_id)
    content = await file.read()
    limit = max(settings.max_upload_mb, 20) * 1024 * 1024
    if len(content) > limit:
        raise HTTPException(413, f"文件超过 {limit // 1024 // 1024}MB 上限")
    if not content:
        raise HTTPException(400, "文件是空的")
    filename = file.filename or "upload.txt"
    try:
        parsed = vimp.parse_bytes(filename, content)
    except vimp.ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc

    # 校验与重复统计
    seen: set[str] = set()
    dup_in_file = 0
    invalid: list[dict[str, Any]] = []
    for idx, row in enumerate(parsed.rows):
        rec, err = vimp.build_record(row, parsed.mapping)
        if err:
            if len(invalid) < 30:
                invalid.append({"row": idx + 1, "reason": err})
            continue
        norm = vimp.normalize_word(rec["word"])
        if norm in seen:
            dup_in_file += 1
        else:
            seen.add(norm)
    dup_existing = 0
    if book_id and seen:
        norms = list(seen)
        for i in range(0, len(norms), 500):
            chunk = norms[i : i + 500]
            cnt = db.scalar(
                select(func.count())
                .select_from(VocabWord)
                .where(VocabWord.book_id == book_id, VocabWord.word_norm.in_(chunk))
            ) or 0
            dup_existing += int(cnt)

    _purge_previews()
    token = secrets.token_urlsafe(16)
    _PREVIEWS[token] = {
        "created_at": time_module.time(),
        "filename": filename,
        "format": parsed.format,
        "headers": parsed.headers,
        "rows": parsed.rows,
        "has_header": parsed.has_header,
        "mapping": parsed.mapping,
        "total_rows": parsed.total_rows,
    }
    return {
        "token": token,
        "filename": filename,
        "format": parsed.format,
        "size": len(content),
        "total_rows": parsed.total_rows,
        "has_header": parsed.has_header,
        "headers": parsed.headers,
        "columns": [
            {"index": i, "name": h, "label": f"{h}（第{i + 1}列）"}
            for i, h in enumerate(parsed.headers)
        ],
        "mapping": {f: parsed.mapping.get(f) for f in vimp.WORD_FIELDS},
        "field_labels": vimp.FIELD_LABELS,
        "sample": parsed.rows[:50],
        "duplicate_in_file": dup_in_file,
        "duplicate_existing": dup_existing,
        "invalid": invalid,
        "notes": parsed.notes,
    }


@router.post("/import/commit")
def import_commit(payload: ImportCommitIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    book = _book_or_404(db, payload.book_id)
    tenancy.require_shared_owner(book)  # 全局词书普通账号只读
    preview = _PREVIEWS.get(payload.token)
    if not preview:
        raise HTTPException(400, "预览已过期，请重新上传文件")
    if time_module.time() - preview["created_at"] > PREVIEW_TTL_SEC:
        _PREVIEWS.pop(payload.token, None)
        raise HTTPException(400, "预览已过期，请重新上传文件")

    mapping: dict[str, Any] = {
        f: (payload.mapping.get(f) if payload.mapping.get(f) not in ("", "null", None) else None)
        for f in vimp.WORD_FIELDS
    }
    if mapping.get("word") is None:
        raise HTTPException(400, "请先为「英文单词」选择对应的列")
    try:
        int(mapping["word"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "字段映射不合法") from exc

    rows: list[list[str]] = preview["rows"]
    created = updated = skipped = failed = 0
    dup_in_file = 0
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    valid: list[tuple[int, dict[str, str], str]] = []
    for idx, row in enumerate(rows):
        rec, err = vimp.build_record(row, mapping)
        if err:
            failed += 1
            if len(errors) < 100:
                errors.append({"row": idx + 1, "word": "", "reason": err})
            continue
        norm = vimp.normalize_word(rec["word"])
        if norm in seen:
            dup_in_file += 1
            skipped += 1
            if len(errors) < 100:
                errors.append(
                    {"row": idx + 1, "word": rec["word"], "reason": "文件内重复单词，已跳过"}
                )
            continue
        seen.add(norm)
        valid.append((idx + 1, rec, norm))

    # 分批查已有词，避免一次查询参数过多
    existing_map: dict[str, VocabWord] = {}
    by_norm = {norm: (row_no, rec) for row_no, rec, norm in valid}
    norms = list(by_norm.keys())
    for i in range(0, len(norms), 500):
        chunk = norms[i : i + 500]
        for w in db.scalars(
            select(VocabWord).where(
                VocabWord.book_id == payload.book_id, VocabWord.word_norm.in_(chunk)
            )
        ).all():
            existing_map[w.word_norm] = w

    for row_no, rec, norm in valid:
        current = existing_map.get(norm)
        if current is not None:
            if payload.dedupe == "skip":
                skipped += 1
                if len(errors) < 100:
                    errors.append(
                        {"row": row_no, "word": rec["word"], "reason": "词书中已存在该单词，已跳过"}
                    )
                continue
            changed = False
            for f in vimp.WORD_FIELDS:
                if f == "word":
                    continue
                val = rec.get(f, "")
                if val and getattr(current, f) != val:
                    setattr(current, f, val)
                    changed = True
            if changed:
                updated += 1
            else:
                skipped += 1
            continue
        w = VocabWord(
            book_id=payload.book_id,
            word=rec["word"],
            word_norm=norm,
            **{
                f: (rec.get(f) or None)
                for f in vimp.WORD_FIELDS
                if f != "word"
            },
        )
        db.add(w)
        existing_map[norm] = w
        created += 1

    db.commit()
    _PREVIEWS.pop(payload.token, None)
    return {
        "book_id": payload.book_id,
        "total": len(rows),
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "duplicate_in_file": dup_in_file,
        "errors": errors,
    }


@router.get("/books/{book_id}/export")
def export_words(book_id: int, format: str = Query("csv"), db: Session = Depends(get_db)) -> Response:
    book = _book_or_404(db, book_id)
    fmt = format.lower()
    if fmt not in ("csv", "xlsx"):
        raise HTTPException(400, "导出只支持 csv 或 xlsx")
    words = list(
        db.scalars(select(VocabWord).where(VocabWord.book_id == book_id).order_by(VocabWord.id)).all()
    )
    if fmt == "xlsx":
        content = vimp.words_to_xlsx(words)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = vimp.words_to_csv(words)
        media = "text/csv; charset=utf-8"
    filename = f"{book.name}_单词表.{fmt}"
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


# ================================================================ 学习队列


def _correct_text(word: VocabWord, mode: str) -> str:
    if mode == "en2zh":
        return (word.meaning or word.definition or "").strip() or "（暂无释义）"
    if mode in ("zh2en", "listen", "spell", "card"):
        return word.word
    return word.meaning or word.word


def _build_options(db: Session, target: VocabWord, kind: str, book_ids: list[int]) -> list[dict[str, str]]:
    """kind='meaning' 生成中文释义干扰项；kind='word' 生成英文单词干扰项。"""
    if kind == "meaning":
        correct = (target.meaning or target.definition or "").strip()
        col_a = VocabWord.meaning
        col_b = VocabWord.definition
        target_skip = lambda v: v.strip().lower() == correct.lower() or not v.strip()  # noqa: E731
    else:
        correct = target.word.strip()
        col_a = VocabWord.word
        col_b = VocabWord.word
        target_skip = lambda v: v.strip().lower() == correct.lower() or not v.strip()  # noqa: E731

    def collect(restrict_books: bool, limit: int = 80) -> list[str]:
        stmt = (
            select(VocabWord.id, col_a, col_b)
            .where(VocabWord.id != target.id)
            .order_by(func.random())
            .limit(limit)
        )
        if restrict_books and book_ids:
            stmt = stmt.where(VocabWord.book_id.in_(book_ids))
        found: list[str] = []
        for _, a, b in db.execute(stmt).all():
            for val in (a, b):
                if val and not target_skip(val):
                    text = val.strip()
                    if text not in found:
                        found.append(text)
                        break
            if len(found) >= 12:
                break
        return found

    pool = collect(True)
    if len(pool) < 3:
        extra = collect(False)
        for text in extra:
            if text not in pool:
                pool.append(text)
            if len(pool) >= 12:
                break
    if not correct:
        correct = "（暂无释义）" if kind == "meaning" else target.word
    random.shuffle(pool)
    distractors = pool[:3]
    filler = ["以上均不正确", "以上都不对", "暂无其他选项"]
    fi = 0
    while len(distractors) < 3:
        cand = filler[fi % len(filler)]
        fi += 1
        if cand not in distractors and cand != correct:
            distractors.append(cand)
    options = [correct] + distractors
    random.shuffle(options)
    return [{"key": k, "text": text} for k, text in zip("ABCD", options)]


def _resolve_item_mode(mode: str) -> str:
    if mode in ("random", "mistake"):
        return random.choice(("en2zh", "zh2en", "spell"))
    return mode


def _queue_item(
    db: Session,
    word: VocabWord,
    progress: VocabProgress | None,
    mode: str,
    book_ids: list[int],
    book_name: str | None = None,
    wrong_count: int = 0,
) -> dict[str, Any]:
    resolved = _resolve_item_mode(mode)
    options: list[dict[str, str]] = []
    if resolved == "en2zh":
        options = _build_options(db, word, "meaning", book_ids)
    elif resolved in ("zh2en", "listen"):
        options = _build_options(db, word, "word", book_ids)
    p = progress
    return {
        "word_id": word.id,
        "book_id": word.book_id,
        "book_name": book_name,
        "mode": resolved,
        "word": word.word,
        "phonetic": word.phonetic,
        "meaning": word.meaning,
        "definition": word.definition,
        "part_of_speech": word.part_of_speech,
        "example": word.example,
        "example_translation": word.example_translation,
        "synonyms": word.synonyms,
        "antonyms": word.antonyms,
        "audio_url": word.audio_url,
        "options": options,
        "is_new": p is None or p.last_reviewed_at is None,
        "state": p.state if p else "new",
        "due_at": _iso(p.due_at) if p else None,
        "is_favorite": bool(p.is_favorite) if p else False,
        "wrong_count": max(int(p.wrong_count or 0) if p else 0, int(wrong_count or 0)),
    }


def _compact_word(
    word: VocabWord,
    progress: VocabProgress | None = None,
    book_name: str | None = None,
    wrong_count: int = 0,
    mistake_id: int | None = None,
) -> dict[str, Any]:
    return {
        "word_id": word.id,
        "book_id": word.book_id,
        "book_name": book_name,
        "word": word.word,
        "phonetic": word.phonetic,
        "meaning": word.meaning,
        "audio_url": word.audio_url,
        "state": progress.state if progress else "new",
        "due_at": _iso(progress.due_at) if progress else None,
        "wrong_count": int(wrong_count or (progress.wrong_count if progress else 0) or 0),
        "mistake_id": mistake_id,
    }


def _build_queue(
    db: Session,
    *,
    book_ids: list[int],
    mode: str,
    count: int,
    scope: str,
    word_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    if mode not in STUDY_MODES:
        raise HTTPException(400, "不支持的学习模式")
    now = now_utc()
    book_names = dict(db.execute(select(VocabBook.id, VocabBook.name)).all())
    if not book_ids:
        book_ids = _resolve_book_ids(db)
    count = max(1, min(200, count))

    selected: list[tuple[VocabWord, VocabProgress | None]] = []

    if word_ids:
        ids = list(dict.fromkeys(int(x) for x in word_ids))
        if ids:
            words = {w.id: w for w in db.scalars(select(VocabWord).where(VocabWord.id.in_(ids))).all()}
            prog_map = {
                p.word_id: p
                for p in db.scalars(
                    select(VocabProgress).where(VocabProgress.word_id.in_(list(words.keys())))
                ).all()
            }
            for wid in ids:
                w = words.get(wid)
                if w is not None:
                    selected.append((w, prog_map.get(wid)))
        selected = selected[:count]
    elif mode == "mistake":
        rows = db.execute(
            select(VocabWord, VocabMistake, VocabProgress)
            .join(VocabMistake, (VocabMistake.word_id == VocabWord.id) & (VocabMistake.book_id == VocabWord.book_id))
            .outerjoin(
                VocabProgress,
                (VocabProgress.word_id == VocabWord.id) & (VocabProgress.book_id == VocabWord.book_id),
            )
            .where(VocabMistake.status == "open", VocabMistake.book_id.in_(book_ids))
            .order_by(VocabMistake.wrong_count.desc(), VocabMistake.last_wrong_at.desc())
            .limit(count)
        ).all()
        selected = [(w, p) for w, _m, p in rows]
    elif scope == "all" or mode == "random":
        words = list(
            db.scalars(
                select(VocabWord)
                .where(VocabWord.book_id.in_(book_ids))
                .order_by(func.random())
                .limit(count)
            ).all()
        )
        prog_map = {
            p.word_id: p
            for p in db.scalars(
                select(VocabProgress).where(VocabProgress.word_id.in_([w.id for w in words]))
            ).all()
        } if words else {}
        selected = [(w, prog_map.get(w.id)) for w in words]
    else:
        daily = _get_settings(db)
        today_new, today_review = _today_counts(db)
        rem_new = max(0, daily["daily_new"] - today_new)
        rem_review = max(0, daily["daily_review"] - today_review)

        due_rows: list[tuple[VocabWord, VocabProgress | None]] = []
        new_rows: list[tuple[VocabWord, VocabProgress | None]] = []

        if scope in ("smart", "review") and rem_review > 0:
            limit = min(count, rem_review)
            due_res = db.execute(
                select(VocabWord, VocabProgress)
                .join(
                    VocabProgress,
                    (VocabProgress.word_id == VocabWord.id)
                    & (VocabProgress.book_id == VocabWord.book_id),
                )
                .where(
                    VocabWord.book_id.in_(book_ids),
                    VocabProgress.last_reviewed_at.is_not(None),
                    VocabProgress.due_at.is_not(None),
                    VocabProgress.due_at <= now,
                )
                .order_by(VocabProgress.due_at.asc(), VocabProgress.id.asc())
                .limit(limit)
            ).all()
            due_rows = [(w, p) for w, p in due_res]

        if scope in ("smart", "new") and rem_new > 0:
            remaining = count - len(due_rows)
            limit = min(remaining, rem_new)
            if limit > 0:
                new_rows = _new_word_rows(db, book_ids, limit)

        selected = due_rows + new_rows

    # 错词本里的词可能也出现在其它模式：带出 wrong_count 用于展示
    word_id_list = [w.id for w, _ in selected]
    wrong_map: dict[int, int] = {}
    if word_id_list:
        wrong_map = dict(
            db.execute(
                select(VocabMistake.word_id, VocabMistake.wrong_count).where(
                    VocabMistake.word_id.in_(word_id_list)
                )
            ).all()
        )
    items = [
        _queue_item(
            db,
            w,
            p,
            mode,
            book_ids,
            book_name=book_names.get(w.book_id),
            wrong_count=wrong_map.get(w.id, 0),
        )
        for w, p in selected
    ]
    if mode == "mistake":
        # 错词专项默认优先考拼写/中译英，仍未限制顺序
        pass
    return items


def _new_word_rows(db: Session, book_ids: list[int], limit: int) -> list[tuple[VocabWord, VocabProgress | None]]:
    res = db.execute(
        select(VocabWord, VocabProgress)
        .outerjoin(
            VocabProgress,
            (VocabProgress.word_id == VocabWord.id) & (VocabProgress.book_id == VocabWord.book_id),
        )
        .where(
            VocabWord.book_id.in_(book_ids),
            or_(VocabProgress.id.is_(None), VocabProgress.last_reviewed_at.is_(None)),
        )
        .order_by(VocabWord.book_id.asc(), VocabWord.id.asc())
        .limit(limit)
    ).all()
    return [(w, p) for w, p in res]


@router.post("/study/queue")
def study_queue(payload: StudyQueueIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    book_ids = _resolve_book_ids(db, payload.book_id, payload.book_ids)
    if not book_ids:
        return {"items": [], "count": 0, "mode": payload.mode, "scope": payload.scope}
    items = _build_queue(
        db,
        book_ids=book_ids,
        mode=payload.mode,
        count=payload.count,
        scope=payload.scope,
        word_ids=payload.word_ids or None,
    )
    return {
        "items": items,
        "count": len(items),
        "mode": payload.mode,
        "scope": payload.scope,
    }


@router.get("/study/plan")
def study_plan(
    book_id: int | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    book_ids = _resolve_book_ids(db, book_id)
    now = now_utc()
    today_start = _local_day_start()
    settings_now = _get_settings(db)
    today_new, today_review = _today_counts(db)
    rem_new = max(0, settings_now["daily_new"] - today_new)
    rem_review = max(0, settings_now["daily_review"] - today_review)

    book_names = dict(db.execute(select(VocabBook.id, VocabBook.name)).all())

    if book_ids:
        words_total = int(
            db.scalar(select(func.count()).select_from(VocabWord).where(VocabWord.book_id.in_(book_ids)))
            or 0
        )
        learned_total = int(
            db.scalar(
                select(func.count())
                .select_from(VocabProgress)
                .where(
                    VocabProgress.book_id.in_(book_ids),
                    VocabProgress.last_reviewed_at.is_not(None),
                )
            )
            or 0
        )
        mastered_total = int(
            db.scalar(
                select(func.count())
                .select_from(VocabProgress)
                .where(
                    VocabProgress.book_id.in_(book_ids),
                    VocabProgress.state == "mastered",
                )
            )
            or 0
        )
        due_total = int(
            db.scalar(
                select(func.count())
                .select_from(VocabProgress)
                .where(
                    VocabProgress.book_id.in_(book_ids),
                    VocabProgress.last_reviewed_at.is_not(None),
                    VocabProgress.due_at.is_not(None),
                    VocabProgress.due_at <= now,
                )
            )
            or 0
        )
        overdue_total = int(
            db.scalar(
                select(func.count())
                .select_from(VocabProgress)
                .where(
                    VocabProgress.book_id.in_(book_ids),
                    VocabProgress.last_reviewed_at.is_not(None),
                    VocabProgress.due_at.is_not(None),
                    VocabProgress.due_at < today_start,
                )
            )
            or 0
        )
        new_available = int(
            db.scalar(
                select(func.count())
                .select_from(VocabWord)
                .outerjoin(
                    VocabProgress,
                    (VocabProgress.word_id == VocabWord.id)
                    & (VocabProgress.book_id == VocabWord.book_id),
                )
                .where(
                    VocabWord.book_id.in_(book_ids),
                    or_(VocabProgress.id.is_(None), VocabProgress.last_reviewed_at.is_(None)),
                )
            )
            or 0
        )
        mistake_open = int(
            db.scalar(
                select(func.count())
                .select_from(VocabMistake)
                .where(VocabMistake.book_id.in_(book_ids), VocabMistake.status == "open")
            )
            or 0
        )
        new_words = [
            _compact_word(w, p, book_names.get(w.book_id))
            for w, p in _new_word_rows(db, book_ids, min(rem_new, 50))
        ]
        due_rows = db.execute(
            select(VocabWord, VocabProgress)
            .join(
                VocabProgress,
                (VocabProgress.word_id == VocabWord.id) & (VocabProgress.book_id == VocabWord.book_id),
            )
            .where(
                VocabWord.book_id.in_(book_ids),
                VocabProgress.last_reviewed_at.is_not(None),
                VocabProgress.due_at.is_not(None),
                VocabProgress.due_at <= now,
            )
            .order_by(VocabProgress.due_at.asc())
            .limit(100)
        ).all()
        review_words = [
            _compact_word(w, p, book_names.get(w.book_id)) for w, p in due_rows[: min(rem_review, 50)]
        ]
        overdue_words = [
            _compact_word(w, p, book_names.get(w.book_id))
            for w, p in due_rows
            if p.due_at is not None and p.due_at < today_start
        ][:50]
        mistake_rows = db.execute(
            select(VocabWord, VocabMistake, VocabProgress)
            .join(VocabWord, VocabWord.id == VocabMistake.word_id)
            .outerjoin(
                VocabProgress,
                (VocabProgress.word_id == VocabWord.id) & (VocabProgress.book_id == VocabWord.book_id),
            )
            .where(VocabMistake.book_id.in_(book_ids), VocabMistake.status == "open")
            .order_by(VocabMistake.wrong_count.desc(), VocabMistake.last_wrong_at.desc())
            .limit(30)
        ).all()
        mistake_words = [
            _compact_word(w, p, book_names.get(w.book_id), wrong_count=m.wrong_count, mistake_id=m.id)
            for w, m, p in mistake_rows
        ]
    else:
        words_total = learned_total = mastered_total = due_total = overdue_total = mistake_open = 0
        new_available = 0
        new_words = review_words = overdue_words = mistake_words = []

    return {
        "date": _local_today().isoformat(),
        "daily_new": settings_now["daily_new"],
        "daily_review": settings_now["daily_review"],
        "today_new": today_new,
        "today_review": today_review,
        "new_remaining": rem_new,
        "review_remaining": rem_review,
        "counts": {
            "words": words_total,
            "learned": learned_total,
            "mastered": mastered_total,
            "due": due_total,
            "overdue": overdue_total,
            "new_available": new_available,
            "mistakes": mistake_open,
        },
        "new_words": new_words,
        "review_words": review_words,
        "overdue_words": overdue_words,
        "mistake_words": mistake_words,
    }


@router.post("/study/answer")
def study_answer(payload: StudyAnswerIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    word = _word_or_404(db, payload.word_id)
    mode = payload.mode if payload.mode in STUDY_MODES else "en2zh"
    progress = _ensure_progress(db, word)
    now = now_utc()
    was_new = progress.last_reviewed_at is None

    correct_answer = _correct_text(word, mode)

    def norm_text(s: str | None) -> str:
        return " ".join((s or "").strip().lower().split())

    if mode == "spell":
        correct_answer = word.word
        if payload.rating is not None:
            rating = int(payload.rating)
            is_correct = rating >= 2
        else:
            typed = norm_text(payload.user_answer).replace("’", "'")
            target = norm_text(word.word).replace("’", "'")
            is_correct = bool(typed) and typed == target
            rating = 2 if is_correct else 0
    elif mode in ("en2zh", "zh2en", "listen"):
        if payload.rating is not None:
            rating = int(payload.rating)
            is_correct = rating >= 2
        else:
            if payload.is_correct is not None and not payload.user_answer:
                is_correct = bool(payload.is_correct)
            else:
                is_correct = norm_text(payload.user_answer) == norm_text(correct_answer)
            rating = 2 if is_correct else 0
    else:  # 卡片 / 随机：以自评为主
        if payload.rating is not None:
            rating = int(payload.rating)
            is_correct = rating >= 2
        elif payload.is_correct is not None:
            is_correct = bool(payload.is_correct)
            rating = 2 if is_correct else 0
        else:
            is_correct = False
            rating = 0

    outcome = srs.schedule(
        state=progress.state,
        ease=progress.ease,
        interval_days=progress.interval_days,
        reps=progress.reps,
        lapses=progress.lapses,
        rating=rating,
        now=now,
    )
    progress.state = outcome.state
    progress.ease = outcome.ease
    progress.interval_days = outcome.interval_days
    progress.reps = outcome.reps
    progress.lapses = outcome.lapses
    progress.last_rating = rating
    progress.due_at = outcome.due_at
    progress.last_reviewed_at = now
    if is_correct:
        progress.correct_count += 1
    else:
        progress.wrong_count += 1
    if outcome.mastered:
        if progress.mastered_at is None:
            progress.mastered_at = now
    else:
        progress.mastered_at = None

    log = VocabReviewLog(
        book_id=word.book_id,
        word_id=word.id,
        mode=mode,
        rating=rating,
        is_correct=is_correct,
        user_answer=(payload.user_answer or "")[:500] or None,
        response_ms=max(0, int(payload.response_ms or 0)),
        is_new=was_new,
        reviewed_at=now,
    )
    db.add(log)

    mistake_out: dict[str, Any] | None = None
    if not is_correct:
        m = db.scalar(
            select(VocabMistake).where(
                VocabMistake.book_id == word.book_id, VocabMistake.word_id == word.id
            )
        )
        if m is None:
            m = VocabMistake(
                book_id=word.book_id,
                word_id=word.id,
                wrong_count=1,
                first_wrong_at=now,
                last_wrong_at=now,
                source="auto",
                status="open",
            )
            db.add(m)
        else:
            m.wrong_count += 1
            m.last_wrong_at = now
            if m.status != "open":
                m.status = "open"
                m.mastered_at = None
        db.flush()
        mistake_out = {
            "id": m.id,
            "word_id": m.word_id,
            "wrong_count": m.wrong_count,
            "status": m.status,
            "last_wrong_at": _iso(m.last_wrong_at),
        }
    else:
        m = db.scalar(
            select(VocabMistake).where(
                VocabMistake.book_id == word.book_id, VocabMistake.word_id == word.id
            )
        )
        if m is not None:
            mistake_out = {
                "id": m.id,
                "word_id": m.word_id,
                "wrong_count": m.wrong_count,
                "status": m.status,
                "last_wrong_at": _iso(m.last_wrong_at),
            }

    db.commit()
    db.refresh(progress)
    return {
        "word_id": word.id,
        "mode": mode,
        "rating": rating,
        "is_correct": is_correct,
        "correct_answer": correct_answer,
        "user_answer": payload.user_answer,
        "was_new": was_new,
        "progress": _progress_dict(progress),
        "word": {
            "id": word.id,
            "word": word.word,
            "phonetic": word.phonetic,
            "meaning": word.meaning,
            "definition": word.definition,
            "part_of_speech": word.part_of_speech,
            "example": word.example,
            "example_translation": word.example_translation,
            "synonyms": word.synonyms,
            "antonyms": word.antonyms,
            "audio_url": word.audio_url,
        },
        "mistake": mistake_out,
    }


# ================================================================ 错词本


def _mistake_item(
    m: VocabMistake,
    w: VocabWord,
    book_name: str,
    progress: VocabProgress | None,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": m.id,
        "book_id": m.book_id,
        "book_name": book_name,
        "word_id": m.word_id,
        "word": w.word,
        "phonetic": w.phonetic,
        "meaning": w.meaning,
        "definition": w.definition,
        "part_of_speech": w.part_of_speech,
        "example": w.example,
        "example_translation": w.example_translation,
        "audio_url": w.audio_url,
        "wrong_count": m.wrong_count,
        "first_wrong_at": _iso(m.first_wrong_at),
        "last_wrong_at": _iso(m.last_wrong_at),
        "source": m.source,
        "status": m.status,
        "mastered_at": _iso(m.mastered_at),
        "note": m.note,
        "state": progress.state if progress else "new",
        "is_favorite": bool(progress.is_favorite) if progress else False,
        "history": history or [],
    }


@router.get("/mistakes")
def list_mistakes(
    book_id: int | None = None,
    status: str = Query("open"),
    sort: str = Query("wrong_count"),
    keyword: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(VocabMistake, VocabWord, VocabBook)
        .join(VocabWord, VocabWord.id == VocabMistake.word_id)
        .join(VocabBook, VocabBook.id == VocabMistake.book_id)
    )
    if status and status != "all":
        stmt = stmt.where(VocabMistake.status == status)
    if book_id:
        stmt = stmt.where(VocabMistake.book_id == book_id)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(
            or_(
                VocabWord.word.ilike(kw),
                func.coalesce(VocabWord.meaning, "").ilike(kw),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    if sort == "last_wrong":
        stmt = stmt.order_by(VocabMistake.last_wrong_at.desc(), VocabMistake.id.desc())
    elif sort == "recent":
        stmt = stmt.order_by(VocabMistake.id.desc())
    else:
        stmt = stmt.order_by(VocabMistake.wrong_count.desc(), VocabMistake.last_wrong_at.desc())
    rows = db.execute(stmt.offset((page - 1) * size).limit(size)).all()
    word_ids = [w.id for _m, w, _b in rows]
    prog_map: dict[int, VocabProgress] = {}
    logs_map: dict[int, list[dict[str, Any]]] = {}
    if word_ids:
        for p in db.scalars(
            select(VocabProgress).where(VocabProgress.word_id.in_(word_ids))
        ).all():
            prog_map[p.word_id] = p
        logs = db.scalars(
            select(VocabReviewLog)
            .where(VocabReviewLog.word_id.in_(word_ids))
            .order_by(VocabReviewLog.reviewed_at.desc())
        ).all()
        for log in logs:
            bucket = logs_map.setdefault(log.word_id, [])
            if len(bucket) < 8:
                bucket.append(
                    {
                        "mode": log.mode,
                        "rating": log.rating,
                        "is_correct": log.is_correct,
                        "user_answer": log.user_answer,
                        "reviewed_at": _iso(log.reviewed_at),
                    }
                )
    items = [
        _mistake_item(m, w, b.name, prog_map.get(w.id), logs_map.get(w.id, []))
        for m, w, b in rows
    ]
    return {"total": total, "page": page, "size": size, "items": items}


def _mistake_detail(db: Session, m: VocabMistake) -> dict[str, Any]:
    w = _word_or_404(db, m.word_id)
    b = _book_or_404(db, m.book_id)
    p = db.scalar(select(VocabProgress).where(VocabProgress.word_id == w.id))
    return _mistake_item(m, w, b.name, p)


@router.post("/mistakes", status_code=201)
def create_mistake(payload: MistakeCreateIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    _book_or_404(db, payload.book_id)
    now = now_utc()
    word: VocabWord | None = None
    if payload.word_id is not None:
        word = _word_or_404(db, payload.word_id)
        if word.book_id != payload.book_id:
            raise HTTPException(400, "单词不属于所选词书")
    elif payload.word and payload.word.strip():
        word_text = " ".join(payload.word.split())
        if len(word_text) > 120 or not word_text:
            raise HTTPException(400, "单词不能为空且不超过 120 字符")
        norm = vimp.normalize_word(word_text)
        word = db.scalar(
            select(VocabWord).where(
                VocabWord.book_id == payload.book_id, VocabWord.word_norm == norm
            )
        )
        if word is None:
            if not any(ch.isalpha() for ch in word_text):
                raise HTTPException(400, "请输入英文单词")
            word = VocabWord(
                book_id=payload.book_id,
                word=word_text,
                word_norm=norm,
                meaning=(payload.meaning or "").strip() or None,
                phonetic=(payload.phonetic or "").strip() or None,
            )
            db.add(word)
            db.flush()
    else:
        raise HTTPException(400, "请提供单词或选择已有单词")

    m = db.scalar(
        select(VocabMistake).where(
            VocabMistake.book_id == payload.book_id, VocabMistake.word_id == word.id
        )
    )
    if m is None:
        m = VocabMistake(
            book_id=payload.book_id,
            word_id=word.id,
            wrong_count=1,
            first_wrong_at=now,
            last_wrong_at=now,
            source="manual",
            status="open",
            note=(payload.note or "").strip() or None,
        )
        db.add(m)
    else:
        if m.status != "open":
            m.status = "open"
            m.mastered_at = None
        if payload.note is not None:
            m.note = payload.note.strip() or None
    db.commit()
    db.refresh(m)
    return _mistake_detail(db, m)


def _mark_mistake_mastered(db: Session, m: VocabMistake) -> VocabProgress:
    now = now_utc()
    word = _word_or_404(db, m.word_id)
    p = _ensure_progress(db, word)
    interval, due = srs.mark_mastered_manually(
        ease=p.ease, interval_days=p.interval_days, now=now
    )
    m.status = "mastered"
    m.mastered_at = now
    p.state = "mastered"
    p.interval_days = interval
    p.due_at = due
    p.mastered_at = now
    return p


@router.post("/mistakes/{mistake_id}/master")
def master_mistake(mistake_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    m = db.get(VocabMistake, mistake_id)
    if not m:
        raise HTTPException(404, "错词记录不存在")
    p = _mark_mistake_mastered(db, m)
    db.commit()
    db.refresh(m)
    db.refresh(p)
    item = _mistake_detail(db, m)
    item["progress"] = _progress_dict(p)
    return item


@router.patch("/mistakes/{mistake_id}")
def update_mistake(
    mistake_id: int, payload: MistakeUpdateIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    m = db.get(VocabMistake, mistake_id)
    if not m:
        raise HTTPException(404, "错词记录不存在")
    data = payload.model_dump(exclude_unset=True)
    if data.get("note") is not None:
        m.note = str(data["note"]).strip() or None
    p: VocabProgress | None = None
    if data.get("status") == "mastered" and m.status != "mastered":
        p = _mark_mistake_mastered(db, m)
    elif data.get("status") == "open" and m.status != "open":
        m.status = "open"
        m.mastered_at = None
        word = _word_or_404(db, m.word_id)
        p = _ensure_progress(db, word)
        if p.state == "mastered":
            p.state = "review"
            p.mastered_at = None
            p.due_at = now_utc()
    db.commit()
    db.refresh(m)
    item = _mistake_detail(db, m)
    if p is not None:
        db.refresh(p)
        item["progress"] = _progress_dict(p)
    return item


@router.delete("/mistakes/{mistake_id}")
def delete_mistake(mistake_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    m = db.get(VocabMistake, mistake_id)
    if not m:
        raise HTTPException(404, "错词记录不存在")
    db.delete(m)
    db.commit()
    return {"deleted": True}


@router.post("/mistakes/retest")
def retest_mistakes(payload: MistakeRetestIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    word_ids: list[int] = []
    if payload.word_ids:
        word_ids = payload.word_ids
    elif payload.ids:
        rows = db.execute(
            select(VocabMistake.word_id).where(VocabMistake.id.in_(payload.ids))
        ).all()
        word_ids = [r[0] for r in rows]
    else:
        stmt = select(VocabMistake.word_id).where(VocabMistake.status == "open")
        book_ids = _resolve_book_ids(db, payload.book_id)
        if book_ids:
            stmt = stmt.where(VocabMistake.book_id.in_(book_ids))
        stmt = stmt.order_by(VocabMistake.wrong_count.desc()).limit(payload.count)
        word_ids = [r[0] for r in db.execute(stmt).all()]
    if not word_ids:
        return {"items": [], "count": 0}
    word_ids = list(dict.fromkeys(word_ids))[: payload.count]
    book_ids = _resolve_book_ids(db, payload.book_id)
    items = _build_queue(
        db,
        book_ids=book_ids,
        mode="mistake",
        count=len(word_ids),
        scope="all",
        word_ids=word_ids,
    )
    return {"items": items, "count": len(items)}


# ================================================================ 设置


@router.get("/settings")
def get_vocab_settings(db: Session = Depends(get_db)) -> dict[str, int]:
    return _get_settings(db)


@router.put("/settings")
def put_vocab_settings(payload: VocabSettingsIn, db: Session = Depends(get_db)) -> dict[str, int]:
    return _save_settings(db, payload)


# ================================================================ AI 单词助手


def _ai_note_out(n: VocabAiNote) -> dict[str, Any]:
    return {
        "id": n.id,
        "word_id": n.word_id,
        "kind": n.kind,
        "content_md": n.content_md,
        "model": n.model,
        "is_edited": n.is_edited,
        "created_at": _iso(n.created_at),
        "updated_at": _iso(n.updated_at),
    }


def _word_brief(word: VocabWord) -> str:
    parts = [f"单词：{word.word}"]
    if word.phonetic:
        parts.append(f"音标：{word.phonetic}")
    if word.part_of_speech:
        parts.append(f"词性：{word.part_of_speech}")
    if word.meaning:
        parts.append(f"中文释义：{word.meaning}")
    if word.definition:
        parts.append(f"英文释义：{word.definition}")
    if word.example:
        parts.append(f"例句：{word.example}")
    if word.example_translation:
        parts.append(f"例句翻译：{word.example_translation}")
    if word.synonyms:
        parts.append(f"同义词：{word.synonyms}")
    if word.antonyms:
        parts.append(f"反义词：{word.antonyms}")
    return "\n".join(parts)


AI_PROMPTS = {
    "roots": "请对下面这个单词做词根词缀分析：拆分前缀/词根/后缀，说明每一部分含义以及如何组合成当前词义，并列出 2-3 个同根词及释义。用 Markdown 输出，可用表格。",
    "mnemonic": "请给出这个单词的 2-3 种记忆技巧（联想、谐音、构词、场景记忆等），每种说明理由，并配 1 个简短例句。用 Markdown 输出。",
    "synonyms": "请辨析这个单词的常见近义词：列出 2-4 个近义词，用表格比较语义强度、使用语境、常见搭配，并各给一个例句。用 Markdown 输出。",
    "confused": "请分析容易与这个单词混淆的形近词/近音词：列出 2-4 个易混词，说明拼写、发音、词义的差别，并给出一句记忆口诀。用 Markdown 输出。",
    "examples": "请为这个单词生成 4 个不同语境（学习、生活、社会、职场等）的英文例句，每句附中文翻译，并标注重点搭配。用 Markdown 输出。",
    "quiz": "请根据这个单词生成 4 道练习题（2 道选择题、1 道填空题、1 道拼写或翻译题），题目后附参考答案与简要解析。用 Markdown 输出。",
    "reinforce": "请根据这个单词的遗忘记录生成强化训练：1) 再次巩固词义与易错点；2) 3 道针对性的快速自测题（附答案）。用 Markdown 输出。",
}


def _build_ai_messages(db: Session, word: VocabWord, kind: str, instruction: str | None) -> list[dict[str, str]]:
    body = [AI_PROMPTS[kind], "", _word_brief(word)]
    if kind == "reinforce":
        p = db.scalar(select(VocabProgress).where(VocabProgress.word_id == word.id))
        m = db.scalar(select(VocabMistake).where(VocabMistake.word_id == word.id))
        lines = [
            "",
            "学习记录：",
            f"- 累计答对 {p.correct_count if p else 0} 次，答错 {p.wrong_count if p else 0} 次，"
            f"遗忘次数(lapses) {p.lapses if p else 0}，当前状态：{p.state if p else 'new'}",
        ]
        if m:
            lines.append(
                f"- 错词本记录：错误 {m.wrong_count} 次，最近错误时间 {_iso(m.last_wrong_at) or '未知'}"
            )
        wrong_logs = db.scalars(
            select(VocabReviewLog)
            .where(VocabReviewLog.word_id == word.id, VocabReviewLog.is_correct.is_(False))
            .order_by(VocabReviewLog.reviewed_at.desc())
            .limit(6)
        ).all()
        if wrong_logs:
            lines.append(
                "- 最近答错记录："
                + "；".join(
                    f"{log.reviewed_at.astimezone().strftime('%m-%d %H:%M')}（{log.mode}）"
                    for log in wrong_logs
                )
            )
        body.extend(lines)
    if instruction and instruction.strip():
        body.extend(["", f"补充要求：{instruction.strip()[:500]}"])
    return [
        {
            "role": "system",
            "content": (
                "你是一名英语词汇老师，面向专升本英语备考学生。"
                "请用简体中文输出 Markdown 格式的学习内容，条理清晰、简洁实用，不要编造不存在的词源。"
            ),
        },
        {"role": "user", "content": "\n".join(body)},
    ]


@router.post("/words/{word_id}/ai/{kind}")
def generate_ai_note(
    word_id: int,
    kind: str,
    payload: AiGenerateIn = AiGenerateIn(),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if kind not in AI_KINDS:
        raise HTTPException(400, "不支持的 AI 功能类型")
    word = _word_or_404(db, word_id)
    messages = _build_ai_messages(db, word, kind, payload.instruction)
    try:
        content, model = _run_ai(messages)
    except ai_service.AIUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ai_service.AICallError as exc:
        raise HTTPException(502, str(exc)) from exc
    note = VocabAiNote(word_id=word.id, kind=kind, content_md=content, model=model)
    db.add(note)
    db.commit()
    db.refresh(note)
    return _ai_note_out(note)


def _run_ai(messages: list[dict[str, str]]) -> tuple[str, str]:
    """同步端点里跑异步 AI 调用。"""
    import asyncio
    import contextvars

    # 捕获当前请求上下文（含 current_uid），线程池不会自动继承 ContextVar。
    ctx = contextvars.copy_context()

    def _call() -> tuple[str, str]:
        return asyncio.run(ai_service.chat(messages))

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _call()
    # 极少数情况下已有事件循环（如测试环境）：放到线程里执行，并带上账号上下文
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(ctx.run, _call).result()


@router.get("/words/{word_id}/ai-notes")
def list_ai_notes(word_id: int, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    _word_or_404(db, word_id)
    notes = db.scalars(
        select(VocabAiNote)
        .where(VocabAiNote.word_id == word_id)
        .order_by(VocabAiNote.created_at.desc(), VocabAiNote.id.desc())
    ).all()
    return [_ai_note_out(n) for n in notes]


@router.post("/words/{word_id}/ai-notes", status_code=201)
def create_ai_note(word_id: int, payload: AiNoteCreateIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    _word_or_404(db, word_id)
    kind = payload.kind if payload.kind in AI_KINDS else "mnemonic"
    note = VocabAiNote(word_id=word_id, kind=kind, content_md=payload.content_md or "", is_edited=True)
    db.add(note)
    db.commit()
    db.refresh(note)
    return _ai_note_out(note)


@router.put("/ai-notes/{note_id}")
def update_ai_note(note_id: int, payload: AiNoteUpdateIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    note = db.get(VocabAiNote, note_id)
    if not note:
        raise HTTPException(404, "笔记不存在")
    note.content_md = payload.content_md
    note.is_edited = True
    if payload.kind and payload.kind in AI_KINDS:
        note.kind = payload.kind
    db.commit()
    db.refresh(note)
    return _ai_note_out(note)


@router.delete("/ai-notes/{note_id}")
def delete_ai_note(note_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    note = db.get(VocabAiNote, note_id)
    if not note:
        raise HTTPException(404, "笔记不存在")
    db.delete(note)
    db.commit()
    return {"deleted": True}


# ================================================================ 统计


@router.get("/stats/overview")
def stats_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    now = now_utc()
    today_start = _local_day_start()
    total_words = int(db.scalar(select(func.count()).select_from(VocabWord)) or 0)

    prog = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((VocabProgress.last_reviewed_at.is_not(None), 1), else_=0)), 0),
            func.coalesce(func.sum(case((VocabProgress.state == "mastered", 1), else_=0)), 0),
            func.coalesce(func.sum(case((VocabProgress.state == "learning", 1), else_=0)), 0),
            func.coalesce(func.sum(case((VocabProgress.state == "review", 1), else_=0)), 0),
            func.coalesce(func.sum(case((VocabProgress.is_favorite.is_(True), 1), else_=0)), 0),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (VocabProgress.last_reviewed_at.is_not(None))
                            & (VocabProgress.due_at.is_not(None))
                            & (VocabProgress.due_at <= now),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (VocabProgress.last_reviewed_at.is_not(None))
                            & (VocabProgress.due_at.is_not(None))
                            & (VocabProgress.due_at < today_start),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
        ).select_from(VocabProgress)
    ).one()
    learned = int(prog[1] or 0)
    mastered = int(prog[2] or 0)
    learning = int(prog[3] or 0)
    review_state = int(prog[4] or 0)
    favorites = int(prog[5] or 0)
    due = int(prog[6] or 0)
    overdue = int(prog[7] or 0)

    logs = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((VocabReviewLog.is_correct.is_(True), 1), else_=0)), 0),
        ).select_from(VocabReviewLog)
    ).one()
    total_logs = int(logs[0] or 0)
    total_correct = int(logs[1] or 0)

    today_start = _local_day_start()
    today_logs = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((VocabReviewLog.is_correct.is_(True), 1), else_=0)), 0),
        )
        .select_from(VocabReviewLog)
        .where(VocabReviewLog.reviewed_at >= today_start)
    ).one()
    today_total = int(today_logs[0] or 0)
    today_correct = int(today_logs[1] or 0)
    today_new, today_review = _today_counts(db)
    mistake_open = int(
        db.scalar(
            select(func.count()).select_from(VocabMistake).where(VocabMistake.status == "open")
        )
        or 0
    )

    # 连续学习天数（本地日界；今天没学但昨天学了仍算连续中）
    since = now - timedelta(days=400)
    stamps = db.scalars(
        select(VocabReviewLog.reviewed_at).where(VocabReviewLog.reviewed_at >= since)
    ).all()
    active_days = {ts.astimezone().date() for ts in stamps if ts is not None}
    today = _local_today()
    cursor = today if today in active_days else today - timedelta(days=1)
    streak = 0
    while cursor in active_days:
        streak += 1
        cursor -= timedelta(days=1)

    books = list(db.scalars(select(VocabBook).order_by(VocabBook.sort_order, VocabBook.id)).all())
    return {
        "total_words": total_words,
        "learned_words": learned,
        "mastered_words": mastered,
        "learning_words": learning,
        "review_words": review_state,
        "unmastered_words": max(0, total_words - mastered),
        "due_words": due,
        "overdue_words": overdue,
        "favorite_words": favorites,
        "mistake_words": mistake_open,
        "total_reviews": total_logs,
        "total_correct": total_correct,
        "accuracy": round(total_correct / total_logs, 4) if total_logs else 0.0,
        "today_total": today_total,
        "today_correct": today_correct,
        "today_accuracy": round(today_correct / today_total, 4) if today_total else 0.0,
        "today_new": today_new,
        "today_review": today_review,
        "streak_days": streak,
        "state_dist": {
            "new": max(0, total_words - learned),
            "learning": learning,
            "review": review_state,
            "mastered": mastered,
        },
        "books": _book_stats(db, books),
    }


@router.get("/stats/daily")
def stats_daily(
    days: int = Query(30, ge=7, le=365),
    book_id: int | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    today = _local_today()
    start_day = today - timedelta(days=days - 1)
    start_utc = _local_day_start(start_day)
    stmt = select(
        VocabReviewLog.reviewed_at,
        VocabReviewLog.is_new,
        VocabReviewLog.is_correct,
    ).where(VocabReviewLog.reviewed_at >= start_utc)
    if book_id:
        stmt = stmt.where(VocabReviewLog.book_id == book_id)
    buckets: dict[date, dict[str, int]] = {}
    for reviewed_at, is_new, is_correct in db.execute(stmt).all():
        d = reviewed_at.astimezone().date()
        slot = buckets.setdefault(d, {"new_count": 0, "review_count": 0, "correct": 0, "total": 0})
        slot["total"] += 1
        if is_new:
            slot["new_count"] += 1
        else:
            slot["review_count"] += 1
        if is_correct:
            slot["correct"] += 1
    items = []
    for i in range(days):
        d = start_day + timedelta(days=i)
        slot = buckets.get(d, {"new_count": 0, "review_count": 0, "correct": 0, "total": 0})
        items.append(
            {
                "date": d.isoformat(),
                "new_count": slot["new_count"],
                "review_count": slot["review_count"],
                "total": slot["total"],
                "correct": slot["correct"],
                "accuracy": round(slot["correct"] / slot["total"], 4) if slot["total"] else None,
            }
        )
    return {"days": days, "items": items}
