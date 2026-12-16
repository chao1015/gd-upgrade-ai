"""自导入 API 测试：密钥加密落库、前端不可见明文、可参与调用与降级。

放在 test_z_ai.py 之后运行（文件名 zz 排在最后），避免污染共享测试库的
模型清单状态。
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select

from app.models import AICustomModel
from app.services import ai as ai_service
from app.services import secret_store


def _create(client, **over):
    payload = {
        "label": "我的 DeepSeek",
        "provider": "openai_compatible",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key": "sk-imported-secret-1234567890",
        "vision": False,
        "price_in": 0.002,
        "price_out": 0.004,
    }
    payload.update(over)
    return client.post("/api/ai/custom-models", json=payload)


def test_list_custom_models_returns_presets_and_providers(client):
    res = client.get("/api/ai/custom-models")
    assert res.status_code == 200
    data = res.json()
    assert "items" in data and "providers" in data and "presets" in data
    # 预设里要有可直接填的常见服务商
    ids = {p["id"] for p in data["presets"]}
    assert {"deepseek", "qwen", "anthropic"} <= ids


def test_import_api_encrypts_key_and_never_returns_plaintext(client):
    res = _create(client)
    assert res.status_code == 200, res.text
    item = res.json()["item"]
    assert item["slug"].startswith("user-")
    assert item["has_key"] is True
    # 前端只拿得到掩码，拿不到明文
    assert "sk-imported-secret-1234567890" not in res.text
    assert item["key_masked"].endswith("7890")
    assert "****" in item["key_masked"]

    # 库里存的是加密信封，不是明文
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        row = db.scalars(select(AICustomModel).order_by(AICustomModel.id.desc())).first()
        assert row is not None
        assert "sk-imported-secret-1234567890" not in (row.api_key_enc or "")
        if secret_store.crypto_available():
            assert row.api_key_enc.startswith("enc:v1:")
            assert secret_store.decrypt(row.api_key_enc) == "sk-imported-secret-1234567890"


def test_import_api_rejects_bad_input(client):
    assert _create(client, api_key="").status_code == 422
    assert _create(client, base_url="ftp://x/v1").status_code == 400
    assert _create(client, model="").status_code == 422
    assert _create(client, provider="unknown-vendor").status_code == 400


def test_imported_model_appears_in_model_list_and_can_be_default(client):
    res = _create(client, label="导入模型A", model="my-model-a")
    slug = res.json()["item"]["slug"]

    models = client.get("/api/ai/models").json()
    ids = [m["id"] for m in models["models"]]
    assert slug in ids
    target = next(m for m in models["models"] if m["id"] == slug)
    assert target["custom"] is True
    assert target["configured"] is True
    # .env 的模型不带掩码（它们本来就不在库里）
    for m in models["models"]:
        if not m["custom"]:
            assert m["key_masked"] == ""

    # 可以设为默认模型
    put = client.put("/api/ai/settings", json={"default_model": slug})
    assert put.status_code == 200, put.text
    assert put.json()["default_model"] == slug

    # 设为默认后仍能正常读到（说明清单里确实有这个模型）
    assert client.get("/api/ai/models").json()["default_model"] == slug


def test_imported_vision_model_can_be_selected(client):
    res = _create(client, label="视觉模型", model="my-vl", vision=True)
    slug = res.json()["item"]["slug"]
    put = client.put("/api/ai/settings", json={"vision_model": slug})
    assert put.status_code == 200, put.text
    assert put.json()["vision_model"] == slug

    # 非视觉模型不能被设为视觉模型
    res2 = _create(client, label="纯文本模型", model="my-text")
    put2 = client.put("/api/ai/settings", json={"vision_model": res2.json()["item"]["slug"]})
    assert put2.status_code == 400


def test_update_and_delete_custom_model(client):
    res = _create(client, label="待改名", model="m1")
    item = res.json()["item"]
    row_id = item["id"]

    upd = client.patch(f"/api/ai/custom-models/{row_id}", json={"label": "新名字", "model": "m2"})
    assert upd.status_code == 200, upd.text
    assert upd.json()["item"]["label"] == "新名字"
    assert upd.json()["item"]["model"] == "m2"

    # 设为默认后再删除，悬空引用应被自动摘掉
    client.put("/api/ai/settings", json={"default_model": item["slug"]})
    dele = client.delete(f"/api/ai/custom-models/{row_id}")
    assert dele.status_code == 200, dele.text
    assert dele.json()["deleted"] is True
    assert item["slug"] not in [m["id"] for m in dele.json()["models"]["models"]]

    # 删完默认模型会回落到可用模型，而不是指着一个不存在的 id
    after = client.get("/api/ai/models").json()
    assert after["default_model"] != item["slug"]


def test_delete_missing_model_returns_404(client):
    assert client.delete("/api/ai/custom-models/999999").status_code == 404


def test_imported_model_actually_calls_upstream(client, monkeypatch):
    """导入的模型要真的能被调用：走真实的清单 + 打桩的上游。"""
    from app.db.session import SessionLocal

    res = _create(client, label="可调用模型", model="callable-model")
    slug = res.json()["item"]["slug"]

    calls: list[dict] = []

    async def _fake(spec, messages, *, temperature, timeout, max_tokens):
        calls.append({"spec": spec, "messages": messages})
        return {"content": "来自导入模型的回答", "tokens_in": 10, "tokens_out": 5, "model": spec.model}

    monkeypatch.setattr(ai_service, "_call_openai_compatible", _fake)
    ai_service.invalidate_custom_cache()

    out = asyncio.run(
        ai_service.complete([{"role": "user", "content": "你好"}], model_id=slug)
    )
    assert "来自导入模型的回答" in out.content
    assert calls and calls[0]["spec"].id == slug
    # 传给上游的密钥是解密后的真身
    assert calls[0]["spec"].api_key == "sk-imported-secret-1234567890"


def test_probe_custom_model_uses_stored_key_without_leaking(client, monkeypatch):
    res = _create(client, label="探活模型", model="probe-model")
    row_id = res.json()["item"]["id"]

    seen: dict = {}

    class _Resp:
        status_code = 200
        text = '{"data": []}'

    def _fake_get(url, headers=None, timeout=None):
        seen["url"] = url
        seen["headers"] = headers or {}
        return _Resp()

    import app.api.v1.ai as ai_api_mod

    monkeypatch.setattr(ai_api_mod.httpx, "get", _fake_get)
    out = client.post(f"/api/ai/custom-models/{row_id}/probe")
    assert out.status_code == 200, out.text
    assert out.json()["ok"] is True
    assert seen["headers"].get("Authorization") == "Bearer sk-imported-secret-1234567890"
    # 响应体里不能出现明文密钥
    assert "sk-imported-secret-1234567890" not in out.text


def test_probe_missing_model_returns_404(client):
    assert client.post("/api/ai/custom-models/999999/probe").status_code == 404


def test_secret_store_roundtrip():
    assert secret_store.crypto_available()
    blob = secret_store.encrypt("sk-round-trip-value")
    assert blob.startswith("enc:v1:")
    assert "sk-round-trip-value" not in blob
    assert secret_store.decrypt(blob) == "sk-round-trip-value"
    # 不同的明文得到不同的信封
    assert secret_store.encrypt("a") != secret_store.encrypt("b")
    # 掩码不泄露中间内容
    masked = secret_store.mask("sk-abcdefghijklmnop")
    assert "sk-a" in masked and "mnop" in masked and "efghijkl" not in masked


@pytest.mark.parametrize("bad", ["", "   ", "x" * 500])
def test_mask_edge_cases(bad):
    assert isinstance(secret_store.mask(bad), str)
