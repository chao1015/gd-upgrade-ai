"""英语阅读训练：文章列表/详情/阅读状态 + 管理端导入预览/确认/审核/发布。

用户端只返回 published 文章，高亮仅 word_id 非空且 review_status ∈ {auto, confirmed}；
管理端写操作全部 require_admin()，导入只写 reading_* 新表，不碰现有词库表。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import tenancy
from app.db.session import get_db
from app.models import ReadingArticle, ReadingUserProgress, ReadingWordOccurrence, VocabWord
from app.schemas.reading import (
    ArticleDetail,
    ArticleListItem,
    ImportCommitIn,
    ImportPreviewIn,
    OccurrenceOut,
    ReadStatusIn,
    ReviewIn,
    ReviewListOut,
    TargetOut,
)
from app.services import reading_service as svc

router = APIRouter(prefix="/reading", tags=["reading"])


def _article_or_404(db: Session, article_id: int) -> ReadingArticle:
    a = db.get(ReadingArticle, article_id)
    if not a:
        raise HTTPException(404, "文章不存在")
    return a


def _occurrence_or_404(db: Session, occ_id: int) -> ReadingWordOccurrence:
    o = db.get(ReadingWordOccurrence, occ_id)
    if not o:
        raise HTTPException(404, "出现记录不存在")
    return o


def _list_item(db: Session, a: ReadingArticle) -> ArticleListItem:
    stats = svc.article_stats(db, a.id)
    return ArticleListItem(
        id=a.id,
        no=a.no,
        title=a.title,
        topic=a.topic,
        difficulty=a.difficulty,
        read_status=svc.read_status_for(db, a.id),
        publish_status=a.publish_status,
        **stats,
    )


# ============================================================ 用户端


@router.get("/articles", response_model=list[ArticleListItem])
def list_articles(db: Session = Depends(get_db)) -> list[ArticleListItem]:
    rows = db.scalars(
        select(ReadingArticle)
        .where(ReadingArticle.publish_status == "published")
        .order_by(ReadingArticle.id)
    ).all()
    return [_list_item(db, a) for a in rows]


@router.get("/articles/{article_id}", response_model=ArticleDetail)
def get_article(article_id: int, db: Session = Depends(get_db)) -> ArticleDetail:
    a = _article_or_404(db, article_id)
    if a.publish_status != "published":
        raise HTTPException(404, "文章不存在或未发布")

    # 只取已确认关联的出现记录用于高亮：word_id 非空 且 auto/confirmed
    occs = db.scalars(
        select(ReadingWordOccurrence)
        .where(
            ReadingWordOccurrence.article_id == article_id,
            ReadingWordOccurrence.word_id.is_not(None),
            ReadingWordOccurrence.review_status.in_(svc.CONFIRMED_STATUSES),
        )
        .order_by(ReadingWordOccurrence.para_index, ReadingWordOccurrence.start_offset)
    ).all()
    targets = svc.article_targets(db, article_id)
    target_word_ids = {t.word_id for t in targets if t.word_id is not None}
    confirmed_word_ids = {o.word_id for o in occs if o.word_id is not None}
    covered_norms = svc.target_hit_norms({o.surface_norm for o in occs})
    highlights = [
        OccurrenceOut(
            id=o.id, word_id=o.word_id, surface_form=o.surface_form,
            surface_norm=o.surface_norm, para_index=o.para_index,
            start_offset=o.start_offset, end_offset=o.end_offset,
            sentence_context=o.sentence_context, match_method=o.match_method,
            confidence=o.confidence, review_status=o.review_status,
            # B+：规则匹配到目标词条 / 目标词屈折变性覆盖 → 属于目标词，前端加高亮样式。
            # 未提供目标词表的通用 JSON 文章退化为全部确认词高亮（保持原有体验）。
            is_target=bool(
                not targets
                or (o.word_id in target_word_ids)
                or o.match_method == "target_inflection"
            ),
        )
        for o in occs
    ]
    target_out = [
        TargetOut(
            id=t.id, word=t.word, surface_norm=t.surface_norm, word_id=t.word_id,
            pos=t.pos, meaning=t.meaning,
            hit=bool(
                (t.word_id is not None and t.word_id in confirmed_word_ids)
                or t.surface_norm in covered_norms
            ),
        )
        for t in targets
    ]
    return ArticleDetail(
        id=a.id, no=a.no, title=a.title, topic=a.topic, difficulty=a.difficulty,
        book_id=a.book_id,
        paragraphs=a.paragraphs_json or [],
        translation=a.translation_json or [],
        questions=a.questions_json or [],
        answer=a.answer_json or [],
        analysis=a.analysis_json or [],
        highlights=highlights,
        targets=target_out,
        read_status=svc.read_status_for(db, article_id),
        publish_status=a.publish_status,
        **svc.article_stats(db, article_id),
    )


@router.post("/articles/{article_id}/read-status")
def set_read_status(
    article_id: int, payload: ReadStatusIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    _article_or_404(db, article_id)
    return svc.mark_read(db, article_id, payload.status)


# ============================================================ 管理端：导入预览 / 确认


@router.post("/admin/preview")
def import_preview(payload: ImportPreviewIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    tenancy.require_admin()
    return svc.preview_articles(db, payload.articles, payload.book_id)


@router.post("/admin/import")
def import_commit(payload: ImportCommitIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    tenancy.require_admin()
    return svc.commit_articles(db, payload.articles, payload.book_id, payload.publish)


@router.get("/admin/articles", response_model=list[ArticleListItem])
def admin_list_articles(db: Session = Depends(get_db)) -> list[ArticleListItem]:
    tenancy.require_admin()
    rows = db.scalars(select(ReadingArticle).order_by(ReadingArticle.id)).all()
    return [_list_item(db, a) for a in rows]


@router.post("/admin/articles/{article_id}/publish")
def publish_article(article_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    tenancy.require_admin()
    a = _article_or_404(db, article_id)
    a.publish_status = "published"
    db.commit()
    return {"id": article_id, "publish_status": a.publish_status}


@router.post("/admin/articles/{article_id}/unpublish")
def unpublish_article(article_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    tenancy.require_admin()
    a = _article_or_404(db, article_id)
    a.publish_status = "unpublished"
    db.commit()
    return {"id": article_id, "publish_status": a.publish_status}


# ============================================================ 管理端：低置信/未匹配审核


@router.get("/admin/reviews", response_model=ReviewListOut)
def list_reviews(
    article_id: int | None = None,
    status: str = Query("pending"),
    match_method: str | None = Query(None),  # 阶段 2：target_inflection=目标词屈折变形待确认
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ReviewListOut:
    tenancy.require_admin()
    stmt = select(ReadingWordOccurrence).where(ReadingWordOccurrence.review_status == status)
    if match_method:
        stmt = stmt.where(ReadingWordOccurrence.match_method == match_method)
    if article_id is not None:
        stmt = stmt.where(ReadingWordOccurrence.article_id == article_id)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.execute(
        stmt.order_by(ReadingWordOccurrence.surface_norm, ReadingWordOccurrence.id)
        .offset((page - 1) * size)
        .limit(size)
    ).scalars().all()
    wids = {o.word_id for o in rows if o.word_id is not None}
    word_map = (
        {w.id: w.word for w in db.scalars(select(VocabWord).where(VocabWord.id.in_(wids))).all()}
        if wids else {}
    )
    items = [
        {
            "id": o.id,
            "article_id": o.article_id,
            "word_id": o.word_id,
            "word": word_map.get(o.word_id) if o.word_id is not None else None,
            "surface_form": o.surface_form,
            "surface_norm": o.surface_norm,
            "sentence_context": o.sentence_context,
            "match_method": o.match_method,
            "confidence": o.confidence,
            "review_status": o.review_status,
            "candidates": o.candidates_json or [],
        }
        for o in rows
    ]
    return ReviewListOut(items=items, total=total, page=page, size=size)


@router.get("/admin/unmatched-highfreq")
def unmatched_highfreq(db: Session = Depends(get_db)) -> dict[str, Any]:
    """未匹配词按 surface_norm 聚合，仅用于后台审核，不存释义、不新建词库。"""
    tenancy.require_admin()
    rows = db.execute(
        select(
            ReadingWordOccurrence.surface_norm,
            func.count(ReadingWordOccurrence.id).label("cnt"),
        )
        .where(ReadingWordOccurrence.review_status == "none")
        .group_by(ReadingWordOccurrence.surface_norm)
        .order_by(func.count(ReadingWordOccurrence.id).desc())
        .limit(200)
    ).all()
    return {"items": [{"surface_norm": r[0], "count": r[1]} for r in rows]}


@router.post("/admin/occurrences/{occ_id}/review")
def review_occurrence(
    occ_id: int, payload: ReviewIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    tenancy.require_admin()
    o = _occurrence_or_404(db, occ_id)
    if payload.action == "confirm":
        if o.word_id is None:
            raise HTTPException(400, "该出现记录没有可确认的 word_id，请用 link 指定")
        if o.match_method == "target_inflection":
            # 目标词屈折变形：保留 match_method 留痕，确认后仍按目标词高亮
            o.review_status = "confirmed"
            o.confidence = 1.0
        else:
            o.review_status = "confirmed"
            o.match_method = "manual"
            o.confidence = 1.0
    elif payload.action == "reject":
        o.word_id = None
        o.review_status = "rejected"
        o.match_method = "none"
        o.confidence = 0.0
    elif payload.action == "link":
        if payload.word_id is None:
            raise HTTPException(400, "link 操作必须提供 word_id")
        word = db.get(VocabWord, payload.word_id)
        if not word:
            raise HTTPException(404, "目标单词不存在")
        o.word_id = payload.word_id
        o.review_status = "confirmed"
        o.match_method = "manual"
        o.confidence = 1.0
    db.commit()
    return {
        "id": o.id,
        "word_id": o.word_id,
        "review_status": o.review_status,
        "match_method": o.match_method,
    }
