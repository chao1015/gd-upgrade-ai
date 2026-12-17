from __future__ import annotations

import hashlib

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core import tenancy
from app.db.session import get_db
from app.models import KnowledgeNode, Question, Subject
from app.models.content import question_nodes
from app.schemas.content import (
    ImportResult,
    QuestionCreate,
    QuestionOut,
    QuestionPage,
    QuestionUpdate,
)
from app.services.question_dedupe import compute_question_hashes
from app.utils import question_import

router = APIRouter(prefix="/questions", tags=["questions"])

VALID_TYPES = {"single", "multiple", "judge", "fill", "code", "subjective"}


def stem_hash(stem: str) -> str:
    return hashlib.sha256("".join((stem or "").split()).encode("utf-8")).hexdigest()


def _attach_nodes(db: Session, q: Question, node_ids: list[int]) -> None:
    if not node_ids:
        q.nodes = []
        return
    nodes = db.scalars(select(KnowledgeNode).where(KnowledgeNode.id.in_(node_ids))).all()
    if len(nodes) != len(set(node_ids)):
        raise HTTPException(400, "存在无效的知识点 id")
    q.nodes = list(nodes)


def _serialize(q: Question) -> Question:
    q.node_ids = [n.id for n in q.nodes]
    return q


def _resolve_node(db: Session, subject_id: int, hint: str | None) -> list[int]:
    """知识点列可以写 node_id，也可以写知识点的标题（精确匹配）。"""
    if not hint:
        return []
    try:
        nid = int(hint)
    except (TypeError, ValueError):
        node = db.scalar(
            select(KnowledgeNode).where(
                KnowledgeNode.subject_id == subject_id, KnowledgeNode.title == hint
            )
        )
        return [node.id] if node else []
    node = db.get(KnowledgeNode, nid)
    return [node.id] if node and node.subject_id == subject_id else []


def _ingest(db: Session, raw: dict, fallback_subject: int | None) -> str:
    """写入一道题，返回 created / skipped。数据不合法直接抛异常，由调用方计失败。"""
    data = dict(raw)
    data.pop("row_no", None)
    data.pop("node_hint", None)
    if fallback_subject:
        data["subject_id"] = fallback_subject
    node_ids = data.pop("node_ids", []) or []
    qtype = data.get("type", "single")
    if qtype not in VALID_TYPES:
        raise ValueError(f"未知题型 {qtype}")
    if not data.get("stem"):
        raise ValueError("缺少题干 stem")
    if not data.get("subject_id") or not db.get(Subject, data["subject_id"]):
        raise ValueError(f"科目 {data.get('subject_id')} 不存在")

    h = stem_hash(data["stem"])
    if db.scalar(select(Question.id).where(Question.stem_hash == h)):
        return "skipped"

    data.setdefault("score", 2.0)
    data.setdefault("difficulty", 3)
    data.setdefault("answer", "")
    q = Question(**{k: v for k, v in data.items() if hasattr(Question, k)})
    q.stem_hash = h
    q.norm_hash, q.simhash = compute_question_hashes(data["stem"])
    _attach_nodes(db, q, node_ids)
    db.add(q)
    db.flush()
    return "created"


@router.get("", response_model=QuestionPage)
def list_questions(
    subject_id: int | None = None,
    node_id: int | None = None,
    type: str | None = None,
    difficulty_min: int | None = Query(None, ge=1, le=5),
    difficulty_max: int | None = Query(None, ge=1, le=5),
    keyword: str | None = None,
    source_type: str | None = None,
    source_year: int | None = None,
    paper_id: int | None = None,
    include_inactive: bool = False,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
) -> QuestionPage:
    stmt = select(Question).options(selectinload(Question.nodes))
    if subject_id:
        stmt = stmt.where(Question.subject_id == subject_id)
    if type:
        stmt = stmt.where(Question.type == type)
    if difficulty_min:
        stmt = stmt.where(Question.difficulty >= difficulty_min)
    if difficulty_max:
        stmt = stmt.where(Question.difficulty <= difficulty_max)
    if keyword:
        stmt = stmt.where(Question.stem.contains(keyword))
    if source_type:
        stmt = stmt.where(Question.source_type == source_type)
    if source_year:
        stmt = stmt.where(Question.source_year == source_year)
    if paper_id:
        stmt = stmt.where(Question.paper_id == paper_id)
    if not include_inactive:
        stmt = stmt.where(Question.is_active.is_(True))
    if node_id:
        stmt = stmt.where(
            Question.id.in_(select(question_nodes.c.question_id).where(question_nodes.c.node_id == node_id))
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(Question.id.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return QuestionPage(
        total=total, page=page, size=size, items=[_serialize(q) for q in rows]
    )


@router.post("", response_model=QuestionOut, status_code=201)
def create_question(payload: QuestionCreate, db: Session = Depends(get_db)) -> Question:
    if not db.get(Subject, payload.subject_id):
        raise HTTPException(404, "科目不存在")
    if payload.type not in VALID_TYPES:
        raise HTTPException(400, "题型不合法")
    data = payload.model_dump(exclude={"node_ids"})
    q = Question(**data)
    q.stem_hash = stem_hash(payload.stem)
    q.norm_hash, q.simhash = compute_question_hashes(payload.stem)
    _attach_nodes(db, q, payload.node_ids)
    db.add(q)
    db.commit()
    db.refresh(q)
    return _serialize(q)


@router.get("/template.csv")
def download_template() -> Response:
    """带 BOM，否则 Excel 打开是乱码。"""
    return Response(
        content="\ufeff" + question_import.CSV_TEMPLATE,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="question-template.csv"'},
    )


@router.post("/import-file", response_model=ImportResult)
def import_file(
    subject_id: int = Query(..., description="导入到哪个科目"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> ImportResult:
    """从 CSV / XLSX 导入。坏行不中断整批，逐行报错。"""
    if not db.get(Subject, subject_id):
        raise HTTPException(404, "科目不存在")

    content = file.file.read()
    if not content:
        raise HTTPException(400, "文件是空的")
    limit = settings.max_upload_mb * 1024 * 1024
    if len(content) > limit:
        raise HTTPException(413, f"文件超过 {settings.max_upload_mb} MB，请拆成几个小文件")

    try:
        rows, errors = question_import.parse(file.filename or "", content)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not rows:
        detail = "；".join(errors[:5]) if errors else "文件里没有可识别的数据行"
        raise HTTPException(400, f"没有一行能导入：{detail}")

    # 解析阶段就挂掉的行也要计入 failed，否则用户看到「成功 2 条」，
    # 却不知道表里还有 3 行根本没进来
    result = ImportResult(failed=len(errors), messages=list(errors))
    for row in rows:
        row["subject_id"] = subject_id
        row["node_ids"] = _resolve_node(db, subject_id, row.get("node_hint"))
        try:
            with db.begin_nested():
                outcome = _ingest(db, row, subject_id)
        except Exception as exc:  # noqa: BLE001
            result.failed += 1
            if len(result.messages) < 30:
                result.messages.append(f"第 {row['row_no']} 行：{exc}")
        else:
            if outcome == "skipped":
                result.skipped += 1
            else:
                result.created += 1
    db.commit()
    return result


@router.get("/{question_id}", response_model=QuestionOut)
def get_question(question_id: int, db: Session = Depends(get_db)) -> Question:
    q = db.scalar(
        select(Question).options(selectinload(Question.nodes)).where(Question.id == question_id)
    )
    if not q:
        raise HTTPException(404, "题目不存在")
    return _serialize(q)


@router.patch("/{question_id}", response_model=QuestionOut)
def update_question(
    question_id: int, payload: QuestionUpdate, db: Session = Depends(get_db)
) -> Question:
    q = db.scalar(
        select(Question).options(selectinload(Question.nodes)).where(Question.id == question_id)
    )
    if not q:
        raise HTTPException(404, "题目不存在")
    tenancy.require_shared_owner(q)
    data = payload.model_dump(exclude_unset=True)
    node_ids = data.pop("node_ids", None)
    for key, value in data.items():
        setattr(q, key, value)
    if "stem" in data and data["stem"]:
        q.stem_hash = stem_hash(q.stem)
        q.norm_hash, q.simhash = compute_question_hashes(q.stem)
    if node_ids is not None:
        _attach_nodes(db, q, node_ids)
    db.commit()
    db.refresh(q)
    return _serialize(q)


@router.delete("/{question_id}")
def delete_question(question_id: int, db: Session = Depends(get_db)) -> dict:
    q = db.get(Question, question_id)
    if not q:
        raise HTTPException(404, "题目不存在")
    tenancy.require_shared_owner(q)
    db.delete(q)
    db.commit()
    return {"deleted": True}


@router.post("/import", response_model=ImportResult)
def import_questions(
    payload: list[dict] = Body(..., description="题目数组，subject_id 可在每项中给出"),
    subject_id: int | None = Query(None, description="统一指定科目，覆盖每项的 subject_id"),
    db: Session = Depends(get_db),
) -> ImportResult:
    """逐条写入，用 SAVEPOINT 隔离：一条坏数据不会把前面已经写好的整批回滚掉。"""
    result = ImportResult()
    for idx, raw in enumerate(payload, start=1):
        try:
            with db.begin_nested():
                outcome = _ingest(db, raw, subject_id)
        except Exception as exc:  # noqa: BLE001
            result.failed += 1
            if len(result.messages) < 20:
                result.messages.append(f"第 {idx} 条：{exc}")
        else:
            if outcome == "skipped":
                result.skipped += 1
            else:
                result.created += 1
    db.commit()
    return result


@router.get("/export/all")
def export_questions(subject_id: int | None = None, db: Session = Depends(get_db)) -> dict:
    stmt = select(Question).options(selectinload(Question.nodes))
    if subject_id:
        stmt = stmt.where(Question.subject_id == subject_id)
    rows = db.scalars(stmt.order_by(Question.id)).all()
    subject = db.get(Subject, subject_id) if subject_id else None
    return {
        "version": 1,
        "subject": subject.name if subject else None,
        "exported_at": "",
        "count": len(rows),
        "questions": [
            {
                "subject_id": q.subject_id,
                "type": q.type,
                "stem": q.stem,
                "options": q.options,
                "answer": q.answer,
                "answer_alt": q.answer_alt,
                "analysis": q.analysis,
                "source": q.source,
                "difficulty": q.difficulty,
                "score": q.score,
                "tags": q.tags,
                "node_ids": [n.id for n in q.nodes],
            }
            for q in rows
        ],
    }
