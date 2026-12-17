"""AI 智能学习与解题模块：智能解题、连续追问、错题分析、图片识题、多模型配置与用量统计。"""

from __future__ import annotations

import base64
import re
import time
from datetime import datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.v1.questions import VALID_TYPES
from app.core import tenancy
from app.core.config import settings
from app.core.time import now_utc
from app.db.session import get_db
from app.models import AICustomModel, AIThread, KnowledgeNode, Mistake, Question, Subject
from app.schemas.ai import (
    AISettingsIn,
    AskIn,
    CustomModelIn,
    CustomModelPatch,
    MistakeAnalysisIn,
    SolveIn,
)
from app.services import ai as ai_service
from app.services import ai_custom, ai_prompts, ocr_local, secret_store

router = APIRouter(prefix="/ai", tags=["ai"])

MAX_OUTPUT_SOLVE = 3200
MAX_OUTPUT_MISTAKE = 2800
MAX_OUTPUT_FOLLOWUP = 1800
MAX_OUTPUT_OCR = 1800


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _usage(res: ai_service.ChatResult) -> dict[str, Any]:
    return {
        "model": res.model,
        "model_id": res.model_id,
        "tokens_in": res.tokens_in,
        "tokens_out": res.tokens_out,
        "latency_ms": res.latency_ms,
        "cost": round(res.cost, 4),
        "fallback_used": res.fallback_used,
        "failed_attempts": res.attempts,
    }


async def _complete(messages: list[dict[str, Any]], **kwargs: Any) -> ai_service.ChatResult:
    try:
        return await ai_service.complete(messages, **kwargs)
    except ai_service.AIQuotaExceeded as exc:
        raise HTTPException(429, str(exc)) from exc
    except ai_service.AIUnavailable as exc:  # 含 AINoVision
        raise HTTPException(503, str(exc)) from exc
    except ai_service.AICallError as exc:
        raise HTTPException(502, str(exc)) from exc


# --------------------------------------------------------------------------- 上下文


def _subject_code(subject: Subject | None) -> str:
    return ai_prompts.subject_key(subject.code if subject else None, subject.name if subject else None)


def _candidate_nodes(db: Session, subject_id: int | None) -> list[dict[str, Any]]:
    if not subject_id:
        return []
    rows = db.scalars(
        select(KnowledgeNode)
        .where(KnowledgeNode.subject_id == subject_id)
        .order_by(KnowledgeNode.level, KnowledgeNode.sort_order, KnowledgeNode.id)
    ).all()
    by_id = {n.id: n for n in rows}

    def path_of(n: KnowledgeNode) -> str:
        parts = [n.title]
        cur = n
        guard = 0
        while cur.parent_id and cur.parent_id in by_id and guard < 6:
            cur = by_id[cur.parent_id]
            parts.append(cur.title)
            guard += 1
        return " / ".join(reversed(parts))

    cand = [n for n in rows if n.level in (2, 3)]
    cand.sort(key=lambda n: (0 if n.level == 3 else 1, n.sort_order or 0, n.id))
    return [{"id": n.id, "title": n.title, "path": path_of(n), "level": n.level} for n in cand[:120]]


def _nodes_of_question(q: Question) -> list[dict[str, Any]]:
    return [{"id": n.id, "title": n.title} for n in (q.nodes or [])]


def _ctx_from_question(q: Question, subject: Subject | None, user_answer: str | None) -> dict[str, Any]:
    code = _subject_code(subject)
    nodes = _nodes_of_question(q)
    return {
        "subject_id": q.subject_id,
        "subject_code": code,
        "subject_name": subject.name if subject else ai_prompts.subject_name(code),
        "question_id": q.id,
        "type": q.type,
        "stem": q.stem,
        "options": q.options,
        "answer": q.answer,
        "answer_alt": q.answer_alt,
        "analysis": q.analysis,
        "source": q.source,
        "user_answer": user_answer,
        "node_ids": [n["id"] for n in nodes],
        "node_titles": [n["title"] for n in nodes],
    }


def _validate_nodes(ids: list[int], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    valid = {c["id"]: c for c in candidates}
    out: list[dict[str, Any]] = []
    for i in ids:
        if i in valid and all(x["id"] != i for x in out):
            out.append({"id": i, "title": valid[i]["title"], "path": valid[i]["path"]})
    return out


def _title_for(stem: str, prefix: str = "") -> str:
    text = re.sub(r"\s+", " ", re.sub(r"[`#*_>]", "", stem or "")).strip()
    return (prefix + (text[:36] or "题目分析"))[:80]


# --------------------------------------------------------------------------- 序列化


def _msg_out(m) -> dict[str, Any]:
    meta = m.meta or {}
    return {
        "id": m.id,
        "role": m.role,
        "content_md": m.content_md,
        "model": m.model,
        "tokens_in": m.tokens_in,
        "tokens_out": m.tokens_out,
        "latency_ms": m.latency_ms,
        "hidden": bool(meta.get("hidden")),
        "structured": meta.get("structured"),
        "meta": {k: v for k, v in meta.items() if k != "hidden"} or None,
        "created_at": _iso(m.created_at),
    }


def _thread_out(t: AIThread, with_messages: bool = True) -> dict[str, Any]:
    ctx = t.context or {}
    data = {
        "id": t.id,
        "title": t.title,
        "kind": t.kind or t.context_type or "solve",
        "subject_id": t.subject_id,
        "node_id": t.node_id,
        "question_id": t.question_id,
        "mistake_id": t.mistake_id,
        "model_id": t.model_id,
        "created_at": _iso(t.created_at),
        "updated_at": _iso(t.updated_at),
        "context_summary": {
            "subject_name": ctx.get("subject_name"),
            "type": ctx.get("type"),
            "stem": (ctx.get("stem") or "")[:160],
            "user_answer": ctx.get("user_answer"),
            "has_bank_answer": bool(ctx.get("answer")),
        },
        "messages": [_msg_out(m) for m in sorted(t.messages, key=lambda x: x.id)]
        if with_messages
        else [],
    }
    if not with_messages:
        first = next(
            (m for m in sorted(t.messages, key=lambda x: x.id) if m.role == "assistant" and m.content_md),
            None,
        )
        data["preview"] = (first.content_md or "")[:120] if first else ""
    return data


def _thread_or_404(db: Session, thread_id: int) -> AIThread:
    t = db.scalar(
        select(AIThread).options(selectinload(AIThread.messages)).where(AIThread.id == thread_id)
    )
    if not t:
        raise HTTPException(404, "AI 对话不存在")
    return t


# --------------------------------------------------------------------------- 模型与设置


@router.get("/models")
def get_models(db: Session = Depends(get_db)) -> dict[str, Any]:
    return ai_service.public_models(db)


# --------------------------------------------------------------------------- 自行导入 API


@router.get("/custom-models")
def list_custom_models(db: Session = Depends(get_db)) -> dict[str, Any]:
    """已导入的自定义模型（只含掩码密钥，不含明文）。"""
    return {
        "items": ai_custom.list_custom(db),
        "providers": [
            {"value": key, "label": label} for key, label in ai_custom.PROVIDERS.items()
        ],
        "presets": ai_custom.PRESETS,
        "encryption": secret_store.crypto_available(),
    }


@router.post("/custom-models")
def create_custom_model(payload: CustomModelIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """导入一个 API：密钥加密后入库，明文永不返回前端。"""
    try:
        item = ai_custom.create_custom(
            db,
            label=payload.label,
            provider=payload.provider,
            base_url=payload.base_url,
            model=payload.model,
            api_key=payload.api_key,
            vision=payload.vision,
            price_in=payload.price_in,
            price_out=payload.price_out,
            max_output_tokens=payload.max_output_tokens,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    ai_service.invalidate_custom_cache()
    return {"item": item, "models": ai_service.public_models(db)}


@router.patch("/custom-models/{row_id}")
def update_custom_model(
    row_id: int, payload: CustomModelPatch, db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = db.get(AICustomModel, row_id)
    if row is not None:
        tenancy.require_shared_owner(row)
    try:
        item = ai_custom.update_custom(db, row_id, payload.model_dump(exclude_unset=True))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    ai_service.invalidate_custom_cache()
    return {"item": item, "models": ai_service.public_models(db)}


@router.delete("/custom-models/{row_id}")
def delete_custom_model(row_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AICustomModel, row_id)
    if row is not None:
        tenancy.require_shared_owner(row)
    try:
        ai_custom.delete_custom(db, row_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    ai_service.invalidate_custom_cache()
    # 删掉的模型如果正挂在默认/备用/视觉位上，一并摘掉，避免悬空引用
    over = ai_service._read_db_overrides(db)
    patch = {}
    if over.get("default_model") and not _model_exists(over["default_model"], db):
        patch["default_model"] = None
    if over.get("vision_model") and not _model_exists(over["vision_model"], db):
        patch["vision_model"] = None
    if isinstance(over.get("fallback_models"), list):
        kept = [x for x in over["fallback_models"] if _model_exists(x, db)]
        if len(kept) != len(over["fallback_models"]):
            patch["fallback_models"] = kept or None
    if patch:
        ai_service.set_runtime_overrides(db, patch)
    return {"deleted": True, "models": ai_service.public_models(db)}


def _model_exists(model_id: str, db: Session) -> bool:
    return any(m.id == model_id for m in ai_service.get_models(db))


@router.post("/custom-models/{row_id}/probe")
def probe_custom_model(row_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """拿已保存的密钥探活：不回显密钥，只返回连通结果。"""
    row = db.get(AICustomModel, row_id)
    if row is None:
        raise HTTPException(404, "模型不存在")
    tenancy.require_can_use_shared(row)
    spec = ai_service._row_to_spec(row)
    if not spec.api_key:
        raise HTTPException(400, "该模型没有可用密钥（可能缺少 cryptography，重启后需重新导入）")
    url = spec.base_url.rstrip("/") + "/models"
    started = time.perf_counter()
    try:
        if spec.provider == "anthropic":
            resp = httpx.get(
                url,
                headers={"x-api-key": spec.api_key, "anthropic-version": "2023-06-01"},
                timeout=15,
            )
        else:
            resp = httpx.get(url, headers={"Authorization": f"Bearer {spec.api_key}"}, timeout=15)
        latency = int((time.perf_counter() - started) * 1000)
        if resp.status_code >= 400:
            return {
                "ok": False,
                "model": spec.model,
                "latency_ms": latency,
                "message": f"HTTP {resp.status_code}: {resp.text[:200]}",
            }
        return {"ok": True, "model": spec.model, "latency_ms": latency, "message": "连接正常"}
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - started) * 1000)
        return {
            "ok": False,
            "model": spec.model,
            "latency_ms": latency,
            "message": ai_service._scrub_all(str(exc))[:200],
        }


@router.put("/settings")
def update_settings(payload: AISettingsIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    tenancy.require_admin()
    data = payload.model_dump(exclude_unset=True)
    models = ai_service.get_models(db)
    by_id = {m.id: m for m in models}
    patch: dict[str, Any] = {}
    if "default_model" in data:
        v = data["default_model"] or ""
        if v and v not in by_id:
            raise HTTPException(400, "默认模型不在模型清单中（.env 的 AI_MODELS 或网页导入的模型）")
        patch["default_model"] = v
    if "vision_model" in data:
        v = data["vision_model"] or ""
        if v and (v not in by_id or not by_id[v].vision):
            raise HTTPException(400, "视觉模型必须是清单中标注支持图片（vision）的模型")
        patch["vision_model"] = v
    if "fallback_models" in data:
        vals = [str(x).strip() for x in (data["fallback_models"] or []) if str(x).strip()]
        for x in vals:
            if x not in by_id:
                raise HTTPException(400, f"备用模型 {x} 不在模型清单中")
        if len(set(vals)) != len(vals):
            raise HTTPException(400, "备用模型列表有重复项")
        patch["fallback_models"] = vals
    if "daily_token_limit" in data:
        patch["daily_token_limit"] = data["daily_token_limit"]
    if "daily_cost_limit" in data:
        patch["daily_cost_limit"] = data["daily_cost_limit"]
    if "thinking_level" in data:
        v = str(data["thinking_level"] or "").strip()
        if v and v not in ai_service.THINKING_LEVELS:
            raise HTTPException(400, "思考快慢档位不合法（可选 off / fast / standard / deep）")
        patch["thinking_level"] = v or None
    if "model_thinking_levels" in data:
        raw = data["model_thinking_levels"] or {}
        if not isinstance(raw, dict):
            raise HTTPException(400, "model_thinking_levels 必须是 {模型id: 档位} 对象")
        clean: dict[str, str] = {}
        for mid, lv in raw.items():
            if mid not in by_id:
                raise HTTPException(400, f"模型 {mid} 不在模型清单中")
            val = str(lv or "").strip()
            if not val:
                continue
            if val not in ai_service.THINKING_LEVELS:
                raise HTTPException(400, f"模型 {mid} 的思考快慢档位不合法（可选 off / fast / standard / deep）")
            clean[mid] = val
        patch["model_thinking_levels"] = clean or None
    if not patch:
        return ai_service.public_models(db)
    ai_service.set_runtime_overrides(db, patch)
    return ai_service.public_models(db)


@router.get("/usage")
def get_usage(days: int = Query(7, ge=1, le=90), db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg = ai_service.effective_config(db)
    return {
        "today": ai_service.today_usage(db),
        "trend": ai_service.daily_trend(db, days),
        "breakdown": ai_service.usage_breakdown(db, days),
        "limits": {
            "daily_token_limit": cfg["daily_token_limit"],
            "daily_cost_limit": cfg["daily_cost_limit"],
        },
        "note": "费用按 AI_MODELS 中配置的单价（元/千 tokens）估算，实际以服务商账单为准。",
    }


# --------------------------------------------------------------------------- 智能解题


@router.post("/solve")
async def solve(payload: SolveIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    subject: Subject | None = None
    ctx: dict[str, Any]
    user_answer = (payload.user_answer or "").strip() or None

    if payload.question_id:
        q = db.scalar(
            select(Question).options(selectinload(Question.nodes)).where(Question.id == payload.question_id)
        )
        if not q:
            raise HTTPException(404, "题目不存在")
        subject = db.get(Subject, q.subject_id)
        ctx = _ctx_from_question(q, subject, user_answer)
    elif payload.question:
        draft = payload.question
        if draft.type not in VALID_TYPES:
            raise HTTPException(400, "题型不合法")
        subject_id = draft.subject_id or payload.subject_id
        if subject_id:
            subject = db.get(Subject, subject_id)
            if not subject:
                raise HTTPException(404, "科目不存在")
        code = _subject_code(subject)
        node_titles: list[str] = []
        if draft.node_ids:
            nodes = db.scalars(
                select(KnowledgeNode).where(
                    KnowledgeNode.id.in_(draft.node_ids),
                    *([KnowledgeNode.subject_id == subject_id] if subject_id else []),
                )
            ).all()
            node_titles = [n.title for n in nodes]
        ctx = {
            "subject_id": subject_id,
            "subject_code": code,
            "subject_name": subject.name if subject else ai_prompts.subject_name(code),
            "question_id": None,
            "type": draft.type,
            "stem": draft.stem,
            "options": draft.options,
            "answer": draft.answer or "",
            "answer_alt": None,
            "analysis": draft.analysis,
            "source": draft.source or "截图识题 / 手动输入",
            "user_answer": user_answer,
            "node_ids": draft.node_ids or [],
            "node_titles": node_titles,
        }
    else:
        raise HTTPException(400, "请提供 question_id 或 question（题干等题面信息）")

    if not (ctx.get("stem") or "").strip():
        raise HTTPException(400, "题干为空，无法分析")

    candidates = _candidate_nodes(db, ctx.get("subject_id"))
    messages = [
        {"role": "system", "content": ai_prompts.solve_system_prompt(ctx["subject_code"])},
        {"role": "user", "content": ai_prompts.solve_user_prompt(ctx, candidates)},
    ]
    res = await _complete(
        messages, db=db, model_id=payload.model, purpose="solve", max_tokens=MAX_OUTPUT_SOLVE
    )
    md, structured = ai_prompts.parse_solution(res.content)
    linked = _validate_nodes((structured or {}).get("weak_node_ids", []), candidates)
    if structured is not None:
        structured["weak_node_ids"] = [x["id"] for x in linked]
        structured["linked_nodes"] = linked

    thread = AIThread(
        title=_title_for(ctx.get("stem") or "", ""),
        kind="solve",
        context_type="question",
        subject_id=ctx.get("subject_id"),
        node_id=(linked[0]["id"] if linked else (ctx.get("node_ids") or [None])[0]),
        question_id=ctx.get("question_id"),
        model_id=res.model_id,
        context=ctx,
    )
    db.add(thread)
    db.flush()
    meta_assistant = {
        "structured": structured,
        "usage": _usage(res),
        "parse_ok": structured is not None,
    }
    if res.fallback_used:
        meta_assistant["fallback_used"] = True
    db.add(_mk_msg(thread.id, "user", messages[1]["content"], hidden=True, model=None))
    a_msg = _mk_msg(
        thread.id,
        "assistant",
        md or res.content,
        model=res.model,
        tokens_in=res.tokens_in,
        tokens_out=res.tokens_out,
        latency_ms=res.latency_ms,
        meta=meta_assistant,
    )
    db.add(a_msg)
    db.commit()
    db.refresh(thread)
    db.refresh(a_msg)
    t = _thread_or_404(db, thread.id)
    return {
        "thread": _thread_out(t),
        "reply": _msg_out(a_msg),
        "structured": structured,
        "linked_nodes": linked,
        "usage": _usage(res),
    }


def _mk_msg(
    thread_id: int,
    role: str,
    content: str,
    *,
    model: str | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    latency_ms: int = 0,
    meta: dict[str, Any] | None = None,
    hidden: bool = False,
):
    from app.models import AIMessage

    m = dict(meta or {})
    if hidden:
        m["hidden"] = True
    return AIMessage(
        thread_id=thread_id,
        role=role,
        content_md=content,
        model=model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        latency_ms=latency_ms,
        meta=m or None,
    )


# --------------------------------------------------------------------------- 连续追问 / 会话


def _followup_system(thread: AIThread) -> str:
    ctx = thread.context or {}
    code = ctx.get("subject_code") or ai_prompts.subject_key(None, ctx.get("subject_name"))
    text = ai_prompts.followup_system_prompt(code, ctx)
    if (thread.kind or "") == "mistake" and isinstance(ctx.get("mistake"), dict):
        mk = ctx["mistake"]
        text += (
            "\n\n【这道题的错题记录】"
            f"累计答错 {mk.get('wrong_count', 1)} 次；学生标记的错误原因：{mk.get('error_reason') or '未标记'}；"
            f"错题备注：{mk.get('note') or '无'}。"
        )
    return text


def _history_for_model(thread: AIThread) -> list[dict[str, str]]:
    msgs = [m for m in sorted(thread.messages, key=lambda x: x.id) if m.role in ("user", "assistant")]
    visible: list[dict[str, str]] = []
    for m in msgs:
        if (m.meta or {}).get("hidden"):
            continue
        text = (m.content_md or "").strip()
        if not text:
            continue
        visible.append({"role": m.role, "content": text})
    if not visible:
        return []
    if visible[0]["role"] != "user":
        visible.insert(0, {"role": "user", "content": "请分析这道题并按要求输出。"})
    # 第一条用户消息 + 第一次完整分析始终保留；后续追问按字符预算从最近往前保留
    if len(visible) <= 2:
        return visible
    head = visible[:2]
    rest = visible[2:]
    pairs: list[list[dict[str, str]]] = []
    # visible[2:] 应当是 (user, assistant), (user, assistant) ... 按对裁剪
    idx = 0
    while idx < len(rest):
        if idx + 1 < len(rest):
            pairs.append([rest[idx], rest[idx + 1]])
            idx += 2
        else:
            pairs.append([rest[idx]])
            idx += 1
    budget = max(2000, int(settings.ai_context_chars))
    used = sum(len(x["content"]) for x in head)
    kept: list[list[dict[str, str]]] = []
    for pair in reversed(pairs):
        size = sum(len(x["content"]) for x in pair)
        if used + size > budget and kept:
            break
        used += size
        kept.append(pair)
    kept.reverse()
    tail = [m for pair in kept for m in pair]
    return head + tail


@router.post("/threads/{thread_id}/messages")
async def ask_followup(thread_id: int, payload: AskIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    thread = _thread_or_404(db, thread_id)
    content = payload.content.strip()
    if not content:
        raise HTTPException(400, "问题不能为空")
    history = _history_for_model(thread)
    if not history:
        raise HTTPException(409, "这个对话还没有分析结果，请先发起一次分析")
    messages: list[dict[str, Any]] = [{"role": "system", "content": _followup_system(thread)}]
    messages.extend(history)
    messages.append({"role": "user", "content": content})
    res = await _complete(
        messages, db=db, model_id=payload.model, purpose="followup", max_tokens=MAX_OUTPUT_FOLLOWUP
    )
    user_msg = _mk_msg(thread.id, "user", content)
    assistant_msg = _mk_msg(
        thread.id,
        "assistant",
        res.content,
        model=res.model,
        tokens_in=res.tokens_in,
        tokens_out=res.tokens_out,
        latency_ms=res.latency_ms,
        meta={"usage": _usage(res), "followup": True},
    )
    db.add(user_msg)
    db.add(assistant_msg)
    thread.updated_at = now_utc()
    if res.model_id:
        thread.model_id = res.model_id
    db.commit()
    db.refresh(user_msg)
    db.refresh(assistant_msg)
    return {
        "thread_id": thread.id,
        "user_message": _msg_out(user_msg),
        "reply": _msg_out(assistant_msg),
        "usage": _usage(res),
    }


@router.get("/threads")
def list_threads(
    kind: str | None = None,
    subject_id: int | None = None,
    question_id: int | None = None,
    mistake_id: int | None = None,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AIThread).options(selectinload(AIThread.messages))
    if kind:
        stmt = stmt.where(AIThread.kind == kind)
    if subject_id:
        stmt = stmt.where(AIThread.subject_id == subject_id)
    if question_id:
        stmt = stmt.where(AIThread.question_id == question_id)
    if mistake_id:
        stmt = stmt.where(AIThread.mistake_id == mistake_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(AIThread.updated_at.desc(), AIThread.id.desc()).offset(offset).limit(limit)
    ).all()
    return {"total": total, "items": [_thread_out(t, with_messages=False) for t in rows]}


@router.get("/threads/{thread_id}")
def get_thread(thread_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _thread_out(_thread_or_404(db, thread_id))


@router.delete("/threads/{thread_id}")
def delete_thread(thread_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    t = db.get(AIThread, thread_id)
    if not t:
        raise HTTPException(404, "AI 对话不存在")
    db.delete(t)
    db.commit()
    return {"deleted": True}


# --------------------------------------------------------------------------- 错题智能分析


@router.post("/mistake-analysis")
async def mistake_analysis(payload: MistakeAnalysisIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    m = db.scalar(
        select(Mistake)
        .options(selectinload(Mistake.question).selectinload(Question.nodes))
        .where(Mistake.id == payload.mistake_id)
    )
    if not m:
        raise HTTPException(404, "错题不存在")
    q = m.question
    if not q:
        raise HTTPException(404, "错题对应的题目已被删除，无法分析")
    subject = db.get(Subject, m.subject_id or q.subject_id)
    ctx = _ctx_from_question(q, subject, m.last_wrong_answer)
    ctx["mistake"] = {
        "id": m.id,
        "wrong_count": m.wrong_count,
        "error_reason": m.error_reason,
        "note": m.note,
    }
    candidates = _candidate_nodes(db, ctx.get("subject_id"))
    meta_ctx = {"wrong_count": m.wrong_count, "error_reason": m.error_reason, "note": m.note}
    messages = [
        {"role": "system", "content": ai_prompts.mistake_system_prompt(ctx["subject_code"])},
        {"role": "user", "content": ai_prompts.mistake_user_prompt(ctx, candidates, meta_ctx)},
    ]
    res = await _complete(
        messages, db=db, model_id=payload.model, purpose="mistake", max_tokens=MAX_OUTPUT_MISTAKE
    )
    md, structured = ai_prompts.parse_mistake(res.content)
    linked = _validate_nodes((structured or {}).get("weak_node_ids", []), candidates)
    if structured is not None:
        structured["weak_node_ids"] = [x["id"] for x in linked]
        structured["linked_nodes"] = linked

    node_linked_now = None
    if linked and m.node_id is None:
        m.node_id = linked[0]["id"]
        node_linked_now = linked[0]

    thread = AIThread(
        title=_title_for(ctx.get("stem") or "", "错题："),
        kind="mistake",
        context_type="mistake",
        subject_id=ctx.get("subject_id"),
        node_id=m.node_id,
        question_id=q.id,
        mistake_id=m.id,
        model_id=res.model_id,
        context=ctx,
    )
    db.add(thread)
    db.flush()
    db.add(
        _mk_msg(thread.id, "user", messages[1]["content"], hidden=True, model=None)
    )
    a_msg = _mk_msg(
        thread.id,
        "assistant",
        md or res.content,
        model=res.model,
        tokens_in=res.tokens_in,
        tokens_out=res.tokens_out,
        latency_ms=res.latency_ms,
        meta={"structured": structured, "usage": _usage(res), "parse_ok": structured is not None},
    )
    db.add(a_msg)
    db.commit()
    db.refresh(thread)
    db.refresh(a_msg)
    t = _thread_or_404(db, thread.id)
    return {
        "thread": _thread_out(t),
        "reply": _msg_out(a_msg),
        "structured": structured,
        "linked_nodes": linked,
        "mistake": {
            "id": m.id,
            "node_id": m.node_id,
            "node_linked_now": node_linked_now,
        },
        "usage": _usage(res),
    }


# --------------------------------------------------------------------------- 图片识题


def _ocr_draft(
    *,
    stem: str = "",
    qtype: str = "unknown",
    options: list[dict[str, Any]] | None = None,
    answer: str | None = None,
    analysis: str | None = None,
    subject_guess: str = "unknown",
    raw_text: str = "",
    confidence: str = "low",
    caveats: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "stem": stem,
        "type": qtype,
        "options": options or [],
        "answer": answer,
        "analysis": analysis,
        "subject_guess": subject_guess,
        "raw_text": raw_text,
        "confidence": confidence,
        "caveats": caveats or [],
    }


@router.post("/ocr")
async def recognize_image(
    file: UploadFile = File(...),
    hint: str | None = Form(None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    data = await file.read()
    limit = int(settings.ai_ocr_max_mb) * 1024 * 1024
    if not data:
        raise HTTPException(400, "图片是空的")
    if len(data) > limit:
        raise HTTPException(413, f"图片超过 {settings.ai_ocr_max_mb} MB 上限，请压缩或截取题目区域后再上传")
    try:
        img_bytes, mime = ocr_local.prepare_image(data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    vision_id = ai_service.vision_model_id(db)
    vision_note: str | None = None

    if vision_id:
        b64 = base64.b64encode(img_bytes).decode("ascii")
        try:
            res = await ai_service.complete(
                [
                    {"role": "system", "content": ai_prompts.OCR_SYSTEM},
                    {"role": "user", "content": ai_prompts.ocr_user_content(b64, mime, hint)},
                ],
                db=db,
                purpose="ocr",
                require_vision=True,
                max_tokens=MAX_OUTPUT_OCR,
                temperature=0.1,
            )
        except ai_service.AIQuotaExceeded as exc:
            raise HTTPException(429, str(exc)) from exc
        except ai_service.AIError as exc:
            if isinstance(exc, ai_service.AINoVision):
                vision_id = None
            else:
                vision_note = f"视觉模型调用失败（{str(exc)[:120]}），已改用本地 OCR，请仔细核对识别结果"
        else:
            parsed = ai_prompts.parse_ocr_json(res.content)
            if parsed is None:
                draft = _ocr_draft(
                    stem="",
                    raw_text=res.content[:6000],
                    caveats=["模型返回的格式异常，以下为原始输出，请手动整理题干"],
                    confidence="low",
                )
            else:
                draft = parsed
                if vision_note:
                    draft["caveats"] = [vision_note] + draft.get("caveats", [])
            return {
                "draft": draft,
                "engine": "vision",
                "model": res.model,
                "usage": _usage(res),
                "vision_available": True,
            }

    # 没有可用的视觉模型（或视觉调用失败）：尝试本地 OCR
    if not ocr_local.ocr_available():
        raise HTTPException(
            503,
            "未配置支持图片识别的视觉模型，且本机没有可用的 OCR 引擎（rapidocr）。"
            "请在 backend/.env 的 AI_MODELS 中添加 vision=true 的模型，或安装 rapidocr 后重试",
        )
    try:
        raw = ocr_local.ocr_image(img_bytes)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    base_caveat = "本地 OCR 仅提取文字，未做结构化；请校对题干、选项、公式上下标与代码缩进，再交给 AI 分析"
    if not raw.strip():
        return {
            "draft": _ocr_draft(
                caveats=["未能从图片中识别出文字，请换一张更清晰、裁剪更紧凑的题目截图"],
                confidence="low",
            ),
            "engine": "local_ocr",
            "model": None,
            "usage": None,
            "vision_available": False,
        }
    draft = _ocr_draft(
        stem=raw[:4000],
        qtype="unknown",
        raw_text=raw[:8000],
        caveats=[base_caveat] + ([vision_note] if vision_note else []),
    )
    engine = "local_ocr"
    model_used = None
    usage = None
    if ai_service.is_configured():
        try:
            res = await ai_service.complete(
                [
                    {"role": "system", "content": ai_prompts.OCR_STRUCT_SYSTEM},
                    {"role": "user", "content": f"原始 OCR 文本：\n{raw[:8000]}"},
                ],
                db=db,
                purpose="ocr_struct",
                max_tokens=MAX_OUTPUT_OCR,
                temperature=0.1,
            )
            parsed = ai_prompts.parse_ocr_json(res.content)
            if parsed and (parsed.get("stem") or parsed.get("raw_text")):
                draft = parsed
                draft["raw_text"] = raw[:8000]
                draft["caveats"] = (
                    ["本结果由本地 OCR + 文本模型整理，请务必核对识别结果"]
                    + ([vision_note] if vision_note else [])
                    + draft.get("caveats", [])
                )
                engine = "local_ocr+model"
                model_used = res.model
                usage = _usage(res)
            else:
                draft["caveats"].append("文本模型未能整理出结构化题目，已返回 OCR 原文")
        except ai_service.AIQuotaExceeded:
            draft["caveats"].append("AI 额度已用完，未做结构化整理，当前为本地 OCR 原文")
        except ai_service.AIError as exc:
            draft["caveats"].append(f"文本模型整理失败（{str(exc)[:100]}），当前为本地 OCR 原文")
    return {
        "draft": draft,
        "engine": engine,
        "model": model_used,
        "usage": usage,
        "vision_available": False,
    }
