from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.db.session import get_db
from app.models import KnowledgeNode, Mistake, Question, ReviewItem
from app.schemas.practice import ReviewAnswerIn, ReviewItemOut
from app.services import config_service
from app.services.review import apply_mastery, get_or_create_item, review as do_review

router = APIRouter(prefix="/review", tags=["review"])


def _decorate(db: Session, item: ReviewItem) -> ReviewItem:
    title, subtitle = "已删除的内容", ""
    if item.item_type == "kp":
        node = db.get(KnowledgeNode, item.ref_id)
        if node:
            title = node.title
            subtitle = "知识点"
    else:
        m = db.get(Mistake, item.ref_id)
        q = db.get(Question, m.question_id) if m else None
        if q:
            title = q.stem[:60]
            subtitle = f"错题 · 错过 {m.wrong_count} 次" if m else "错题"
    item.title = title
    item.subtitle = subtitle
    return item


@router.get("/due", response_model=list[ReviewItemOut])
def due_items(
    limit: int = Query(50, ge=1, le=200),
    subject_id: int | None = None,
    db: Session = Depends(get_db),
) -> list[ReviewItem]:
    stmt = select(ReviewItem).where(ReviewItem.due_at <= now_utc())
    if subject_id:
        stmt = stmt.where(ReviewItem.subject_id == subject_id)
    items = list(db.scalars(stmt.order_by(ReviewItem.due_at).limit(limit)).all())
    return [_decorate(db, i) for i in items]


@router.get("/count")
def due_count(db: Session = Depends(get_db)) -> dict:
    total = db.scalar(
        select(func.count()).select_from(ReviewItem).where(ReviewItem.due_at <= now_utc())
    ) or 0
    return {"due": int(total)}


@router.post("/{item_id}/rate", response_model=ReviewItemOut)
def rate(
    item_id: int, payload: ReviewAnswerIn, db: Session = Depends(get_db)
) -> ReviewItem:
    item = db.get(ReviewItem, item_id)
    if not item:
        raise HTTPException(404, "复习项不存在")
    exam_days = config_service.exam_days_left(db)
    do_review(db, item, payload.rating, exam_days)

    if item.item_type == "kp":
        node = db.get(KnowledgeNode, item.ref_id)
        if node is not None:
            if payload.rating >= 2:
                apply_mastery(db, node, True)
            elif payload.rating == 0:
                apply_mastery(db, node, False)
    else:
        mistake = db.get(Mistake, item.ref_id)
        if mistake and payload.rating >= 2 and mistake.status == "open":
            # 连续两次复习都记得，才允许降级为可解决（仍要用户确认）
            pass
    db.commit()
    db.refresh(item)
    return _decorate(db, item)


@router.post("/enqueue")
def enqueue(
    item_type: str = Query(..., pattern="^(kp|mistake)$"),
    ref_id: int = Query(...),
    subject_id: int = Query(...),
    db: Session = Depends(get_db),
) -> dict:
    item = get_or_create_item(db, item_type, ref_id, subject_id)
    db.commit()
    return {"id": item.id, "due_at": item.due_at}
