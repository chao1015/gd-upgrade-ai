"""历年真题资料库（阶段五）：官方真题统计口径、检索与来源对比。

统计口径硬约束（docs/13-历年真题资料库方案.md §12.3）：
所有「真题统计」统一走 `official_stats_query`，只统计同时满足：
1. questions.paper_id IS NOT NULL；
2. questions.source_type = 'official'；
3. questions.is_active = 1、owner_id IS NULL；
4. 关联 exam_papers：paper_kind='official'、publish_status='published'、
   status != 'archived'、deleted_at IS NULL、copyright_status 允许转正；
5. 存在 approved 候选且 approved_question_id = questions.id、answer_origin ∈ {official, manual}。

试点卷（publish_status='pilot'）、mock/ai_generated 卷、存量未标注题、归档/软删卷、
inferred 候选全部排除；试点数据由 `pilot_stats` 单列。
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    ExamPaper,
    KnowledgeNode,
    Question,
    QuestionCandidate,
    Subject,
    question_nodes,
)
from app.schemas.exam_bank import COPYRIGHT_ALLOWED_FOR_APPROVAL
from app.services.question_dedupe import normalize_stem

# 官方口径的「已审候选」存在性条件
_APPROVED_CAND = exists(
    select(QuestionCandidate.id).where(
        QuestionCandidate.status == "approved",
        QuestionCandidate.approved_question_id == Question.id,
        QuestionCandidate.answer_origin.in_(("official", "manual")),
        QuestionCandidate.batch_id.isnot(None),
    )
)


def _official_filters() -> list[Any]:
    return [
        Question.paper_id.isnot(None),
        Question.source_type == "official",
        Question.is_active.is_(True),
        Question.owner_id.is_(None),
        ExamPaper.paper_kind == "official",
        ExamPaper.publish_status == "published",
        ExamPaper.status != "archived",
        ExamPaper.deleted_at.is_(None),
        ExamPaper.copyright_status.in_(COPYRIGHT_ALLOWED_FOR_APPROVAL),
        _APPROVED_CAND,
    ]


def official_stats_query(
    db: Session,
    *,
    subject_id: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
):
    """返回官方口径的 Question ORM 查询（已 join ExamPaper 条件）。"""
    stmt = select(Question).join(ExamPaper, ExamPaper.id == Question.paper_id).where(*_official_filters())
    if subject_id:
        stmt = stmt.where(Question.subject_id == subject_id)
    if year_from:
        stmt = stmt.where(Question.source_year >= year_from)
    if year_to:
        stmt = stmt.where(Question.source_year <= year_to)
    return stmt


def official_questions(
    db: Session,
    *,
    subject_id: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
) -> list[Question]:
    return list(db.scalars(official_stats_query(
        db, subject_id=subject_id, year_from=year_from, year_to=year_to
    )).all())


def _q_ids(questions: list[Question]) -> list[int]:
    return [q.id for q in questions]


def overview(db: Session, *, subject_id: int | None = None, year_from: int | None = None, year_to: int | None = None) -> dict[str, Any]:
    qs = official_questions(db, subject_id=subject_id, year_from=year_from, year_to=year_to)
    years = sorted({q.source_year for q in qs if q.source_year})
    return {
        "caliber": "official_published",
        "question_count": len(qs),
        "total_score": round(sum(float(q.score or 0) for q in qs), 2),
        "avg_difficulty": round(
            sum(float(q.difficulty or 3) for q in qs) / len(qs), 2
        ) if qs else None,
        "years": years,
        "subject_id": subject_id,
        "definitions": STATS_DEFINITIONS,
    }


def nodes_stats(
    db: Session, *, subject_id: int | None = None, year_from: int | None = None, year_to: int | None = None
) -> dict[str, Any]:
    qs = official_questions(db, subject_id=subject_id, year_from=year_from, year_to=year_to)
    q_by_id = {q.id: q for q in qs}
    if not qs:
        return {"question_count": 0, "nodes": [], "chapters": [], "modules": [], "definitions": STATS_DEFINITIONS}
    node_rows = db.scalars(select(KnowledgeNode)).all()
    node_by_id = {n.id: n for n in node_rows}
    pair_rows = db.execute(
        select(question_nodes.c.question_id, question_nodes.c.node_id).where(
            question_nodes.c.question_id.in_(_q_ids(qs))
        )
    ).all()
    leaf_stat: dict[int, dict[str, Any]] = {}
    all_question_ids: set[int] = set()
    for qid, nid in pair_rows:
        q = q_by_id.get(qid)
        if not q:
            continue
        all_question_ids.add(qid)
        st = leaf_stat.setdefault(nid, {"node_id": nid, "count": 0, "score": 0.0, "_qids": set()})
        if qid not in st["_qids"]:
            st["_qids"].add(qid)
            st["count"] += 1
            st["score"] += float(q.score or 0)

    def ancestors(node: KnowledgeNode) -> dict[str, Any]:
        chain: list[KnowledgeNode] = []
        cur: KnowledgeNode | None = node
        guard = 0
        while cur is not None and guard < 10:
            chain.append(cur)
            cur = node_by_id.get(cur.parent_id) if cur.parent_id else None
            guard += 1
        module = next((c for c in reversed(chain) if c.level == 1), chain[-1] if chain else node)
        chapter = next((c for c in reversed(chain) if c.level == 2), module)
        return {"module": module, "chapter": chapter}

    nodes: list[dict[str, Any]] = []
    chapter_map: dict[int, dict[str, Any]] = {}
    module_map: dict[int, dict[str, Any]] = {}
    for nid, st in leaf_stat.items():
        node = node_by_id.get(nid)
        if not node:
            continue
        anc = ancestors(node)
        qids = st["_qids"]
        nodes.append(
            {
                "node_id": nid,
                "title": node.title,
                "level": node.level,
                "module_id": anc["module"].id,
                "module_title": anc["module"].title,
                "chapter_id": anc["chapter"].id,
                "chapter_title": anc["chapter"].title,
                "count": st["count"],
                "score": round(st["score"], 2),
                "ratio": round(st["count"] / len(qs), 4) if qs else 0.0,
            }
        )
        for bucket, key_node in ((chapter_map, anc["chapter"]), (module_map, anc["module"])):
            b = bucket.setdefault(
                key_node.id,
                {"node_id": key_node.id, "title": key_node.title, "count": 0, "score": 0.0, "_qids": set()},
            )
            for qid in qids:
                if qid not in b["_qids"]:
                    b["_qids"].add(qid)
                    b["count"] += 1
                    b["score"] += float(q_by_id[qid].score or 0)

    def _finalize(bucket: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
        items = [
            {
                "node_id": b["node_id"],
                "title": b["title"],
                "count": b["count"],
                "score": round(b["score"], 2),
                "ratio": round(b["count"] / len(qs), 4) if qs else 0.0,
            }
            for b in bucket.values()
        ]
        items.sort(key=lambda x: (-x["count"], x["title"]))
        return items

    nodes.sort(key=lambda x: (-x["count"], -x["score"], x["title"]))
    return {
        "question_count": len(qs),
        "question_with_nodes": len(all_question_ids),
        "nodes": nodes,
        "chapters": _finalize(chapter_map),
        "modules": _finalize(module_map),
        "definition": (
            "考点频率：question_nodes 关联知识点的「节点-题」对计入；一题多知识点会出现在多个节点，"
            "所以各节点次数之和可能大于题量；占比 = 节点题数 / 官方口径题量；章节/模块按题去重。"
        ),
        "definitions": STATS_DEFINITIONS,
    }


def types_stats(
    db: Session, *, subject_id: int | None = None, year_from: int | None = None, year_to: int | None = None
) -> dict[str, Any]:
    qs = official_questions(db, subject_id=subject_id, year_from=year_from, year_to=year_to)
    by_type: dict[str, dict[str, Any]] = {}
    by_year_type: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for q in qs:
        t = q.type or "unknown"
        st = by_type.setdefault(t, {"type": t, "count": 0, "score": 0.0})
        st["count"] += 1
        st["score"] += float(q.score or 0)
        if q.source_year:
            y = str(q.source_year)
            yt = by_year_type[y].setdefault(t, {"type": t, "count": 0, "score": 0.0})
            yt["count"] += 1
            yt["score"] += float(q.score or 0)
    items = sorted(by_type.values(), key=lambda x: -x["count"])
    for it in items:
        it["score"] = round(it["score"], 2)
        it["ratio"] = round(it["count"] / len(qs), 4) if qs else 0.0
    years = {
        year: [
            {"type": v["type"], "count": v["count"], "score": round(v["score"], 2)}
            for v in sorted(tmap.values(), key=lambda x: -x["count"])
        ]
        for year, tmap in sorted(by_year_type.items())
    }
    return {"question_count": len(qs), "items": items, "by_year": years, "definitions": STATS_DEFINITIONS}


def difficulty_stats(
    db: Session, *, subject_id: int | None = None, year_from: int | None = None, year_to: int | None = None
) -> dict[str, Any]:
    qs = official_questions(db, subject_id=subject_id, year_from=year_from, year_to=year_to)
    dist: dict[int, int] = defaultdict(int)
    year_dist: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    for q in qs:
        d = int(q.difficulty or 3)
        dist[d] += 1
        if q.source_year:
            year_dist[str(q.source_year)][d] += 1
    items = [
        {
            "difficulty": d,
            "count": dist.get(d, 0),
            "ratio": round(dist.get(d, 0) / len(qs), 4) if qs else 0.0,
        }
        for d in range(1, 6)
    ]
    trends = {
        year: [{"difficulty": d, "count": ydist.get(d, 0)} for d in range(1, 6)]
        for year, ydist in sorted(year_dist.items())
    }
    return {"question_count": len(qs), "items": items, "by_year": trends, "definitions": STATS_DEFINITIONS}


def trend_stats(
    db: Session, *, subject_id: int | None = None, year_from: int | None = None, year_to: int | None = None
) -> dict[str, Any]:
    qs = official_questions(db, subject_id=subject_id, year_from=year_from, year_to=year_to)
    years: dict[int, dict[str, Any]] = {}
    for q in qs:
        if not q.source_year:
            continue
        item = years.setdefault(
            q.source_year,
            {"year": q.source_year, "question_count": 0, "total_score": 0.0, "types": {}},
        )
        item["question_count"] += 1
        item["total_score"] += float(q.score or 0)
        item["types"][q.type or "unknown"] = item["types"].get(q.type or "unknown", 0) + 1
    items = []
    for y in sorted(years):
        it = years[y]
        it["total_score"] = round(it["total_score"], 2)
        items.append(it)
    return {"items": items, "definitions": STATS_DEFINITIONS}


def _source_group(
    db: Session, *, source_type: str | None, subject_id: int | None, year_from: int | None, year_to: int | None
) -> dict[str, Any]:
    """来源对比：每组独立计算，绝不混入官方口径。"""
    if source_type == "official":
        qs = official_questions(db, subject_id=subject_id, year_from=year_from, year_to=year_to)
        label = "官方真题（已发布）"
    elif source_type in ("mock", "ai_generated"):
        stmt = (
            select(Question)
            .join(ExamPaper, ExamPaper.id == Question.paper_id)
            .where(
                Question.source_type == source_type,
                Question.is_active.is_(True),
                Question.owner_id.is_(None),
                ExamPaper.paper_kind == source_type,
                ExamPaper.deleted_at.is_(None),
                ExamPaper.status != "archived",
            )
        )
        if subject_id:
            stmt = stmt.where(Question.subject_id == subject_id)
        if year_from:
            stmt = stmt.where(Question.source_year >= year_from)
        if year_to:
            stmt = stmt.where(Question.source_year <= year_to)
        qs = list(db.scalars(stmt).all())
        label = {"mock": "模拟题", "ai_generated": "AI 生成题"}[source_type]
    else:
        stmt = select(Question).where(
            Question.source_type.is_(None),
            Question.is_active.is_(True),
            Question.owner_id.is_(None),
        )
        if subject_id:
            stmt = stmt.where(Question.subject_id == subject_id)
        qs = list(db.scalars(stmt).all())
        source_type = None
        label = "存量未标注来源"
    return {
        "source_type": source_type,
        "label": label,
        "question_count": len(qs),
        "total_score": round(sum(float(q.score or 0) for q in qs), 2),
        "avg_difficulty": round(sum(float(q.difficulty or 3) for q in qs) / len(qs), 2) if qs else None,
    }


def sources_stats(
    db: Session, *, subject_id: int | None = None, year_from: int | None = None, year_to: int | None = None
) -> dict[str, Any]:
    groups = [
        _source_group(db, source_type=st, subject_id=subject_id, year_from=year_from, year_to=year_to)
        for st in ("official", "mock", "ai_generated", None)
    ]
    return {
        "groups": groups,
        "note": "来源对比各组独立计算、不合并进官方真题统计口径；官方口径只含已发布 official 卷且答案已审的题。",
    }


def pilot_stats(db: Session, *, subject_id: int | None = None) -> dict[str, Any]:
    """试点数据单列（未发布），明确不计入官方真题统计。"""
    stmt = (
        select(ExamPaper)
        .where(ExamPaper.publish_status == "pilot", ExamPaper.deleted_at.is_(None))
    )
    if subject_id:
        stmt = stmt.where(ExamPaper.subject_id == subject_id)
    papers = db.scalars(stmt.order_by(ExamPaper.id.asc())).all()
    items = []
    total_q = 0
    total_approved = 0
    for p in papers:
        subject = db.get(Subject, p.subject_id)
        approved = (
            db.scalar(
                select(func.count())
                .select_from(QuestionCandidate)
                .where(
                    QuestionCandidate.paper_id == p.id,
                    QuestionCandidate.status == "approved",
                    QuestionCandidate.answer_origin.in_(("official", "manual")),
                )
            )
            or 0
        )
        total_approved += int(approved)
        q_count = (
            db.scalar(select(func.count()).select_from(Question).where(Question.paper_id == p.id)) or 0
        )
        total_q += int(q_count)
        items.append(
            {
                "paper_id": p.id,
                "title": p.title,
                "year": p.year,
                "paper_kind": p.paper_kind,
                "subject_id": p.subject_id,
                "subject_name": subject.name if subject else None,
                "status": p.status,
                "publish_status": p.publish_status,
                "approved_candidates": int(approved),
                "questions": int(q_count),
                "active_questions_visible_to_users": 0,
            }
        )
    return {
        "caliber": "pilot_not_counted",
        "note": "试点数据（未发布），不计入官方真题统计；试点卷转正题 is_active=False，普通用户不可见。",
        "paper_count": len(items),
        "approved_questions": total_approved,
        "questions": total_q,
        "items": items,
    }


def retrieve(
    db: Session,
    *,
    subject_id: int,
    year_from: int | None = None,
    year_to: int | None = None,
    years: list[int] | None = None,
    node_ids: list[int] | None = None,
    types: list[str] | None = None,
    difficulty_min: int | None = None,
    difficulty_max: int | None = None,
    source_type: str | None = None,
    keyword: str | None = None,
    exclude_ids: list[int] | None = None,
    include_pilot: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    stmt = (
        select(Question, ExamPaper)
        .join(ExamPaper, ExamPaper.id == Question.paper_id)
        .where(
            Question.subject_id == subject_id,
            Question.owner_id.is_(None),
            ExamPaper.deleted_at.is_(None),
            ExamPaper.status != "archived",
        )
    )
    if include_pilot:
        stmt = stmt.where(
            ExamPaper.publish_status.in_(("published", "pilot")),
            or_(Question.is_active.is_(True), ExamPaper.publish_status == "pilot"),
        )
    else:
        stmt = stmt.where(
            Question.is_active.is_(True), ExamPaper.publish_status == "published"
        )
    if year_from:
        stmt = stmt.where(Question.source_year >= year_from)
    if year_to:
        stmt = stmt.where(Question.source_year <= year_to)
    if years:
        stmt = stmt.where(Question.source_year.in_(years))
    if types:
        stmt = stmt.where(Question.type.in_(types))
    if difficulty_min:
        stmt = stmt.where(Question.difficulty >= difficulty_min)
    if difficulty_max:
        stmt = stmt.where(Question.difficulty <= difficulty_max)
    if source_type:
        stmt = stmt.where(Question.source_type == source_type)
    if keyword:
        stmt = stmt.where(Question.stem.contains(keyword.strip()))
    if exclude_ids:
        stmt = stmt.where(Question.id.notin_(exclude_ids))
    if node_ids:
        stmt = stmt.where(
            Question.id.in_(
                select(question_nodes.c.question_id).where(question_nodes.c.node_id.in_(node_ids))
            )
        )
    rows = db.execute(stmt.order_by(Question.id.asc()).limit(min(max(limit, 1), 100))).all()
    out: list[dict[str, Any]] = []
    for q, paper in rows:
        stem = " ".join((q.stem or "").split())
        out.append(
            {
                "question_id": q.id,
                "stem": stem if len(stem) <= 120 else stem[:120] + "…",
                "type": q.type,
                "difficulty": q.difficulty,
                "score": q.score,
                "source_year": q.source_year,
                "source_type": q.source_type,
                "node_ids": [n.id for n in q.nodes],
                "paper_id": paper.id,
                "publish_status": paper.publish_status,
            }
        )
    return out


def extract_syllabus_text(data: bytes, filename: str) -> str:
    """从考纲文件（PDF/DOCX/TXT）提取纯文本（尽力而为，不依赖 AI）。"""
    lower = (filename or "").lower()
    if lower.endswith(".pdf"):
        try:
            import pymupdf

            doc = pymupdf.open(stream=data, filetype="pdf")
            return "\n".join(page.get_text("text") for page in doc).strip()
        except Exception:  # noqa: BLE001
            return ""
    if lower.endswith(".docx"):
        try:
            import io

            from docx import Document

            doc = Document(io.BytesIO(data))
            return "\n".join(p.text for p in doc.paragraphs).strip()
        except Exception:  # noqa: BLE001
            return ""
    if lower.endswith(".txt") or lower.endswith(".md"):
        return data.decode("utf-8", errors="ignore").strip()
    return ""


STATS_DEFINITIONS = {
    "caliber": (
        "官方真题统计只统计：questions.paper_id 非空、source_type='official'、is_active=1、owner_id 为空、"
        "所属试卷 paper_kind='official' 且 publish_status='published' 且未归档未软删且版权允许、"
        "存在 approved 候选且 answer_origin∈{official, manual}。"
    ),
    "excluded": (
        "明确排除：待审/需核对/待定答案候选、answer_origin='inferred' 的 AI 推测答案、duplicate/rejected/superseded、"
        "mock/ai_generated 卷、存量 source_type IS NULL 的题、归档或软删试卷的题、publish_status='pilot' 试点卷。"
    ),
    "nodes": (
        "考点频率按「节点-题」对计入，一题多知识点会在多个节点各计一次，故节点次数之和可能大于题量；"
        "占比分母为官方口径题量；章节/模块按题去重。"
    ),
    "pilot": "试点卷数据单独返回并标注「未发布，不计入官方统计」。",
}
