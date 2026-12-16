from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import KnowledgeNode, Question, Subject
from app.models.content import question_nodes
from app.core import tenancy
from app.services.review import overlay_mastery
from app.schemas.content import NodeCreate, NodeOut, NodeUpdate

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def _decorate(db: Session, nodes: list[KnowledgeNode]) -> list[KnowledgeNode]:
    if not nodes:
        return nodes
    ids = [n.id for n in nodes]
    q_counts = dict(
        db.execute(
            select(question_nodes.c.node_id, func.count())
            .where(question_nodes.c.node_id.in_(ids))
            .group_by(question_nodes.c.node_id)
        ).all()
    )
    child_counts = dict(
        db.execute(
            select(KnowledgeNode.parent_id, func.count())
            .where(KnowledgeNode.parent_id.in_(ids))
            .group_by(KnowledgeNode.parent_id)
        ).all()
    )
    for node in nodes:
        node.question_count = q_counts.get(node.id, 0) or 0
        node.child_count = child_counts.get(node.id, 0) or 0
    return nodes


@router.get("", response_model=list[NodeOut])
def list_nodes(
    subject_id: int | None = None,
    level: int | None = Query(None, ge=1, le=3),
    parent_id: int | None = None,
    keyword: str | None = None,
    db: Session = Depends(get_db),
) -> list[KnowledgeNode]:
    stmt = select(KnowledgeNode)
    if subject_id:
        stmt = stmt.where(KnowledgeNode.subject_id == subject_id)
    if level:
        stmt = stmt.where(KnowledgeNode.level == level)
    if parent_id is not None:
        stmt = stmt.where(KnowledgeNode.parent_id == parent_id)
    if keyword:
        stmt = stmt.where(KnowledgeNode.title.contains(keyword))
    stmt = stmt.order_by(KnowledgeNode.level, KnowledgeNode.sort_order, KnowledgeNode.id)
    rows = list(db.scalars(stmt).all())
    overlay_mastery(db, rows)
    return _decorate(db, rows)


@router.post("", response_model=NodeOut, status_code=201)
def create_node(payload: NodeCreate, db: Session = Depends(get_db)) -> KnowledgeNode:
    tenancy.require_admin()
    subject = db.get(Subject, payload.subject_id)
    if not subject:
        raise HTTPException(404, "科目不存在")
    level = 1
    if payload.parent_id:
        parent = db.get(KnowledgeNode, payload.parent_id)
        if not parent or parent.subject_id != payload.subject_id:
            raise HTTPException(400, "父节点不存在或不属于该科目")
        if parent.level >= 3:
            raise HTTPException(400, "知识点（第 3 级）下不能再建子节点")
        level = parent.level + 1
    node = KnowledgeNode(level=level, **payload.model_dump())
    db.add(node)
    db.commit()
    db.refresh(node)
    overlay_mastery(db, [node])
    node.question_count = 0
    node.child_count = 0
    return node


@router.patch("/{node_id}", response_model=NodeOut)
def update_node(node_id: int, payload: NodeUpdate, db: Session = Depends(get_db)) -> KnowledgeNode:
    node = db.get(KnowledgeNode, node_id)
    if not node:
        raise HTTPException(404, "知识点不存在")
    data = payload.model_dump(exclude_unset=True)
    if tenancy.current_uid.get() is not None:
        allowed = {"mastery", "status"}
        if set(data) - allowed:
            raise HTTPException(403, "普通账号只能修改自己的掌握度，知识树结构由管理员维护")
    if "mastery" in data and data["mastery"] is not None and "status" not in data:
        from app.services.review import set_mastery
        set_mastery(db, node, float(data.pop("mastery")))
    for key, value in data.items():
        setattr(node, key, value)
    db.commit()
    db.refresh(node)
    overlay_mastery(db, [node])
    _decorate(db, [node])
    return node


@router.delete("/{node_id}")
def delete_node(node_id: int, db: Session = Depends(get_db)) -> dict:
    tenancy.require_admin()
    node = db.get(KnowledgeNode, node_id)
    if not node:
        raise HTTPException(404, "知识点不存在")
    child_total = db.scalar(
        select(func.count()).select_from(KnowledgeNode).where(KnowledgeNode.parent_id == node_id)
    ) or 0
    db.delete(node)
    db.commit()
    return {"deleted": True, "children_removed": child_total}


@router.post("/reorder")
def reorder(payload: list[dict], db: Session = Depends(get_db)) -> dict:
    """payload: [{id, sort_order, parent_id?}]"""
    tenancy.require_admin()
    updated = 0
    for row in payload:
        node = db.get(KnowledgeNode, row.get("id"))
        if not node:
            continue
        if "sort_order" in row:
            node.sort_order = int(row["sort_order"])
        if row.get("parent_id") is not None:
            parent = db.get(KnowledgeNode, row["parent_id"])
            if parent and parent.subject_id == node.subject_id and parent.level < 3:
                node.parent_id = parent.id
                node.level = parent.level + 1
        updated += 1
    db.commit()
    return {"updated": updated}
