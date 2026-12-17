"""统一 AI 调用层：多服务商 / 多模型 / 备用降级 / 额度与费用记录。

- 模型清单来自环境变量 `AI_MODELS`（JSON 数组），每个模型通过 `api_key_env`
  引用「环境变量名」，密钥值只存在于后端环境变量 / `.env`，绝不入库、绝不下发前端。
- 未配置 `AI_MODELS` 时自动退化为旧版单模型配置（AI_BASE_URL / AI_MODEL / AI_API_KEY），
  单词助手等旧调用方无需改动。
- 每次调用（成功、失败、降级尝试）都写 `ai_usage_logs`，用于每日额度与费用统计。
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import case, func, select

from app.core import tenancy
from app.core.config import settings
from app.db.session import SessionLocal
from app.models import AICustomModel, AIUsageLog, AppConfig
from app.services import secret_store


class AIError(RuntimeError):
    """AI 相关错误基类。"""


class AIUnavailable(AIError):
    """未配置任何可用模型（缺密钥）。"""


class AINoVision(AIUnavailable):
    """未配置支持图片识别的视觉模型。"""


class AIQuotaExceeded(AIError):
    """超过每日调用额度。"""


class AICallError(AIError):
    """上游接口报错、超时或返回格式异常（含所有备用模型都失败）。"""


class _ProviderError(RuntimeError):
    """内部：单个模型调用失败。"""


SUPPORTED_PROVIDERS = {"openai_compatible", "anthropic"}
# 思考快慢档位：off=关闭思考（最快）/ fast=快速（低强度）/ standard=标准 / deep=深度。
# 具体映射见 _apply_thinking_payload；不支持的厂商忽略这些参数。
THINKING_LEVELS = ("off", "fast", "standard", "deep")


# --------------------------------------------------------------------------- 模型清单


@dataclass(frozen=True)
class ModelSpec:
    id: str
    label: str
    provider: str
    base_url: str
    model: str
    api_key: str
    vision: bool = False
    price_in: float = 0.0
    price_out: float = 0.0
    max_output_tokens: int = 1800
    source: str = "env"
    # 思考快慢档位（off/fast/standard/deep），由 complete() 按全局设置或模型覆盖写入
    thinking_level: str = "standard"

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


def _dotenv_values() -> dict[str, str]:
    try:
        from dotenv import dotenv_values

        from app.core.config import BASE_DIR

        env_file = BASE_DIR / ".env"
        if not env_file.exists():
            return {}
        return {k: (v or "") for k, v in dotenv_values(env_file).items()}
    except Exception:  # noqa: BLE001
        return {}


def resolve_secret(name: str) -> str:
    """按「进程环境变量 → backend/.env」顺序读取密钥，返回空串表示未配置。"""
    if not name:
        return ""
    val = os.environ.get(name)
    if val:
        return val.strip()
    if name == "AI_API_KEY" and settings.ai_api_key:
        return settings.ai_api_key.strip()
    return (_dotenv_values().get(name) or "").strip()


def _legacy_spec() -> ModelSpec:
    provider = settings.ai_provider if settings.ai_provider in SUPPORTED_PROVIDERS else "openai_compatible"
    model = settings.ai_model or "default"
    return ModelSpec(
        id=model,
        label=f"{model}（默认）",
        provider=provider,
        base_url=settings.ai_base_url,
        model=model,
        api_key=settings.ai_api_key,
        vision=False,
        price_in=0.0,
        price_out=0.0,
        max_output_tokens=settings.ai_max_output_tokens,
        source="legacy",
    )


def _spec_from_dict(raw: dict[str, Any]) -> ModelSpec | None:
    model = str(raw.get("model") or "").strip()
    if not model:
        return None
    base_url = str(raw.get("base_url") or "").strip()
    if not base_url:
        return None
    provider = str(raw.get("provider") or "openai_compatible").strip()
    if provider not in SUPPORTED_PROVIDERS:
        provider = "openai_compatible"
    key_env = str(raw.get("api_key_env") or "AI_API_KEY").strip()
    return ModelSpec(
        id=str(raw.get("id") or model).strip(),
        label=str(raw.get("label") or raw.get("id") or model).strip(),
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=resolve_secret(key_env),
        vision=bool(raw.get("vision")),
        price_in=float(raw.get("price_in") or 0),
        price_out=float(raw.get("price_out") or 0),
        max_output_tokens=int(raw.get("max_output_tokens") or settings.ai_max_output_tokens),
        source="env",
    )


def get_models(db=None) -> list[ModelSpec]:
    """当前进程可见的模型清单（含未配置密钥的，configured=False）。

    两部分合并：
    1. `.env` 的 `AI_MODELS`（或旧的单模型配置）—— 密钥来自环境变量；
    2. 用户在网页「设置 → 导入自己的 API」里添加的自定义模型 —— 密钥解密后使用。

    自定义模型的 id 统一带 `user-` 前缀，不会与 .env 中的 id 冲突。
    每次重建 env 部分；数据库部分走短 TTL 缓存，写入时立即失效。
    """
    base = _env_specs()
    custom = _custom_specs(db)
    seen = {m.id for m in base}
    for spec in custom:
        if spec.id not in seen:
            base.append(spec)
            seen.add(spec.id)
    return base


def _env_specs() -> list[ModelSpec]:
    raw = (settings.ai_models or "").strip()
    if raw:
        try:
            items = json.loads(raw)
        except ValueError:
            items = None
        if isinstance(items, list):
            specs: list[ModelSpec] = []
            seen: set[str] = set()
            for item in items:
                if not isinstance(item, dict):
                    continue
                spec = _spec_from_dict(item)
                if spec and spec.id not in seen:
                    specs.append(spec)
                    seen.add(spec.id)
            if specs:
                return specs
    return [_legacy_spec()]


# --- 自定义模型（网页导入）---

_CUSTOM_CACHE_TTL = 10.0
# 缓存按账号 uid 分桶：None=管理员/系统上下文。避免 A 账号导入的私有模型
# 出现在 B 账号的模型清单里（串号 + 密钥串用）。
_custom_cache: dict[int | None, list[ModelSpec]] = {}
_custom_cache_ts: dict[int | None, float] = {}


def invalidate_custom_cache() -> None:
    """自定义模型有写入时调用，让所有账号的下一次读取立即生效。"""
    global _custom_cache_ts
    _custom_cache_ts = {}


def _row_to_spec(row: AICustomModel) -> ModelSpec:
    key = secret_store.decrypt(row.api_key_enc)
    if not key:
        key = secret_store.memory_lookup(row.api_key_enc)
    provider = row.provider if row.provider in SUPPORTED_PROVIDERS else "openai_compatible"
    return ModelSpec(
        id=row.slug,
        label=row.label or row.slug,
        provider=provider,
        base_url=row.base_url,
        model=row.model,
        api_key=key,
        vision=bool(row.vision),
        price_in=float(row.price_in or 0),
        price_out=float(row.price_out or 0),
        max_output_tokens=int(row.max_output_tokens or settings.ai_max_output_tokens),
        source="custom",
    )


def _custom_specs(db=None) -> list[ModelSpec]:
    """读取数据库里的自定义模型；失败时安静返回空列表（不能拖垮 AI 调用）。

    传入 db 时（HTTP 请求）直接查库，由 ORM 自动作用域按 uid 过滤；
    db=None 时（旧 chat 调用链）走按 uid 分桶的短 TTL 缓存，避免账号串号。
    """
    global _custom_cache, _custom_cache_ts
    uid = tenancy.current_uid.get()
    had_db = db is not None
    now = time.monotonic()
    if not had_db and uid in _custom_cache_ts and (now - _custom_cache_ts[uid]) < _CUSTOM_CACHE_TTL:
        return list(_custom_cache.get(uid, []))

    own = False
    if not had_db:
        try:
            # 新建 Session 仍受 tenancy 的 do_orm_execute 钩子约束，按 uid 过滤。
            db = SessionLocal()
            own = True
        except Exception:  # noqa: BLE001
            return []
    try:
        rows = db.scalars(
            select(AICustomModel).where(AICustomModel.enabled.is_(True)).order_by(AICustomModel.id)
        ).all()
        specs = [_row_to_spec(r) for r in rows]
    except Exception:  # noqa: BLE001
        specs = []
    finally:
        if own:
            db.close()
    _custom_cache[uid] = specs
    _custom_cache_ts[uid] = now if had_db else time.monotonic()
    return list(specs)


def is_configured(db=None) -> bool:
    return any(m.configured for m in get_models(db))


# --------------------------------------------------------------------------- 运行时配置（env + 网页可覆盖）


def _env_runtime() -> dict[str, Any]:
    return {
        "default_model": (settings.ai_default_model or "").strip(),
        "fallback_models": [x.strip() for x in (settings.ai_fallback_models or "").split(",") if x.strip()],
        "vision_model": (settings.ai_vision_model or "").strip(),
        "daily_token_limit": int(settings.ai_daily_token_limit or 0),
        "daily_cost_limit": float(settings.ai_daily_cost_limit or 0),
        "thinking_level": "standard",
        "model_thinking_levels": {},
    }


def _read_db_overrides(db) -> dict[str, Any]:
    try:
        row = db.get(AppConfig, "ai")
        if row and isinstance(row.value, dict):
            return row.value
    except Exception:  # noqa: BLE001
        pass
    return {}


def effective_config(db=None) -> dict[str, Any]:
    """env 默认 + 网页「设置 → AI」覆盖（只覆盖有值的项）。"""
    cfg = _env_runtime()
    own = False
    if db is None:
        try:
            db = SessionLocal()
            own = True
        except Exception:  # noqa: BLE001
            return cfg
    try:
        over = _read_db_overrides(db)
    finally:
        if own:
            db.close()
    if over.get("default_model"):
        cfg["default_model"] = str(over["default_model"])
    if isinstance(over.get("fallback_models"), list):
        cfg["fallback_models"] = [str(x) for x in over["fallback_models"] if str(x).strip()]
    if over.get("vision_model"):
        cfg["vision_model"] = str(over["vision_model"])
    if over.get("daily_token_limit") is not None:
        try:
            cfg["daily_token_limit"] = int(over["daily_token_limit"])
        except (TypeError, ValueError):
            pass
    if over.get("daily_cost_limit") is not None:
        try:
            cfg["daily_cost_limit"] = float(over["daily_cost_limit"])
        except (TypeError, ValueError):
            pass
    if over.get("thinking_level") in THINKING_LEVELS:
        cfg["thinking_level"] = str(over["thinking_level"])
    if isinstance(over.get("model_thinking_levels"), dict):
        cfg["model_thinking_levels"] = {
            str(k): str(v)
            for k, v in over["model_thinking_levels"].items()
            if str(v) in THINKING_LEVELS
        }
    return cfg


def _pick_default(models: list[ModelSpec], cfg: dict[str, Any]) -> str:
    by_id = {m.id: m for m in models}
    want = cfg.get("default_model") or ""
    if want in by_id:
        return want
    for m in models:
        if m.configured:
            return m.id
    return models[0].id if models else ""


def _pick_vision(models: list[ModelSpec], cfg: dict[str, Any]) -> str | None:
    vision_models = [m for m in models if m.vision and m.configured]
    if not vision_models:
        return None
    want = cfg.get("vision_model") or ""
    for m in vision_models:
        if m.id == want:
            return m.id
    return vision_models[0].id


def vision_model_id(db=None) -> str | None:
    """当前生效的视觉模型 id（未配置则 None）。"""
    return _pick_vision(get_models(db), effective_config(db))


def public_models(db=None) -> dict[str, Any]:
    """给前端/设置页看的安全视图：永不含密钥。"""
    models = get_models(db)
    cfg = effective_config(db)
    default_id = _pick_default(models, cfg)
    usage = today_usage(db)
    return {
        "configured": any(m.configured for m in models),
        "vision_available": _pick_vision(models, cfg) is not None,
        "default_model": default_id,
        "fallback_models": [x for x in cfg["fallback_models"] if any(m.id == x for m in models)],
        "vision_model": _pick_vision(models, cfg),
        "models": [
            {
                "id": m.id,
                "label": m.label,
                "provider": m.provider,
                "model": m.model,
                "vision": m.vision,
                "configured": m.configured,
                "price_in": m.price_in,
                "price_out": m.price_out,
                "max_output_tokens": m.max_output_tokens,
                "is_default": m.id == default_id,
                "source": m.source,
                # 自定义模型（网页导入）才带掩码密钥，.env 模型不在库里
                "key_masked": secret_store.mask(m.api_key) if m.source == "custom" else "",
                "custom": m.source == "custom",
            }
            for m in models
        ],
        "limits": {
            "daily_token_limit": cfg["daily_token_limit"],
            "daily_cost_limit": cfg["daily_cost_limit"],
        },
        "thinking_level": cfg.get("thinking_level") or "standard",
        "model_thinking_levels": cfg.get("model_thinking_levels") or {},
        "usage": usage,
        "runtime_overrides": _public_overrides(db),
    }


def _public_overrides(db) -> dict[str, Any]:
    try:
        over = _read_db_overrides(db)
    except Exception:  # noqa: BLE001
        over = {}
    return {
        "default_model": over.get("default_model") or None,
        "fallback_models": over.get("fallback_models") if isinstance(over.get("fallback_models"), list) else None,
        "vision_model": over.get("vision_model") or None,
        "daily_token_limit": over.get("daily_token_limit"),
        "daily_cost_limit": over.get("daily_cost_limit"),
        "thinking_level": over.get("thinking_level") if over.get("thinking_level") in THINKING_LEVELS else None,
        "model_thinking_levels": (
            over.get("model_thinking_levels")
            if isinstance(over.get("model_thinking_levels"), dict)
            else None
        ),
    }


# --------------------------------------------------------------------------- 用量 / 额度


def _local_day_start_utc(day: datetime | None = None) -> datetime:
    """本地时区当天 0 点对应的 UTC 时刻。"""
    now_local = (day or datetime.now(timezone.utc)).astimezone()
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_local.astimezone(timezone.utc)


def today_usage(db=None) -> dict[str, Any]:
    own = False
    if db is None:
        try:
            db = SessionLocal()
            own = True
        except Exception:  # noqa: BLE001
            return {"date": datetime.now().strftime("%Y-%m-%d"), "calls": 0, "tokens": 0, "cost": 0.0, "errors": 0}
    try:
        start = _local_day_start_utc()
        row = db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(AIUsageLog.tokens_in + AIUsageLog.tokens_out), 0),
                func.coalesce(func.sum(AIUsageLog.cost), 0.0),
                func.coalesce(func.sum(case((AIUsageLog.status == "error", 1), else_=0)), 0),
            ).where(AIUsageLog.created_at >= start)
        ).one()
        return {
            "date": start.astimezone().strftime("%Y-%m-%d"),
            "calls": int(row[0] or 0),
            "tokens": int(row[1] or 0),
            "cost": round(float(row[2] or 0.0), 4),
            "errors": int(row[3] or 0),
        }
    except Exception:  # noqa: BLE001
        return {"date": datetime.now().strftime("%Y-%m-%d"), "calls": 0, "tokens": 0, "cost": 0.0, "errors": 0}
    finally:
        if own:
            db.close()


def daily_trend(db=None, days: int = 7) -> list[dict[str, Any]]:
    days = max(1, min(days, 31))
    own = False
    if db is None:
        db = SessionLocal()
        own = True
    try:
        end_local = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        start = (end_local - timedelta(days=days)).astimezone(timezone.utc)
        rows = db.scalars(select(AIUsageLog).where(AIUsageLog.created_at >= start)).all()
        buckets: dict[str, dict[str, Any]] = {}
        for i in range(days):
            d = (end_local - timedelta(days=days - i)).strftime("%Y-%m-%d")
            buckets[d] = {"date": d, "calls": 0, "tokens": 0, "cost": 0.0, "errors": 0}
        for r in rows:
            key = r.created_at.astimezone().strftime("%Y-%m-%d")
            if key not in buckets:
                continue
            b = buckets[key]
            b["calls"] += 1
            b["tokens"] += int(r.tokens_in or 0) + int(r.tokens_out or 0)
            b["cost"] = round(b["cost"] + float(r.cost or 0), 4)
            if r.status == "error":
                b["errors"] += 1
        return list(buckets.values())
    finally:
        if own:
            db.close()


def usage_breakdown(db=None, days: int = 7) -> dict[str, Any]:
    """按用途 / 模型聚合，设置页展示。"""
    days = max(1, min(days, 90))
    own = False
    if db is None:
        db = SessionLocal()
        own = True
    try:
        start_local = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
        start = start_local.astimezone(timezone.utc)
        rows = db.scalars(select(AIUsageLog).where(AIUsageLog.created_at >= start)).all()
        by_purpose: dict[str, dict[str, Any]] = {}
        by_model: dict[str, dict[str, Any]] = {}
        for r in rows:
            for bucket, key in ((by_purpose, r.purpose or "chat"), (by_model, r.model_id or r.model or "未知")):
                b = bucket.setdefault(
                    key, {"key": key, "calls": 0, "tokens": 0, "cost": 0.0, "errors": 0}
                )
                b["calls"] += 1
                b["tokens"] += int(r.tokens_in or 0) + int(r.tokens_out or 0)
                b["cost"] = round(b["cost"] + float(r.cost or 0), 4)
                if r.status == "error":
                    b["errors"] += 1
        return {
            "days": days,
            "by_purpose": sorted(by_purpose.values(), key=lambda x: -x["calls"]),
            "by_model": sorted(by_model.values(), key=lambda x: -x["calls"]),
            "total": {
                "calls": sum(b["calls"] for b in by_purpose.values()),
                "tokens": sum(b["tokens"] for b in by_purpose.values()),
                "cost": round(sum(b["cost"] for b in by_purpose.values()), 4),
            },
        }
    finally:
        if own:
            db.close()


def _check_quota(db, cfg: dict[str, Any]) -> None:
    token_limit = int(cfg.get("daily_token_limit") or 0)
    cost_limit = float(cfg.get("daily_cost_limit") or 0)
    if token_limit <= 0 and cost_limit <= 0:
        return
    used = today_usage(db)
    if token_limit > 0 and used["tokens"] >= token_limit:
        raise AIQuotaExceeded(
            f"今日 AI 调用额度已用完（token {used['tokens']}/{token_limit}）。可在「设置 → AI」调高额度或明天再来。"
        )
    if cost_limit > 0 and used["cost"] >= cost_limit:
        raise AIQuotaExceeded(
            f"今日 AI 费用额度已用完（约 {used['cost']:.2f} 元 / 上限 {cost_limit:.2f} 元）。可在「设置 → AI」调高额度或明天再来。"
        )


def set_runtime_overrides(db, patch: dict[str, Any]) -> dict[str, Any]:
    """写入 AppConfig.ai 覆盖项；值为 None 表示恢复跟随环境变量。"""
    row = db.get(AppConfig, "ai")
    cur = dict(row.value) if row and isinstance(row.value, dict) else {}
    for key in (
        "default_model",
        "vision_model",
        "fallback_models",
        "daily_token_limit",
        "daily_cost_limit",
        "thinking_level",
        "model_thinking_levels",
    ):
        if key in patch:
            val = patch[key]
            if val is None or val == "" or val == [] or val == {}:
                cur.pop(key, None)
            else:
                cur[key] = val
    if row:
        row.value = cur
    else:
        db.add(AppConfig(key="ai", value=cur))
    db.commit()
    return cur


# --------------------------------------------------------------------------- 调用


@dataclass
class ChatResult:
    content: str
    model_id: str
    model: str
    provider: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    cost: float = 0.0
    attempts: list[dict[str, Any]] = field(default_factory=list)

    @property
    def fallback_used(self) -> bool:
        return len(self.attempts) > 0


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cjk = 0
    for ch in text:
        if ord(ch) >= 0x2E80:
            cjk += 1
    other = len(text) - cjk
    return max(1, int(round(cjk + other / 3.5)))


def _estimate_messages_tokens(messages: list[dict[str, Any]]) -> int:
    total = 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            total += estimate_tokens(content) + 4
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    total += estimate_tokens(str(part.get("text") or "")) + 2
                elif isinstance(part, dict) and part.get("type") == "image":
                    total += 300
            total += 4
    return total


def _scrub(text: str, secret: str) -> str:
    if secret and len(secret) >= 6:
        text = text.replace(secret, "***")
    return text


def _scrub_all(text: str) -> str:
    """把文本里可能出现的任何已知密钥、以及形似 sk- 的串都抹掉。

    会覆盖 .env 模型与用户自行导入的自定义模型的密钥。
    """
    for m in get_models():
        text = _scrub(text, m.api_key)
    text = _scrub(text, settings.ai_api_key)
    return re.sub(r"sk-[A-Za-z0-9_\-]{6,}", "sk-***", text)


def _content_to_plain(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, dict):
                if part.get("type") == "text":
                    out.append(str(part.get("text") or ""))
                elif "text" in part:
                    out.append(str(part.get("text") or ""))
        return "\n".join(out)
    return str(content or "")


def _to_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            parts = []
            for p in content:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text":
                    parts.append({"type": "text", "text": str(p.get("text") or "")})
                elif p.get("type") == "image":
                    parts.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{p.get('mime') or 'image/png'};base64,{p.get('b64') or ''}"},
                        }
                    )
            out.append({"role": m.get("role", "user"), "content": parts})
        else:
            out.append({"role": m.get("role", "user"), "content": str(content or "")})
    return out


def _to_anthropic_messages(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    system_parts: list[str] = []
    conv: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content")
        if role == "system":
            system_parts.append(_content_to_plain(content))
            continue
        if isinstance(content, list):
            parts = []
            for p in content:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text":
                    parts.append({"type": "text", "text": str(p.get("text") or "")})
                elif p.get("type") == "image":
                    parts.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": p.get("mime") or "image/png",
                                "data": p.get("b64") or "",
                            },
                        }
                    )
            msg = {"role": role, "content": parts}
        else:
            msg = {"role": role, "content": _content_to_plain(content)}
        # Anthropic 要求 user/assistant 交替出现
        if conv and conv[-1]["role"] == role:
            prev = conv[-1]["content"]
            if isinstance(prev, str) and isinstance(msg["content"], str):
                conv[-1]["content"] = prev + "\n\n" + msg["content"]
            else:
                a = prev if isinstance(prev, list) else [{"type": "text", "text": prev}]
                b = msg["content"] if isinstance(msg["content"], list) else [{"type": "text", "text": msg["content"]}]
                conv[-1]["content"] = a + b
        else:
            conv.append(msg)
    if not conv or conv[0]["role"] != "user":
        conv.insert(0, {"role": "user", "content": "（开始）"})
    return "\n\n".join(system_parts), conv


def _apply_thinking_payload(payload: dict[str, Any], spec: ModelSpec) -> None:
    """把「思考快慢」档位翻译成各家支持的上游参数（不认识的服务商不发送）。

    - 智谱 GLM-5.3 / 5.4 系列强制思考，只能用 `reasoning_effort` 调档（仅 low/high/max）；
      其余 GLM 用 `thinking.type` 切换（off/fast 关闭、deep 开启）。
    - DeepSeek 用 `thinking.type`：off/fast 关闭思考，deep 显式开启，standard 走默认。
    - 其他 OpenAI 兼容服务商保持原样，避免不支持的字段导致 400。
    """
    level = spec.thinking_level if spec.thinking_level in THINKING_LEVELS else "standard"
    url = (spec.base_url or "").lower()
    model = (spec.model or "").lower()
    zhipu = "bigmodel.cn" in url or model.startswith("glm")
    deepseek = "deepseek.com" in url or model.startswith("deepseek")
    if zhipu:
        if model.startswith(("glm-5.3", "glm-5.4")):
            payload["reasoning_effort"] = {
                "off": "low",
                "fast": "low",
                "standard": "high",
                "deep": "max",
            }[level]
        elif level in ("off", "fast"):
            payload["thinking"] = {"type": "disabled"}
        elif level == "deep":
            payload["thinking"] = {"type": "enabled"}
    elif deepseek:
        if level in ("off", "fast"):
            payload["thinking"] = {"type": "disabled"}
        elif level == "deep":
            payload["thinking"] = {"type": "enabled"}


def _thinking_level_for(spec: ModelSpec, cfg: dict[str, Any]) -> str:
    """模型级覆盖优先，其次全局档位，缺省 standard。"""
    per_model = cfg.get("model_thinking_levels") or {}
    level = str(per_model.get(spec.id) or cfg.get("thinking_level") or "standard")
    return level if level in THINKING_LEVELS else "standard"


async def _call_openai_compatible(
    spec: ModelSpec, messages: list[dict[str, Any]], *, temperature: float, timeout: float, max_tokens: int
) -> dict[str, Any]:
    url = spec.base_url.rstrip("/") + "/chat/completions"
    payload: dict[str, Any] = {
        "model": spec.model,
        "messages": _to_openai_messages(messages),
        "temperature": temperature,
        "stream": False,
    }
    if max_tokens:
        payload["max_tokens"] = max_tokens
    _apply_thinking_payload(payload, spec)
    headers = {"Content-Type": "application/json"}
    if spec.api_key:
        headers["Authorization"] = f"Bearer {spec.api_key}"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise _ProviderError(f"网络异常：{type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise _ProviderError(_scrub(f"HTTP {resp.status_code}：{resp.text[:300]}", spec.api_key))
    try:
        data = resp.json()
        message = data["choices"][0]["message"]
        if not isinstance(message, dict):
            raise TypeError("message 不是对象")
        content = _content_to_plain(message.get("content")).strip()
        if not content:
            # 兼容只返回思考内容的模型（如 GLM-5.3 强制思考、部分推理模型）：
            # 最终 content 为空时回退到 reasoning_content，避免误判「返回内容为空」。
            content = _content_to_plain(message.get("reasoning_content")).strip()
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise _ProviderError("返回格式无法解析") from exc
    if not content:
        raise _ProviderError("AI 返回内容为空")
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens") or _estimate_messages_tokens(messages))
    tokens_out = int(usage.get("completion_tokens") or estimate_tokens(content))
    return {
        "content": content,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "model": str(data.get("model") or spec.model),
    }


async def _call_anthropic(
    spec: ModelSpec, messages: list[dict[str, Any]], *, temperature: float, timeout: float, max_tokens: int
) -> dict[str, Any]:
    url = spec.base_url.rstrip("/") + "/messages"
    system, conv = _to_anthropic_messages(messages)
    payload: dict[str, Any] = {
        "model": spec.model,
        "messages": conv,
        "max_tokens": max_tokens or 1024,
        "temperature": temperature,
    }
    if system:
        payload["system"] = system
    headers = {
        "content-type": "application/json",
        "x-api-key": spec.api_key,
        "anthropic-version": "2023-06-01",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise _ProviderError(f"网络异常：{type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise _ProviderError(_scrub(f"HTTP {resp.status_code}：{resp.text[:300]}", spec.api_key))
    try:
        data = resp.json()
        blocks = data.get("content") or []
        content = "\n".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text").strip()
    except (ValueError, KeyError, TypeError) as exc:
        raise _ProviderError("返回格式无法解析") from exc
    if not content:
        raise _ProviderError("AI 返回内容为空")
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("input_tokens") or _estimate_messages_tokens(messages))
    tokens_out = int(usage.get("output_tokens") or estimate_tokens(content))
    return {
        "content": content,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "model": str(data.get("model") or spec.model),
    }


def _log_usage(db, **kwargs: Any) -> None:
    """写流水；失败只吞掉，绝不因为记账把正常回答弄挂。"""
    own = False
    session = db
    try:
        if session is None:
            session = SessionLocal()
            own = True
        session.add(AIUsageLog(**kwargs))
        session.commit()
    except Exception:  # noqa: BLE001
        try:
            if session is not None:
                session.rollback()
        except Exception:  # noqa: BLE001
            pass
    finally:
        if own and session is not None:
            session.close()


def _build_chain(
    models: list[ModelSpec], cfg: dict[str, Any], model_id: str | None, require_vision: bool
) -> list[ModelSpec]:
    by_id = {m.id: m for m in models}
    chain: list[ModelSpec] = []

    def add(m: ModelSpec | None) -> None:
        if m is None or m.id in {c.id for c in chain}:
            return
        if not m.configured:
            return
        if require_vision and not m.vision:
            return
        chain.append(m)

    if model_id:
        spec = by_id.get(model_id)
        if spec is None:
            raise AICallError(
                f"模型「{model_id}」不存在，请检查「设置 → AI」的模型清单"
                "（.env 的 AI_MODELS 或网页导入的模型）"
            )
        if not spec.configured:
            raise AIUnavailable(f"模型「{spec.label}」尚未配置 API Key，请在设置里补上密钥")
        if require_vision and not spec.vision:
            raise AICallError(f"模型「{spec.label}」不支持图片识别，请选择标注为视觉模型的选项")
        add(spec)
    else:
        if require_vision:
            add(by_id.get(_pick_vision(models, cfg) or ""))
        else:
            add(by_id.get(_pick_default(models, cfg) or ""))
    # 备用模型：主模型失败时按顺序尝试
    for fid in cfg.get("fallback_models", []):
        add(by_id.get(fid))
    # 显式指定模型或视觉模型时，最后回落到默认模型（若可用）
    if model_id or require_vision:
        add(by_id.get(_pick_default(models, cfg) or ""))
    return chain


async def complete(
    messages: list[dict[str, Any]],
    *,
    db=None,
    model_id: str | None = None,
    purpose: str = "chat",
    temperature: float | None = None,
    timeout: float | None = None,
    max_tokens: int | None = None,
    require_vision: bool = False,
) -> ChatResult:
    """调用可用模型（主模型失败自动降级到备用模型），返回结果并记录流水。"""
    all_models = get_models(db)
    usable = [m for m in all_models if m.configured]
    if not usable:
        raise AIUnavailable(
            "系统尚未配置 AI 模型：请到「设置 → 导入自己的 API」添加接口与密钥，"
            "或在 backend/.env 中设置 AI_API_KEY（或配置多模型 AI_MODELS）后重启服务"
        )
    if require_vision and not any(m.vision for m in usable):
        raise AINoVision(
            "未配置支持图片识别的视觉模型：可在「设置 → 导入自己的 API」里添加 vision 模型"
            "（如通义千问 VL、Gemini），或在 backend/.env 的 AI_MODELS 中标注 vision=true，"
            "也可改用本机 OCR 仅提取文字"
        )
    cfg = effective_config(db)
    chain = _build_chain(all_models, cfg, model_id, require_vision)
    if not chain:
        if require_vision:
            raise AINoVision("没有可用的视觉模型，请检查已配置的模型是否标注为支持图片")
        raise AIUnavailable("没有可用的 AI 模型，请检查模型清单与对应密钥")

    if db is not None:
        _check_quota(db, cfg)

    t = temperature if temperature is not None else settings.ai_temperature
    to = float(timeout or settings.ai_timeout)
    attempts: list[dict[str, Any]] = []
    last_error = ""

    for index, spec in enumerate(chain):
        level = _thinking_level_for(spec, cfg)
        call_spec = replace(spec, thinking_level=level) if level != spec.thinking_level else spec
        mt = max_tokens or spec.max_output_tokens or settings.ai_max_output_tokens
        started = time.perf_counter()
        try:
            if spec.provider == "anthropic":
                out = await _call_anthropic(spec, messages, temperature=t, timeout=to, max_tokens=mt)
            else:
                out = await _call_openai_compatible(call_spec, messages, temperature=t, timeout=to, max_tokens=mt)
        except _ProviderError as exc:
            latency = int((time.perf_counter() - started) * 1000)
            err = _scrub_all(_scrub(str(exc), spec.api_key))[:400]
            last_error = f"{spec.label}：{err}"
            attempts.append({"model_id": spec.id, "model": spec.model, "ok": False, "error": err, "latency_ms": latency})
            _log_usage(
                db,
                purpose=purpose,
                provider=spec.provider,
                model_id=spec.id,
                model=spec.model,
                status="error",
                tokens_in=0,
                tokens_out=0,
                latency_ms=latency,
                cost=0.0,
                error=err,
            )
            continue
        latency = int((time.perf_counter() - started) * 1000)
        cost = round(out["tokens_in"] / 1000 * spec.price_in + out["tokens_out"] / 1000 * spec.price_out, 6)
        attempts.append(
            {"model_id": spec.id, "model": out["model"], "ok": True, "latency_ms": latency}
        )
        _log_usage(
            db,
            purpose=purpose,
            provider=spec.provider,
            model_id=spec.id,
            model=out["model"],
            status="ok",
            tokens_in=out["tokens_in"],
            tokens_out=out["tokens_out"],
            latency_ms=latency,
            cost=cost,
            error=None,
        )
        return ChatResult(
            content=out["content"],
            model_id=spec.id,
            model=out["model"],
            provider=spec.provider,
            tokens_in=out["tokens_in"],
            tokens_out=out["tokens_out"],
            latency_ms=latency,
            cost=cost,
            attempts=attempts[:-1],
        )

    raise AICallError(
        f"AI 调用失败（已尝试 {len(chain)} 个模型）：{_scrub_all(last_error)[:300] or '未知错误'}"
    )


async def chat(
    messages: list[dict[str, Any]],
    *,
    temperature: float | None = None,
    timeout: float | None = None,
) -> tuple[str, str]:
    """旧接口：返回 (content, model)。供单词助手等既有模块继续使用。"""
    res = await complete(messages, purpose="chat", temperature=temperature, timeout=timeout)
    return res.content, res.model
