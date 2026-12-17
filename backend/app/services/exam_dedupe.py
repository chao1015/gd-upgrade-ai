"""历年真题资料库 · 相似度查重服务（阶段三）。

两级判定（docs/13-历年真题资料库方案.md §6）：
- 精确重复：`norm_hash` 相同（同科目 `questions` 或同科目其他试卷的当前批次候选）；
- 近似重复：64-bit SimHash 汉明距离 ≤ `exam_dup_hamming` 且 3-gram Jaccard ≥
  `exam_dup_jaccard`。

范围约定：
- `questions` 全库（仅管理员全局题 `owner_id IS NULL`），包含本卷已转正题；
- 其他试卷**当前生效批次**的候选（`parse_batches.is_current = 1`，状态非 `superseded`）；
- 排除本卷历史批次候选，避免同卷重解析时新旧批次互相判重；
- 本模块只做「检测 + 提示 + 拦截」，从不自动删除、合并、覆盖已有题目。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import ExamPaper, ParseBatch, Question, QuestionCandidate
from app.services.question_dedupe import (
    hamming_distance,
    norm_hash_of,
    trigram_jaccard,
)


def _excerpt(stem: str | None, limit: int = 80) -> str:
    text = (stem or "").strip().replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


def _source_label(paper: ExamPaper | None, seq: str | None = None) -> str | None:
    if not paper:
        return None
    bits = []
    if paper.year:
        bits.append(f"{paper.year}年")
    bits.append(paper.title or "")
    label = "".join(bits).strip() or None
    if label and seq:
        label = f"{label} 第{seq}题"
    return label


def _match_score(stem: str | None, simhash: int | None, other_stem: str | None) -> tuple[int, float] | None:
    """返回 (汉明距离, Jaccard)；不满足近似阈值返回 None。"""
    if simhash is None:
        return None
    other_sim = None
    from app.services.question_dedupe import simhash_of

    other_sim = simhash_of(other_stem)
    if other_sim is None:
        return None
    hamming = hamming_distance(simhash, other_sim)
    if hamming > int(settings.exam_dup_hamming):
        return None
    jaccard = trigram_jaccard(stem, other_stem)
    if jaccard < float(settings.exam_dup_jaccard):
        return None
    return hamming, jaccard


def find_matches(
    db: Session,
    *,
    subject_id: int | None,
    norm_hash: str | None,
    simhash: int | None,
    stem: str | None,
    paper_id: int | None,
    exclude_candidate_id: int | None = None,
    exclude_question_id: int | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """查找与给定题干重复/近似的题库题与候选。"""
    result: dict[str, Any] = {"exact": [], "similar": []}
    if subject_id is None:
        return result
    n_hash = norm_hash or norm_hash_of(stem)
    sim_hash = simhash
    if sim_hash is None and stem:
        from app.services.question_dedupe import simhash_of

        sim_hash = simhash_of(stem)

    exact: list[dict[str, Any]] = []
    similar: list[dict[str, Any]] = []

    # 1) 正式题库（全局题）
    q_stmt = select(Question).where(
        Question.subject_id == subject_id, Question.owner_id.is_(None)
    )
    if exclude_question_id is not None:
        q_stmt = q_stmt.where(Question.id != exclude_question_id)
    if n_hash:
        q_exact = db.scalars(q_stmt.where(Question.norm_hash == n_hash).limit(limit)).all()
    else:
        q_exact = []
    q_exact_ids = {q.id for q in q_exact}
    papers = {
        p.id: p
        for p in db.scalars(select(ExamPaper).where(ExamPaper.subject_id == subject_id)).all()
    }
    for q in q_exact:
        paper = papers.get(q.paper_id) if q.paper_id else None
        exact.append(
            {
                "kind": "question",
                "id": q.id,
                "question_id": q.id,
                "paper_id": q.paper_id,
                "paper_title": paper.title if paper else None,
                "source_year": q.source_year,
                "seq": None,
                "stem": _excerpt(q.stem),
                "source": q.source,
                "answer": q.answer,
                "origin": "本卷已转正" if (paper_id and q.paper_id == paper_id) else "题库已有",
                "similarity": 1.0,
                "hamming": 0,
                "jaccard": 1.0,
            }
        )

    if sim_hash is not None and stem:
        # SQLite 无法在 SQL 里算汉明距离，先按同科目取候选集在 Python 内比较；
        # 存量 2333 题全量比较 < 0.5s，超过 5 万题再改 4 段 LSH 分桶（预留）。
        for q in db.scalars(q_stmt.limit(20000)).all():
            if q.id in q_exact_ids:
                continue
            score = _match_score(stem, sim_hash, q.stem)
            if score is None:
                continue
            hamming, jaccard = score
            paper = papers.get(q.paper_id) if q.paper_id else None
            similar.append(
                {
                    "kind": "question",
                    "id": q.id,
                    "question_id": q.id,
                    "paper_id": q.paper_id,
                    "paper_title": paper.title if paper else None,
                    "source_year": q.source_year,
                    "seq": None,
                    "stem": _excerpt(q.stem),
                    "source": q.source,
                    "answer": q.answer,
                    "origin": "本卷已转正" if (paper_id and q.paper_id == paper_id) else "题库已有",
                    "similarity": round(jaccard, 4),
                    "hamming": hamming,
                    "jaccard": round(jaccard, 4),
                }
            )

    # 2) 其他试卷当前生效批次的候选
    c_stmt = (
        select(QuestionCandidate, ParseBatch)
        .join(ParseBatch, ParseBatch.id == QuestionCandidate.batch_id)
        .where(
            QuestionCandidate.subject_id == subject_id,
            ParseBatch.is_current.is_(True),
            QuestionCandidate.status.notin_(("superseded",)),
            QuestionCandidate.status != "rejected",
        )
    )
    if paper_id is not None:
        c_stmt = c_stmt.where(QuestionCandidate.paper_id != paper_id)
    if exclude_candidate_id is not None:
        c_stmt = c_stmt.where(QuestionCandidate.id != exclude_candidate_id)
    cands = db.execute(c_stmt.limit(20000)).all()
    c_exact_ids: set[int] = set()
    for cand, _batch in cands:
        if n_hash and cand.norm_hash == n_hash:
            c_exact_ids.add(cand.id)
            paper = db.get(ExamPaper, cand.paper_id)
            exact.append(
                {
                    "kind": "candidate",
                    "id": cand.id,
                    "candidate_id": cand.id,
                    "question_id": cand.approved_question_id,
                    "paper_id": cand.paper_id,
                    "paper_title": paper.title if paper else None,
                    "source_year": paper.year if paper else None,
                    "seq": cand.seq,
                    "stem": _excerpt(cand.stem),
                    "source": _source_label(paper, cand.seq),
                    "origin": "候选重复",
                    "status": cand.status,
                    "similarity": 1.0,
                    "hamming": 0,
                    "jaccard": 1.0,
                }
            )
    if sim_hash is not None and stem:
        for cand, _batch in cands:
            if cand.id in c_exact_ids:
                continue
            score = _match_score(stem, sim_hash, cand.stem)
            if score is None:
                continue
            hamming, jaccard = score
            paper = db.get(ExamPaper, cand.paper_id)
            similar.append(
                {
                    "kind": "candidate",
                    "id": cand.id,
                    "candidate_id": cand.id,
                    "question_id": cand.approved_question_id,
                    "paper_id": cand.paper_id,
                    "paper_title": paper.title if paper else None,
                    "source_year": paper.year if paper else None,
                    "seq": cand.seq,
                    "stem": _excerpt(cand.stem),
                    "source": _source_label(paper, cand.seq),
                    "origin": "候选重复",
                    "status": cand.status,
                    "similarity": round(jaccard, 4),
                    "hamming": hamming,
                    "jaccard": round(jaccard, 4),
                }
            )

    similar.sort(key=lambda x: (-x["similarity"], x["hamming"]))
    result["exact"] = exact[:limit]
    result["similar"] = similar[:limit]
    return result


def apply_duplicate_marks(db: Session, cand: QuestionCandidate) -> dict[str, Any]:
    """解析入库后给候选打重复标记（精确 → duplicate；近似 → 写相似度与 flag）。"""
    matches = find_matches(
        db,
        subject_id=cand.subject_id,
        norm_hash=cand.norm_hash,
        simhash=cand.simhash,
        stem=cand.stem,
        paper_id=cand.paper_id,
        exclude_candidate_id=cand.id,
    )
    exact = matches["exact"]
    similar = matches["similar"]
    if exact:
        first = exact[0]
        cand.status = "duplicate"
        if first["kind"] == "question":
            cand.duplicate_question_id = first["question_id"]
        else:
            cand.duplicate_candidate_id = first["candidate_id"]
        cand.similarity_score = 1.0
        flags = list(cand.review_flags or [])
        if "重复题" not in flags:
            flags.append("重复题")
        cand.review_flags = flags
    elif similar:
        first = similar[0]
        cand.similarity_score = float(first["similarity"])
        if first["kind"] == "question":
            cand.duplicate_question_id = first["question_id"]
        else:
            cand.duplicate_candidate_id = first["candidate_id"]
        flags = list(cand.review_flags or [])
        if "疑似重复" not in flags:
            flags.append("疑似重复")
        cand.review_flags = flags
        if cand.status == "pending":
            cand.status = "needs_review"
    return matches


def similar_for_candidate(db: Session, cand: QuestionCandidate) -> dict[str, Any]:
    """某个候选的重复/相似列表（含本卷已转正题提示）。"""
    matches = find_matches(
        db,
        subject_id=cand.subject_id,
        norm_hash=cand.norm_hash,
        simhash=cand.simhash,
        stem=cand.stem,
        paper_id=cand.paper_id,
        exclude_candidate_id=cand.id,
        exclude_question_id=cand.approved_question_id,
    )
    matches["candidate_id"] = cand.id
    matches["thresholds"] = {
        "hamming": int(settings.exam_dup_hamming),
        "jaccard": float(settings.exam_dup_jaccard),
    }
    return matches


__all__ = [
    "apply_duplicate_marks",
    "find_matches",
    "similar_for_candidate",
]
