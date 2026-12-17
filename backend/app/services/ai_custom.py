"""自定义 AI 模型（用户自行导入 API）的数据校验与持久化。

放在 service 层而不是路由里，是为了：
- 路由只做 HTTP 语义（状态码、错误信息）；
- 加密信封、掩码、slug 生成等细节集中一处，便于测试。
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import AICustomModel
from app.services import secret_store

PROVIDERS = {
    "openai_compatible": "OpenAI 兼容（DeepSeek / 通义 / Kimi / 智谱 / OpenAI / 硅基流动 等）",
    "anthropic": "Anthropic 官方（Claude）",
}

# 常见服务商的默认地址，用户只要填密钥就能用
PRESETS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "provider": "openai_compatible",
    },
    {
        "id": "qwen",
        "label": "通义千问（阿里百炼）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "provider": "openai_compatible",
    },
    {
        "id": "qwen-vl",
        "label": "通义千问 VL（支持图片）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-vl-plus",
        "provider": "openai_compatible",
        "vision": True,
    },
    {
        "id": "moonshot",
        "label": "Kimi（月之暗面）",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "provider": "openai_compatible",
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-5.3-flashx",
        "provider": "openai_compatible",
    },
    {
        "id": "siliconflow",
        "label": "硅基流动",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "provider": "openai_compatible",
    },
    {
        "id": "openai",
        "label": "OpenAI 官方",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "provider": "openai_compatible",
    },
    {
        "id": "anthropic",
        "label": "Anthropic Claude",
        "base_url": "https://api.anthropic.com",
        "model": "claude-sonnet-4-5",
        "provider": "anthropic",
    },
    {
        "id": "ollama",
        "label": "Ollama 本地模型",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "provider": "openai_compatible",
    },
]

_SLUG_RE = re.compile(r"[^a-z0-9\-_]+")


def normalize_base_url(raw: str) -> str:
    """去掉末尾斜杠；不带路径的补 /v1（OpenAI 兼容几乎都需要）。"""
    url = (raw or "").strip().rstrip("/")
    if not url:
        raise ValueError("接口地址不能为空")
    if not url.startswith(("http://", "https://")):
        raise ValueError("接口地址必须以 http:// 或 https:// 开头")
    if len(url) > 300:
        raise ValueError("接口地址过长")
    return url


def make_slug(label: str, model: str, db: Session) -> str:
    base = _SLUG_RE.sub("-", (label or model or "model").strip().lower()).strip("-")[:32]
    if not base:
        base = "model"
    slug = f"user-{base}"
    exists = set(db.scalars(select(AICustomModel.slug)).all())
    if slug not in exists:
        return slug
    n = 2
    while f"{slug}-{n}" in exists:
        n += 1
    return f"{slug}-{n}"


def public_view(row: AICustomModel) -> dict[str, Any]:
    """给前端的视图：只有掩码密钥，没有明文。"""
    return {
        "id": row.id,
        "slug": row.slug,
        "label": row.label,
        "provider": row.provider,
        "base_url": row.base_url,
        "model": row.model,
        "vision": bool(row.vision),
        "price_in": float(row.price_in or 0),
        "price_out": float(row.price_out or 0),
        "max_output_tokens": int(row.max_output_tokens or settings.ai_max_output_tokens),
        "enabled": bool(row.enabled),
        "has_key": bool(row.api_key_enc),
        "key_masked": row.key_masked,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_custom(db: Session) -> list[dict[str, Any]]:
    rows = db.scalars(select(AICustomModel).order_by(AICustomModel.id)).all()
    return [public_view(r) for r in rows]


def create_custom(
    db: Session,
    *,
    label: str,
    provider: str,
    base_url: str,
    model: str,
    api_key: str,
    vision: bool = False,
    price_in: float = 0,
    price_out: float = 0,
    max_output_tokens: int | None = None,
) -> dict[str, Any]:
    label = (label or "").strip()[:120]
    model = (model or "").strip()[:160]
    if not model:
        raise ValueError("模型名不能为空")
    if provider not in PROVIDERS:
        raise ValueError("服务商类型不支持，请选择 OpenAI 兼容或 Anthropic")
    url = normalize_base_url(base_url)
    key = (api_key or "").strip()
    if not key:
        raise ValueError("API Key 不能为空")

    row = AICustomModel(
        slug=make_slug(label, model, db),
        label=label or model,
        provider=provider,
        base_url=url,
        model=model,
        vision=bool(vision),
        price_in=max(0.0, float(price_in or 0)),
        price_out=max(0.0, float(price_out or 0)),
        max_output_tokens=int(max_output_tokens or settings.ai_max_output_tokens),
        enabled=True,
    )
    # 密钥加密后入库；前端永远拿不到明文
    blob = secret_store.encrypt(key)
    if not blob:
        # 无 cryptography：退化为进程内存保存，重启后需重新导入
        blob = secret_store.random_token(16)
        secret_store.store_memory(blob, key)
    row.api_key_enc = blob
    row.key_masked = secret_store.mask(key)
    db.add(row)
    db.commit()
    db.refresh(row)
    return public_view(row)


def update_custom(db: Session, row_id: int, patch: dict[str, Any]) -> dict[str, Any]:
    row = db.get(AICustomModel, row_id)
    if row is None:
        raise LookupError("模型不存在")
    if "label" in patch and patch["label"] is not None:
        row.label = str(patch["label"]).strip()[:120] or row.label
    if "provider" in patch and patch["provider"]:
        if patch["provider"] not in PROVIDERS:
            raise ValueError("服务商类型不支持")
        row.provider = str(patch["provider"])
    if "base_url" in patch and patch["base_url"]:
        row.base_url = normalize_base_url(str(patch["base_url"]))
    if "model" in patch and patch["model"]:
        row.model = str(patch["model"]).strip()[:160]
    if "vision" in patch and patch["vision"] is not None:
        row.vision = bool(patch["vision"])
    if "price_in" in patch and patch["price_in"] is not None:
        row.price_in = max(0.0, float(patch["price_in"]))
    if "price_out" in patch and patch["price_out"] is not None:
        row.price_out = max(0.0, float(patch["price_out"]))
    if "max_output_tokens" in patch and patch["max_output_tokens"]:
        row.max_output_tokens = int(patch["max_output_tokens"])
    if "enabled" in patch and patch["enabled"] is not None:
        row.enabled = bool(patch["enabled"])
    if patch.get("api_key"):
        key = str(patch["api_key"]).strip()
        blob = secret_store.encrypt(key)
        if not blob:
            blob = secret_store.random_token(16)
            secret_store.store_memory(blob, key)
        row.api_key_enc = blob
        row.key_masked = secret_store.mask(key)
    db.commit()
    db.refresh(row)
    return public_view(row)


def delete_custom(db: Session, row_id: int) -> None:
    row = db.get(AICustomModel, row_id)
    if row is None:
        raise LookupError("模型不存在")
    db.delete(row)
    db.commit()
