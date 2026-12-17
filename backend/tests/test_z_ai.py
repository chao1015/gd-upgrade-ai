"""AI 智能学习与解题模块测试：多模型/降级/额度/连续追问/错题分析/图片识题/密钥不外泄。"""

from __future__ import annotations

import asyncio
import io
import json
import uuid

import pytest
from PIL import Image

from app.services import ai as ai_service
from app.services import ocr_local


# --------------------------------------------------------------------------- 工具


def make_spec(mid: str, *, vision: bool = False, price_in: float = 0.0, price_out: float = 0.0,
              provider: str = "openai_compatible", base_url: str = "https://fake.example/v1",
              model: str | None = None, thinking_level: str = "standard"):
    return ai_service.ModelSpec(
        id=mid,
        label=mid,
        provider=provider,
        base_url=base_url,
        model=model or mid,
        api_key=f"sk-unit-secret-{mid}",
        vision=vision,
        price_in=price_in,
        price_out=price_out,
        thinking_level=thinking_level,
    )


def patch_models(monkeypatch, specs, *, default=None, fallbacks=None, vision="", token_limit=0, cost_limit=0):
    monkeypatch.setattr(ai_service, "get_models", lambda db=None: specs)
    cfg = {
        "default_model": default if default is not None else (specs[0].id if specs else ""),
        "fallback_models": list(fallbacks or []),
        "vision_model": vision,
        "daily_token_limit": token_limit,
        "daily_cost_limit": cost_limit,
    }
    monkeypatch.setattr(ai_service, "effective_config", lambda db=None: dict(cfg))


def patch_provider(monkeypatch, fn):
    calls: list[dict] = []

    async def _fake(spec, messages, *, temperature, timeout, max_tokens):
        calls.append({"spec": spec, "messages": messages, "max_tokens": max_tokens, "temperature": temperature})
        out = fn(spec, messages)
        if isinstance(out, Exception):
            raise out
        if isinstance(out, dict):
            return out
        return {"content": out, "tokens_in": 120, "tokens_out": 80, "model": spec.model}

    monkeypatch.setattr(ai_service, "_call_openai_compatible", _fake)
    return calls


SOLUTION_MD = """## 一、考查知识点
函数极限与等价无穷小。

## 二、难度判断
中等。

## 三、解题思路
先判断类型，再用等价无穷小替换。

## 四、详细分析
当 x→0 时 sin x ~ x，因此极限为 1。

## 五、正确答案
A

## 六、常见错误与原因
误用洛必达法则。

## 七、知识点总结
等价无穷小替换只能在乘除中使用。

## 八、举一反三
1. 求极限……

```json
{"subject": "math", "knowledge_points": ["等价无穷小", "极限计算"], "difficulty": 3,
 "difficulty_reason": "需要先判断类型", "answer": "A", "answer_consistent_with_bank": true,
 "confidence": "high", "caveats": [], "weak_node_ids": [__NODE__],
 "common_mistakes": [{"mistake": "加减法中直接替换", "reason": "等价无穷小替换条件不满足"}],
 "similar_questions": [{"stem": "求 lim x→0 tan x / x", "answer": "1", "explanation": "tan x ~ x"}],
 "subject_specific": {"formulas": ["sin x ~ x (x→0)"]}}
```
"""


def _new_node(client, subject_id: int, title: str, parent_id: int | None = None) -> int:
    payload = {"subject_id": subject_id, "title": title, "importance": 3}
    if parent_id:
        payload["parent_id"] = parent_id
    r = client.post("/api/knowledge", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _new_leaf(client, subject_id: int, title: str) -> int:
    module = _new_node(client, subject_id, f"模块-{uuid.uuid4().hex[:6]}")
    chapter = _new_node(client, subject_id, f"章节-{uuid.uuid4().hex[:6]}", parent_id=module)
    return _new_node(client, subject_id, title, parent_id=chapter)


def _new_question(client, subject_id: int, node_id: int | None = None, *, qtype="single", stem=None):
    stem = stem or f"测试题 {uuid.uuid4().hex[:8]}：当 x→0 时 sin x / x 的极限是？"
    payload = {
        "subject_id": subject_id,
        "type": qtype,
        "stem": stem,
        "options": [
            {"key": "A", "text": "1"},
            {"key": "B", "text": "0"},
            {"key": "C", "text": "∞"},
            {"key": "D", "text": "不存在"},
        ],
        "answer": "A",
        "analysis": "等价无穷小 sin x ~ x。",
        "difficulty": 2,
        "source": "单元测试",
    }
    if node_id:
        payload["node_ids"] = [node_id]
    r = client.post("/api/questions", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def _subject_by_code(client, code: str) -> dict:
    subs = client.get("/api/subjects").json()
    return next(s for s in subs if s["code"] == code)


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 80), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


# --------------------------------------------------------------------------- 模型与设置


def test_models_public_view_hides_secrets(client, monkeypatch):
    specs = [make_spec("m1", price_in=1.0, price_out=2.0), make_spec("m2", vision=True)]
    patch_models(monkeypatch, specs, default="m1")
    r = client.get("/api/ai/models")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["configured"] is True
    assert body["vision_available"] is True
    assert body["vision_model"] == "m2"
    assert body["default_model"] == "m1"
    ids = [m["id"] for m in body["models"]]
    assert ids == ["m1", "m2"]
    raw = r.text
    assert "sk-unit-secret" not in raw


def test_ai_not_configured_returns_503(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_models", "")
    monkeypatch.setattr(settings, "ai_api_key", "")
    monkeypatch.setattr(ai_service, "resolve_secret", lambda name: "")
    r = client.get("/api/ai/models")
    assert r.status_code == 200
    assert r.json()["configured"] is False
    r = client.post("/api/ai/solve", json={"question": {"stem": "1+1=?", "type": "single"}})
    assert r.status_code == 503
    assert "配置" in r.json()["detail"]


def test_settings_validation_and_overrides(client):
    models = client.get("/api/ai/models").json()["models"]
    first_id = models[0]["id"]
    r = client.put("/api/ai/settings", json={"default_model": "not-exist-model"})
    assert r.status_code == 400
    r = client.put("/api/ai/settings", json={"fallback_models": ["nope"]})
    assert r.status_code == 400
    r = client.put("/api/ai/settings", json={"vision_model": first_id})  # 默认模型不是视觉模型
    assert r.status_code in (200, 400)
    r = client.put("/api/ai/settings", json={"default_model": first_id, "daily_token_limit": 5000})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["default_model"] == first_id
    assert body["limits"]["daily_token_limit"] == 5000
    # 恢复跟随环境变量
    r = client.put("/api/ai/settings", json={"default_model": None, "daily_token_limit": None})
    assert r.status_code == 200
    assert r.json()["runtime_overrides"]["daily_token_limit"] is None


# --------------------------------------------------------------------------- 智能解题


def test_solve_with_question_id_persists_thread_and_usage(client, monkeypatch):
    math = _subject_by_code(client, "math")
    node_id = _new_leaf(client, math["id"], f"极限-{uuid.uuid4().hex[:5]}")
    q = _new_question(client, math["id"], node_id)
    specs = [make_spec("m1", price_in=1.0, price_out=2.0)]
    patch_models(monkeypatch, specs, default="m1")
    captured = {}
    usage_before = client.get("/api/ai/usage").json()["today"]

    def handler(spec, messages):
        captured["messages"] = messages
        return SOLUTION_MD.replace("__NODE__", str(node_id))

    patch_provider(monkeypatch, handler)
    r = client.post("/api/ai/solve", json={"question_id": q["id"], "user_answer": "B"})
    assert r.status_code == 200, r.text
    body = r.json()
    st = body["structured"]
    assert st is not None
    assert "等价无穷小" in st["knowledge_points"]
    assert st["difficulty"] == 3
    assert st["answer"] == "A"
    # 不存在的节点 id 被过滤，只保留题目所属科目的有效节点
    assert st["weak_node_ids"] == [node_id]
    assert [n["id"] for n in body["linked_nodes"]] == [node_id]
    thread = body["thread"]
    assert thread["kind"] == "solve" and thread["question_id"] == q["id"]
    assert len(thread["messages"]) == 2
    hidden = [m for m in thread["messages"] if m["hidden"]]
    assert len(hidden) == 1 and hidden[0]["role"] == "user"
    assistant = [m for m in thread["messages"] if m["role"] == "assistant"][0]
    assert "考查知识点" in assistant["content_md"]
    assert "```json" not in assistant["content_md"], "展示正文里不应带 JSON 摘要块"
    assert assistant["structured"]["answer"] == "A"
    # 费用：120/1000*1 + 80/1000*2 = 0.28
    assert abs(body["usage"]["cost"] - 0.28) < 1e-6
    assert body["usage"]["fallback_used"] is False

    # 发送给模型的提示词包含完整题目信息、科目与防编造规则
    sys_prompt = captured["messages"][0]["content"]
    user_prompt = captured["messages"][1]["content"]
    assert "硬性规则" in sys_prompt and "2027" in sys_prompt
    assert "公式讲解" in sys_prompt and "推导过程" in sys_prompt  # 数学分科目解析
    assert q["stem"] in user_prompt and "B. 0" in user_prompt and "【用户作答】B" in user_prompt
    assert "【题库参考答案】A" in user_prompt and f"id={node_id}" in user_prompt

    # 用量流水已记录
    usage_after = client.get("/api/ai/usage").json()["today"]
    assert usage_after["calls"] == usage_before["calls"] + 1
    assert usage_after["tokens"] == usage_before["tokens"] + 200

    # 题目被删除后，历史对话仍可查看（题目快照随会话保存）
    r = client.delete(f"/api/questions/{q['id']}")
    assert r.status_code == 200
    r = client.get(f"/api/ai/threads/{thread['id']}")
    assert r.status_code == 200
    assert r.json()["context_summary"]["stem"]


def test_solve_ad_hoc_question_works_without_question_id(client, monkeypatch):
    specs = [make_spec("m1")]
    patch_models(monkeypatch, specs)
    patch_provider(monkeypatch, lambda spec, messages: "## 考查知识点\n等价无穷小。\n\n## 正确答案\n1")
    r = client.post(
        "/api/ai/solve",
        json={
            "question": {
                "type": "single",
                "stem": "1+1 等于多少？",
                "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
            },
            "subject_id": _subject_by_code(client, "math")["id"],
            "user_answer": "A",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["structured"] is None  # 没有 JSON 摘要也不影响展示
    assert body["thread"]["question_id"] is None
    assert "正确答案" in body["reply"]["content_md"]

    # 既没有 question_id 也没有 question
    assert client.post("/api/ai/solve", json={"user_answer": "A"}).status_code == 400
    # 题干为空
    assert client.post("/api/ai/solve", json={"question": {"stem": "", "type": "single"}}).status_code == 422
    # 题型非法
    assert (
        client.post("/api/ai/solve", json={"question": {"stem": "abc", "type": "weird"}}).status_code == 400
    )


def test_subject_specific_prompts(client, monkeypatch):
    """四个科目的解析要求必须各带自己的专属小节。"""
    from app.services import ai_prompts

    cases = {
        "math": ["公式讲解", "推导过程", "解题方法比较", "计算步骤"],
        "english": ["单词解释", "语法分析", "长难句拆解", "阅读理解分析", "选项辨析"],
        "politics": ["概念解释", "易混淆概念对比", "材料分析思路", "知识点归纳"],
        "cs": ["逐行代码分析", "变量变化追踪", "循环执行过程", "输出结果", "示例代码", "常见语法错误"],
    }
    for code, needles in cases.items():
        prompt = ai_prompts.solve_system_prompt(code)
        for n in needles:
            assert n in prompt, (code, n)
        assert "严禁声称" in prompt and "caveats" in prompt


def test_fallback_to_backup_model_and_error_scrub(client, monkeypatch):
    math = _subject_by_code(client, "math")
    bad, good = make_spec("bad"), make_spec("good", price_in=0.5, price_out=0.5)
    patch_models(monkeypatch, [bad, good], default="bad", fallbacks=["good"])

    def handler(spec, messages):
        if spec.id == "bad":
            return ai_service._ProviderError("HTTP 401: invalid api key sk-unit-secret-bad")
        return "## 正确答案\nA"

    calls = patch_provider(monkeypatch, handler)
    r = client.post("/api/ai/solve", json={"question": {"stem": "备用模型测试题", "type": "single"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["usage"]["fallback_used"] is True
    assert body["usage"]["model_id"] == "good"
    assert body["usage"]["failed_attempts"][0]["model_id"] == "bad"
    assert "sk-unit-secret" not in json.dumps(body, ensure_ascii=False)
    assert len(calls) == 2

    # 全部失败 → 502，且错误信息里不泄露密钥
    def always_fail(spec, messages):
        return ai_service._ProviderError("HTTP 401: bad key sk-unit-secret-bad")

    patch_provider(monkeypatch, always_fail)
    r = client.post("/api/ai/solve", json={"question": {"stem": "全部失败测试题", "type": "single"}})
    assert r.status_code == 502
    assert "sk-unit-secret" not in r.text


def test_quota_limit_blocks_calls(client, monkeypatch):
    specs = [make_spec("m1")]
    patch_models(monkeypatch, specs, token_limit=1)

    def boom(spec, messages):
        raise AssertionError("额度用尽后不应再调用模型")

    patch_provider(monkeypatch, boom)
    r = client.post("/api/ai/solve", json={"question": {"stem": "额度测试题", "type": "single"}})
    assert r.status_code == 429
    assert "额度" in r.json()["detail"]

    # 费用额度：改用 cost_limit（当前今日已有费用）
    patch_models(monkeypatch, specs, cost_limit=0.0001)
    r = client.post("/api/ai/solve", json={"question": {"stem": "费用额度测试题", "type": "single"}})
    assert r.status_code == 429
    assert "费用" in r.json()["detail"]


# --------------------------------------------------------------------------- 连续追问


def test_followup_keeps_context_and_history(client, monkeypatch):
    specs = [make_spec("m1")]
    patch_models(monkeypatch, specs)
    captured: list[list[dict]] = []

    def handler(spec, messages):
        captured.append(messages)
        if "之前的问题" in messages[-1]["content"]:
            return "## 追问回答\n因为等价无穷小替换要求乘法因子。"
        return SOLUTION_MD.replace("__NODE__", "[]")

    patch_provider(monkeypatch, handler)
    r = client.post(
        "/api/ai/solve",
        json={"question": {"stem": "追问测试：求 lim x→0 sin x/x", "type": "single", "answer": "1"}},
    )
    assert r.status_code == 200, r.text
    tid = r.json()["thread"]["id"]
    first_analysis = r.json()["reply"]["content_md"]

    # 第一轮追问
    r1 = client.post(f"/api/ai/threads/{tid}/messages", json={"content": "为什么可以这样替换？"})
    assert r1.status_code == 200, r1.text
    assert "等价无穷小" in r1.json()["reply"]["content_md"]
    # 第二轮追问
    r2 = client.post(f"/api/ai/threads/{tid}/messages", json={"content": "这是之前的问题的延续吗？"})
    assert r2.status_code == 200, r2.text

    # 第二次追问发给模型的消息：system + 合成首问 + 首次分析 + 第一轮问答 + 当前问题
    msgs2 = captured[2]
    assert "当前题目信息" in msgs2[0]["content"] and "追问环节" in msgs2[0]["content"]
    roles = [m["role"] for m in msgs2]
    assert roles == ["system", "user", "assistant", "user", "assistant", "user"]
    assert msgs2[2]["content"] == first_analysis
    assert msgs2[3]["content"] == "为什么可以这样替换？"
    assert msgs2[-1]["content"] == "这是之前的问题的延续吗？"

    # 会话消息落库：隐藏的首次提问 + 首次分析 + 2 轮追问
    t = client.get(f"/api/ai/threads/{tid}").json()
    visible_roles = [m["role"] for m in t["messages"] if not m["hidden"]]
    assert visible_roles == ["assistant", "user", "assistant", "user", "assistant"]

    assert client.post("/api/ai/threads/999999/messages", json={"content": "hi"}).status_code == 404
    assert client.post(f"/api/ai/threads/{tid}/messages", json={"content": ""}).status_code == 422


def test_threads_list_and_delete(client, monkeypatch):
    specs = [make_spec("m1")]
    patch_models(monkeypatch, specs)
    patch_provider(monkeypatch, lambda spec, messages: "## 正确答案\nA")
    r = client.post("/api/ai/solve", json={"question": {"stem": "列表测试题", "type": "single"}})
    tid = r.json()["thread"]["id"]
    listing = client.get("/api/ai/threads", params={"kind": "solve", "limit": 5}).json()
    assert listing["total"] >= 1
    assert any(it["id"] == tid for it in listing["items"])
    assert all("messages" in it and it["messages"] == [] for it in listing["items"])
    r = client.delete(f"/api/ai/threads/{tid}")
    assert r.status_code == 200
    assert client.get(f"/api/ai/threads/{tid}").status_code == 404
    assert client.delete(f"/api/ai/threads/{tid}").status_code == 404


# --------------------------------------------------------------------------- 错题智能分析


MISTAKE_MD = """## 一、错因分析
把加减法中的等价无穷小替换误用到加减项上。

## 二、正确思路纠正
先通分再替换。

## 三、薄弱知识点
等价无穷小替换条件。

## 四、针对性复习建议
复习替换的乘除条件。

## 五、举一反三
1. 求 lim x→0 (sin x - x)/x^3

```json
{"error_categories": ["概念不清"], "error_summary": "滥用了等价无穷小替换",
 "weak_points": ["等价无穷小替换条件"], "weak_node_ids": [__NODE__],
 "review_advice": ["重看替换条件", "做 5 道同类题"], "confidence": "high", "caveats": []}
```
"""


def test_mistake_analysis_links_knowledge_node(client, monkeypatch):
    cs = _subject_by_code(client, "cs")
    leaf = _new_leaf(client, cs["id"], f"运算符-{uuid.uuid4().hex[:5]}")
    q = _new_question(client, cs["id"], None, stem="int a=1; a+=a-=a*a; 执行后 a 的值是？")
    # 手工建一条错题（node_id 为空）
    r = client.post("/api/mistakes", json={"question_id": q["id"], "error_reason": "计算失误"})
    assert r.status_code == 201, r.text
    mistake = r.json()
    assert mistake["node_id"] is None

    specs = [make_spec("m1")]
    patch_models(monkeypatch, specs)
    captured = {}

    def handler(spec, messages):
        captured["messages"] = messages
        return MISTAKE_MD.replace("__NODE__", str(leaf))

    patch_provider(monkeypatch, handler)
    r = client.post(
        "/api/ai/mistake-analysis",
        json={"mistake_id": mistake["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["structured"]["error_categories"] == ["概念不清"]
    assert [n["id"] for n in body["linked_nodes"]] == [leaf]
    assert body["mistake"]["node_id"] == leaf
    assert body["mistake"]["node_linked_now"]["id"] == leaf
    sys_prompt = captured["messages"][0]["content"]
    user_prompt = captured["messages"][1]["content"]
    assert "错因分析" in sys_prompt and "薄弱知识点" in sys_prompt
    assert "错题记录" in user_prompt and "计算失误" in user_prompt
    assert "逐行代码分析" in sys_prompt  # cs 科目提示也带上

    # 错题本里已经关联上知识点
    listed = client.get("/api/mistakes", params={"status": "all", "size": 100}).json()["items"]
    got = next(x for x in listed if x["id"] == mistake["id"])
    assert got["node_id"] == leaf

    # 错题线程的追问系统提示里带错题记录
    tid = body["thread"]["id"]
    patch_provider(monkeypatch, lambda spec, messages: "继续解释。")
    r = client.post(f"/api/ai/threads/{tid}/messages", json={"content": "再讲讲"})
    assert r.status_code == 200
    t = client.get(f"/api/ai/threads/{tid}").json()
    assert t["kind"] == "mistake" and t["mistake_id"] == mistake["id"]

    assert client.post("/api/ai/mistake-analysis", json={"mistake_id": 999999}).status_code == 404


# --------------------------------------------------------------------------- 图片识题


def test_ocr_vision_path(client, monkeypatch):
    specs = [make_spec("vl", vision=True)]
    patch_models(monkeypatch, specs, vision="vl")

    def handler(spec, messages):
        return json.dumps(
            {
                "stem": "当 x→0 时，sin x / x 的极限是（  ）",
                "type": "single",
                "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "0"}],
                "answer": None,
                "analysis": None,
                "subject_guess": "math",
                "raw_text": "当 x→0 时，sin x / x 的极限是（  ） A. 1 B. 0",
                "confidence": "high",
                "caveats": [],
            },
            ensure_ascii=False,
        )

    calls = patch_provider(monkeypatch, handler)
    r = client.post("/api/ai/ocr", files={"file": ("q.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["engine"] == "vision"
    assert body["draft"]["stem"].startswith("当 x→0")
    assert body["draft"]["options"][0]["key"] == "A"
    assert body["draft"]["type"] == "single"
    # 图片以 base64 data 形式传给视觉模型
    content = calls[0]["messages"][1]["content"]
    img_part = next(p for p in content if p["type"] == "image")
    assert img_part["mime"] == "image/png" and len(img_part["b64"]) > 50


def test_ocr_local_fallback_and_structuring(client, monkeypatch):
    specs = [make_spec("text-only")]  # 没有视觉模型
    patch_models(monkeypatch, specs)
    monkeypatch.setattr(ocr_local, "ocr_available", lambda: True)
    monkeypatch.setattr(ocr_local, "ocr_image", lambda data: "1+1=?\nA. 1\nB. 2\nC. 3")
    raw = "1+1=?\nA. 1\nB. 2\nC. 3"

    def handler(spec, messages):
        assert "原始 OCR 文本" in messages[1]["content"]
        return json.dumps(
            {
                "stem": "1+1=?",
                "type": "single",
                "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}, {"key": "C", "text": "3"}],
                "subject_guess": "math",
                "confidence": "medium",
                "caveats": ["选项 C 可能识别不完整"],
            },
            ensure_ascii=False,
        )

    patch_provider(monkeypatch, handler)
    r = client.post("/api/ai/ocr", files={"file": ("q.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["engine"] == "local_ocr+model"
    assert body["draft"]["stem"] == "1+1=?"
    assert body["draft"]["raw_text"] == raw
    assert any("本地 OCR" in c for c in body["draft"]["caveats"])

    # 连文本模型也未配置：只返回本地 OCR 原文
    monkeypatch.setattr(ai_service, "is_configured", lambda: False)
    r = client.post("/api/ai/ocr", files={"file": ("q.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["engine"] == "local_ocr"
    assert body["draft"]["stem"] == raw
    assert body["draft"]["confidence"] == "low"


def test_ocr_rejects_bad_upload(client, monkeypatch):
    patch_models(monkeypatch, [make_spec("vl", vision=True)], vision="vl")
    r = client.post("/api/ai/ocr", files={"file": ("q.png", b"this is not an image", "image/png")})
    assert r.status_code == 400
    assert "图片" in r.json()["detail"]
    r = client.post("/api/ai/ocr", files={"file": ("q.png", b"", "image/png")})
    assert r.status_code == 400


# --------------------------------------------------------------------------- 适配器细节


def test_openai_adapter_parses_usage_and_sends_auth(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200
        text = ""

        def json(self):
            return {
                "model": "fake-model-001",
                "choices": [{"message": {"content": "你好"}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            }

    class FakeClient:
        def __init__(self, timeout=None):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return FakeResp()

    import types

    import httpx as real_httpx

    monkeypatch.setattr(
        ai_service,
        "httpx",
        types.SimpleNamespace(AsyncClient=FakeClient, HTTPError=real_httpx.HTTPError),
    )
    spec = make_spec("m1")
    out = asyncio.run(
        ai_service._call_openai_compatible(
            spec,
            [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
            temperature=0.2,
            timeout=30,
            max_tokens=512,
        )
    )
    assert out == {"content": "你好", "tokens_in": 11, "tokens_out": 7, "model": "fake-model-001"}
    assert captured["url"] == "https://fake.example/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer sk-unit-secret-m1"
    assert captured["json"]["max_tokens"] == 512 and captured["json"]["model"] == "m1"


def test_anthropic_message_translation():
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": [{"type": "text", "text": "看图"}, {"type": "image", "mime": "image/png", "b64": "AAA"}]},
        {"role": "user", "content": "补充"},
        {"role": "assistant", "content": "好的"},
    ]
    system, conv = ai_service._to_anthropic_messages(msgs)
    assert system == "sys"
    assert [m["role"] for m in conv] == ["user", "assistant"]
    assert conv[0]["content"][0]["type"] == "text"
    assert conv[0]["content"][1] == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAA"}}
    assert conv[0]["content"][2]["text"] == "补充"


def test_openai_message_translation_for_vision():
    msgs = [{"role": "user", "content": [{"type": "text", "text": "识别"}, {"type": "image", "mime": "image/jpeg", "b64": "XYZ"}]}]
    out = ai_service._to_openai_messages(msgs)
    assert out[0]["content"][0] == {"type": "text", "text": "识别"}
    assert out[0]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,XYZ"


def test_estimate_tokens_basic():
    assert ai_service.estimate_tokens("") == 0
    assert ai_service.estimate_tokens("abcd") >= 1
    assert ai_service.estimate_tokens("这是一段中文") >= 5


# --------------------------------------------------------------------------- 思考快慢 / reasoning_content


def test_thinking_payload_mapping():
    def payload(model: str, base_url: str, level: str) -> dict:
        p: dict = {}
        spec = make_spec("m", model=model, base_url=base_url, thinking_level=level)
        ai_service._apply_thinking_payload(p, spec)
        return p

    zp = "https://open.bigmodel.cn/api/paas/v4"
    # GLM-5.3/5.4 强制思考：只能调 reasoning_effort（low/high/max）
    assert payload("glm-5.3-flashx", zp, "off") == {"reasoning_effort": "low"}
    assert payload("glm-5.3-flashx", zp, "fast") == {"reasoning_effort": "low"}
    assert payload("glm-5.3-flashx", zp, "standard") == {"reasoning_effort": "high"}
    assert payload("glm-5.3-flashx", zp, "deep") == {"reasoning_effort": "max"}
    # 其他 GLM 可关闭/开启思考
    assert payload("glm-4.7-flash", zp, "off") == {"thinking": {"type": "disabled"}}
    assert payload("glm-4.7-flash", zp, "fast") == {"thinking": {"type": "disabled"}}
    assert payload("glm-4.7-flash", zp, "standard") == {}
    assert payload("glm-4.7-flash", zp, "deep") == {"thinking": {"type": "enabled"}}
    # DeepSeek
    ds = "https://api.deepseek.com/v1"
    assert payload("deepseek-flash", ds, "off") == {"thinking": {"type": "disabled"}}
    assert payload("deepseek-flash", ds, "fast") == {"thinking": {"type": "disabled"}}
    assert payload("deepseek-flash", ds, "standard") == {}
    assert payload("deepseek-flash", ds, "deep") == {"thinking": {"type": "enabled"}}
    # 未知服务商不发送思考参数
    assert payload("other-model", "https://other.example/v1", "deep") == {}


def test_openai_adapter_falls_back_to_reasoning_content(monkeypatch):
    class FakeResp:
        status_code = 200
        text = ""

        def json(self):
            return {
                "model": "glm-5.3-flashx",
                "choices": [{"message": {"content": "", "reasoning_content": "推理得到的结果"}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 5},
            }

    class FakeClient:
        def __init__(self, timeout=None):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            return FakeResp()

    import types

    import httpx as real_httpx

    monkeypatch.setattr(
        ai_service,
        "httpx",
        types.SimpleNamespace(AsyncClient=FakeClient, HTTPError=real_httpx.HTTPError),
    )
    spec = make_spec(
        "glm", model="glm-5.3-flashx", base_url="https://open.bigmodel.cn/api/paas/v4", thinking_level="fast"
    )
    out = asyncio.run(
        ai_service._call_openai_compatible(
            spec, [{"role": "user", "content": "hi"}], temperature=0.2, timeout=30, max_tokens=512
        )
    )
    assert out["content"] == "推理得到的结果"
    assert out["tokens_in"] == 9 and out["tokens_out"] == 5


def test_openai_adapter_empty_content_still_errors(monkeypatch):
    class FakeResp:
        status_code = 200
        text = ""

        def json(self):
            return {"choices": [{"message": {"content": "  ", "reasoning_content": ""}}]}

    class FakeClient:
        def __init__(self, timeout=None):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            return FakeResp()

    import types

    import httpx as real_httpx

    monkeypatch.setattr(
        ai_service,
        "httpx",
        types.SimpleNamespace(AsyncClient=FakeClient, HTTPError=real_httpx.HTTPError),
    )
    spec = make_spec("m1")
    with pytest.raises(ai_service._ProviderError, match="AI 返回内容为空"):
        asyncio.run(
            ai_service._call_openai_compatible(
                spec, [{"role": "user", "content": "hi"}], temperature=0.2, timeout=30, max_tokens=512
            )
        )


def test_complete_applies_model_thinking_level(client, monkeypatch):
    m1, m2 = make_spec("m1"), make_spec("m2")
    patch_models(monkeypatch, [m1, m2], default="m1")
    base_cfg = ai_service.effective_config

    def cfg(db=None):
        c = dict(base_cfg(db))
        c.update({"thinking_level": "fast", "model_thinking_levels": {"m1": "deep"}})
        return c

    monkeypatch.setattr(ai_service, "effective_config", cfg)
    calls = patch_provider(monkeypatch, lambda spec, messages: "ok")
    res = asyncio.run(ai_service.complete([{"role": "user", "content": "hi"}], purpose="chat"))
    assert res.content == "ok"
    # 模型级覆盖优先于全局
    assert calls[0]["spec"].id == "m1" and calls[0]["spec"].thinking_level == "deep"
    calls.clear()
    res2 = asyncio.run(ai_service.complete([{"role": "user", "content": "hi"}], model_id="m2", purpose="chat"))
    assert res2.content == "ok"
    assert calls[0]["spec"].id == "m2" and calls[0]["spec"].thinking_level == "fast"


def test_settings_thinking_levels(client):
    models = client.get("/api/ai/models").json()["models"]
    mid = models[0]["id"]
    r = client.put("/api/ai/settings", json={"thinking_level": "fast"})
    assert r.status_code == 200, r.text
    assert r.json()["thinking_level"] == "fast"
    r = client.put("/api/ai/settings", json={"model_thinking_levels": {mid: "deep"}})
    assert r.status_code == 200, r.text
    assert r.json()["model_thinking_levels"] == {mid: "deep"}
    # 非法档位 / 不在清单里的模型
    assert client.put("/api/ai/settings", json={"thinking_level": "turbo"}).status_code == 400
    assert client.put("/api/ai/settings", json={"model_thinking_levels": {"nope": "fast"}}).status_code == 400
    assert client.put("/api/ai/settings", json={"model_thinking_levels": {mid: "turbo"}}).status_code == 400
    # 恢复默认
    r = client.put("/api/ai/settings", json={"thinking_level": None, "model_thinking_levels": None})
    assert r.status_code == 200
    assert r.json()["runtime_overrides"]["thinking_level"] is None
    assert r.json()["runtime_overrides"]["model_thinking_levels"] is None
    assert r.json()["thinking_level"] == "standard"
    assert r.json()["model_thinking_levels"] == {}
