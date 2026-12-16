from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.time import now_utc
from app.db.session import get_db
from app.models import Mistake, Question
from app.schemas.content import QuestionPublic
from app.schemas.practice import MistakeCreate, MistakeOut, MistakeUpdate

router = APIRouter(prefix="/mistakes", tags=["mistakes"])


def _decorate(m: Mistake) -> Mistake:
    if m.question is not None:
        m.question_public = QuestionPublic.model_validate(m.question)
    return m


@router.get("")
def list_mistakes(
    status: str | None = Query("open"),
    subject_id: int | None = None,
    node_id: int | None = None,
    keyword: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Mistake).options(selectinload(Mistake.question))
    if status and status != "all":
        stmt = stmt.where(Mistake.status == status)
    if subject_id:
        stmt = stmt.where(Mistake.subject_id == subject_id)
    if node_id:
        stmt = stmt.where(Mistake.node_id == node_id)
    if keyword:
        stmt = stmt.where(
            Mistake.question_id.in_(select(Question.id).where(Question.stem.contains(keyword)))
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(Mistake.last_wrong_at.desc()).offset((page - 1) * size).limit(size)
    ).all()

    items = []
    for m in rows:
        items.append(
            {
                "id": m.id,
                "question_id": m.question_id,
                "subject_id": m.subject_id,
                "node_id": m.node_id,
                "last_wrong_answer": m.last_wrong_answer,
                "error_reason": m.error_reason,
                "status": m.status,
                "wrong_count": m.wrong_count,
                "first_wrong_at": m.first_wrong_at,
                "last_wrong_at": m.last_wrong_at,
                "note": m.note,
                "question": QuestionPublic.model_validate(m.question) if m.question else None,
            }
        )
    return {"total": total, "page": page, "size": size, "items": items}


@router.post("", response_model=MistakeOut, status_code=201)
def create_mistake(payload: MistakeCreate, db: Session = Depends(get_db)) -> Mistake:
    question = db.get(Question, payload.question_id)
    if not question:
        raise HTTPException(404, "题目不存在")
    exist = db.scalar(select(Mistake).where(Mistake.question_id == payload.question_id))
    if exist:
        raise HTTPException(409, "该题已在错题本中")
    node_id = None
    if payload.question_id:
        q = db.scalar(
            select(Question).options(selectinload(Question.nodes)).where(Question.id == payload.question_id)
        )
        if q and q.nodes:
            node_id = q.nodes[0].id
    m = Mistake(
        question_id=payload.question_id,
        subject_id=question.subject_id,
        node_id=node_id,
        error_reason=payload.error_reason,
        note=payload.note,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


@router.patch("/{mistake_id}", response_model=MistakeOut)
def update_mistake(
    mistake_id: int, payload: MistakeUpdate, db: Session = Depends(get_db)
) -> Mistake:
    m = db.get(Mistake, mistake_id)
    if not m:
        raise HTTPException(404, "错题不存在")
    data = payload.model_dump(exclude_unset=True)
    if data.get("status") == "resolved" and m.status != "resolved":
        m.resolved_at = now_utc()
    if data.get("status") == "open":
        m.resolved_at = None
    for key, value in data.items():
        setattr(m, key, value)
    db.commit()
    db.refresh(m)
    return m


@router.delete("/{mistake_id}")
def delete_mistake(mistake_id: int, db: Session = Depends(get_db)) -> dict:
    m = db.get(Mistake, mistake_id)
    if not m:
        raise HTTPException(404, "错题不存在")
    db.delete(m)
    db.commit()
    return {"deleted": True}


@router.get("/stats/by-node")
def mistake_by_node(
    subject_id: int | None = None, db: Session = Depends(get_db)
) -> list[dict]:
    """反复出错的知识点排行——错题本里最该看的一张表。"""
    stmt = (
        select(Mistake.node_id, func.count().label("cnt"), func.sum(Mistake.wrong_count))
        .where(Mistake.node_id.is_not(None))
        .group_by(Mistake.node_id)
        .order_by(func.sum(Mistake.wrong_count).desc())
        .limit(20)
    )
    if subject_id:
        stmt = stmt.where(Mistake.subject_id == subject_id)
    from app.models import KnowledgeNode

    rows = db.execute(stmt).all()
    out = []
    for node_id, cnt, wrong_total in rows:
        node = db.get(KnowledgeNode, node_id)
        out.append(
            {
                "node_id": node_id,
                "title": node.title if node else f"知识点 #{node_id}",
                "subject_id": node.subject_id if node else None,
                "mistake_count": int(cnt or 0),
                "wrong_total": int(wrong_total or 0),
            }
        )
    return out
