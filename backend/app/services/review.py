"""间隔重复（SM-2 变体）+ 掌握度演进。

备考场景的两条硬规则：
1. 距考试不足 60 天，间隔上限压到 14 天，不能让知识点在考前飘走。
2. 逾期超过 3 天才复习，说明记忆已经凉了，强制按 1 天重排，不许"假熟练"。
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.time import now_utc
from app.models import KnowledgeNode, NodeProgress, ReviewItem, ReviewLog

EASE_MIN = 1.3
EASE_MAX = 2.8
MAX_INTERVAL = 180
EXAM_NEAR_DAYS = 60
EXAM_NEAR_MAX_INTERVAL = 14
LAPSE_OVERDUE_DAYS = 3


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def status_from_mastery(mastery: float) -> str:
    if mastery <= 0:
        return "未学习"
    if mastery < 1.2:
        return "学习中"
    if mastery < 2.4:
        return "基本掌握"
    return "熟练掌握"


def _progress_for(db: Session, node: KnowledgeNode) -> NodeProgress | None:
    """取当前账号对该知识点的进度。管理员上下文没有个人进度，返回 None。"""
    if tenancy.current_uid.get() is None:
        return None
    return db.scalar(
        select(NodeProgress).where(NodeProgress.node_id == node.id)
    )


def mastery_of(db: Session, node: KnowledgeNode) -> float:
    """读取"我"对知识点的掌握度：普通账号用个人进度，管理员用节点全局值。"""
    if tenancy.current_uid.get() is None:
        return float(node.mastery or 0)
    p = _progress_for(db, node)
    return float(p.mastery) if p else 0.0


def mastery_expr():
    """返回可在 SELECT 里当 KnowledgeNode.mastery 用的表达式（按当前账号）。

    普通账号：左连接自己的 NodeProgress，取不到按 0；管理员：直接用全局节点值。
    这样 stats / planner 的聚合查询无需逐条改写。
    """
    from app.core import tenancy as _t

    if _t.current_uid.get() is None:
        return KnowledgeNode.mastery
    return func.coalesce(
        select(NodeProgress.mastery)
        .where(NodeProgress.node_id == KnowledgeNode.id, NodeProgress.user_id == _t.current_uid.get())
        .correlate(KnowledgeNode)
        .scalar_subquery(),
        0.0,
    )


def status_expr():
    """返回当前账号的知识点 status 表达式，供聚合查询用。"""
    from app.core import tenancy as _t

    uid = _t.current_uid.get()
    if uid is None:
        return KnowledgeNode.status
    return func.coalesce(
        select(NodeProgress.status)
        .where(NodeProgress.node_id == KnowledgeNode.id, NodeProgress.user_id == uid)
        .correlate(KnowledgeNode)
        .scalar_subquery(),
        "未学习",
    )


def overlay_mastery(db: Session, nodes) -> None:
    """把节点对象的 mastery/status 覆盖成当前账号的进度，仅供响应序列化用。

    节点是从全局树 load 出来的，直接序列化会把全局掌握度暴露给每个账号。
    这里在返回前就地改写属性值（不 commit），Pydantic 序列化即得个人值。
    """
    if tenancy.current_uid.get() is None:
        return
    nodes = list(nodes)
    if not nodes:
        return
    ids = [n.id for n in nodes]
    progress = {
        p.node_id: p
        for p in db.scalars(select(NodeProgress).where(NodeProgress.node_id.in_(ids))).all()
    }
    for n in nodes:
        p = progress.get(n.id)
        n.mastery = float(p.mastery) if p else 0.0
        n.status = p.status if p else "未学习"


def set_mastery(db: Session, node: KnowledgeNode, value: float) -> None:
    """直接设置掌握度（手动调整）：普通账号写个人进度，管理员写全局节点。"""
    value = clamp(value, 0.0, 4.0)
    if tenancy.current_uid.get() is None:
        node.mastery = value
        node.status = status_from_mastery(value)
        return
    p = _progress_for(db, node)
    if p is None:
        p = NodeProgress(node_id=node.id, mastery=0.0, status="未学习")
        db.add(p)
        db.flush()
    p.mastery = value
    p.status = status_from_mastery(value)


def apply_mastery(db: Session, node: KnowledgeNode | None, is_correct: bool) -> float:
    """推进掌握度。普通账号写 NodeProgress；管理员写全局节点。

    返回本次增量，供动画/统计显示。调用方都持有 db。
    """
    if node is None:
        return 0.0
    if tenancy.current_uid.get() is None:
        before = float(node.mastery or 0)
        node.mastery = clamp(before + (0.2 if is_correct else -0.3), 0.0, 4.0)
        node.status = status_from_mastery(node.mastery)
        return round(node.mastery - before, 2)

    p = _progress_for(db, node)
    if p is None:
        p = NodeProgress(node_id=node.id, mastery=0.0, status="未学习")
        db.add(p)
        db.flush()
    before = float(p.mastery or 0)
    p.mastery = clamp(before + (0.2 if is_correct else -0.3), 0.0, 4.0)
    p.status = status_from_mastery(p.mastery)
    return round(p.mastery - before, 2)


def _next_interval(item: ReviewItem, rating: int, exam_days_left: int | None) -> tuple[float, str, float]:
    cap = MAX_INTERVAL
    if exam_days_left is not None and exam_days_left < EXAM_NEAR_DAYS:
        cap = min(cap, EXAM_NEAR_MAX_INTERVAL)

    ease = item.ease
    prev = item.interval_days

    if prev <= 0:
        table = {0: 10 / 1440, 1: 1.0, 2: 1.0, 3: 3.0}
        interval = table.get(rating, 1.0)
        state = "learning" if rating <= 2 else "review"
    elif rating == 0:
        interval = 1.0
        ease = clamp(ease - 0.2, EASE_MIN, EASE_MAX)
        state = "relearning"
    elif rating == 1:
        interval = max(1.0, prev * 1.2)
        ease = clamp(ease - 0.05, EASE_MIN, EASE_MAX)
        state = "review"
    elif rating == 2:
        interval = max(1.0, prev * ease)
        state = "review"
    else:
        interval = max(1.0, prev * ease * 1.3)
        ease = clamp(ease + 0.1, EASE_MIN, EASE_MAX)
        state = "review"

    # 逾期太久：压回 1 天
    overdue_days = (now_utc() - item.due_at).days
    if overdue_days >= LAPSE_OVERDUE_DAYS and rating >= 1:
        interval = min(interval, 1.0)
        state = "relearning"

    interval = min(interval, cap)
    return interval, state, ease


def review(
    db: Session,
    item: ReviewItem,
    rating: int,
    exam_days_left: int | None = None,
) -> ReviewItem:
    prev_interval, prev_ease = item.interval_days, item.ease
    interval, state, ease = _next_interval(item, rating, exam_days_left)

    item.interval_days = round(interval, 4)
    item.ease = round(ease, 3)
    item.state = state
    item.last_rating = rating
    item.last_reviewed_at = now_utc()
    item.reps += 1
    if rating == 0:
        item.lapses += 1
    item.due_at = now_utc() + timedelta(days=interval)

    db.add(
        ReviewLog(
            review_item_id=item.id,
            rating=rating,
            prev_interval=prev_interval,
            new_interval=item.interval_days,
            prev_ease=prev_ease,
            new_ease=item.ease,
        )
    )
    return item


def get_or_create_item(
    db: Session, item_type: str, ref_id: int, subject_id: int
) -> ReviewItem:
    item = db.scalar(
        select(ReviewItem).where(
            ReviewItem.item_type == item_type, ReviewItem.ref_id == ref_id
        )
    )
    if item:
        return item
    item = ReviewItem(
        item_type=item_type,
        ref_id=ref_id,
        subject_id=subject_id,
        due_at=now_utc(),
        state="new",
    )
    db.add(item)
    db.flush()
    return item


def mark_wrong(db: Session, item_type: str, ref_id: int, subject_id: int) -> ReviewItem:
    """答错立刻进队列，当天就要再见一次。"""
    item = get_or_create_item(db, item_type, ref_id, subject_id)
    item.due_at = now_utc()
    item.interval_days = 0
    item.state = "relearning"
    item.lapses += 1
    return item
