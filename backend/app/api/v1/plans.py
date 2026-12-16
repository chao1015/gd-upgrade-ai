from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.db.session import get_db
from app.models import PlanTask, ReviewItem
from app.schemas.plan import (
    CompleteIn,
    DayOut,
    DaySummary,
    GenerateIn,
    TaskCreate,
    TaskOut,
    TaskPatch,
    WeekOut,
)
from app.services import config_service, planner

router = APIRouter(prefix="/plans", tags=["plans"])


# ---------------------------------------------------------------- 辅助


def _tasks(db: Session, day: date) -> list[PlanTask]:
    rows = list(
        db.scalars(
            select(PlanTask)
            .where(PlanTask.plan_date == day.isoformat())
            .order_by(PlanTask.priority.desc(), PlanTask.id)
        ).all()
    )
    # 展示顺序：复习 → 错题 → 学习 → 刷题，同组内按优先级
    order = {"review": 0, "mistake": 1, "learn": 2, "practice": 3}
    rows.sort(key=lambda t: (order.get(t.task_type, 9), -t.priority, t.id))
    return planner.decorate(db, rows)


def _advice(db: Session, day: date, tasks: list[PlanTask], summary: dict) -> str:
    days_left = config_service.exam_days_left(db)
    due = (
        db.scalar(
            select(func.count()).select_from(ReviewItem).where(ReviewItem.due_at <= now_utc())
        )
        or 0
    )
    if days_left < 0:
        return "考试日期已过，可在设置里改成新的考试日期"
    if not tasks:
        return "今天没有任务。点右上角「重新规划」，系统会按掌握度缺口重新排一次"

    parts: list[str] = []
    if summary["progress"] >= 1:
        parts.append("今天的任务已经全部完成")
    elif summary["progress"] >= 0.6:
        parts.append(f"完成 {summary['done']}/{summary['total']}，还剩 {summary['total_minutes'] - summary['done_minutes']} 分钟")
    else:
        parts.append(f"完成 {summary['done']}/{summary['total']}")

    if due:
        parts.append(f"另有 {due} 项间隔重复已到期，去「复习」页可一并处理")
    if days_left <= 60:
        parts.append(f"距考试 {days_left} 天，新学知识点已自动降权，优先保住已学的")
    elif days_left <= 120:
        parts.append(f"距考试 {days_left} 天，开始向「复习 + 错题」倾斜")
    else:
        parts.append(f"距考试 {days_left} 天，仍以推进新知识点为主")
    return "；".join(parts)


def _day_out(db: Session, day: date, tasks: list[PlanTask] | None = None) -> DayOut:
    tasks = tasks if tasks is not None else _tasks(db, day)
    summary = planner.day_summary(tasks)
    return DayOut(
        date=day.isoformat(),
        tasks=[TaskOut.model_validate(t) for t in tasks],
        summary=DaySummary(**summary),
        advice=_advice(db, day, tasks, summary),
    )


def _ensure(db: Session, day: date) -> None:
    """当天完全没任务时自动生成一次，省掉用户每天点「规划」这一步。

    只在"零任务"时触发：已经有任务（无论是自动还是手工改过）就不动，
    否则手工调整会被下一次刷新覆盖。
    """
    count = db.scalar(
        select(func.count()).select_from(PlanTask).where(PlanTask.plan_date == day.isoformat())
    )
    if count:
        return
    if day < date.today() - timedelta(days=1):
        return  # 往回翻历史页时不补生成
    planner.generate(db, day, days=1, rebuild=False)


# ---------------------------------------------------------------- 读


@router.get("/today", response_model=DayOut)
def today(
    day: date | None = Query(None, description="默认今天"),
    auto: bool = Query(True, description="无任务时自动生成"),
    db: Session = Depends(get_db),
) -> DayOut:
    target = day or date.today()
    if auto:
        _ensure(db, target)
    return _day_out(db, target)


@router.get("/monthly")
def monthly(
    month: str | None = Query(None, description="YYYY-MM，默认本月"),
    db: Session = Depends(get_db),
) -> dict:
    if month:
        try:
            first = date.fromisoformat(f"{month}-01")
        except ValueError as exc:
            raise HTTPException(400, "月份格式应为 YYYY-MM") from exc
    else:
        first = date.today().replace(day=1)
    return planner.month_summary(db, first)


@router.get("/week", response_model=WeekOut)
def week(
    start: date | None = Query(None, description="默认本周一"),
    auto: bool = Query(False, description="是否顺便生成缺失的日子（默认只读）"),
    db: Session = Depends(get_db),
) -> WeekOut:
    anchor = start or (date.today() - timedelta(days=date.today().weekday()))
    if auto:
        # 只补今天：提前把整周按当前掌握度排好没有意义，掌握度明天就变了
        planner.generate(db, date.today(), days=1, rebuild=False)
    days: list[DayOut] = []
    for i in range(7):
        d = anchor + timedelta(days=i)
        days.append(_day_out(db, d))
    return WeekOut(
        start=anchor.isoformat(),
        days=days,
        total_minutes=sum(d.summary.total_minutes for d in days),
        done_minutes=sum(d.summary.done_minutes for d in days),
    )


# ---------------------------------------------------------------- 生成


@router.post("/generate")
def generate(payload: GenerateIn, db: Session = Depends(get_db)) -> dict:
    start = payload.start or date.today()
    result = planner.generate(db, start, days=payload.days, rebuild=payload.rebuild)
    day = _day_out(db, start)
    return {**result, "today": day.model_dump()}


# ---------------------------------------------------------------- 任务维护


@router.post("/tasks", response_model=TaskOut, status_code=201)
def create_task(payload: TaskCreate, db: Session = Depends(get_db)) -> PlanTask:
    row = PlanTask(
        plan_date=payload.plan_date.isoformat(),
        subject_id=payload.subject_id,
        node_id=payload.node_id,
        task_type=payload.task_type,
        title=payload.title.strip(),
        target_minutes=payload.target_minutes,
        target_count=payload.target_count,
        status="pending",
        # 手工任务优先级给高值，排在自动任务之后不会被算法排序顶掉
        priority=900.0,
        note=payload.note,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return planner.decorate(db, [row])[0]


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def patch_task(task_id: int, payload: TaskPatch, db: Session = Depends(get_db)) -> PlanTask:
    row = db.get(PlanTask, task_id)
    if not row:
        raise HTTPException(404, "任务不存在")
    data = payload.model_dump(exclude_unset=True)
    if "plan_date" in data and data["plan_date"] is not None:
        row.plan_date = data.pop("plan_date").isoformat()
    for key, value in data.items():
        setattr(row, key, value)
    if payload.status == "pending":
        row.completed_at = None
        row.actual_minutes = 0
        row.actual_count = 0
        row.timer_started_at = None
    db.commit()
    db.refresh(row)
    return planner.decorate(db, [row])[0]


@router.post("/tasks/{task_id}/timer/start", response_model=TaskOut)
def start_timer(task_id: int, db: Session = Depends(get_db)) -> PlanTask:
    row = db.get(PlanTask, task_id)
    if not row:
        raise HTTPException(404, "任务不存在")
    try:
        planner.start_timer(db, row)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return planner.decorate(db, [row])[0]


@router.post("/tasks/{task_id}/timer/stop")
def stop_timer(task_id: int, db: Session = Depends(get_db)) -> dict:
    row = db.get(PlanTask, task_id)
    if not row:
        raise HTTPException(404, "任务不存在")
    return {"elapsed_sec": planner.stop_timer(db, row)}


@router.post("/tasks/{task_id}/complete", response_model=TaskOut)
def complete_task(task_id: int, payload: CompleteIn, db: Session = Depends(get_db)) -> PlanTask:
    row = db.get(PlanTask, task_id)
    if not row:
        raise HTTPException(404, "任务不存在")
    if row.status in ("done", "done_late"):
        raise HTTPException(409, "这项任务已经完成了")
    planner.complete(db, row, minutes=payload.minutes, count=payload.count)
    db.commit()
    db.refresh(row)
    return planner.decorate(db, [row])[0]


@router.post("/tasks/{task_id}/skip", response_model=TaskOut)
def skip_task(task_id: int, db: Session = Depends(get_db)) -> PlanTask:
    row = db.get(PlanTask, task_id)
    if not row:
        raise HTTPException(404, "任务不存在")
    row.status = "skipped"
    db.commit()
    db.refresh(row)
    return planner.decorate(db, [row])[0]


@router.delete("/tasks/{task_id}")
def delete_task(task_id: int, db: Session = Depends(get_db)) -> dict:
    row = db.get(PlanTask, task_id)
    if not row:
        raise HTTPException(404, "任务不存在")
    db.delete(row)
    db.commit()
    return {"deleted": True}
