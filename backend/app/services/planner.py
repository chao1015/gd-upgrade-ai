"""学习计划生成。

设计原则（与用户需求对齐，不是把总时长按科目平均切）：

1. **以掌握度缺口定权重**，不以科目时长占比定权重。
   科目分到的份额 = 该科「重要度加权的未掌握量」× 该科考试权重。
   已经掌握 80% 的科目，不该再占 1/4 的时间。
2. **临考切换策略**。距考试 < 60 天，复习与错题优先级大幅上调、新学下调；
   因为考前学新知识点的收益远低于保住已学的。
3. **到期复习项优先于一切**，它已经过了遗忘曲线该复习的点，拖一天掉一天。
4. **任务数有上限**（默认 6）。列 12 条做不完的计划等于没有计划。
   预算有富余时加长主任务时长，而不是硬塞零碎任务。
5. **未完成的顺延**，但逾期 7 天以上自动放弃 —— 一直滚动的僵尸任务会让
   整个列表失去可信度，宁可明确告诉你"这条没做，算了"。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.models import (
    KnowledgeNode,
    Mistake,
    Plan,
    PlanTask,
    Question,
    ReviewItem,
    StudySession,
    Subject,
)
from app.services import config_service
from app.services.review import overlay_mastery, set_mastery

PLAN_DEFAULTS: dict[str, float | int] = {
    "max_daily_tasks": 6,
    "weak_mastery": 1.2,
    "review_item_minutes": 2.5,
    "learn_node_minutes": 20,
    "max_carry_days": 7,
}

ALGO_VERSION = "planner-1"

# 单次计时上限。忘了点"完成"就把页面关掉的情况一定会发生，
# 与其把一整夜记成学习时长，不如截断到 4 小时并在备注里留痕。
MAX_TIMER_MINUTES = 240


# ---------------------------------------------------------------- 配置


def plan_settings(db: Session) -> dict:
    merged: dict = dict(PLAN_DEFAULTS)
    section = config_service.get_section(db, "plan")
    for k, v in section.items():
        if k in merged and v is not None:
            merged[k] = v
    return merged


# ---------------------------------------------------------------- 数据准备


def _leaves(nodes: list[KnowledgeNode]) -> list[KnowledgeNode]:
    """叶子节点 = 真正能被"学习/复习"的知识点（模块、章节本身不作为任务对象）。"""
    parents = {n.parent_id for n in nodes if n.parent_id}
    return [n for n in nodes if n.id not in parents]


def _subject_stats(db: Session) -> dict[int, dict]:
    subjects = list(
        db.scalars(
            select(Subject).where(Subject.is_active.is_(True)).order_by(Subject.sort_order, Subject.id)
        ).all()
    )
    if not subjects:
        return {}

    all_nodes = list(db.scalars(select(KnowledgeNode)).all())
    overlay_mastery(db, all_nodes)
    leaves = _leaves(all_nodes)

    due = {
        int(sid): int(c)
        for sid, c in db.execute(
            select(ReviewItem.subject_id, func.count())
            .where(ReviewItem.due_at <= now_utc())
            .group_by(ReviewItem.subject_id)
        ).all()
        if sid
    }
    open_mistakes = {
        int(sid): int(c)
        for sid, c in db.execute(
            select(Question.subject_id, func.count())
            .select_from(Mistake)
            .join(Question, Mistake.question_id == Question.id)
            .where(Mistake.status == "open")
            .group_by(Question.subject_id)
        ).all()
        if sid
    }
    q_counts = {
        int(sid): int(c)
        for sid, c in db.execute(
            select(Question.subject_id, func.count()).group_by(Question.subject_id)
        ).all()
        if sid
    }

    stats: dict[int, dict] = {}
    for s in subjects:
        mine = [n for n in leaves if n.subject_id == s.id]
        # 缺口 = Σ 重要度占比 × (1 - 掌握率)。没有知识点时缺口语义上为 0（无从下手）
        gap = sum((n.importance / 5.0) * (1.0 - min(n.mastery, 4.0) / 4.0) for n in mine)
        weight = max(0.1, float(s.exam_weight or 1.0)) * max(0.5, float(s.full_score or 100) / 100.0)
        stats[s.id] = {
            "subject": s,
            "leaves": mine,
            "gap": gap,
            "weight": weight,
            "due": due.get(s.id, 0),
            "mistakes": open_mistakes.get(s.id, 0),
            "questions": q_counts.get(s.id, 0),
        }
    return stats


# ---------------------------------------------------------------- 候选任务


def build_candidates(db: Session, settings: dict, days_left: int | None) -> list[dict]:
    stats = _subject_stats(db)
    if not stats:
        return []

    scored = {sid: v["gap"] * v["weight"] for sid, v in stats.items()}
    total = sum(scored.values())
    near_exam = days_left is not None and days_left < 60
    mid_exam = days_left is not None and 60 <= days_left < 120

    cands: list[dict] = []
    for sid, info in stats.items():
        s: Subject = info["subject"]
        share = scored[sid] / total if total > 0 else 1.0 / len(stats)

        if info["due"] > 0:
            mins = int(min(45, max(8, round(info["due"] * float(settings["review_item_minutes"])))))
            cands.append(
                {
                    "task_type": "review",
                    "subject_id": sid,
                    "node_id": None,
                    "title": f"{s.name}：复习到期 {info['due']} 项",
                    "target_minutes": mins,
                    "target_count": info["due"],
                    "priority": 120.0 + min(info["due"], 40) * 2,
                    "note": "间隔重复队列已到期，优先处理",
                }
            )

        if info["mistakes"] >= 3:
            n = min(info["mistakes"], 10)
            cands.append(
                {
                    "task_type": "mistake",
                    "subject_id": sid,
                    "node_id": None,
                    "title": f"{s.name}：重做 {n} 道错题",
                    "target_minutes": int(min(40, max(10, n * 2))),
                    "target_count": n,
                    "priority": 95.0 + min(info["mistakes"], 20),
                    "note": f"当前 {info['mistakes']} 道未解决",
                }
            )

        weak = sorted(
            [n for n in info["leaves"] if 0 < n.mastery < float(settings["weak_mastery"])],
            key=lambda n: (-n.importance, n.mastery),
        )[:2]
        for n in weak:
            cands.append(
                {
                    "task_type": "learn",
                    "subject_id": sid,
                    "node_id": n.id,
                    "title": f"{s.name}：《{n.title}》",
                    "target_minutes": int(settings["learn_node_minutes"]),
                    "target_count": 0,
                    "priority": 80.0 + n.importance * 5 + (4 - n.mastery) * 4,
                    "note": f"重要度 {n.importance} · 掌握 {n.mastery:.1f}/4，该补了",
                }
            )

        fresh = sorted(
            [n for n in info["leaves"] if n.mastery <= 0 and n.status == "未学习"],
            key=lambda n: (-n.importance, n.sort_order, n.id),
        )[:1]
        for n in fresh:
            cands.append(
                {
                    "task_type": "learn",
                    "subject_id": sid,
                    "node_id": n.id,
                    "title": f"{s.name}：《{n.title}》",
                    "target_minutes": int(settings["learn_node_minutes"]),
                    "target_count": 0,
                    "priority": 60.0 + n.importance * 4,
                    "note": f"未学习 · 重要度 {n.importance}",
                }
            )

        # 没有知识点但有题库：退化为刷题任务，否则该科目永远排不进计划
        if not info["leaves"] and info["questions"] > 0:
            n = min(info["questions"], 10)
            cands.append(
                {
                    "task_type": "practice",
                    "subject_id": sid,
                    "node_id": None,
                    "title": f"{s.name}：做 {n} 道题",
                    "target_minutes": 15,
                    "target_count": n,
                    "priority": 50.0,
                    "note": "还没有建知识点，先按科目刷题",
                }
            )

    # 临考两档：<60 天大幅转向复习与错题，60–120 天温和转向。
    # 文案里说的"开始向复习倾斜"必须有对应行为，否则就是空话。
    for c in cands:
        if c["task_type"] in ("review", "mistake"):
            c["priority"] += 40 if near_exam else (18 if mid_exam else 0)
        elif near_exam:
            c["priority"] -= 25
        elif mid_exam:
            c["priority"] -= 10
        c["share"] = round(share, 4)
    return cands


def pick(
    cands: list[dict], budget: int, settings: dict
) -> list[dict]:
    """按优先级取任务，同时守住两条线：任务数上限、总时长不超过预算的 1.25 倍。"""
    cands = sorted(cands, key=lambda c: -c["priority"])
    max_tasks = int(settings["max_daily_tasks"])
    hard_cap = int(budget * 1.25) if budget > 0 else 0

    picked: list[dict] = []
    used = 0
    seen_learn: set[int] = set()
    for c in cands:
        if len(picked) >= max_tasks:
            break
        # 同一知识点不重复排两条（薄弱 + 新学可能撞上）
        if c["node_id"] and c["task_type"] == "learn":
            if c["node_id"] in seen_learn:
                continue
        if hard_cap and picked and used + c["target_minutes"] > hard_cap:
            continue
        picked.append(c)
        used += c["target_minutes"]
        if c["node_id"] and c["task_type"] == "learn":
            seen_learn.add(c["node_id"])

    # 预算富余：加长主任务，而不是硬塞零碎任务
    if picked and budget > 0 and used < budget * 0.8:
        room = int(budget * 0.95) - used
        if room > 5:
            target = next(
                (c for c in picked if c["task_type"] in ("learn", "practice")),
                picked[0],
            )
            target["target_minutes"] = min(
                60, target["target_minutes"] + room
            )

    order = {"review": 0, "mistake": 1, "learn": 2, "practice": 3}
    picked.sort(key=lambda c: (order.get(c["task_type"], 9), -c["priority"]))
    return picked


# ---------------------------------------------------------------- 顺延


def carry_over(db: Session, day: date, settings: dict) -> int:
    """把之前没做完的任务搬到今天。逾期太久或与今日任务撞知识点则放弃。"""
    iso = day.isoformat()
    max_carry = int(settings["max_carry_days"])
    stale = list(
        db.scalars(
            select(PlanTask)
            .where(PlanTask.plan_date < iso, PlanTask.status == "pending")
            .order_by(PlanTask.plan_date, -PlanTask.priority)
        ).all()
    )
    if not stale:
        return 0

    today_tasks = list(
        db.scalars(select(PlanTask).where(PlanTask.plan_date == iso)).all()
    )
    existing_nodes = {t.node_id for t in today_tasks if t.node_id}
    budget_left = int(settings["max_daily_tasks"]) - len(today_tasks)

    moved = 0
    for t in stale:
        age = (day - date.fromisoformat(t.plan_date)).days
        if age > max_carry:
            t.status = "dropped"
            t.note = f"{t.note or ''}｜逾期 {age} 天，已放弃".strip("｜")
            continue
        if t.node_id and t.node_id in existing_nodes:
            t.status = "dropped"
            t.note = f"{t.note or ''}｜今日已重新排入，避免重复".strip("｜")
            continue
        if budget_left <= 0:
            # 不再往今天堆，留在原日期继续等（下次调用会再来一次判断）
            continue
        if t.carry_over_from is None:
            t.carry_over_from = t.plan_date
        t.plan_date = iso
        t.priority += 15
        moved += 1
        budget_left -= 1
        if t.node_id:
            existing_nodes.add(t.node_id)
    return moved


# ---------------------------------------------------------------- 生成入口


def generate(db: Session, start: date, days: int = 1, rebuild: bool = True) -> dict:
    """为 start 起的 days 天生成计划。已有任务的日子默认不覆盖（保护手工调整）。"""
    settings = plan_settings(db)
    days_left = config_service.exam_days_left(db)
    exam_day = config_service.exam_date(db)
    budget = config_service.daily_goal_minutes(db)

    created = 0
    carried = 0
    skipped_days: list[str] = []

    for offset in range(max(1, days)):
        day = start + timedelta(days=offset)
        iso = day.isoformat()
        if day > exam_day:
            skipped_days.append(iso)
            continue

        existing = list(db.scalars(select(PlanTask).where(PlanTask.plan_date == iso)).all())
        if existing and rebuild:
            # 只清未完成的；今天已经做完的记录要留着，否则学习时长会被抹掉
            for t in existing:
                if t.status == "pending":
                    db.delete(t)
            db.flush()
            existing = [t for t in existing if t.status != "pending"]
        elif existing:
            # 非重建模式：已有任务就不动，保护用户手工调整
            skipped_days.append(iso)
            continue

        # 顺延必须在清理之后：否则昨天搬来的任务会被当成"今日已有任务"占满名额
        if offset == 0:
            carried += carry_over(db, day, settings)
            db.flush()

        # 已被占用的内容不再重复排（顺延来的任务也算占用）
        occupied_nodes: set[int] = set()
        occupied_slots: set[tuple[int | None, str]] = set()
        for t in db.scalars(select(PlanTask).where(PlanTask.plan_date == iso)).all():
            if t.node_id:
                occupied_nodes.add(t.node_id)
            if t.task_type != "learn":
                occupied_slots.add((t.subject_id, t.task_type))

        def _conflict(c: dict) -> bool:
            if c.get("node_id"):
                return c["node_id"] in occupied_nodes
            return (c["subject_id"], c["task_type"]) in occupied_slots

        # 当天预算：周末按配置加长
        day_budget = budget
        goal = config_service.get_section(db, "goal")
        if day.weekday() >= 5:
            try:
                day_budget = int(goal.get("daily_minutes_weekend", budget))
            except (TypeError, ValueError):
                day_budget = budget

        picked = [
            c
            for c in pick(build_candidates(db, settings, days_left), day_budget, settings)
            if not _conflict(c)
        ]
        if not picked:
            skipped_days.append(iso)
            continue

        plan = db.scalar(select(Plan).where(Plan.period_type == "day", Plan.start_date == iso))
        if plan is None:
            plan = Plan(
                period_type="day",
                start_date=iso,
                end_date=iso,
                generated_by="auto",
                algo_version=ALGO_VERSION,
            )
            db.add(plan)
            db.flush()

        for c in picked:
            db.add(
                PlanTask(
                    plan_id=plan.id,
                    plan_date=iso,
                    subject_id=c["subject_id"],
                    node_id=c["node_id"],
                    task_type=c["task_type"],
                    title=c["title"],
                    target_minutes=c["target_minutes"],
                    target_count=c["target_count"],
                    status="pending",
                    priority=round(c["priority"], 2),
                    note=c.get("note"),
                )
            )
            created += 1
        plan.note = f"{len(picked)} 项 · 预算 {day_budget} 分钟"

    db.commit()
    return {"created": created, "carried": carried, "skipped": skipped_days}


# ---------------------------------------------------------------- 读写


# ---------------------------------------------------------------- 计时


def elapsed_sec(task: PlanTask) -> int:
    if task.timer_started_at is None:
        return 0
    return max(0, int((now_utc() - task.timer_started_at).total_seconds()))


def start_timer(db: Session, task: PlanTask) -> PlanTask:
    if task.status in ("done", "done_late", "skipped", "dropped"):
        raise ValueError("这项任务已经结束了，不能再开始计时")
    if task.timer_started_at is not None:
        return task  # 幂等：重复点"开始"不重置，否则会偷掉已经计的时间
    task.timer_started_at = now_utc()
    db.commit()
    db.refresh(task)
    return task


def stop_timer(db: Session, task: PlanTask) -> int:
    """只停表，不代表完成。返回这次计了多少秒。"""
    seconds = elapsed_sec(task)
    task.timer_started_at = None
    db.commit()
    db.refresh(task)
    return seconds


def decorate(db: Session, tasks: list[PlanTask]) -> list[PlanTask]:
    subs = {s.id: s for s in db.scalars(select(Subject)).all()}
    nodes = {n.id: n for n in db.scalars(select(KnowledgeNode)).all()}
    for t in tasks:
        s = subs.get(t.subject_id or -1)
        t.subject_name = s.name if s else None
        t.subject_color = s.color if s else "gray"
        n = nodes.get(t.node_id or -1)
        t.node_title = n.title if n else None
        t.timer_elapsed_sec = elapsed_sec(t)
    return tasks


def day_summary(tasks: list[PlanTask]) -> dict:
    total = sum(t.target_minutes for t in tasks)
    done = [t for t in tasks if t.status in ("done", "done_late")]
    done_units = sum(t.actual_minutes or t.target_minutes for t in done)
    return {
        "total": len(tasks),
        "done": len(done),
        "total_minutes": total,
        "done_minutes": done_units,
        "progress": round(len(done) / len(tasks), 3) if tasks else 0.0,
    }


def complete(db: Session, task: PlanTask, minutes: int | None = None, count: int | None = None) -> PlanTask:
    """完成任务 = 记一条学习时长 + （学习类）把知识点推入复习队列。

    这是闭环的关键一步：任务的"完成"必须产生可统计的行为，
    否则计划页只是个打勾清单，仪表盘的数字永远和它对不上。

    时长口径，按优先级：
    1. 调用方显式给了 minutes（用户手填）；
    2. 任务点过"开始计时"，就用真实耗时；
    3. 都没有，才退回预计时长 —— 这种在 note 里标出来，因为它是估值不是实测。
    """
    timer_sec = elapsed_sec(task)
    used_timer = False

    if minutes is not None:
        actual_min = minutes
    elif timer_sec >= 30:
        actual_min = max(1, timer_sec // 60)
        used_timer = True
    else:
        actual_min = task.target_minutes

    # 忘记点结束（挂着过夜）时不能把 14 小时记成学习时长
    capped = False
    if actual_min > MAX_TIMER_MINUTES:
        actual_min = MAX_TIMER_MINUTES
        capped = True

    actual_cnt = count if count is not None else task.target_count

    task.status = "done_late" if task.plan_date < date.today().isoformat() else "done"
    task.actual_minutes = max(0, int(actual_min))
    task.actual_count = max(0, int(actual_cnt or 0))
    task.completed_at = now_utc()

    if actual_min > 0:
        end = now_utc()
        start_at = end - timedelta(seconds=timer_sec) if used_timer else end - timedelta(minutes=task.actual_minutes)
        tags = []
        if used_timer:
            tags.append("计时")
        if capped:
            tags.append(f"原始计时超过 {MAX_TIMER_MINUTES} 分钟已截断")
        suffix = f"（{'，'.join(tags)}）" if tags else ""
        db.add(
            StudySession(
                subject_id=task.subject_id,
                node_id=task.node_id,
                source="plan",
                duration_sec=task.actual_minutes * 60,
                started_at=start_at,
                ended_at=end,
                note=f"计划任务：{task.title}{suffix}",
            )
        )

    task.timer_started_at = None

    # 学习类任务完成后，知识点进入"学习中"，并排入间隔重复（次日再见）
    if task.node_id and task.task_type == "learn":
        node = db.get(KnowledgeNode, task.node_id)
        if node is not None and node.mastery <= 0:
            set_mastery(db, node, 0.4)
        if node is not None and task.subject_id:
            from app.services.review import get_or_create_item

            item = get_or_create_item(db, "kp", node.id, task.subject_id)
            if item.last_reviewed_at is None:
                # 当天学的，第二天必须再见一次，否则等于没学
                item.due_at = now_utc() + timedelta(days=1)
    return task


# ---------------------------------------------------------------- 月度视图

MASTERED_LINE = 2.4  # 和 stats 里"已掌握"的口径保持一致，不能各算一套
FEASIBLE_PER_WEEK = 25  # 一周能真正拿下（不是"看过"）的知识点上限，纯经验值


def month_summary(db: Session, first: date) -> dict:
    """按月看：每天排了多少、做了多少、真实学了多久。

    里程碑部分只做算术，不做承诺 —— 「还剩 N 个知识点、剩 M 周，每周要 K 个」
    是从你库里的数据推出来的，不是我替你定的目标。
    """
    first = first.replace(day=1)
    next_first = (first + timedelta(days=32)).replace(day=1)
    last = next_first - timedelta(days=1)
    today = date.today()
    exam_day = config_service.exam_date(db)

    month_start = datetime.combine(first, time.min).astimezone().astimezone(timezone.utc)
    month_end = datetime.combine(next_first, time.min).astimezone().astimezone(timezone.utc)

    tasks = list(
        db.scalars(
            select(PlanTask).where(
                PlanTask.plan_date >= first.isoformat(),
                PlanTask.plan_date <= last.isoformat(),
            )
        ).all()
    )

    by_day: dict[str, dict] = defaultdict(lambda: {"target": 0, "done_min": 0, "count": 0, "done": 0})
    by_subject: dict[int | None, dict] = defaultdict(
        lambda: {"plan_minutes": 0, "tasks": 0, "done": 0}
    )
    for t in tasks:
        b = by_day[t.plan_date]
        b["target"] += t.target_minutes
        b["count"] += 1
        sb = by_subject[t.subject_id]
        sb["plan_minutes"] += t.target_minutes
        sb["tasks"] += 1
        if t.status in ("done", "done_late"):
            b["done"] += 1
            b["done_min"] += t.actual_minutes or t.target_minutes
            sb["done"] += 1

    study_by_day: dict[str, int] = defaultdict(int)
    study_by_subject: dict[int | None, int] = defaultdict(int)
    for ended_at, sid, sec in db.execute(
        select(StudySession.ended_at, StudySession.subject_id, StudySession.duration_sec).where(
            StudySession.ended_at >= month_start, StudySession.ended_at < month_end
        )
    ).all():
        if ended_at is None:
            continue
        iso = ended_at.astimezone().date().isoformat()
        study_by_day[iso] += int((sec or 0) // 60)
        study_by_subject[sid] += int((sec or 0) // 60)

    subs = {s.id: s for s in db.scalars(select(Subject)).all()}

    days: list[dict] = []
    cursor = first
    while cursor <= last:
        iso = cursor.isoformat()
        b = by_day.get(iso) or {"target": 0, "done_min": 0, "count": 0, "done": 0}
        days.append(
            {
                "date": iso,
                "day": cursor.day,
                "weekday": cursor.weekday(),
                "task_count": b["count"],
                "done_count": b["done"],
                "target_minutes": b["target"],
                "done_minutes": b["done_min"],
                "study_minutes": study_by_day.get(iso, 0),
                "is_today": cursor == today,
                "is_past": cursor < today,
                "is_weekend": cursor.weekday() >= 5,
                "is_exam_day": cursor == exam_day,
            }
        )
        cursor += timedelta(days=1)

    subject_rows = []
    for sid, agg in by_subject.items():
        s = subs.get(sid or -1)
        subject_rows.append(
            {
                "subject_id": sid,
                "name": s.name if s else "未归科目",
                "color": s.color if s else "gray",
                "plan_minutes": agg["plan_minutes"],
                "tasks": agg["tasks"],
                "done": agg["done"],
                "study_minutes": study_by_subject.get(sid, 0),
            }
        )
    for sid, minutes in study_by_subject.items():
        if sid in by_subject:
            continue
        s = subs.get(sid or -1)
        subject_rows.append(
            {
                "subject_id": sid,
                "name": s.name if s else "未归科目",
                "color": s.color if s else "gray",
                "plan_minutes": 0,
                "tasks": 0,
                "done": 0,
                "study_minutes": minutes,
            }
        )
    subject_rows.sort(key=lambda r: -(r["plan_minutes"] + r["study_minutes"]))

    total_target = sum(d["target_minutes"] for d in days)
    total_done = sum(d["done_minutes"] for d in days)
    total_study = sum(d["study_minutes"] for d in days)
    total_tasks = sum(d["task_count"] for d in days)
    total_done_tasks = sum(d["done_count"] for d in days)
    active_days = sum(1 for d in days if d["study_minutes"] > 0 or d["done_count"] > 0)

    # 用"叶子节点"而不是硬编码 level==3：只建了两层树的人（模块直挂知识点）
    # 也该算进来，否则月度里程碑会显示"0 个知识点"，和计划页能排出任务自相矛盾。
    all_nodes = list(db.scalars(select(KnowledgeNode)).all())
    overlay_mastery(db, all_nodes)
    leaves = _leaves(all_nodes)
    leaf_total = len(leaves)
    leaf_mastered = sum(1 for n in leaves if (n.mastery or 0) >= MASTERED_LINE)
    leaf_remaining = leaf_total - leaf_mastered
    important_remaining = sum(
        1 for n in leaves if (n.importance or 0) >= 4 and (n.mastery or 0) < MASTERED_LINE
    )

    days_left = (exam_day - today).days
    weeks_left = max(1, -(-max(days_left, 1) // 7))  # 向上取整
    need_per_week = round(leaf_remaining / weeks_left, 1) if leaf_total else 0.0
    need_per_week_important = round(important_remaining / weeks_left, 1) if leaf_total else 0.0
    weeks_in_month_left = max(0, -(-max((last - max(today, first)).days, 0) // 7))
    month_due = round(need_per_week * weeks_in_month_left) if weeks_left else 0
    feasible = need_per_week <= FEASIBLE_PER_WEEK

    parts: list[str] = []
    if days_left < 0:
        parts.append("考试日期已过，可在设置里改新的日期")
    elif leaf_total == 0:
        parts.append("知识树还没建，先把考纲模块和知识点录进来，月度规划才有依据")
    else:
        parts.append(
            f"距考试 {days_left} 天（{weeks_left} 周），{leaf_total} 个知识点里还有 "
            f"{leaf_remaining} 个没到「基本掌握」，每周要拿下 {need_per_week} 个"
        )
        if not feasible:
            parts.append(
                f"这个速度不现实。只抓重要度 ≥ 4 的 {important_remaining} 个，"
                f"每周 {need_per_week_important} 个，是能做完的量"
            )
    if total_tasks:
        rate = total_done_tasks / total_tasks
        parts.append(
            f"本月排了 {total_tasks} 项、完成 {total_done_tasks} 项（{rate * 100:.0f}%），"
            f"实际学习 {total_study // 60} 小时 {total_study % 60} 分"
        )
    else:
        parts.append("本月还没有排计划")

    return {
        "month": first.strftime("%Y-%m"),
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "days": days,
        "totals": {
            "task_count": total_tasks,
            "done_count": total_done_tasks,
            "target_minutes": total_target,
            "done_minutes": total_done,
            "study_minutes": total_study,
            "active_days": active_days,
            "completion": round(total_done_tasks / total_tasks, 3) if total_tasks else 0.0,
        },
        "by_subject": subject_rows,
        "milestone": {
            "days_left": days_left,
            "weeks_left": weeks_left,
            "leaf_total": leaf_total,
            "leaf_mastered": leaf_mastered,
            "leaf_remaining": leaf_remaining,
            "important_remaining": important_remaining,
            "need_per_week": need_per_week,
            "need_per_week_important": need_per_week_important,
            "month_due": month_due,
            "weeks_in_month_left": weeks_in_month_left,
            "feasible": feasible,
            "mastered_line": MASTERED_LINE,
        },
        "advice": "；".join(parts),
    }
