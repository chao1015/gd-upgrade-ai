from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.session import get_db
from app.models import Exam, ExamQuestion, Question
from app.schemas.content import QuestionPublic
from app.schemas.exam import (
    BlueprintSuggest,
    ExamAnswerIn,
    ExamAnswerOut,
    ExamCreateIn,
    ExamDetail,
    ExamOut,
    ExamPaper,
    SubjectiveRateIn,
)
from app.services import exam_service

router = APIRouter(prefix="/exams", tags=["exams"])


def _load(db: Session, exam_id: int) -> Exam:
    exam = db.scalar(
        select(Exam)
        .options(selectinload(Exam.questions).selectinload(ExamQuestion.question))
        .where(Exam.id == exam_id)
    )
    if not exam:
        raise HTTPException(404, "考试不存在")
    return exam


def _meta(exam: Exam) -> dict:
    answered = sum(1 for q in exam.questions if (q.user_answer or "").strip())
    return {
        "id": exam.id,
        "title": exam.title,
        "subject_id": exam.subject_id,
        "status": exam.status,
        "total_score": exam.total_score,
        "duration_min": exam.duration_min,
        "score": exam.score,
        "question_count": len(exam.questions),
        "answered_count": answered,
        "started_at": exam.started_at,
        "submitted_at": exam.submitted_at,
        "created_at": exam.created_at,
        "seconds_left": exam_service.seconds_left(exam),
    }


def _items(exam: Exam) -> list[dict]:
    return [
        {
            "question_id": eq.question_id,
            "order_index": eq.order_index,
            "section": eq.section,
            "score": eq.score,
            "user_answer": eq.user_answer,
            "question": QuestionPublic.model_validate(eq.question) if eq.question else None,
        }
        for eq in sorted(exam.questions, key=lambda x: x.order_index)
    ]


@router.get("/suggest", response_model=BlueprintSuggest)
def suggest(
    subject_id: int,
    target_count: int | None = Query(None, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict:
    return exam_service.suggest(db, subject_id, target_count)


@router.post("", response_model=ExamOut, status_code=201)
def create_exam(payload: ExamCreateIn, db: Session = Depends(get_db)) -> dict:
    exam = exam_service.create(db, payload)
    return _meta(exam)


@router.get("", response_model=list[ExamOut])
def list_exams(
    subject_id: int | None = None,
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(Exam).options(selectinload(Exam.questions)).order_by(Exam.created_at.desc())
    if subject_id:
        stmt = stmt.where(Exam.subject_id == subject_id)
    return [_meta(e) for e in db.scalars(stmt.limit(limit)).all()]


@router.get("/{exam_id}", response_model=ExamDetail)
def get_exam(exam_id: int, db: Session = Depends(get_db)) -> dict:
    exam = _load(db, exam_id)
    data = _meta(exam)
    data["report"] = exam.report
    data["items"] = _items(exam)

    # 交卷之后才把答案和解析下发，考试中一律不给
    if exam.status == "graded":
        reveal = []
        for eq in sorted(exam.questions, key=lambda x: x.order_index):
            q = eq.question
            reveal.append(
                {
                    "question_id": eq.question_id,
                    "answer": q.answer if q else "",
                    "analysis": q.analysis if q else None,
                    "is_correct": eq.is_correct,
                    "score_awarded": eq.score_awarded,
                    "score": eq.score,
                }
            )
        data["reveal"] = reveal
    return data


@router.post("/{exam_id}/start", response_model=ExamOut)
def start_exam(exam_id: int, db: Session = Depends(get_db)) -> dict:
    exam = _load(db, exam_id)
    return _meta(exam_service.start(db, exam))


@router.post("/{exam_id}/answer", response_model=ExamAnswerOut)
def answer(exam_id: int, payload: ExamAnswerIn, db: Session = Depends(get_db)) -> dict:
    exam = _load(db, exam_id)
    return exam_service.save_answer(db, exam, payload.question_id, payload.answer)


@router.post("/{exam_id}/submit", response_model=ExamDetail)
def submit_exam(exam_id: int, db: Session = Depends(get_db)) -> dict:
    exam = _load(db, exam_id)
    exam_service.submit(db, exam)
    return get_exam(exam_id, db)


@router.post("/{exam_id}/abandon", response_model=ExamOut)
def abandon_exam(exam_id: int, db: Session = Depends(get_db)) -> dict:
    exam = _load(db, exam_id)
    return _meta(exam_service.abandon(db, exam))


@router.post("/{exam_id}/subjective", response_model=ExamDetail)
def rate_subjective(exam_id: int, payload: SubjectiveRateIn, db: Session = Depends(get_db)) -> dict:
    exam = _load(db, exam_id)
    exam_service.rate_subjective(db, exam, payload.question_id, payload.rating)
    return get_exam(exam_id, db)


@router.delete("/{exam_id}")
def delete_exam(exam_id: int, db: Session = Depends(get_db)) -> dict:
    exam = db.get(Exam, exam_id)
    if not exam:
        raise HTTPException(404, "考试不存在")
    db.delete(exam)
    db.commit()
    return {"deleted": True}
