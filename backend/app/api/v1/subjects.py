from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import tenancy
from app.db.session import get_db
from app.models import KnowledgeNode, Question, Subject
from app.schemas.content import NodeOut, SubjectCreate, SubjectOut, SubjectUpdate
from app.services.review import mastery_expr, overlay_mastery

router = APIRouter(prefix="/subjects", tags=["subjects"])


def _decorate(db: Session, subject: Subject) -> Subject:
    node_total = db.scalar(
        select(func.count()).select_from(KnowledgeNode).where(KnowledgeNode.subject_id == subject.id)
    ) or 0
    mastery_sum = db.scalar(
        select(func.coalesce(func.sum(mastery_expr()), 0.0)).where(
            KnowledgeNode.subject_id == subject.id, KnowledgeNode.level == 3
        )
    ) or 0.0
    leaf_total = db.scalar(
        select(func.count())
        .select_from(KnowledgeNode)
        .where(KnowledgeNode.subject_id == subject.id, KnowledgeNode.level == 3)
    ) or 0
    q_total = db.scalar(
        select(func.count()).select_from(Question).where(Question.subject_id == subject.id)
    ) or 0

    subject.node_count = node_total
    subject.question_count = q_total
    subject.mastered_ratio = round(float(mastery_sum) / (leaf_total * 4), 3) if leaf_total else 0.0
    return subject


@router.get("", response_model=list[SubjectOut])
def list_subjects(
    include_inactive: bool = Query(False), db: Session = Depends(get_db)
) -> list[Subject]:
    stmt = select(Subject).order_by(Subject.sort_order, Subject.id)
    if not include_inactive:
        stmt = stmt.where(Subject.is_active.is_(True))
    return [_decorate(db, s) for s in db.scalars(stmt).all()]


@router.post("", response_model=SubjectOut, status_code=201)
def create_subject(payload: SubjectCreate, db: Session = Depends(get_db)) -> Subject:
    tenancy.require_admin()
    exists = db.scalar(select(Subject).where(Subject.name == payload.name))
    if exists:
        raise HTTPException(409, "同名科目已存在")
    subject = Subject(**payload.model_dump())
    db.add(subject)
    db.commit()
    db.refresh(subject)
    return _decorate(db, subject)


@router.patch("/{subject_id}", response_model=SubjectOut)
def update_subject(
    subject_id: int, payload: SubjectUpdate, db: Session = Depends(get_db)
) -> Subject:
    tenancy.require_admin()
    subject = db.get(Subject, subject_id)
    if not subject:
        raise HTTPException(404, "科目不存在")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(subject, key, value)
    db.commit()
    db.refresh(subject)
    return _decorate(db, subject)


@router.delete("/{subject_id}")
def delete_subject(
    subject_id: int, force: bool = Query(False), db: Session = Depends(get_db)
) -> dict:
    tenancy.require_admin()
    subject = db.get(Subject, subject_id)
    if not subject:
        raise HTTPException(404, "科目不存在")
    q_total = db.scalar(
        select(func.count()).select_from(Question).where(Question.subject_id == subject_id)
    ) or 0
    if q_total and not force:
        raise HTTPException(400, f"该科目下还有 {q_total} 道题，如确定连带删除请加 force=true")
    db.delete(subject)
    db.commit()
    return {"deleted": True, "questions_removed": q_total}


@router.get("/{subject_id}/tree", response_model=list[NodeOut])
def subject_tree(subject_id: int, db: Session = Depends(get_db)) -> list[NodeOut]:
    nodes = list(db.scalars(
        select(KnowledgeNode)
        .where(KnowledgeNode.subject_id == subject_id)
        .order_by(KnowledgeNode.level, KnowledgeNode.sort_order, KnowledgeNode.id)
    ).all())
    overlay_mastery(db, nodes)
    counts = dict(
        db.execute(
            select(KnowledgeNode.parent_id, func.count()).group_by(KnowledgeNode.parent_id)
        ).all()
    )
    out_map: dict[int, NodeOut] = {}
    roots: list[NodeOut] = []
    for node in nodes:
        item = NodeOut.model_validate(node)
        item.child_count = counts.get(node.id, 0) or 0
        out_map[node.id] = item
        if node.parent_id and node.parent_id in out_map:
            out_map[node.parent_id].children.append(item)
        else:
            roots.append(item)
    return roots
