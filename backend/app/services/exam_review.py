"""历年真题资料库（阶段三）：核定答案 / 转正 / 发布 / 溯源 / 抽样核验 / 质量统计。

所有写操作都要求调用方（API 层）先完成 `require_admin()` 与解析冻结校验；
本模块负责业务规则与事务（commit 由本模块完成），并在关键动作写
`candidate_revisions` 与 `exam_audit` 审计。
"""

from __future__ import annotations

import hashlib
import math
import random
import re
import unicodedata
import uuid
from collections import Counter
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import now_utc
from app.models import (
    CandidateRevision,
    ExamPaper,
    ExamPaperFile,
    ExamPaperPage,
    KnowledgeNode,
    ParseBatch,
    ParseQualityReview,
    Question,
    QuestionCandidate,
    Subject,
)
from app.schemas.exam_bank import COPYRIGHT_ALLOWED_FOR_APPROVAL, PAPER_KINDS
from app.services import exam_audit
from app.services.exam_dedupe import find_matches
from app.services.question_dedupe import compute_question_hashes, normalize_stem

VALID_QUESTION_TYPES = ("single", "multiple", "judge", "fill", "code", "subjective")
CHOICE_TYPES = ("single", "multiple")
KIND_LABELS = {"official": "真题", "mock": "模拟题", "ai_generated": "AI生成题"}
ANSWER_FLAGS = (
    "答案未在原文找到",
    "AI推测答案",
    "答案卷未上传",
    "答案不在选项内",
    "答案匹配不确定",
    "答案卷与题目卷不一致",
)
FIELD_FLAGS = ("选项缺失", "分值缺失", "难度未标注", "知识点未标注", "低置信", "题型未识别")


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------


def normalize_answer_for_compare(value: str | None) -> str:
    """答案比较用归一化：全半角统一、小写、去空白标点；纯选项字母排序。"""
    s = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    s = re.sub(r"[\s，。；、,.;:：!！?？\"'“”‘’()（）]+", "", s)
    if s and len(s) <= 6 and re.fullmatch(r"[a-f]+", s):
        return "".join(sorted(s))
    return s


def _norm_options_for_compare(options: list | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for opt in options or []:
        if not isinstance(opt, dict):
            continue
        out[str(opt.get("key") or "").strip().upper()] = normalize_stem(str(opt.get("text") or ""))
    return out


def _contains_norm(haystack: str | None, needle: str | None) -> bool:
    """归一化包含判断（去空白/标点后包含）。"""
    h = normalize_stem(haystack)
    n = normalize_stem(needle)
    if not h or not n:
        return False
    return n in h


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    """二项比例的 Wilson 95% 置信区间；n=0 返回 (None, None)。"""
    if n <= 0:
        return None, None
    p = successes / n
    z2 = z * z
    denom = 1 + z2 / n
    center = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def _stem_hash(stem: str) -> str:
    return hashlib.sha256("".join((stem or "").split()).encode("utf-8")).hexdigest()


def _revision(
    db: Session,
    cand: QuestionCandidate,
    action: str,
    actor_id: int | None,
    actor_name: str | None,
    *,
    diff: dict | None = None,
    note: str | None = None,
    batch_id: int | None = None,
) -> CandidateRevision:
    rev = CandidateRevision(
        candidate_id=cand.id,
        paper_id=cand.paper_id,
        batch_id=cand.batch_id if batch_id is None else batch_id,
        action=action,
        actor_id=actor_id,
        actor_name=actor_name,
        diff=diff,
        note=note,
    )
    db.add(rev)
    return rev


def _recount_approved(db: Session, paper: ExamPaper) -> int:
    count = (
        db.scalar(
            select(func.count())
            .select_from(QuestionCandidate)
            .where(
                QuestionCandidate.paper_id == paper.id,
                QuestionCandidate.status == "approved",
            )
        )
        or 0
    )
    paper.approved_count = int(count)
    return paper.approved_count


# ---------------------------------------------------------------------------
# 核定答案
# ---------------------------------------------------------------------------


def resolve_answer(
    db: Session,
    cand: QuestionCandidate,
    *,
    answer: str | None,
    note: str | None,
    answer_file_id: int | None,
    answer_page_no: int | None,
    answer_raw_text: str | None,
    actor_id: int | None,
    actor_name: str | None,
    ip: str | None = None,
) -> QuestionCandidate:
    """管理员核定答案（→ answer_origin='manual'），必须填写核定依据 note。"""
    if cand.status == "superseded":
        raise HTTPException(409, "该候选题已被新解析批次替代（只读保留），不可操作")
    if cand.status == "rejected":
        raise HTTPException(409, "该候选题已忽略，不可再核定答案")
    if cand.status == "approved":
        raise HTTPException(409, "该候选题已转正，如需修改请在题库中编辑或先撤回")
    note_clean = (note or "").strip()
    if not note_clean:
        raise HTTPException(422, "核定答案必须填写核定依据 note")

    final_answer = (answer if answer is not None else cand.ai_suggested_answer) or ""
    final_answer = final_answer.strip()
    if not final_answer:
        raise HTTPException(422, "核定答案不能为空（请填写 answer 或先由 AI 给出建议答案）")
    if cand.question_type in CHOICE_TYPES:
        keys = {str(o.get("key", "")).strip().upper() for o in (cand.options or []) if isinstance(o, dict)}
        letters = {ch for ch in final_answer.upper() if ch.isalpha()}
        if not letters or not letters.issubset(keys):
            raise HTTPException(422, "答案不在选项字母范围内")
        if cand.question_type == "single" and len(letters) > 1:
            raise HTTPException(422, "单选题答案只能有一个选项字母")

    # 可选：标注人工认定的原文出处（必须真实存在于本题原文/答案卷分页）
    file_id = answer_file_id
    page_no = answer_page_no
    raw_text = (answer_raw_text or "").strip() or None
    if any(v is not None for v in (file_id, page_no, raw_text)):
        if file_id is None or page_no is None:
            raise HTTPException(422, "标注出处时 answer_file_id 与 answer_page_no 必填")
        file = db.get(ExamPaperFile, file_id)
        if not file or file.paper_id != cand.paper_id:
            raise HTTPException(422, "答案出处文件不属于该试卷")
        page = db.scalar(
            select(ExamPaperPage).where(
                ExamPaperPage.file_id == file_id, ExamPaperPage.page_no == page_no
            )
        )
        if not page:
            raise HTTPException(422, "答案出处页码不存在")
        if raw_text and not _contains_norm(page.text_content, raw_text):
            raise HTTPException(422, "答案原文片段在该页原文中找不到，请核对页码或原文")
    else:
        file_id, page_no, raw_text = (
            cand.answer_file_id,
            cand.answer_page_no,
            cand.answer_raw_text,
        )

    before = {
        "answer": cand.answer,
        "answer_origin": cand.answer_origin,
        "answer_file_id": cand.answer_file_id,
        "answer_page_no": cand.answer_page_no,
        "answer_raw_text": cand.answer_raw_text,
    }
    cand.answer = final_answer
    cand.answer_origin = "manual"
    cand.answer_file_id = file_id
    cand.answer_page_no = page_no
    cand.answer_raw_text = raw_text
    flags = [f for f in (cand.review_flags or []) if f not in ANSWER_FLAGS]
    if not cand.review_flags or flags != list(cand.review_flags):
        cand.review_flags = flags
    if cand.status in ("pending", "needs_review") and cand.status != "duplicate":
        cand.status = "needs_review" if flags else "pending"
    after = {
        "answer": cand.answer,
        "answer_origin": cand.answer_origin,
        "answer_file_id": cand.answer_file_id,
        "answer_page_no": cand.answer_page_no,
        "answer_raw_text": cand.answer_raw_text,
    }
    diff = {
        k: {"before": before[k], "after": after[k]} for k in before if before[k] != after[k]
    }
    cand.reviewed_by = actor_id
    cand.reviewed_at = now_utc()
    _revision(db, cand, "resolve_answer", actor_id, actor_name, diff=diff, note=note_clean)
    db.commit()
    db.refresh(cand)
    exam_audit.log_event(
        "candidate_resolve_answer",
        cand.paper_id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=ip,
        candidate_id=cand.id,
        answer=final_answer,
        note=note_clean,
    )
    return cand


# ---------------------------------------------------------------------------
# 转正（审核通过）
# ---------------------------------------------------------------------------


def _check_paper_approvable(paper: ExamPaper) -> None:
    if paper.deleted_at is not None:
        raise HTTPException(404, "试卷不存在或已删除")
    if paper.status == "archived":
        raise HTTPException(409, "已归档试卷不可转正")
    if paper.paper_kind not in PAPER_KINDS:
        raise HTTPException(409, "试卷来源类型不合法")
    if paper.copyright_status not in COPYRIGHT_ALLOWED_FOR_APPROVAL:
        raise HTTPException(
            409,
            {
                "message": f"版权状态为 {paper.copyright_status}，不允许转正入正式题库；请先补全版权信息",
                "code": "copyright_blocked",
            },
        )


def _validate_answer_evidence(db: Session, cand: QuestionCandidate) -> None:
    """official 答案必须带齐出处，且原文可校验；manual 给了出处也要可校验。"""
    if cand.answer_origin == "official":
        if not (cand.answer_file_id and cand.answer_page_no and (cand.answer_raw_text or "").strip()):
            raise HTTPException(
                409,
                {
                    "message": "答案来源为 official 但缺少出处（文件/页码/原文），请重新核定答案",
                    "code": "answer_evidence_missing",
                },
            )
    if cand.answer_origin in ("official", "manual") and cand.answer_file_id:
        file = db.get(ExamPaperFile, cand.answer_file_id)
        if not file or file.paper_id != cand.paper_id:
            raise HTTPException(
                409,
                {"message": "答案出处文件已失效，请重新核定答案", "code": "answer_evidence_missing"},
            )
        page = db.scalar(
            select(ExamPaperPage).where(
                ExamPaperPage.file_id == cand.answer_file_id,
                ExamPaperPage.page_no == cand.answer_page_no,
            )
        )
        raw = cand.answer_raw_text or ""
        if page is None or (raw.strip() and not _contains_norm(page.text_content, raw)):
            raise HTTPException(
                409,
                {"message": "答案原文出处与留档原文不一致，请重新核定答案", "code": "answer_evidence_missing"},
            )


def _sync_question_fields(
    q: Question,
    cand: QuestionCandidate,
    *,
    paper: ExamPaper,
    subject: Subject,
    defaulted: list[str],
) -> None:
    q.type = cand.question_type
    q.stem = cand.stem
    q.options = cand.options
    q.answer = cand.answer or ""
    q.analysis = cand.analysis
    q.difficulty = cand.difficulty or 3
    q.score = cand.score if cand.score is not None else 2.0
    q.source_type = paper.paper_kind
    q.paper_id = paper.id
    q.source_year = paper.year
    q.source = _source_label(paper, subject, cand.seq)
    q.tags = _question_tags(cand, paper, subject)
    q.norm_hash, q.simhash = compute_question_hashes(cand.stem)
    q.stem_hash = cand.stem_hash or _stem_hash(cand.stem)
    if defaulted:
        q.source = q.source


def _source_label(paper: ExamPaper, subject: Subject | None, seq: str | None) -> str:
    year = f"{paper.year}年" if paper.year else ""
    subject_name = subject.name if subject else ""
    kind = KIND_LABELS.get(paper.paper_kind, paper.paper_kind)
    label = f"{year}{subject_name}·{kind}·第{seq or '?'}题"
    return label[:128]


def _question_tags(cand: QuestionCandidate, paper: ExamPaper, subject: Subject | None) -> list[str]:
    tags: list[str] = []
    if paper.year:
        tags.append(f"{paper.year}年真题")
    tags.append(KIND_LABELS.get(paper.paper_kind, paper.paper_kind))
    tags.append("解析:AI辅助")
    if cand.confidence:
        tags.append(f"AI置信度:{cand.confidence}")
    return list(dict.fromkeys(tags))


def approve_candidate(
    db: Session,
    cand: QuestionCandidate,
    *,
    force: bool = False,
    reason: str | None = None,
    no_official_answer: bool = False,
    note: str | None = None,
    actor_id: int | None,
    actor_name: str | None,
    ip: str | None = None,
) -> tuple[Question, bool]:
    """审核通过 → 转正为正式 `Question`。返回 (question, created)。"""
    paper = db.get(ExamPaper, cand.paper_id)
    if paper is None:
        raise HTTPException(404, "试卷不存在")
    if cand.status == "approved" and cand.approved_question_id:
        existing = db.get(Question, cand.approved_question_id)
        if existing is not None:
            # 幂等：以试卷发布状态为准修正 is_active
            want_active = paper.publish_status == "published" and paper.status != "archived"
            if bool(existing.is_active) != want_active:
                existing.is_active = want_active
                db.commit()
            return existing, False
        # 题目被删除：允许重新转正
        cand.status = "needs_review"
        cand.approved_question_id = None
    if cand.status == "superseded":
        raise HTTPException(409, "该候选题已被新解析批次替代，不可转正")
    if cand.status == "rejected":
        raise HTTPException(409, "该候选题已忽略，不可转正")
    _check_paper_approvable(paper)

    batch = db.get(ParseBatch, cand.batch_id)
    if batch is None or not batch.is_current:
        raise HTTPException(409, "仅当前生效批次的候选题可通过")

    stem = (cand.stem or "").strip()
    if not stem:
        raise HTTPException(422, "题干为空，不可转正")
    if cand.question_type not in VALID_QUESTION_TYPES:
        raise HTTPException(422, "题型未识别，请先编辑题型后再通过")

    note_clean = (note or "").strip() or None
    defaulted: list[str] = []
    if cand.difficulty is None:
        defaulted.append("difficulty=3")
    if cand.score is None:
        defaulted.append("score=2.0")

    # 答案门槛
    if no_official_answer:
        if cand.question_type not in ("subjective", "code", "fill"):
            raise HTTPException(422, "只有主观/编程/填空题可勾选「无标准答案」")
        if not note_clean:
            raise HTTPException(422, "勾选无标准答案时必须填写备注 note")
        if cand.answer_origin != "manual":
            cand.answer_origin = "manual"
            _revision(
                db, cand, "resolve_answer", actor_id, actor_name,
                diff={"answer_origin": {"before": "missing", "after": "manual"}},
                note=f"主观题无标准答案：{note_clean}",
            )
    else:
        if cand.answer_origin == "inferred":
            raise HTTPException(
                409,
                {
                    "message": "AI 推测答案（非官方）不可直接转正，请先人工核定答案",
                    "code": "answer_not_verified",
                    "suggested_answer": cand.ai_suggested_answer,
                },
            )
        if cand.answer_origin not in ("official", "manual"):
            raise HTTPException(
                409,
                {"message": "缺少答案，请先核定答案后再通过", "code": "answer_missing"},
            )
        if not (cand.answer or "").strip():
            raise HTTPException(
                409,
                {"message": "答案为空，请先核定答案", "code": "answer_missing"},
            )
        _validate_answer_evidence(db, cand)

    # 转正前强制再查一次重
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
    if matches["exact"]:
        raise HTTPException(
            409,
            {
                "message": "与已有题目/候选精确重复，不可转正",
                "code": "exact_duplicate",
                "similar": matches["exact"],
            },
        )
    override_reason: str | None = None
    if matches["similar"]:
        if not force:
            raise HTTPException(
                409,
                {
                    "message": "存在相似题目，确认不重复后可带 force=true 并填写理由后转正",
                    "code": "similar_exists",
                    "similar": matches["similar"],
                },
            )
        override_reason = (reason or "").strip()
        if not override_reason:
            raise HTTPException(422, "忽略相似重复需要填写理由 reason")

    subject = db.get(Subject, cand.subject_id or paper.subject_id)
    if not subject:
        raise HTTPException(404, "科目不存在")

    active = paper.publish_status == "published" and paper.status != "archived"
    q = Question(
        subject_id=subject.id,
        type=cand.question_type,
        stem=stem,
        options=cand.options,
        answer=cand.answer or "",
        analysis=cand.analysis,
        source=_source_label(paper, subject, cand.seq),
        difficulty=cand.difficulty or 3,
        score=cand.score if cand.score is not None else 2.0,
        tags=_question_tags(cand, paper, subject),
        stem_hash=cand.stem_hash or _stem_hash(stem),
        source_type=paper.paper_kind,
        paper_id=paper.id,
        source_year=paper.year,
        norm_hash=cand.norm_hash,
        simhash=cand.simhash,
        is_active=active,
        owner_id=None,
    )
    q.norm_hash, q.simhash = compute_question_hashes(stem)
    q.stem_hash = _stem_hash(stem)
    if cand.node_ids:
        nodes = db.scalars(
            select(KnowledgeNode).where(
                KnowledgeNode.id.in_(cand.node_ids), KnowledgeNode.subject_id == subject.id
            )
        ).all()
        q.nodes = list(nodes)
    db.add(q)
    db.flush()

    before_status = cand.status
    cand.status = "approved"
    cand.approved_question_id = q.id
    cand.reviewed_by = actor_id
    cand.reviewed_at = now_utc()
    if override_reason:
        cand.dup_override_reason = override_reason
    if note_clean:
        cand.review_note = note_clean
    _recount_approved(db, paper)

    diff: dict[str, Any] = {
        "status": {"before": before_status, "after": "approved"},
        "question_id": q.id,
        "is_active": active,
    }
    if defaulted:
        diff["defaulted"] = defaulted
    if override_reason:
        diff["force_override"] = {"reason": override_reason, "similar": matches["similar"][:5]}
    _revision(
        db, cand, "approve", actor_id, actor_name,
        diff=diff,
        note=note_clean or override_reason,
    )
    db.commit()
    db.refresh(q)
    exam_audit.log_event(
        "candidate_approve",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=ip,
        candidate_id=cand.id,
        question_id=q.id,
        is_active=active,
        forced=bool(override_reason),
        defaults=defaulted,
    )
    return q, True


def batch_approve_clean(
    db: Session,
    paper: ExamPaper,
    *,
    actor_id: int | None,
    actor_name: str | None,
    ip: str | None = None,
) -> dict[str, Any]:
    """批量通过当前生效批次中「干净」的候选：无 flag、非重复、答案非推测、字段完整。"""
    _check_paper_approvable(paper)
    if paper.current_batch_id is None:
        raise HTTPException(409, "该试卷尚无生效解析批次")
    cands = db.scalars(
        select(QuestionCandidate)
        .where(
            QuestionCandidate.batch_id == paper.current_batch_id,
            QuestionCandidate.status == "pending",
        )
        .order_by(QuestionCandidate.id.asc())
    ).all()
    approved: list[int] = []
    skipped: list[dict[str, Any]] = []
    for cand in cands:
        reasons: list[str] = []
        if cand.review_flags:
            reasons.append("存在复核标记")
        if cand.status == "duplicate":
            reasons.append("重复题")
        if cand.answer_origin not in ("official", "manual"):
            reasons.append("答案非官方/未核定")
        if not (cand.answer or "").strip():
            reasons.append("缺少答案")
        if not (cand.stem or "").strip():
            reasons.append("缺少题干")
        if cand.question_type not in VALID_QUESTION_TYPES:
            reasons.append("题型未识别")
        if reasons:
            skipped.append({"candidate_id": cand.id, "reasons": reasons})
            continue
        try:
            q, created = approve_candidate(
                db, cand, actor_id=actor_id, actor_name=actor_name, ip=ip
            )
        except HTTPException as exc:
            db.rollback()
            detail = exc.detail
            msg = detail.get("message") if isinstance(detail, dict) else str(detail)
            skipped.append({"candidate_id": cand.id, "reasons": [msg]})
        else:
            approved.append(q.id)
    return {
        "paper_id": paper.id,
        "approved_count": len(approved),
        "skipped_count": len(skipped),
        "question_ids": approved,
        "skipped": skipped,
    }


# ---------------------------------------------------------------------------
# 发布 / 取消发布
# ---------------------------------------------------------------------------


def _ensure_batch_not_running(db: Session, paper_id: int) -> None:
    running = db.scalar(
        select(ParseBatch.id).where(
            ParseBatch.paper_id == paper_id, ParseBatch.status.in_(("queued", "running"))
        )
    )
    if running:
        raise HTTPException(409, "试卷解析中，候选审核操作已冻结，请等待解析完成")


def publish_paper(
    db: Session, paper: ExamPaper, *, confirm: bool, actor_id: int | None, actor_name: str | None, ip: str | None = None
) -> ExamPaper:
    if paper.deleted_at is not None:
        raise HTTPException(404, "试卷不存在或已删除")
    _ensure_batch_not_running(db, paper.id)
    if not confirm:
        raise HTTPException(422, "发布需要二次确认 confirm=true")
    if paper.status == "archived":
        raise HTTPException(409, "已归档试卷不可发布")
    if paper.publish_status == "published":
        raise HTTPException(409, "该试卷已发布")
    if paper.copyright_status not in COPYRIGHT_ALLOWED_FOR_APPROVAL:
        raise HTTPException(
            409,
            {"message": f"版权状态为 {paper.copyright_status}，补全版权信息后才可发布", "code": "copyright_blocked"},
        )
    approved = db.scalars(
        select(QuestionCandidate).where(
            QuestionCandidate.paper_id == paper.id,
            QuestionCandidate.status == "approved",
            QuestionCandidate.approved_question_id.isnot(None),
        )
    ).all()
    qids = [c.approved_question_id for c in approved if c.approved_question_id]
    if not qids:
        raise HTTPException(409, "该试卷没有已通过的题目，无法发布")
    questions = db.scalars(select(Question).where(Question.paper_id == paper.id)).all()
    pub_ids = {q.id for q in questions if q.id in set(qids)}
    if not pub_ids:
        raise HTTPException(409, "已通过候选对应的题目不存在，无法发布")
    paper.publish_status = "published"
    paper.published_at = now_utc()
    paper.published_by = actor_id
    for q in questions:
        q.is_active = True
    for cand in approved:
        _revision(
            db, cand, "publish", actor_id, actor_name,
            diff={"publish_status": {"before": "pilot", "after": "published"}},
            note="整卷发布：转正题批量置 is_active=True",
        )
    _recount_approved(db, paper)
    db.commit()
    exam_audit.log_event(
        "paper_publish",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=ip,
        activated_questions=len(questions),
    )
    return paper


def unpublish_paper(
    db: Session, paper: ExamPaper, *, actor_id: int | None, actor_name: str | None, ip: str | None = None
) -> ExamPaper:
    if paper.deleted_at is not None:
        raise HTTPException(404, "试卷不存在或已删除")
    _ensure_batch_not_running(db, paper.id)
    if paper.publish_status != "published":
        raise HTTPException(409, "该试卷当前不是已发布状态")
    paper.publish_status = "pilot"
    paper.published_at = None
    paper.published_by = None
    questions = db.scalars(select(Question).where(Question.paper_id == paper.id)).all()
    for q in questions:
        q.is_active = False
    approved = db.scalars(
        select(QuestionCandidate).where(
            QuestionCandidate.paper_id == paper.id, QuestionCandidate.status == "approved"
        )
    ).all()
    for cand in approved:
        _revision(
            db, cand, "unpublish", actor_id, actor_name,
            diff={"publish_status": {"before": "published", "after": "pilot"}},
            note="取消发布：回到试点态，转正题批量置 is_active=False",
        )
    db.commit()
    exam_audit.log_event(
        "paper_unpublish",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=ip,
        deactivated_questions=len(questions),
    )
    return paper


# ---------------------------------------------------------------------------
# 溯源
# ---------------------------------------------------------------------------


def _file_meta(db: Session, file_id: int | None) -> dict[str, Any] | None:
    if not file_id:
        return None
    f = db.get(ExamPaperFile, file_id)
    if not f:
        return None
    return {
        "file_id": f.id,
        "filename": f.filename,
        "role": f.role,
        "sha256": f.sha256,
        "size": f.size,
        "mime": f.mime,
        "storage_backend": f.storage_backend,
    }


def _page_text(db: Session, file_id: int | None, page_no: int | None) -> dict[str, Any] | None:
    if not file_id or not page_no:
        return None
    page = db.scalar(
        select(ExamPaperPage).where(
            ExamPaperPage.file_id == file_id, ExamPaperPage.page_no == page_no
        )
    )
    if not page:
        return None
    return {
        "page_no": page.page_no,
        "extract_method": page.extract_method,
        "ocr_confidence": page.ocr_confidence,
        "char_count": page.char_count,
        "text_content": page.text_content,
    }


def _paper_meta(paper: ExamPaper | None) -> dict[str, Any] | None:
    if not paper:
        return None
    return {
        "id": paper.id,
        "title": paper.title,
        "year": paper.year,
        "paper_kind": paper.paper_kind,
        "exam_name": paper.exam_name,
        "province": paper.province,
        "source_note": paper.source_note,
        "source_url": paper.source_url,
        "source_org": paper.source_org,
        "copyright_status": paper.copyright_status,
        "rights_holder": paper.rights_holder,
        "license_note": paper.license_note,
        "publish_status": paper.publish_status,
        "published_at": paper.published_at.isoformat() if paper.published_at else None,
        "status": paper.status,
    }


def _batch_meta(batch: ParseBatch | None) -> dict[str, Any] | None:
    if not batch:
        return None
    return {
        "id": batch.id,
        "batch_no": batch.batch_no,
        "purpose": batch.purpose,
        "status": batch.status,
        "is_current": batch.is_current,
        "model_id": batch.model_id,
        "model_name": batch.model_name,
        "prompt_version": batch.prompt_version,
        "schema_version": batch.schema_version,
        "parent_batch_id": batch.parent_batch_id,
        "trigger_reason": batch.trigger_reason,
        "started_at": batch.started_at.isoformat() if batch.started_at else None,
        "finished_at": batch.finished_at.isoformat() if batch.finished_at else None,
    }


def _reviews_for_candidate(db: Session, cand_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(ParseQualityReview)
        .where(ParseQualityReview.candidate_id == cand_id)
        .order_by(ParseQualityReview.id.asc())
    ).all()
    return [
        {
            "id": r.id,
            "sample_batch_no": r.sample_batch_no,
            "status": r.status,
            "verdict": r.verdict,
            "verifier_id": r.verifier_id,
            "verified_at": r.verified_at.isoformat() if r.verified_at else None,
        }
        for r in rows
    ]


def trace_of_candidate(db: Session, cand: QuestionCandidate) -> dict[str, Any]:
    paper = db.get(ExamPaper, cand.paper_id)
    batch = db.get(ParseBatch, cand.batch_id)
    subject = db.get(Subject, cand.subject_id or (paper.subject_id if paper else 0))
    stem_file = _file_meta(db, cand.stem_file_id)
    stem_page = _page_text(db, cand.stem_file_id, cand.stem_page_no)
    ans_file = _file_meta(db, cand.answer_file_id)
    ans_page = _page_text(db, cand.answer_file_id, cand.answer_page_no)
    snapshot = cand.parsed_snapshot or {}
    answer_evidence = {
        "origin": cand.answer_origin,
        "answer": cand.answer,
        "suggested_answer": cand.ai_suggested_answer,
        "file_id": cand.answer_file_id,
        "filename": ans_file["filename"] if ans_file else None,
        "role": ans_file["role"] if ans_file else None,
        "sha256": ans_file["sha256"] if ans_file else None,
        "page_no": cand.answer_page_no,
        "raw_text": cand.answer_raw_text,
        "seq": cand.answer_seq or cand.seq,
        "page_extract_method": ans_page["extract_method"] if ans_page else None,
    }
    if snapshot.get("answer_evidence"):
        answer_evidence["parse_evidence"] = snapshot["answer_evidence"]
    revisions = db.scalars(
        select(CandidateRevision)
        .where(CandidateRevision.candidate_id == cand.id)
        .order_by(CandidateRevision.id.asc())
    ).all()
    timeline = [
        {
            "action": r.action,
            "at": r.created_at.isoformat() if r.created_at else None,
            "actor_id": r.actor_id,
            "actor_name": r.actor_name,
            "diff": r.diff,
            "note": r.note,
        }
        for r in revisions
    ]
    return {
        "paper": _paper_meta(paper),
        "subject": {"id": subject.id, "name": subject.name} if subject else None,
        "batch": _batch_meta(batch),
        "candidate": {
            "id": cand.id,
            "seq": cand.seq,
            "status": cand.status,
            "question_type": cand.question_type,
            "stem": cand.stem,
            "options": cand.options,
            "answer": cand.answer,
            "answer_origin": cand.answer_origin,
            "ai_suggested_answer": cand.ai_suggested_answer,
            "analysis": cand.analysis,
            "analysis_origin": cand.analysis_origin,
            "score": cand.score,
            "difficulty": cand.difficulty,
            "node_ids": cand.node_ids,
            "confidence": cand.confidence,
            "review_flags": cand.review_flags,
            "approved_question_id": cand.approved_question_id,
            "similarity_score": cand.similarity_score,
            "duplicate_question_id": cand.duplicate_question_id,
            "duplicate_candidate_id": cand.duplicate_candidate_id,
        },
        "stem_evidence": {
            "file_id": cand.stem_file_id,
            "filename": stem_file["filename"] if stem_file else None,
            "role": stem_file["role"] if stem_file else None,
            "sha256": stem_file["sha256"] if stem_file else None,
            "page_no": cand.stem_page_no,
            "raw_text": cand.raw_text,
            "page_extract_method": stem_page["extract_method"] if stem_page else None,
            "ocr_confidence": stem_page["ocr_confidence"] if stem_page else None,
        },
        "answer_evidence": answer_evidence,
        "snapshot": snapshot,
        "timeline": timeline,
        "reviews": _reviews_for_candidate(db, cand.id),
    }


def trace_of_question(db: Session, question_id: int) -> dict[str, Any]:
    q = db.get(Question, question_id)
    if not q:
        raise HTTPException(404, "题目不存在")
    if q.owner_id is not None:
        raise HTTPException(404, "题目不存在")
    cand = db.scalar(
        select(QuestionCandidate)
        .where(QuestionCandidate.approved_question_id == q.id)
        .order_by(QuestionCandidate.id.desc())
    )
    if cand is None:
        if q.paper_id:
            paper = db.get(ExamPaper, q.paper_id)
            return {
                "question": {
                    "id": q.id,
                    "stem": q.stem,
                    "answer": q.answer,
                    "source": q.source,
                    "source_type": q.source_type,
                    "source_year": q.source_year,
                    "paper_id": q.paper_id,
                    "is_active": q.is_active,
                },
                "paper": _paper_meta(paper),
                "subject": None,
                "batch": None,
                "candidate": None,
                "stem_evidence": None,
                "answer_evidence": None,
                "snapshot": None,
                "timeline": [],
                "reviews": [],
            }
        raise HTTPException(404, "该题目不是来自真题资料库（无溯源记录）")
    data = trace_of_candidate(db, cand)
    data["question"] = {
        "id": q.id,
        "stem": q.stem,
        "answer": q.answer,
        "source": q.source,
        "source_type": q.source_type,
        "source_year": q.source_year,
        "paper_id": q.paper_id,
        "is_active": q.is_active,
        "nodes": [n.id for n in q.nodes],
    }
    return data


# ---------------------------------------------------------------------------
# 抽样核验
# ---------------------------------------------------------------------------


def create_sample(
    db: Session,
    paper: ExamPaper,
    *,
    ratio: float | None,
    n: int | None,
    actor_id: int | None,
    actor_name: str | None,
    ip: str | None = None,
) -> dict[str, Any]:
    _ensure_batch_not_running(db, paper.id)
    if paper.current_batch_id is None:
        raise HTTPException(409, "该试卷尚无生效解析批次")
    approved = db.scalars(
        select(QuestionCandidate)
        .where(
            QuestionCandidate.batch_id == paper.current_batch_id,
            QuestionCandidate.status == "approved",
        )
        .order_by(QuestionCandidate.id.asc())
    ).all()
    total = len(approved)
    if total == 0:
        raise HTTPException(409, "当前生效批次没有已通过的题目，无法抽样")
    if n is not None:
        if n < 1:
            raise HTTPException(422, "抽样数量 n 必须 ≥ 1")
        size = min(n, total)
    else:
        r = settings.exam_sample_ratio if ratio is None else ratio
        if not (0 < r <= 1):
            raise HTTPException(422, "抽样比例 ratio 必须在 (0, 1] 之间")
        size = max(int(settings.exam_sample_min), math.ceil(total * r))
        size = min(size, total)
    picked = random.sample(approved, size)
    batch_no = f"S{paper.id}-{now_utc():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:6]}"
    reviews: list[ParseQualityReview] = []
    for cand in picked:
        review = ParseQualityReview(
            paper_id=paper.id,
            candidate_id=cand.id,
            question_id=cand.approved_question_id,
            sample_batch_no=batch_no,
            sampled_by=actor_id,
            status="pending",
        )
        db.add(review)
        reviews.append(review)
        cand.verify_status = "sampled"
        _revision(
            db, cand, "sample", actor_id, actor_name,
            note=f"抽样核验批次 {batch_no}",
        )
    db.commit()
    exam_audit.log_event(
        "sample_create",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=ip,
        sample_batch_no=batch_no,
        total_approved=total,
        sampled=size,
    )
    return {
        "paper_id": paper.id,
        "sample_batch_no": batch_no,
        "total_approved": total,
        "sampled": size,
        "review_ids": [r.id for r in reviews],
    }


def submit_quality_review(
    db: Session,
    review: ParseQualityReview,
    *,
    verdict: dict[str, Any],
    note: str | None,
    verifier_id: int | None,
    verifier_name: str | None,
    ip: str | None = None,
) -> ParseQualityReview:
    if review.status == "done":
        raise HTTPException(409, "该抽样核验已提交，不可修改（只增不删）")
    cand = db.get(QuestionCandidate, review.candidate_id)
    if not cand:
        raise HTTPException(404, "候选题不存在")
    allowed = {"correct", "partial", "wrong", "na"}
    cleaned: dict[str, Any] = {}
    has_options = bool(cand.options)
    for field in ("stem", "options", "answer"):
        val = verdict.get(field)
        if val is None and field == "options" and not has_options:
            val = "na"
        if val not in allowed:
            raise HTTPException(422, f"字段 {field} 的核验结论必须是 correct/partial/wrong/na")
        if val == "na" and field != "options":
            raise HTTPException(422, f"字段 {field} 不能为 na")
        if field == "options" and val == "na" and has_options:
            raise HTTPException(422, "该题有选项，options 不能判 na")
        cleaned[field] = val
    note_clean = (note or "").strip() or None
    if note_clean:
        cleaned["note"] = note_clean
    review.status = "done"
    review.verdict = cleaned
    review.verifier_id = verifier_id
    review.verified_at = now_utc()
    cand.verify_status = "verified"
    _revision(
        db, cand, "verify", verifier_id, verifier_name,
        diff={"verdict": cleaned},
        note=f"抽样批次 {review.sample_batch_no}",
    )
    db.commit()
    db.refresh(review)
    exam_audit.log_event(
        "quality_review_done",
        review.paper_id,
        actor_id=verifier_id,
        actor_name=verifier_name,
        ip=ip,
        review_id=review.id,
        candidate_id=cand.id,
        verdict=cleaned,
    )
    return review


# ---------------------------------------------------------------------------
# 质量统计（双口径）
# ---------------------------------------------------------------------------


def _field_snapshot_value(cand: QuestionCandidate, field: str) -> Any:
    raw = (cand.parsed_snapshot or {}).get("raw_question") or {}
    if field == "stem":
        return raw.get("stem")
    if field == "options":
        return raw.get("options")
    if field == "answer":
        if (raw.get("answer") or "").strip():
            return raw.get("answer")
        if (raw.get("answer_suggested") or "").strip():
            return raw.get("answer_suggested")
    return None


def _ai_had_output(cand: QuestionCandidate, field: str) -> bool:
    val = _field_snapshot_value(cand, field)
    if field == "options":
        if isinstance(val, list):
            return len(val) > 0
        if isinstance(val, str):
            try:
                import json

                parsed = json.loads(val)
                return isinstance(parsed, list) and len(parsed) > 0
            except Exception:  # noqa: BLE001
                return False
        return False
    return bool(str(val or "").strip())


def _final_field_value(cand: QuestionCandidate, field: str) -> Any:
    if field == "stem":
        return cand.stem
    if field == "options":
        return cand.options
    if field == "answer":
        if cand.answer_origin in ("official", "manual"):
            return cand.answer
        if cand.answer:
            return cand.answer
        return cand.ai_suggested_answer
    return None


def _changed(cand: QuestionCandidate, field: str) -> bool:
    raw_val = _field_snapshot_value(cand, field)
    final_val = _final_field_value(cand, field)
    if field == "stem":
        return normalize_stem(str(raw_val or "")) != normalize_stem(str(final_val or ""))
    if field == "options":
        import json

        raw_opts = raw_val
        if isinstance(raw_opts, str):
            try:
                raw_opts = json.loads(raw_opts)
            except Exception:  # noqa: BLE001
                raw_opts = []
        return _norm_options_for_compare(raw_opts if isinstance(raw_opts, list) else None) != (
            _norm_options_for_compare(final_val if isinstance(final_val, list) else None)
        )
    if field == "answer":
        return normalize_answer_for_compare(raw_val) != normalize_answer_for_compare(final_val)
    return False


def _revision_block(cands: list[QuestionCandidate]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for field in ("stem", "options", "answer"):
        ai_output = sum(1 for c in cands if _ai_had_output(c, field))
        changed = sum(1 for c in cands if _ai_had_output(c, field) and _changed(c, field))
        missing = len(cands) - ai_output
        rate = round(changed / ai_output, 4) if ai_output else None
        acc = round(1 - rate, 4) if rate is not None else None
        wl, wh = wilson_interval(changed, ai_output)
        out[field] = {
            "ai_output": ai_output,
            "changed": changed,
            "missing": missing,
            "revision_rate": rate,
            "accuracy": acc,
            "accuracy_wilson_low": round(1 - wh, 4) if wh is not None else None,
            "accuracy_wilson_high": round(1 - wl, 4) if wl is not None else None,
            "low_sample": ai_output < 30,
        }
    return out


def _sampling_block(done_reviews: list[ParseQualityReview]) -> dict[str, Any]:
    out: dict[str, Any] = {"reviewed": len(done_reviews), "fields": {}}
    for field in ("stem", "options", "answer"):
        counts = {"correct": 0, "partial": 0, "wrong": 0, "na": 0}
        for r in done_reviews:
            v = (r.verdict or {}).get(field)
            if v in counts:
                counts[v] += 1
        denom = counts["correct"] + counts["partial"] + counts["wrong"]
        strict_low, strict_high = wilson_interval(counts["correct"], denom)
        weighted = (
            round((counts["correct"] + 0.5 * counts["partial"]) / denom, 4)
            if denom
            else None
        )
        out["fields"][field] = {
            "counts": counts,
            "strict_accuracy": {
                "n": denom,
                "correct": counts["correct"],
                "rate": round(counts["correct"] / denom, 4) if denom else None,
                "wilson_low": strict_low,
                "wilson_high": strict_high,
                "low_sample": denom < 30,
            },
            "weighted_score": {"n": denom, "score": weighted},
        }
    # 题级全对率：题干/答案 + 选项（na 忽略）全部 correct
    all_n = len(done_reviews)
    all_correct = 0
    for r in done_reviews:
        v = r.verdict or {}
        fields = {f: v.get(f) for f in ("stem", "options", "answer") if v.get(f) != "na"}
        if fields and all(val == "correct" for val in fields.values()):
            all_correct += 1
    al, ah = wilson_interval(all_correct, all_n)
    out["all_correct_rate"] = {
        "n": all_n,
        "correct": all_correct,
        "rate": round(all_correct / all_n, 4) if all_n else None,
        "wilson_low": al,
        "wilson_high": ah,
        "low_sample": all_n < 30,
    }
    return out


def _group_summary(
    cands: list[QuestionCandidate],
    done_reviews_by_cand: dict[int, list[ParseQualityReview]],
) -> dict[str, Any]:
    status_counts = Counter(c.status for c in cands)
    done_reviews: list[ParseQualityReview] = []
    for c in cands:
        done_reviews.extend(done_reviews_by_cand.get(c.id, []))
    reviewed = [c for c in cands if c.status in ("approved", "rejected")]
    return {
        "candidates": len(cands),
        "status_counts": dict(status_counts),
        "reviewed": len(reviewed),
        "revision": _revision_block(reviewed),
        "sampling": _sampling_block(done_reviews),
    }


def quality_stats(
    db: Session,
    *,
    subject_id: int | None = None,
    paper_id: int | None = None,
    paper_kind: str | None = None,
    model: str | None = None,
    prompt_version: str | None = None,
    batch_no: int | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict[str, Any]:
    stmt = (
        select(QuestionCandidate, ParseBatch, ExamPaper)
        .join(ParseBatch, ParseBatch.id == QuestionCandidate.batch_id)
        .join(ExamPaper, ExamPaper.id == QuestionCandidate.paper_id)
        .where(QuestionCandidate.status != "superseded")
    )
    if subject_id:
        stmt = stmt.where(ExamPaper.subject_id == subject_id)
    if paper_id:
        stmt = stmt.where(QuestionCandidate.paper_id == paper_id)
    if paper_kind:
        stmt = stmt.where(ExamPaper.paper_kind == paper_kind)
    if model:
        stmt = stmt.where(ParseBatch.model_id == model)
    if prompt_version:
        stmt = stmt.where(ParseBatch.prompt_version == prompt_version)
    if batch_no:
        stmt = stmt.where(ParseBatch.batch_no == batch_no)
    if date_from:
        stmt = stmt.where(QuestionCandidate.created_at >= date_from)
    if date_to:
        stmt = stmt.where(QuestionCandidate.created_at <= date_to)
    rows = db.execute(stmt.order_by(QuestionCandidate.created_at.asc(), QuestionCandidate.id.asc())).all()
    if not rows:
        return {
            "filters": {
                "subject_id": subject_id,
                "paper_id": paper_id,
                "paper_kind": paper_kind,
                "model": model,
                "prompt_version": prompt_version,
                "batch_no": batch_no,
            },
            "summary": {
                "candidates": 0,
                "status_counts": {},
                "reviewed": 0,
                "duplicate_count": 0,
                "superseded_count": _superseded_count(
                    db, paper_id=paper_id, subject_id=subject_id, batch_no=batch_no
                ),
                "revision": _revision_block([]),
                "sampling": _sampling_block([]),
            },
            "groups": {"papers": [], "batches": [], "models": [], "prompt_versions": [], "months": []},
            "confidence": [],
            "flags": [],
            "definitions": QUALITY_DEFINITIONS,
        }

    cands = [r[0] for r in rows]
    cand_by_id = {c.id: c for c in cands}
    done_reviews = db.scalars(
        select(ParseQualityReview).where(
            ParseQualityReview.status == "done",
            ParseQualityReview.candidate_id.in_(list(cand_by_id.keys())),
        )
    ).all()
    done_by_cand: dict[int, list[ParseQualityReview]] = {}
    for r in done_reviews:
        done_by_cand.setdefault(r.candidate_id, []).append(r)

    review_rows = [c for c in cands if c.status in ("approved", "rejected")]
    status_counts = Counter(c.status for c in cands)
    summary = {
        "candidates": len(cands),
        "status_counts": dict(status_counts),
        "reviewed": len(review_rows),
        "approved_count": status_counts.get("approved", 0),
        "rejected_count": status_counts.get("rejected", 0),
        "pending_count": status_counts.get("pending", 0) + status_counts.get("needs_review", 0),
        "duplicate_count": status_counts.get("duplicate", 0),
        "superseded_count": _superseded_count(
            db, paper_id=paper_id, subject_id=subject_id, batch_no=batch_no
        ),
        "revision": _revision_block(review_rows),
        "sampling": _sampling_block(done_reviews),
    }

    # 分组
    def group_by(key_fn) -> list[dict[str, Any]]:
        groups: dict[Any, list[QuestionCandidate]] = {}
        meta: dict[Any, dict[str, Any]] = {}
        for cand, batch, paper in rows:
            key, extra = key_fn(cand, batch, paper)
            groups.setdefault(key, []).append(cand)
            meta.setdefault(key, {"key": key, **extra})
        items = []
        for key, subset in groups.items():
            item = dict(meta[key])
            item.update(_group_summary(subset, done_by_cand))
            items.append(item)
        items.sort(key=lambda x: str(x.get("key")))
        return items

    def by_paper(cand, batch, paper):
        return paper.id, {"paper_id": paper.id, "title": paper.title, "year": paper.year, "paper_kind": paper.paper_kind}

    def by_batch(cand, batch, paper):
        key = f"{paper.id}#{batch.batch_no}"
        return key, {
            "paper_id": paper.id,
            "paper_title": paper.title,
            "batch_no": batch.batch_no,
            "batch_id": batch.id,
            "purpose": batch.purpose,
            "model_id": batch.model_id,
            "model_name": batch.model_name,
            "prompt_version": batch.prompt_version,
        }

    def by_model(cand, batch, paper):
        key = batch.model_id or "(未记录模型)"
        return key, {"model_id": batch.model_id, "model_name": batch.model_name}

    def by_prompt(cand, batch, paper):
        key = batch.prompt_version or "(未知)"
        return key, {"prompt_version": batch.prompt_version}

    def by_month(cand, batch, paper):
        dt = cand.created_at
        key = dt.strftime("%Y-%m") if dt else "(未知)"
        return key, {"month": key}

    # 置信度校准
    conf_rows: list[dict[str, Any]] = []
    for level in ("high", "medium", "low"):
        subset = [c for c in cands if (c.confidence or "low") == level]
        if not subset:
            continue
        approved = sum(1 for c in subset if c.status == "approved")
        reviewed_subset = [c for c in subset if c.status in ("approved", "rejected")]
        if not reviewed_subset:
            reviewed_subset = []
        sample_subset = [c for c in subset if c.id in done_by_cand]
        conf_rows.append(
            {
                "confidence": level,
                "candidates": len(subset),
                "approved": approved,
                "approval_rate": round(approved / len(subset), 4) if subset else None,
                "sampled": len(sample_subset),
                "revision": _revision_block(reviewed_subset),
                "sampling": _sampling_block(
                    [r for c in sample_subset for r in done_by_cand.get(c.id, [])]
                ),
            }
        )

    flag_counter: Counter[str] = Counter()
    for c in cands:
        for f in c.review_flags or []:
            flag_counter[f] += 1
    flags = [{"flag": k, "count": v} for k, v in flag_counter.most_common()]

    return {
        "filters": {
            "subject_id": subject_id,
            "paper_id": paper_id,
            "paper_kind": paper_kind,
            "model": model,
            "prompt_version": prompt_version,
            "batch_no": batch_no,
        },
        "summary": summary,
        "groups": {
            "papers": group_by(by_paper),
            "batches": group_by(by_batch),
            "models": group_by(by_model),
            "prompt_versions": group_by(by_prompt),
            "months": group_by(by_month),
        },
        "confidence": conf_rows,
        "flags": flags,
        "definitions": QUALITY_DEFINITIONS,
    }


def _superseded_count(
    db: Session, *, paper_id: int | None, subject_id: int | None, batch_no: int | None
) -> int:
    stmt = (
        select(func.count())
        .select_from(QuestionCandidate)
        .join(ExamPaper, ExamPaper.id == QuestionCandidate.paper_id)
        .where(QuestionCandidate.status == "superseded")
    )
    if paper_id:
        stmt = stmt.where(QuestionCandidate.paper_id == paper_id)
    if subject_id:
        stmt = stmt.where(ExamPaper.subject_id == subject_id)
    if batch_no:
        stmt = stmt.where(QuestionCandidate.batch_no == batch_no)
    return int(db.scalar(stmt) or 0)


QUALITY_DEFINITIONS = {
    "revision": (
        "口径A 审核修订率（全量自动）：已审核（approved/rejected）候选题中，将 parsed_snapshot 的 AI 原始输出"
        "与审核后最终字段按归一化（忽略空白/标点/选项顺序）比较，字段有差异计为被修改；仅统计 AI 原始输出非空的题。"
        "审核口径准确率 = 1 - 修订率；修订率是二项比例，附 Wilson 95% 区间（样本 < 30 标注仅供参考）。"
    ),
    "strict_accuracy": (
        "口径B 抽样严格正确率：correct / (correct + partial + wrong)，partial 与 wrong 均视为非完全正确，"
        "na 从分母排除；二项比例附 Wilson 95% 区间（样本 < 30 仅供参考）。"
    ),
    "weighted_score": (
        "加权得分 = (correct + 0.5 × partial) / (correct + partial + wrong)，只报点估计与样本量；"
        "加权得分不是二项比例，不适用 Wilson/正态置信区间，故不展示区间，也不与严格正确率/题级全对率混算。"
    ),
    "all_correct_rate": (
        "题级全对率：题干、选项（无选项时为 na 则忽略）、答案全部 correct 的已核验题数 / 已核验题数；"
        "二项比例附 Wilson 95% 区间。"
    ),
    "groups": "按试卷、解析批次（paper_id + batch_no）、模型、prompt 版本、月份分组；同卷不同批次可直接对比。",
    "purpose": "准确率仅用于质量度量与改进依据，不参与任何自动改题或自动转正。",
}
