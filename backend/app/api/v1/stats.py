from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.db.session import get_db
from app.models import (
    Exam,
    KnowledgeNode,
    Mistake,
    PlanTask,
    PracticeItem,
    Question,
    ReviewItem,
    StudySession,
    Subject,
)
from app.schemas.system import DashboardOut, StatsOut
from app.services import config_service
from app.services.review import mastery_expr, mastery_of, status_expr

router = APIRouter(prefix="/stats", tags=["stats"])

STATUS_BUCKETS = ["未学习", "学习中", "基本掌握", "熟练掌握", "需要复习"]


def _midnight_utc(day: date) -> datetime:
    return datetime.combine(day, time.min).astimezone().astimezone(timezone.utc)


def _to_local_date(dt: datetime | None) -> date | None:
    if dt is None:
        return None
    return dt.astimezone().date()


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(db: Session = Depends(get_db)) -> DashboardOut:
    today = datetime.now().date()
    today_start = _midnight_utc(today)
    today_end = today_start + timedelta(days=1)
    week_start = _midnight_utc(today - timedelta(days=today.weekday()))
    now = now_utc()

    exam = config_service.exam_date(db)
    goal = config_service.daily_goal_minutes(db)

    def minutes_between(since: datetime, until: datetime | None = None) -> int:
        stmt = select(func.coalesce(func.sum(StudySession.duration_sec), 0)).where(
            StudySession.ended_at >= since
        )
        if until:
            stmt = stmt.where(StudySession.ended_at < until)
        return int((db.scalar(stmt) or 0) // 60)

    today_minutes = minutes_between(today_start, today_end)
    week_minutes = minutes_between(week_start)

    flags = db.scalars(
        select(PracticeItem.is_correct).where(
            PracticeItem.answered_at >= today_start, PracticeItem.answered_at < today_end
        )
    ).all()
    today_questions = len(flags)
    today_correct = sum(1 for f in flags if f is True)

    review_due = db.scalar(
        select(func.count()).select_from(ReviewItem).where(ReviewItem.due_at <= now)
    ) or 0
    mistake_open = db.scalar(
        select(func.count()).select_from(Mistake).where(Mistake.status == "open")
    ) or 0
    total_questions = db.scalar(
        select(func.count()).select_from(Question).where(Question.is_active.is_(True))
    ) or 0

    # ---- 各科目进度 ----
    nodes = db.execute(
        select(KnowledgeNode.subject_id, KnowledgeNode.level, mastery_expr())
    ).all()
    node_total: dict[int, int] = {}
    node_mastered: dict[int, int] = {}
    mastery_sum: dict[int, float] = {}
    leaf_total: dict[int, int] = {}
    for sid, level, mastery in nodes:
        if level != 3:
            continue
        leaf_total[sid] = leaf_total.get(sid, 0) + 1
        mastery_sum[sid] = mastery_sum.get(sid, 0.0) + float(mastery or 0)
        if (mastery or 0) >= 2.4:
            node_mastered[sid] = node_mastered.get(sid, 0) + 1
    for sid, cnt in db.execute(
        select(KnowledgeNode.subject_id, func.count())
        .where(KnowledgeNode.level == 3)
        .group_by(KnowledgeNode.subject_id)
    ).all():
        node_total[sid] = int(cnt or 0)

    week_min_by_subject = {
        sid: int((sec or 0) // 60)
        for sid, sec in db.execute(
            select(StudySession.subject_id, func.coalesce(func.sum(StudySession.duration_sec), 0))
            .where(StudySession.ended_at >= week_start)
            .group_by(StudySession.subject_id)
        ).all()
        if sid
    }

    acc_rows = db.execute(
        select(
            Question.subject_id,
            func.count(PracticeItem.id),
            func.coalesce(
                func.sum(case((PracticeItem.is_correct.is_(True), 1), else_=0)), 0
            ),
        )
        .join(PracticeItem, PracticeItem.question_id == Question.id)
        .where(PracticeItem.answered_at >= week_start)
        .group_by(Question.subject_id)
    ).all()
    week_q_by_subject = {sid: int(cnt or 0) for sid, cnt, _ in acc_rows}
    week_ok_by_subject = {sid: int(ok or 0) for sid, _, ok in acc_rows}

    subjects = list(db.scalars(select(Subject).order_by(Subject.sort_order)).all())
    subject_progress = []
    for s in subjects:
        leaf = leaf_total.get(s.id, 0)
        subject_progress.append(
            {
                "subject_id": s.id,
                "name": s.name,
                "color": s.color,
                "node_total": node_total.get(s.id, 0),
                "node_mastered": node_mastered.get(s.id, 0),
                "mastery_ratio": round(mastery_sum.get(s.id, 0.0) / (leaf * 4), 3) if leaf else 0.0,
                "minutes_7d": week_min_by_subject.get(s.id, 0),
                "questions_7d": week_q_by_subject.get(s.id, 0),
                "accuracy_7d": (
                    round(week_ok_by_subject.get(s.id, 0) / week_q_by_subject[s.id], 3)
                    if week_q_by_subject.get(s.id)
                    else None
                ),
            }
        )

    # ---- 最近错题 / 待复习 ----
    recent_mistakes = []
    for m in db.scalars(
        select(Mistake).where(Mistake.status == "open").order_by(Mistake.last_wrong_at.desc()).limit(5)
    ).all():
        q = db.get(Question, m.question_id)
        recent_mistakes.append(
            {
                "id": m.id,
                "question_id": m.question_id,
                "subject_id": m.subject_id,
                "stem": (q.stem[:80] if q else ""),
                "wrong_count": m.wrong_count,
                "error_reason": m.error_reason,
                "last_wrong_at": m.last_wrong_at,
            }
        )

    due_reviews = []
    for item in db.scalars(
        select(ReviewItem).where(ReviewItem.due_at <= now).order_by(ReviewItem.due_at).limit(5)
    ).all():
        title = ""
        if item.item_type == "kp":
            node = db.get(KnowledgeNode, item.ref_id)
            title = node.title if node else "已删除的知识点"
        else:
            m = db.get(Mistake, item.ref_id)
            q = db.get(Question, m.question_id) if m else None
            title = (q.stem[:60] if q else "已删除的错题")
        due_reviews.append(
            {
                "id": item.id,
                "item_type": item.item_type,
                "title": title,
                "state": item.state,
                "interval_days": item.interval_days,
                "due_at": item.due_at,
            }
        )

    today_tasks = []
    for t in db.scalars(
        select(PlanTask)
        .where(PlanTask.plan_date == today.isoformat())
        .order_by(PlanTask.priority.desc())
    ).all():
        today_tasks.append(
            {
                "id": t.id,
                "title": t.title,
                "task_type": t.task_type,
                "subject_id": t.subject_id,
                "target_minutes": t.target_minutes,
                "actual_minutes": t.actual_minutes,
                "status": t.status,
            }
        )

    # ---- 连续学习天数 ----
    days = sorted(
        {
            d
            for d in (
                _to_local_date(dt)
                for dt in db.scalars(
                    select(StudySession.ended_at).where(
                        StudySession.ended_at >= _midnight_utc(today - timedelta(days=120))
                    )
                ).all()
            )
            if d
        },
        reverse=True,
    )
    streak = 0
    cursor = today
    for d in days:
        if d == cursor:
            streak += 1
            cursor -= timedelta(days=1)
        elif d < cursor:
            break

    planned_minutes = sum(t["target_minutes"] for t in today_tasks) or goal

    return DashboardOut(
        exam_date=exam.isoformat(),
        days_left=(exam - today).days,
        today_minutes=today_minutes,
        today_goal_minutes=goal,
        week_minutes=week_minutes,
        week_goal_minutes=goal * 7,
        today_questions=today_questions,
        today_correct=today_correct,
        today_accuracy=round(today_correct / today_questions, 3) if today_questions else None,
        review_due=int(review_due),
        mistake_open=int(mistake_open),
        total_questions=int(total_questions),
        streak_days=streak,
        has_data=bool(total_questions or today_questions or today_minutes),
        subject_progress=subject_progress,
        recent_mistakes=recent_mistakes,
        due_reviews=due_reviews,
        today_tasks=today_tasks,
        plan_summary={"planned_minutes": planned_minutes, "task_count": len(today_tasks)},
    )


@router.get("/overview", response_model=StatsOut)
def overview(days: int = Query(30, ge=7, le=180), db: Session = Depends(get_db)) -> StatsOut:
    today = datetime.now().date()
    start_day = today - timedelta(days=days - 1)
    start = _midnight_utc(start_day)

    trend: dict[date, dict] = {
        start_day + timedelta(days=i): {"minutes": 0, "questions": 0, "correct": 0}
        for i in range(days)
    }
    for started_at, sec in db.execute(
        select(StudySession.ended_at, StudySession.duration_sec).where(
            StudySession.ended_at >= start
        )
    ).all():
        d = _to_local_date(started_at)
        if d in trend:
            trend[d]["minutes"] += int((sec or 0) // 60)

    for answered_at, is_correct in db.execute(
        select(PracticeItem.answered_at, PracticeItem.is_correct).where(
            PracticeItem.answered_at >= start
        )
    ).all():
        d = _to_local_date(answered_at)
        if d in trend and d is not None:
            trend[d]["questions"] += 1
            if is_correct is True:
                trend[d]["correct"] += 1

    trend_list = [
        {"date": d.isoformat(), **v} for d, v in sorted(trend.items())
    ]

    subject_minutes = [
        {"subject_id": sid, "minutes": int((sec or 0) // 60)}
        for sid, sec in db.execute(
            select(StudySession.subject_id, func.coalesce(func.sum(StudySession.duration_sec), 0))
            .where(StudySession.ended_at >= start, StudySession.subject_id.is_not(None))
            .group_by(StudySession.subject_id)
        ).all()
    ]
    subject_accuracy = [
        {
            "subject_id": sid,
            "questions": int(cnt or 0),
            "correct": int(ok or 0),
            "accuracy": round(int(ok or 0) / int(cnt), 3) if cnt else None,
        }
        for sid, cnt, ok in db.execute(
            select(
                Question.subject_id,
                func.count(PracticeItem.id),
                func.coalesce(func.sum(case((PracticeItem.is_correct.is_(True), 1), else_=0)), 0),
            )
            .join(PracticeItem, PracticeItem.question_id == Question.id)
            .where(PracticeItem.answered_at >= start)
            .group_by(Question.subject_id)
        ).all()
    ]

    dist = {k: 0 for k in STATUS_BUCKETS}
    for (status,) in db.execute(
        select(status_expr()).where(KnowledgeNode.level == 3)
    ).all():
        dist[status if status in dist else "未学习"] += 1
    mastery_distribution = [{"status": k, "count": v} for k, v in dist.items()]

    mistake_trend = []
    for d in sorted(trend.keys()):
        cnt = db.scalar(
            select(func.count()).select_from(Mistake).where(
                Mistake.first_wrong_at >= _midnight_utc(d),
                Mistake.first_wrong_at < _midnight_utc(d + timedelta(days=1)),
            )
        ) or 0
        mistake_trend.append({"date": d.isoformat(), "minutes": 0, "questions": int(cnt), "correct": 0})

    exam_trend = [
        {
            "id": e.id,
            "title": e.title,
            "score": e.score,
            "total_score": e.total_score,
            "submitted_at": e.submitted_at,
        }
        for e in db.scalars(
            select(Exam).where(Exam.status == "graded").order_by(Exam.submitted_at).limit(30)
        ).all()
    ]

    weak_nodes = [
        {
            "node_id": n.id,
            "title": n.title,
            "subject_id": n.subject_id,
            "mastery": mastery_of(db, n),
            "importance": n.importance,
        }
        for n in db.scalars(
            select(KnowledgeNode)
            .where(KnowledgeNode.level == 3)
            .order_by(mastery_expr().asc(), KnowledgeNode.importance.desc())
            .limit(10)
        ).all()
    ]

    repeated = []
    for node_id, cnt, wrong_total in db.execute(
        select(Mistake.node_id, func.count(), func.sum(Mistake.wrong_count))
        .where(Mistake.node_id.is_not(None))
        .group_by(Mistake.node_id)
        .order_by(func.sum(Mistake.wrong_count).desc())
        .limit(10)
    ).all():
        node = db.get(KnowledgeNode, node_id)
        repeated.append(
            {
                "node_id": node_id,
                "title": node.title if node else f"#{node_id}",
                "mistake_count": int(cnt or 0),
                "wrong_total": int(wrong_total or 0),
            }
        )

    return StatsOut(
        range_days=days,
        trend=[{"date": t["date"], "minutes": t["minutes"], "questions": t["questions"], "correct": t["correct"]} for t in trend_list],
        subject_minutes=subject_minutes,
        subject_accuracy=subject_accuracy,
        mastery_distribution=mastery_distribution,
        mistake_trend=mistake_trend,
        exam_trend=exam_trend,
        weak_nodes=weak_nodes,
        repeated_mistake_nodes=repeated,
    )
