from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.time import now_utc
from app.db.session import get_db
from app.models import (
    CodeSubmission,
    KnowledgeNode,
    Mistake,
    PracticeItem,
    PracticeSession,
    Question,
    StudySession,
)
from app.models.content import question_nodes
from app.schemas.content import QuestionPublic
from app.schemas.practice import (
    AnswerIn,
    AnswerOut,
    PracticeStartIn,
    SelfRatingIn,
    SessionDetail,
    SessionItemOut,
    SessionOut,
)
from app.services import config_service
from app.services.grading import grade
from app.services.review import apply_mastery, mark_wrong
from app.utils.code_runner import gcc_available, run_c

router = APIRouter(prefix="/practice", tags=["practice"])


def _load_session(db: Session, session_id: int) -> PracticeSession:
    session = db.scalar(
        select(PracticeSession)
        .options(selectinload(PracticeSession.items).selectinload(PracticeItem.question))
        .where(PracticeSession.id == session_id)
    )
    if not session:
        raise HTTPException(404, "练习不存在")
    return session


def _to_detail(session: PracticeSession) -> SessionDetail:
    items = sorted(session.items, key=lambda i: i.order_index)
    return SessionDetail(
        id=session.id,
        mode=session.mode,
        title=session.title,
        subject_id=session.subject_id,
        status=session.status,
        total_count=session.total_count,
        correct_count=session.correct_count,
        score=session.score,
        duration_sec=session.duration_sec,
        started_at=session.started_at,
        ended_at=session.ended_at,
        limit_min=(session.config or {}).get("limit_min"),
        items=[
            SessionItemOut(
                id=i.id,
                order_index=i.order_index,
                question=QuestionPublic.model_validate(i.question),
                user_answer=i.user_answer,
                is_correct=i.is_correct,
                score_awarded=i.score_awarded,
                time_spent_ms=i.time_spent_ms,
            )
            for i in items
        ],
    )


def _recalc(db: Session, session: PracticeSession) -> None:
    flags = db.scalars(
        select(PracticeItem.is_correct).where(PracticeItem.session_id == session.id)
    ).all()
    session.correct_count = sum(1 for v in flags if v is True)
    total_score = db.scalar(
        select(func.coalesce(func.sum(PracticeItem.score_awarded), 0.0)).where(
            PracticeItem.session_id == session.id
        )
    )
    session.score = round(float(total_score or 0), 2)


@router.post("/sessions", response_model=SessionDetail, status_code=201)
def start_session(payload: PracticeStartIn, db: Session = Depends(get_db)) -> SessionDetail:
    stmt = select(Question).where(Question.is_active.is_(True))
    if payload.subject_id:
        stmt = stmt.where(Question.subject_id == payload.subject_id)
    if payload.types:
        stmt = stmt.where(Question.type.in_(payload.types))
    if payload.difficulty:
        stmt = stmt.where(Question.difficulty.in_(payload.difficulty))
    if payload.node_ids:
        stmt = stmt.where(
            Question.id.in_(
                select(question_nodes.c.question_id).where(
                    question_nodes.c.node_id.in_(payload.node_ids)
                )
            )
        )
    if payload.only_mistakes:
        stmt = stmt.where(
            Question.id.in_(select(Mistake.question_id).where(Mistake.status == "open"))
        )
    if payload.question_ids:
        stmt = stmt.where(Question.id.in_(payload.question_ids))
    stmt = stmt.order_by(func.random() if payload.order == "random" else Question.id)
    questions = list(db.scalars(stmt.limit(payload.count)).all())
    if not questions:
        raise HTTPException(400, "按当前条件没有找到题目，先导入题库或放宽筛选条件")

    session = PracticeSession(
        mode=payload.mode,
        title=payload.title or "练习",
        subject_id=payload.subject_id,
        config=payload.model_dump(),
        total_count=len(questions),
    )
    db.add(session)
    db.flush()
    for idx, q in enumerate(questions):
        db.add(PracticeItem(session_id=session.id, question_id=q.id, order_index=idx))
    db.commit()
    return _to_detail(_load_session(db, session.id))


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(
    limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)
) -> list[PracticeSession]:
    return list(
        db.scalars(
            select(PracticeSession)
            .order_by(PracticeSession.started_at.desc())
            .limit(limit)
        ).all()
    )


@router.get("/sessions/{session_id}", response_model=SessionDetail)
def get_session(session_id: int, db: Session = Depends(get_db)) -> SessionDetail:
    return _to_detail(_load_session(db, session_id))


@router.post("/sessions/{session_id}/answer", response_model=AnswerOut)
def submit_answer(
    session_id: int, payload: AnswerIn, db: Session = Depends(get_db)
) -> AnswerOut:
    session = db.get(PracticeSession, session_id)
    if not session:
        raise HTTPException(404, "练习不存在")
    item = db.get(PracticeItem, payload.item_id)
    if not item or item.session_id != session_id:
        raise HTTPException(404, "作答记录不存在")
    if item.answered_at is not None:
        raise HTTPException(409, "该题已作答，不能重复提交")

    question = db.scalar(
        select(Question).options(selectinload(Question.nodes)).where(Question.id == item.question_id)
    )
    if not question:
        raise HTTPException(404, "题目已被删除")

    cfg = config_service.get_section(db, "grading")
    is_correct: bool | None
    ratio = 0.0
    code_meta: dict = {}

    if question.type == "code":
        cases = (question.options or {}).get("test_cases", []) if question.options else []
        if not gcc_available():
            raise HTTPException(500, "本机未找到 gcc，无法判分编程题")
        run = run_c(payload.answer, cases)
        code_meta = asdict(run)
        is_correct = run.all_passed
        ratio = (run.passed / run.total) if run.total else 0.0
    elif question.type == "subjective":
        is_correct = None
    else:
        result = grade(question.type, question.answer, payload.answer, question.answer_alt, cfg)
        is_correct = result.is_correct
        ratio = result.ratio

    item.user_answer = (payload.answer or "")[:20000]
    item.is_correct = is_correct
    item.score_awarded = round(question.score * ratio, 2)
    item.time_spent_ms = payload.time_spent_ms
    item.answered_at = now_utc()

    if code_meta:
        db.add(
            CodeSubmission(
                item_id=item.id,
                code=payload.answer,
                compile_ok=code_meta.get("compiled"),
                compile_output=code_meta.get("compile_output"),
                cases_result=code_meta.get("cases"),
                passed_count=code_meta.get("passed", 0),
                total_count=code_meta.get("total", 0),
            )
        )

    node = question.nodes[0] if question.nodes else None
    delta = 0.0
    mistake_created = False
    mistake = None
    if is_correct is not None:
        delta = apply_mastery(db, node, is_correct)

    if is_correct is False:
        mistake = db.scalar(select(Mistake).where(Mistake.question_id == question.id))
        if mistake:
            mistake.wrong_count += 1
            mistake.last_wrong_at = now_utc()
            mistake.last_wrong_answer = item.user_answer
            mistake.status = "open"
            mistake.resolved_at = None
        else:
            mistake = Mistake(
                question_id=question.id,
                subject_id=question.subject_id,
                node_id=node.id if node else None,
                last_wrong_answer=item.user_answer,
            )
            db.add(mistake)
            db.flush()
            mistake_created = True
        mark_wrong(db, "mistake", mistake.id, question.subject_id)
    elif is_correct is True and node is not None:
        # 答对不再自动解决错题，交给用户手动确认（防"蒙对就消灭"）
        pass

    db.flush()
    _recalc(db, session)
    db.commit()

    return AnswerOut(
        item_id=item.id,
        is_correct=is_correct,
        correct_answer=question.answer or "",
        analysis=question.analysis,
        score_awarded=item.score_awarded,
        mastery_delta=delta,
        mistake_created=mistake_created,
        pending_self_review=is_correct is None,
        mistake_id=mistake.id if (is_correct is False and mistake is not None) else None,
    )


@router.post("/sessions/{session_id}/self-rating", response_model=AnswerOut)
def self_rating(
    session_id: int, payload: SelfRatingIn, db: Session = Depends(get_db)
) -> AnswerOut:
    item = db.get(PracticeItem, payload.item_id)
    if not item or item.session_id != session_id:
        raise HTTPException(404, "作答记录不存在")
    question = db.scalar(
        select(Question).options(selectinload(Question.nodes)).where(Question.id == item.question_id)
    )
    if not question:
        raise HTTPException(404, "题目已被删除")
    if item.answered_at is not None:
        raise HTTPException(409, "该题已自评")

    ratio = {0: 0.0, 1: 0.5, 2: 1.0}[payload.rating]
    is_correct = payload.rating == 2
    item.user_answer = item.user_answer or ""
    item.is_correct = is_correct
    item.score_awarded = round(question.score * ratio, 2)
    item.answered_at = now_utc()

    node = question.nodes[0] if question.nodes else None
    delta = apply_mastery(db, node, payload.rating > 0)
    mistake = None
    if payload.rating == 0:
        mistake = db.scalar(select(Mistake).where(Mistake.question_id == question.id))
        if not mistake:
            mistake = Mistake(
                question_id=question.id,
                subject_id=question.subject_id,
                node_id=node.id if node else None,
            )
            db.add(mistake)
            db.flush()
        mark_wrong(db, "mistake", mistake.id, question.subject_id)

    session = db.get(PracticeSession, session_id)
    if session:
        _recalc(db, session)
    db.commit()
    return AnswerOut(
        item_id=item.id,
        is_correct=is_correct,
        correct_answer=question.answer or "",
        analysis=question.analysis,
        score_awarded=item.score_awarded,
        mastery_delta=delta,
        mistake_id=mistake.id if mistake is not None else None,
    )


@router.post("/sessions/{session_id}/finish", response_model=SessionOut)
def finish_session(session_id: int, db: Session = Depends(get_db)) -> PracticeSession:
    session = db.get(PracticeSession, session_id)
    if not session:
        raise HTTPException(404, "练习不存在")
    if session.status == "finished":
        return session
    now = now_utc()
    session.status = "finished"
    session.ended_at = now
    started = session.started_at
    if started is not None:
        session.duration_sec = max(0, int((now - started).total_seconds()))
    _recalc(db, session)

    # 刷题时长计入学习时长，仪表盘才有真实数据
    if session.duration_sec >= 60:
        db.add(
            StudySession(
                subject_id=session.subject_id,
                source="practice",
                duration_sec=session.duration_sec,
                started_at=session.started_at,
                ended_at=now,
                note=f"{session.title or '刷题'} · {session.total_count} 题",
            )
        )
    db.commit()
    db.refresh(session)
    return session


class CodeRunIn(BaseModel):
    question_id: int
    code: str = ""


@router.post("/code/run")
def run_code(payload: CodeRunIn, db: Session = Depends(get_db)) -> dict:
    """试运行编程题：只看能不能过用例，不计分、不写作答记录。"""
    q = db.get(Question, payload.question_id)
    if not q:
        raise HTTPException(404, "题目不存在")
    cases = (q.options or {}).get("test_cases", []) if q.options else []
    if not cases:
        raise HTTPException(400, "该题还没有配置测试用例（存在 options.test_cases 里）")
    if not gcc_available():
        raise HTTPException(500, "本机未找到 gcc，请先安装 MinGW / w64devkit 并加入 PATH")
    run = run_c(payload.code, cases)
    data = asdict(run)
    data["gcc_available"] = True
    return data
