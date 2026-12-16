from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.db.session import get_db
from app.models import StudySession
from app.schemas.practice import StudySessionIn, StudySessionOut

router = APIRouter(prefix="/study", tags=["study"])


def _day_bounds(day: str | None) -> tuple[datetime, datetime]:
    """按本地日期取区间，但返回 UTC 时间——库里统一存 UTC。"""
    if day:
        base = datetime.fromisoformat(day).date()
    else:
        base = datetime.now().date()
    start_local = datetime.combine(base, time.min).astimezone()
    start = start_local.astimezone(timezone.utc)
    return start, start + timedelta(days=1)


@router.post("/sessions", response_model=StudySessionOut, status_code=201)
def add_session(payload: StudySessionIn, db: Session = Depends(get_db)) -> StudySession:
    if payload.duration_sec > 12 * 3600:
        raise HTTPException(400, "单次时长超过 12 小时，请检查是否误填")
    ended = payload.ended_at or now_utc()
    started = payload.started_at or (ended - timedelta(seconds=payload.duration_sec))
    row = StudySession(
        subject_id=payload.subject_id,
        node_id=payload.node_id,
        source=payload.source,
        duration_sec=payload.duration_sec,
        started_at=started,
        ended_at=ended,
        note=payload.note,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.get("/sessions", response_model=list[StudySessionOut])
def list_sessions(
    day: str | None = Query(None, description="YYYY-MM-DD，默认今天"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[StudySession]:
    start, end = _day_bounds(day)
    return list(
        db.scalars(
            select(StudySession)
            .where(StudySession.ended_at >= start, StudySession.ended_at < end)
            .order_by(StudySession.ended_at.desc())
            .limit(limit)
        ).all()
    )


@router.delete("/sessions/{session_id}")
def delete_session(session_id: int, db: Session = Depends(get_db)) -> dict:
    row = db.get(StudySession, session_id)
    if not row:
        raise HTTPException(404, "记录不存在")
    db.delete(row)
    db.commit()
    return {"deleted": True}


@router.get("/summary")
def summary(db: Session = Depends(get_db)) -> dict:
    today_start, today_end = _day_bounds(None)
    today_sec = db.scalar(
        select(func.coalesce(func.sum(StudySession.duration_sec), 0)).where(
            StudySession.ended_at >= today_start, StudySession.ended_at < today_end
        )
    ) or 0
    week_start = today_start - timedelta(days=today_start.weekday())
    week_sec = db.scalar(
        select(func.coalesce(func.sum(StudySession.duration_sec), 0)).where(
            StudySession.ended_at >= week_start
        )
    ) or 0
    rows = db.execute(
        select(StudySession.subject_id, func.coalesce(func.sum(StudySession.duration_sec), 0))
        .where(StudySession.ended_at >= week_start)
        .group_by(StudySession.subject_id)
    ).all()
    return {
        "today_minutes": int(today_sec // 60),
        "week_minutes": int(week_sec // 60),
        "by_subject": [{"subject_id": sid, "minutes": int(sec // 60)} for sid, sec in rows],
    }
