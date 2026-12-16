"""模拟考试：组卷、作答、交卷判分、报告。

和「刷题」不同的三条硬规则，都来自同一个出发点——模考要像真考，否则练出来的节奏是假的：

1. **组卷结构不猜。** 广东省统考的卷面题型结构我没有权威依据，系统就不自造。
   默认只按题库里实际存在的题型分布给一份「建议蓝本」，题数、每题分值都由你改；
   卷面总分 = Σ(题数 × 每题分值)，凑不满科目满分就直说凑不满，
   不会悄悄缩放然后告诉你"这就是 200 分卷"。
2. **考试中不判分。** 刷题是即答即判，考试不是。作答接口只回「存上了」，
   对错、正确答案、解析一律不下发，直到交卷。答案可以改，这点和刷题相反。
3. **交卷才入统计。** 交卷时把整卷镜像成一条 `PracticeSession(mode=exam)`，
   题量 / 正确率 / 时长 / 错题 / 掌握度全部沿用既有口径，不另开一套算法。
   同一知识点在一张卷里最多计 3 次掌握度变化——一套卷把某个知识点从 0 打到 4
   或者打到 0，都是失真的。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.models import (
    Exam,
    ExamQuestion,
    KnowledgeNode,
    Mistake,
    PracticeItem,
    PracticeSession,
    Question,
    StudySession,
    Subject,
)
from app.services import config_service
from app.services.grading import grade
from app.services.review import apply_mastery, mark_wrong
from app.utils.code_runner import gcc_available, run_c

TYPE_ORDER = ["single", "multiple", "judge", "fill", "code", "subjective"]
TYPE_LABEL = {
    "single": "单选题",
    "multiple": "多选题",
    "judge": "判断题",
    "fill": "填空题",
    "code": "编程题",
    "subjective": "主观题",
}
VALID_TYPES = set(TYPE_LABEL)

# 单张卷子同一知识点最多计几次掌握度变化
MAX_MASTERY_HITS_PER_NODE = 3
# 交卷宽限：倒计时归零后仍接受 60 秒内的提交，超过即记为超时
SUBMIT_GRACE_SEC = 60
# 默认建议题量：再多也答不完，摸不到真实节奏
DEFAULT_SUGGEST_COUNT = 40


# ---------------------------------------------------------------- 组卷


def _avail(db: Session, subject_id: int) -> dict[str, dict]:
    rows = db.execute(
        select(Question.type, func.count(Question.id), func.avg(Question.score))
        .where(Question.subject_id == subject_id, Question.is_active.is_(True))
        .group_by(Question.type)
    ).all()
    return {
        str(t): {"count": int(c or 0), "avg_score": float(a or 2.0)}
        for t, c, a in rows
        if t in VALID_TYPES
    }


def suggest(db: Session, subject_id: int, target_count: int | None = None) -> dict:
    """按题库实际分布推一份蓝本，并把「依据」和「缺口」明确写给用户看。"""
    subject = db.get(Subject, subject_id)
    if not subject:
        raise HTTPException(404, "科目不存在")

    avail = _avail(db, subject_id)
    total_avail = sum(v["count"] for v in avail.values())
    notes: list[str] = []

    if total_avail == 0:
        return {
            "subject_id": subject.id,
            "subject_name": subject.name,
            "subject_full_score": float(subject.full_score or 100),
            "duration_min": int(subject.exam_duration_min or 120),
            "items": [],
            "raw_total": 0.0,
            "notes": ["这个科目还没有题目，先去题库导入，再来组卷。"],
        }

    base = min(target_count or DEFAULT_SUGGEST_COUNT, total_avail)
    items: list[dict] = []
    for t in TYPE_ORDER:
        info = avail.get(t)
        if not info or info["count"] <= 0:
            continue
        n = max(1, round(base * info["count"] / total_avail))
        n = min(n, info["count"])
        per = max(1.0, round(info["avg_score"], 1))
        items.append(
            {
                "type": t,
                "label": TYPE_LABEL[t],
                "count": n,
                "per_score": per,
                "available": info["count"],
            }
        )

    raw_total = sum(i["count"] * i["per_score"] for i in items)
    full = float(subject.full_score or 100)

    notes.append(
        f"题库现有 {total_avail} 道，本卷取 {sum(i['count'] for i in items)} 道，卷面合计 {raw_total:g} 分。"
    )
    if abs(raw_total - full) >= 0.5:
        scale = full / raw_total if raw_total else 1
        notes.append(
            f"卷面 {raw_total:g} 分与科目满分 {full:g} 分不一致。"
            f"想按满分时段练时间分配，就把每题分值调到合计 {full:g} 分"
            f"（各题型等比例缩放约 ×{scale:.2f}）；只想练题就不必调。"
        )
    short = [i for i in items if i["count"] >= i["available"]]
    for i in short:
        notes.append(f"{i['label']}题库只有 {i['available']} 道，已经全部取进来了。")
    notes.append(
        "这份蓝本是按你题库的题型分布推出来的，不是官方卷面结构。"
        "拿到真题卷面后，按真题的题数和分值改一次即可。"
    )

    return {
        "subject_id": subject.id,
        "subject_name": subject.name,
        "subject_full_score": full,
        "duration_min": int(subject.exam_duration_min or 120),
        "items": items,
        "raw_total": round(raw_total, 2),
        "notes": notes,
    }


def create(db: Session, payload) -> Exam:
    subject = db.get(Subject, payload.subject_id)
    if not subject:
        raise HTTPException(404, "科目不存在")
    if not payload.blueprint:
        raise HTTPException(400, "至少给一种题型")

    picked: list[tuple[int, str, float]] = []
    for item in payload.blueprint:
        if item.type not in VALID_TYPES:
            raise HTTPException(400, f"未知题型 {item.type}")
        available = db.scalar(
            select(func.count())
            .select_from(Question)
            .where(
                Question.subject_id == payload.subject_id,
                Question.type == item.type,
                Question.is_active.is_(True),
            )
        ) or 0
        if available < item.count:
            raise HTTPException(
                400,
                f"{TYPE_LABEL[item.type]}只有 {int(available)} 道，组不出 {item.count} 道。"
                f"把题数改小，或先去题库补题。",
            )
        ids = list(
            db.scalars(
                select(Question.id)
                .where(
                    Question.subject_id == payload.subject_id,
                    Question.type == item.type,
                    Question.is_active.is_(True),
                )
                .order_by(func.random())
                .limit(item.count)
            ).all()
        )
        picked.extend((qid, TYPE_LABEL[item.type], float(item.per_score)) for qid in ids)

    if not picked:
        raise HTTPException(400, "没有抽到题")

    if payload.shuffle:
        import random

        random.shuffle(picked)

    total = round(sum(s for _, _, s in picked), 2)
    exam = Exam(
        title=payload.title
        or f"{subject.name} 模考 {now_utc().astimezone():%m-%d %H:%M}",
        subject_id=payload.subject_id,
        total_score=total,
        duration_min=payload.duration_min,
        status="draft",
        config={
            "blueprint": [b.model_dump() for b in payload.blueprint],
            "subject_full_score": float(subject.full_score or 100),
            "count": len(picked),
        },
    )
    db.add(exam)
    db.flush()

    for idx, (qid, section, score) in enumerate(picked):
        db.add(
            ExamQuestion(
                exam_id=exam.id,
                question_id=qid,
                section=section,
                order_index=idx,
                score=score,
            )
        )
    db.commit()
    db.refresh(exam)
    return exam


# ---------------------------------------------------------------- 状态流转


def start(db: Session, exam: Exam) -> Exam:
    if exam.status == "graded":
        raise HTTPException(409, "这张卷已经交过了")
    if exam.status == "abandoned":
        raise HTTPException(409, "这张卷已放弃，重新组一张")
    if exam.status == "ongoing":
        return exam
    exam.status = "ongoing"
    exam.started_at = now_utc()
    db.commit()
    db.refresh(exam)
    return exam


def deadline(exam: Exam):
    if exam.started_at is None:
        return None
    return exam.started_at + timedelta(minutes=exam.duration_min)


def seconds_left(exam: Exam) -> int | None:
    if exam.status != "ongoing" or exam.started_at is None:
        return None
    dl = deadline(exam)
    return max(0, int((dl - now_utc()).total_seconds())) if dl else None


def save_answer(db: Session, exam: Exam, question_id: int, answer: str) -> dict:
    """只存答案。这一层**故意**不返回任何判分信息。"""
    if exam.status == "draft":
        raise HTTPException(409, "考试还没开始")
    if exam.status != "ongoing":
        raise HTTPException(409, "这张卷已经结束，不能再作答")

    eq = next((q for q in exam.questions if q.question_id == question_id), None)
    if eq is None:
        raise HTTPException(404, "这道题不在这张卷里")

    dl = deadline(exam)
    if dl and now_utc() > dl + timedelta(seconds=SUBMIT_GRACE_SEC):
        raise HTTPException(409, "考试时间已到，请交卷")

    eq.user_answer = (answer or "")[:20000]
    db.commit()

    answered = sum(1 for q in exam.questions if (q.user_answer or "").strip())
    return {
        "saved": True,
        "answered_count": answered,
        "question_count": len(exam.questions),
    }


# ---------------------------------------------------------------- 判分


def _evaluate(db: Session, question: Question | None, answer: str | None, cfg: dict):
    """单题判分。返回 (is_correct, ratio, meta)，code/subjective 的语义和刷题保持一致。"""
    if question is None:
        return False, 0.0, {"error": "题目已被删除"}

    if question.type == "code":
        cases = (question.options or {}).get("test_cases") or []
        if not cases:
            return False, 0.0, {"error": "该题没有配置测试用例"}
        if not gcc_available():
            return False, 0.0, {"error": "本机未找到 gcc，编程题按 0 分计"}
        run = run_c(answer or "", cases)
        ratio = (run.passed / run.total) if run.total else 0.0
        return bool(run.all_passed), ratio, {
            "passed": run.passed,
            "total": run.total,
            "compiled": run.compiled,
        }

    if question.type == "subjective":
        return None, 0.0, {}

    result = grade(question.type, question.answer, answer, question.answer_alt, cfg)
    return result.is_correct, result.ratio, {}


def submit(db: Session, exam: Exam) -> Exam:
    if exam.status == "graded":
        raise HTTPException(409, "这张卷已经交过了")
    if exam.status == "abandoned":
        raise HTTPException(409, "这张卷已放弃，交不了卷")
    if exam.status == "draft":
        raise HTTPException(409, "考试还没开始，不能交卷")

    now = now_utc()
    dl = deadline(exam)
    overtime = bool(dl and now > dl)

    cfg = config_service.get_section(db, "grading")
    node_hits: dict[int, int] = defaultdict(int)

    for eq in sorted(exam.questions, key=lambda x: x.order_index):
        question = db.get(Question, eq.question_id)
        is_correct, ratio, _meta = _evaluate(db, question, eq.user_answer, cfg)
        eq.is_correct = is_correct
        eq.score_awarded = round(float(eq.score) * ratio, 2)

        if question is None:
            continue
        node = question.nodes[0] if question.nodes else None

        if is_correct is False:
            mistake = db.scalar(select(Mistake).where(Mistake.question_id == question.id))
            if mistake:
                mistake.wrong_count += 1
                mistake.last_wrong_at = now
                mistake.last_wrong_answer = eq.user_answer
                mistake.status = "open"
                mistake.resolved_at = None
            else:
                mistake = Mistake(
                    question_id=question.id,
                    subject_id=question.subject_id,
                    node_id=node.id if node else None,
                    last_wrong_answer=eq.user_answer,
                )
                db.add(mistake)
                db.flush()
            mark_wrong(db, "mistake", mistake.id, question.subject_id)

        if is_correct is not None and node is not None:
            if node_hits[node.id] < MAX_MASTERY_HITS_PER_NODE:
                apply_mastery(db, node, is_correct)
                node_hits[node.id] += 1

    exam.score = round(sum(eq.score_awarded for eq in exam.questions), 2)
    exam.status = "graded"
    exam.submitted_at = now

    session = _mirror_session(db, exam, now, overtime)
    exam.session_id = session.id if session else None
    db.flush()

    exam.report = _build_report(db, exam, overtime)
    db.commit()
    db.refresh(exam)
    return exam


def _mirror_session(db: Session, exam: Exam, now, overtime: bool) -> PracticeSession | None:
    """把整卷镜像成一条刷题 session：题量、正确率、时长、趋势图不用再写一套统计。"""
    if exam.session_id:
        return db.get(PracticeSession, exam.session_id)

    started = exam.started_at or now
    duration = max(0, int((now - started).total_seconds()))
    flags = [eq.is_correct for eq in exam.questions]

    session = PracticeSession(
        mode="exam",
        title=exam.title,
        subject_id=exam.subject_id,
        config={"exam_id": exam.id, "overtime": overtime},
        status="finished",
        total_count=len(exam.questions),
        correct_count=sum(1 for f in flags if f is True),
        score=exam.score,
        duration_sec=duration,
        started_at=started,
        ended_at=now,
    )
    db.add(session)
    db.flush()

    for eq in sorted(exam.questions, key=lambda x: x.order_index):
        db.add(
            PracticeItem(
                session_id=session.id,
                question_id=eq.question_id,
                order_index=eq.order_index,
                user_answer=eq.user_answer,
                is_correct=eq.is_correct,
                score_awarded=eq.score_awarded,
                answered_at=now,
            )
        )

    if duration >= 60:
        db.add(
            StudySession(
                subject_id=exam.subject_id,
                source="exam",
                duration_sec=duration,
                started_at=started,
                ended_at=now,
                note=f"模拟考试：{exam.title}",
            )
        )
    return session


def _build_report(db: Session, exam: Exam, overtime: bool | None = None) -> dict:
    items = sorted(exam.questions, key=lambda x: x.order_index)
    total = float(exam.total_score or 0)
    score = float(exam.score or 0)

    by_type: dict[str, dict] = {}
    by_node: dict[int, dict] = {}
    wrong: list[dict] = []
    pending_subjective = 0

    for eq in items:
        question = db.get(Question, eq.question_id)
        label = TYPE_LABEL.get(question.type if question else "single", "未知")
        bucket = by_type.setdefault(
            question.type if question else "unknown",
            {"type": question.type if question else "unknown", "label": label,
             "count": 0, "correct": 0, "score": 0.0, "full_score": 0.0},
        )
        bucket["count"] += 1
        bucket["full_score"] += float(eq.score or 0)
        bucket["score"] += float(eq.score_awarded or 0)
        if eq.is_correct is True:
            bucket["correct"] += 1
        if question is not None and question.type == "subjective" and eq.is_correct is None:
            pending_subjective += 1

        node = question.nodes[0] if question and question.nodes else None
        if node is not None:
            nb = by_node.setdefault(
                node.id,
                {"node_id": node.id, "title": node.title, "subject_id": node.subject_id,
                 "count": 0, "wrong": 0, "score": 0.0, "full_score": 0.0},
            )
            nb["count"] += 1
            nb["full_score"] += float(eq.score or 0)
            nb["score"] += float(eq.score_awarded or 0)
            if eq.is_correct is False:
                nb["wrong"] += 1

        if eq.is_correct is False and len(wrong) < 60:
            wrong.append(
                {
                    "question_id": eq.question_id,
                    "type": question.type if question else "single",
                    "label": label,
                    "stem": (question.stem if question else "（题目已删除）")[:500],
                    "user_answer": (eq.user_answer or "")[:2000],
                    "answer": (question.answer if question else "")[:2000],
                    "analysis": (question.analysis if question else None),
                    "score_lost": round(float(eq.score or 0) - float(eq.score_awarded or 0), 2),
                }
            )

    session = db.get(PracticeSession, exam.session_id) if exam.session_id else None
    duration = session.duration_sec if session else 0

    if overtime is None:
        dl = deadline(exam)
        overtime = bool(dl and exam.submitted_at and exam.submitted_at > dl)
    if exam.status == "ongoing" and exam.report:
        overtime = bool(exam.report.get("overtime"))

    prev = db.scalar(
        select(Exam)
        .where(
            Exam.subject_id == exam.subject_id,
            Exam.status == "graded",
            Exam.id != exam.id,
            Exam.submitted_at.is_not(None),
        )
        .order_by(Exam.submitted_at.desc())
        .limit(1)
    )
    compare = None
    if prev is not None:
        def pct(e):
            return round(float(e.score) / float(e.total_score) * 100, 1) if e.total_score else 0.0

        compare = {
            "exam_id": prev.id,
            "title": prev.title,
            "rate": pct(prev),
            "delta": round(pct(exam) - pct(prev), 1),
        }

    rate = round(score / total * 100, 1) if total else 0.0
    weakest = sorted(
        [n for n in by_node.values() if n["wrong"] > 0],
        key=lambda n: (-n["wrong"], -(n["full_score"] - n["score"])),
    )[:3]

    if pending_subjective:
        tail = f"另有 {pending_subjective} 道主观题未判，自评后总分才准。"
    else:
        tail = ""
    if rate < 50:
        head = f"得分率 {rate}%，这套卷还不到一半。"
        advice = head + "别急着刷新卷，先把错题清单里重复出现的知识点补掉——模考的价值在错题，不在分数。" + tail
    elif rate < 75:
        head = f"得分率 {rate}%，过半但离稳还不够。"
        advice = head + "错得集中的知识点优先补，剩下的时间拿去练时间分配，别在会做的题上磨太久。" + tail
    else:
        head = f"得分率 {rate}%，这套卷基本吃得下。"
        advice = head + "接下来重点是提速和防手滑，而不是继续堆新题。" + tail
    if weakest:
        names = "、".join(n["title"] for n in weakest)
        advice += f"本次错得最多的是：{names}。"

    return {
        "score": round(score, 2),
        "total_score": round(total, 2),
        "rate": rate,
        "correct_count": sum(1 for eq in items if eq.is_correct is True),
        "question_count": len(items),
        "answered_count": sum(1 for eq in items if (eq.user_answer or "").strip()),
        "duration_sec": duration,
        "duration_limit_sec": int(exam.duration_min) * 60,
        "overtime": bool(overtime),
        "pending_subjective": pending_subjective,
        "by_type": sorted(by_type.values(), key=lambda x: -x["full_score"]),
        "by_node": sorted(by_node.values(), key=lambda x: (-x["wrong"], -x["full_score"]))[:10],
        "wrong_items": wrong,
        "compare": compare,
        "advice": advice,
    }


def rate_subjective(db: Session, exam: Exam, question_id: int, rating: int) -> Exam:
    if exam.status != "graded":
        raise HTTPException(409, "先交卷，再自评主观题")
    eq = next((q for q in exam.questions if q.question_id == question_id), None)
    if eq is None:
        raise HTTPException(404, "这道题不在这张卷里")
    question = db.get(Question, eq.question_id)
    if question is None or question.type != "subjective":
        raise HTTPException(400, "只有主观题需要自评")

    ratio = {0: 0.0, 1: 0.5, 2: 1.0}[rating]
    eq.is_correct = rating == 2
    eq.score_awarded = round(float(eq.score) * ratio, 2)

    if eq.is_correct is False:
        node = question.nodes[0] if question.nodes else None
        mistake = db.scalar(select(Mistake).where(Mistake.question_id == question.id))
        if not mistake:
            mistake = Mistake(
                question_id=question.id,
                subject_id=question.subject_id,
                node_id=node.id if node else None,
                last_wrong_answer=eq.user_answer,
            )
            db.add(mistake)
            db.flush()
        mark_wrong(db, "mistake", mistake.id, question.subject_id)

    exam.score = round(sum(q.score_awarded for q in exam.questions), 2)
    session = db.get(PracticeSession, exam.session_id) if exam.session_id else None
    if session:
        session.score = exam.score
        session.correct_count = sum(1 for q in exam.questions if q.is_correct is True)
        items = list(db.scalars(select(PracticeItem).where(PracticeItem.session_id == session.id)).all())
        for pi in items:
            if pi.question_id == question_id:
                pi.is_correct = eq.is_correct
                pi.score_awarded = eq.score_awarded

    exam.report = _build_report(db, exam)
    db.commit()
    db.refresh(exam)
    return exam


def abandon(db: Session, exam: Exam) -> Exam:
    if exam.status == "graded":
        raise HTTPException(409, "已交卷的卷子不能放弃")
    exam.status = "abandoned"
    db.commit()
    db.refresh(exam)
    return exam
