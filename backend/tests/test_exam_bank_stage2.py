"""历年真题资料库（阶段二）端到端测试。

覆盖：解析触发（initial/retry/reparse 规则与权限）、AI 拆题严格校验、
答案出处校验（未找到→inferred、答案不在选项内、缺失）、独立答案卷匹配与冲突、
重解析新批次与旧候选 superseded、候选编辑（diff/flag 重算/密封字段）与忽略、
解析运行期间冻结、扫描页/图片视觉转写与无视觉模型失败、AI 格式异常整批失败。
"""

from __future__ import annotations

import io
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.services import ai as ai_service

PAGE_1 = (
    "1. Compute lim x->0 sin(3x)/x.\n"
    "A. 3\n"
    "B. 1\n"
    "C. -1\n"
    "D. -3\n"
    "Answer: A\n"
    "2. If f(x)=x^2-cos x, find f'(pi/2).\n"
    "A. pi-1\n"
    "B. pi\n"
    "C. pi+1\n"
    "D. 2pi\n"
)
ANSWER_PAGE = "1. Compute 1+1.\nA. 1\nB. 2\nC. 3\nD. 4\n"
NODE_TITLE = "真题测试知识点"


def _make_pdf(pages: list[str]) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        y = 72
        for line in text.splitlines():
            page.insert_text((72, y), line, fontsize=10)
            y += 14
    return doc.tobytes()


def _make_png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (240, 120), "white").save(buf, format="PNG")
    return buf.getvalue()


class FakeAI:
    """可编程的 AI mock：按系统提示词分流，记录调用。"""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict] = []

    async def __call__(self, messages, **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        content = self.handler(messages, kwargs)
        if isinstance(content, Exception):
            raise content
        return SimpleNamespace(
            content=content,
            model_id=kwargs.get("model_id") or "fake-model",
            model=kwargs.get("model_id") or "fake-model",
            tokens_in=10,
            tokens_out=10,
        )


def _is_question_call(messages) -> bool:
    return "结构化抽取器" in (messages[0].get("content") or "")


def _is_answer_call(messages) -> bool:
    return "参考答案抽取器" in (messages[0].get("content") or "")


def _handler(questions, answers=None, vision_text="", vision_exc=None):
    def handle(messages, kwargs):
        if kwargs.get("require_vision"):
            if vision_exc is not None:
                raise vision_exc
            return vision_text
        if _is_question_call(messages):
            if isinstance(questions, Exception):
                raise questions
            return questions if isinstance(questions, str) else json.dumps(
                {"questions": questions}, ensure_ascii=False
            )
        if _is_answer_call(messages):
            if isinstance(answers, Exception):
                raise answers
            return json.dumps({"answers": answers or []}, ensure_ascii=False)
        raise AssertionError("unexpected AI call")

    return handle


def _purge():
    from app.db.session import SessionLocal
    from app.models import KnowledgeNode, User, UserConfig
    from app.models.exam_bank import (
        CandidateRevision,
        ExamPaper,
        ExamPaperFile,
        ExamPaperPage,
        ParseBatch,
        ParseQualityReview,
        QuestionCandidate,
        SyllabusDocument,
    )

    with SessionLocal() as db:
        for model in (
            CandidateRevision,
            ParseQualityReview,
            QuestionCandidate,
            ParseBatch,
            ExamPaperPage,
            ExamPaperFile,
            ExamPaper,
            SyllabusDocument,
        ):
            db.query(model).delete()
        db.query(KnowledgeNode).filter(KnowledgeNode.title == NODE_TITLE).delete()
        for model in (UserConfig, User):
            db.query(model).delete()
        db.commit()


@pytest.fixture(autouse=True)
def _isolated(client, tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_disabled", False)
    monkeypatch.setattr(settings, "upload_root", tmp_path / "uploads")
    monkeypatch.setattr(settings, "exam_audit_log", tmp_path / "logs" / "exam_bank_audit.jsonl")
    monkeypatch.setattr(settings, "exam_upload_max_mb", 50)
    monkeypatch.setattr(settings, "exam_paper_max_mb", 200)
    monkeypatch.setattr(settings, "exam_paper_max_files", 30)
    monkeypatch.setattr(settings, "exam_storage_quota_mb", 5120)
    monkeypatch.setattr(settings, "storage_backend", "local")
    monkeypatch.setattr(settings, "exam_parse_model", "")
    monkeypatch.setattr(settings, "exam_parse_chunk_chars", 6000)
    _purge()
    yield
    _purge()


def _clients():
    from app.main import app

    return TestClient(app), TestClient(app), TestClient(app)


def _register(client: TestClient, username: str) -> None:
    r = client.post("/api/auth/register", json={"username": username, "password": "Passw0rd!"})
    assert r.status_code == 201, r.text


def _setup(monkeypatch, handler) -> tuple[TestClient, int, int]:
    """注册管理员、取科目、建一个测试知识点并挂载 FakeAI；返回 (admin, subject_id, node_id)。"""
    admin, _, _ = _clients()
    admin.__enter__()
    _register(admin, "admin")
    sid = admin.get("/api/subjects").json()[0]["id"]
    from app.db.session import SessionLocal
    from app.models import KnowledgeNode

    with SessionLocal() as db:
        node = KnowledgeNode(subject_id=sid, level=3, title=NODE_TITLE, sort_order=999)
        db.add(node)
        db.commit()
        nid = node.id
    fake = FakeAI(handler)
    monkeypatch.setattr(ai_service, "complete", fake)
    return admin, sid, nid


def _upload(client: TestClient, sid: int, paper_pdf: bytes, answer_pdf: bytes | None = None,
            paper_name="paper.pdf", answer_name="answer.pdf") -> int:
    data = {
        "subject_id": str(sid),
        "title": "真题测试卷",
        "paper_kind": "official",
        "year": "2024",
        "source_note": "内部学习使用测试资料",
        "copyright_status": "internal_use",
    }
    files = [("files", (paper_name, paper_pdf, "application/pdf"))]
    if answer_pdf is not None:
        files.append(("answer_files", (answer_name, answer_pdf, "application/pdf")))
    r = client.post("/api/exam-bank/papers", data=data, files=files)
    assert r.status_code == 201, r.text
    return r.json()["paper"]["id"]


def _parse(client: TestClient, paper_id: int, body: dict | None = None):
    return client.post(f"/api/exam-bank/papers/{paper_id}/parse", json=body or {"mode": "initial"})


def _cands(client: TestClient, paper_id: int, **params):
    r = client.get("/api/exam-bank/candidates", params={"paper_id": paper_id, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _question(seq: str, stem: str, raw_text: str, *, nid: int, answer: str | None = None,
              answer_raw: str | None = None, answer_page: int | None = None,
              score: float | None = 3, difficulty: int | None = 2,
              qtype: str = "single", confidence: str = "high", options: list | None = None) -> dict:
    return {
        "seq": seq,
        "section": "一、单项选择题",
        "type": qtype,
        "stem": stem,
        "options": options
        if options is not None
        else [
            {"key": "A", "text": "3"},
            {"key": "B", "text": "1"},
            {"key": "C", "text": "-1"},
            {"key": "D", "text": "-3"},
        ],
        "answer": answer,
        "answer_page_no": answer_page,
        "answer_raw_text": answer_raw,
        "analysis": None,
        "score": score,
        "difficulty": difficulty,
        "node_ids": [nid],
        "confidence": confidence,
        "stem_page_no": 1,
        "raw_text": raw_text,
    }


# ---------------------------------------------------------------------------


def test_stage2_permissions(monkeypatch):
    admin, _, _ = _clients()
    user, anon, _ = _clients()
    with admin, user, anon:
        _register(admin, "admin")
        _register(user, "alice")
        sid = admin.get("/api/subjects").json()[0]["id"]
        pid = _upload(admin, sid, _make_pdf([PAGE_1]))
        assert anon.post(f"/api/exam-bank/papers/{pid}/parse", json={"mode": "initial"}).status_code == 401
        assert user.post(f"/api/exam-bank/papers/{pid}/parse", json={"mode": "initial"}).status_code == 403
        assert anon.get(f"/api/exam-bank/papers/{pid}/parse-status").status_code == 401
        assert user.get(f"/api/exam-bank/papers/{pid}/parse-status").status_code == 403
        assert user.get("/api/exam-bank/candidates").status_code == 403
        assert anon.get("/api/exam-bank/candidates").status_code == 401
        assert user.get(f"/api/exam-bank/papers/{pid}/batches").status_code == 403
        assert admin.get("/api/exam-bank/candidates").status_code == 200
        admin.__exit__(None, None, None)
        user.__exit__(None, None, None)
        anon.__exit__(None, None, None)


def test_initial_parse_questions_flags_and_candidate_review(monkeypatch):
    from app.db.session import SessionLocal
    from app.models import ExamPaperFile, Question

    admin, sid, nid = _setup(monkeypatch, lambda m, k: "")
    fake = FakeAI(lambda m, k: None)
    try:
        def handle(messages, kwargs):
            if kwargs.get("require_vision"):
                return ""
            if _is_question_call(messages):
                return json.dumps(
                    {
                        "questions": [
                            _question(
                                "1",
                                "Compute lim x->0 sin(3x)/x.",
                                "1. Compute lim x->0 sin(3x)/x.",
                                nid=nid,
                                answer="A",
                                answer_raw="Answer: A",
                                answer_page=1,
                            ),
                            _question(
                                "2",
                                "If f(x)=x^2-cos x, find f'(pi/2).",
                                "2. If f(x)=x^2-cos x, find f'(pi/2).",
                                nid=nid,
                                answer="B",
                                answer_raw="Answer: B",
                                answer_page=1,
                                score=None,
                                confidence="medium",
                                options=[
                                    {"key": "A", "text": "pi-1"},
                                    {"key": "B", "text": "pi"},
                                    {"key": "C", "text": "pi+1"},
                                    {"key": "D", "text": "2pi"},
                                ],
                            ),
                        ]
                    },
                    ensure_ascii=False,
                )
            raise AssertionError("unexpected")

        monkeypatch.setattr(ai_service, "complete", FakeAI(handle))
        with SessionLocal() as db:
            before_questions = db.scalar(select(func.count()).select_from(Question)) or 0

        pid = _upload(admin, sid, _make_pdf([PAGE_1]))
        with SessionLocal() as db:
            paper_file_id = db.scalar(
                select(ExamPaperFile.id).where(
                    ExamPaperFile.paper_id == pid, ExamPaperFile.role == "paper"
                )
            )
        r = _parse(admin, pid)
        assert r.status_code == 202, r.text
        assert r.json()["batch"]["batch_no"] == 1
        assert r.json()["batch"]["purpose"] == "initial"

        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["running"] is False
        assert st["current_batch"]["status"] == "succeeded", st["current_batch"]["error"]
        assert st["latest_batch"]["batch_no"] == 1
        assert st["paper_status"] == "parsed"

        pages = admin.get(f"/api/exam-bank/papers/{pid}/pages").json()
        assert pages["total"] == 1
        assert pages["items"][0]["extract_method"] == "text"
        assert "Compute lim" in pages["items"][0]["text_content"]

        data = _cands(admin, pid)
        assert data["total"] == 2
        by_seq = {c["seq"]: c for c in data["items"]}

        c1 = by_seq["1"]
        assert c1["answer_origin"] == "official"
        assert c1["answer"] == "A"
        assert c1["answer_file_id"] == paper_file_id
        assert c1["answer_page_no"] == 1
        assert c1["answer_raw_text"] == "Answer: A"
        assert c1["status"] == "pending"
        assert not (c1["review_flags"] or [])
        assert c1["node_ids"] == [nid]
        assert c1["score"] == 3

        c2 = by_seq["2"]
        assert c2["answer"] is None
        assert c2["answer_origin"] == "inferred"
        assert c2["ai_suggested_answer"] == "B"
        assert "答案未在原文找到" in c2["review_flags"]
        assert "分值缺失" in c2["review_flags"]
        assert c2["status"] == "needs_review"
        detail2 = admin.get(f"/api/exam-bank/candidates/{c2['id']}").json()
        assert detail2["parsed_snapshot"]["raw_question"]["answer"] == "B"
        assert detail2["parsed_snapshot"]["answer_evidence"] is None
        assert [rv["action"] for rv in detail2["revisions"]] == ["parse"]

        # 候选只进入待审池，绝不自动写入正式题库；试卷计数更新
        with SessionLocal() as db:
            after_questions = db.scalar(select(func.count()).select_from(Question)) or 0
        assert after_questions == before_questions
        paper = admin.get(f"/api/exam-bank/papers/{pid}").json()
        assert paper["question_count"] == 2
        assert paper["approved_count"] == 0

        # 列表筛选（中文 flag 过滤）
        assert _cands(admin, pid, status="needs_review")["total"] == 1
        assert _cands(admin, pid, flag="分值缺失")["total"] == 1

        # 编辑：题干/分值/选项 key 归一化；不改变快照；写 diff 审计；flag 重算
        r = admin.patch(
            f"/api/exam-bank/candidates/{c2['id']}",
            json={
                "stem": "If f(x)=x^2-cos x, find f'(pi/2) (edited).",
                "score": 5,
                "difficulty": 3,
                "options": [
                    {"key": "a", "text": "pi-1"},
                    {"key": "B", "text": "pi"},
                    {"key": "C", "text": "pi+1"},
                    {"key": "D", "text": "2pi"},
                ],
                "node_ids": [nid],
            },
        )
        assert r.status_code == 200, r.text
        edited = r.json()
        assert edited["score"] == 5
        assert edited["difficulty"] == 3
        assert edited["options"][0]["key"] == "A"
        assert edited["parsed_snapshot"]["raw_question"]["answer"] == "B"
        assert edited["parsed_snapshot"]["raw_question"]["stem"] == "If f(x)=x^2-cos x, find f'(pi/2)."
        assert edited["norm_hash"] != c2["norm_hash"]
        assert "分值缺失" not in edited["review_flags"]
        assert "答案未在原文找到" in edited["review_flags"]
        assert edited["status"] == "needs_review"
        edit_revs = [rv for rv in edited["revisions"] if rv["action"] == "edit"]
        assert len(edit_revs) == 1
        assert "score" in edit_revs[0]["diff"]
        assert edit_revs[0]["diff"]["score"] == {"before": None, "after": 5}
        assert edit_revs[0]["actor_name"] == "admin"

        # 无变化不产生新审计
        r = admin.patch(f"/api/exam-bank/candidates/{c2['id']}", json={"score": 5})
        assert r.status_code == 200
        assert len([rv for rv in r.json()["revisions"] if rv["action"] == "edit"]) == 1

        # 禁止通过本接口改答案/答案来源/快照
        r = admin.patch(f"/api/exam-bank/candidates/{c2['id']}", json={"answer": "A"})
        assert r.status_code == 422
        r = admin.patch(f"/api/exam-bank/candidates/{c2['id']}", json={"answer_origin": "manual"})
        assert r.status_code == 422
        # 无效知识点 id 被拒
        r = admin.patch(f"/api/exam-bank/candidates/{c2['id']}", json={"node_ids": [999999]})
        assert r.status_code == 400

        # 忽略（幂等），之后不可再编辑
        r = admin.post(f"/api/exam-bank/candidates/{c2['id']}/reject", json={"reason": "题干错误，忽略"})
        assert r.status_code == 200, r.text
        rej = r.json()
        assert rej["status"] == "rejected"
        assert rej["review_note"] == "题干错误，忽略"
        assert rej["revisions"][-1]["action"] == "reject"
        r = admin.post(f"/api/exam-bank/candidates/{c2['id']}/reject", json={"reason": "again"})
        assert r.status_code == 200
        assert len(r.json()["revisions"]) == len(rej["revisions"])
        assert admin.patch(f"/api/exam-bank/candidates/{c2['id']}", json={"score": 4}).status_code == 409
    finally:
        admin.__exit__(None, None, None)


def test_parse_failure_no_partial_candidates_and_retry(monkeypatch):
    from app.db.session import SessionLocal
    from app.models import ParseBatch, QuestionCandidate

    state = {"answer": "not a json"}

    def handle(messages, kwargs):
        if _is_question_call(messages):
            if state["answer"] == "not a json":
                return "not a json"
            return json.dumps(
                {
                    "questions": [
                        _question(
                            "1",
                            "Compute lim x->0 sin(3x)/x.",
                            "1. Compute lim x->0 sin(3x)/x.",
                            nid=state["nid"],
                            answer="A",
                            answer_raw="Answer: A",
                            answer_page=1,
                        )
                    ]
                },
                ensure_ascii=False,
            )
        raise AssertionError("unexpected")

    admin, sid, nid = _setup(monkeypatch, handle)
    state["nid"] = nid
    try:
        pid = _upload(admin, sid, _make_pdf([PAGE_1]))
        r = _parse(admin, pid, {"mode": "initial"})
        assert r.status_code == 202
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["running"] is False
        assert st["current_batch"] is None
        assert st["latest_batch"]["status"] == "failed"
        assert "JSON" in (st["latest_batch"]["error"] or "")
        assert st["paper_status"] == "failed"
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(QuestionCandidate)) == 0
            assert db.scalar(select(func.count()).select_from(ParseBatch)) == 1

        # 失败后默认 retry：新建 batch_no=2，parent 指向失败批次
        state["answer"] = "json"
        r = _parse(admin, pid, {})
        assert r.status_code == 202, r.text
        assert r.json()["batch"]["batch_no"] == 2
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded"
        assert st["latest_batch"]["parent_batch_id"] is not None
        assert st["paper_status"] == "parsed"
        assert _cands(admin, pid)["total"] == 1
        batches = admin.get(f"/api/exam-bank/papers/{pid}/batches").json()
        assert batches["total"] == 2

        # 已有成功批次后：不带 reparse 被拒、reparse 无原因 422
        assert _parse(admin, pid, {}).status_code == 400
        assert _parse(admin, pid, {"mode": "reparse"}).status_code == 422
        assert _parse(admin, pid, {"mode": "reparse", "reason": "x", "prompt_version": "v9"}).status_code == 422
        assert _parse(admin, pid, {"mode": "reparse", "reason": "x", "model_id": "nope"}).status_code == 422
        assert _parse(admin, pid, {"mode": "initial"}).status_code == 400
    finally:
        admin.__exit__(None, None, None)


def test_answer_volume_match_and_conflict(monkeypatch):
    nid_holder = {"nid": 0}

    def q_handler(messages, kwargs):
        if _is_question_call(messages):
            return json.dumps(
                {
                    "questions": [
                        {
                            "seq": "1",
                            "section": "一、单项选择题",
                            "type": "single",
                            "stem": "Compute 1+1.",
                            "options": [
                                {"key": "A", "text": "1"},
                                {"key": "B", "text": "2"},
                                {"key": "C", "text": "3"},
                                {"key": "D", "text": "4"},
                            ],
                            "answer": None,
                            "analysis": None,
                            "score": 3,
                            "difficulty": 2,
                            "node_ids": [nid_holder["nid"]],
                            "confidence": "high",
                            "stem_page_no": 1,
                            "raw_text": "1. Compute 1+1.",
                        }
                    ]
                },
                ensure_ascii=False,
            )
        if _is_answer_call(messages):
            return json.dumps(
                {
                    "answers": state["answers"],
                },
                ensure_ascii=False,
            )
        raise AssertionError("unexpected")

    state = {
        "answers": [{"seq": "1", "answer": "B", "page_no": 1, "raw_text": "1. Answer: B"}]
    }
    admin, sid, nid = _setup(monkeypatch, q_handler)
    nid_holder["nid"] = nid
    try:
        from app.db.session import SessionLocal
        from app.models import ExamPaperFile

        ans_page = "2024 Answers\n1. Answer: B\n2. Answer: C\n3. Answer: D\n"
        pid = _upload(admin, sid, _make_pdf([ANSWER_PAGE]), _make_pdf([ans_page]))
        with SessionLocal() as db:
            answer_file_id = db.scalar(
                select(ExamPaperFile.id).where(
                    ExamPaperFile.paper_id == pid, ExamPaperFile.role == "answer"
                )
            )
        r = _parse(admin, pid)
        assert r.status_code == 202, r.text
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded", st["latest_batch"]["error"]
        cand = _cands(admin, pid)["items"][0]
        assert cand["answer"] == "B"
        assert cand["answer_origin"] == "official"
        assert cand["answer_file_id"] == answer_file_id
        assert cand["answer_page_no"] == 1
        assert cand["answer_seq"] == "1"
        assert cand["answer_raw_text"] == "1. Answer: B"
        assert cand["status"] == "pending"

        # 冲突：同题号两个不同答案 → 不选用、flag 答案匹配不确定
        state["answers"] = [
            {"seq": "1", "answer": "B", "page_no": 1, "raw_text": "1. Answer: B"},
            {"seq": "1", "answer": "C", "page_no": 1, "raw_text": "1. Answer: C"},
        ]
        conflict_page = "2024 Answers\n1. Answer: B\n1. Answer: C\n3. Answer: D\n"
        pid2 = _upload(admin, sid, _make_pdf([ANSWER_PAGE]), _make_pdf([conflict_page]))
        r = _parse(admin, pid2)
        assert r.status_code == 202
        st = admin.get(f"/api/exam-bank/papers/{pid2}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded", st["latest_batch"]["error"]
        cand2 = _cands(admin, pid2)["items"][0]
        assert cand2["answer"] is None
        assert cand2["answer_origin"] == "missing"
        assert "答案匹配不确定" in cand2["review_flags"]
        # 阶段三起：与另一张卷当前批次候选精确重复 → 标记 duplicate（不可转正）
        assert cand2["status"] == "duplicate"
        assert "重复题" in cand2["review_flags"]
    finally:
        admin.__exit__(None, None, None)


def test_reparse_supersedes_old_batch_and_keeps_snapshot(monkeypatch):
    from app.db.session import SessionLocal
    from app.models import ParseBatch, QuestionCandidate

    state = {"stem": "Compute lim x->0 sin(3x)/x."}

    def handle(messages, kwargs):
        if not _is_question_call(messages):
            raise AssertionError("unexpected")
        return json.dumps(
            {
                "questions": [
                    _question(
                        "1",
                        state["stem"],
                        "1. Compute lim x->0 sin(3x)/x.",
                        nid=state["nid"],
                        answer="A",
                        answer_raw="Answer: A",
                        answer_page=1,
                    )
                ]
            },
            ensure_ascii=False,
        )

    admin, sid, nid = _setup(monkeypatch, handle)
    state["nid"] = nid
    try:
        pid = _upload(admin, sid, _make_pdf([PAGE_1]))
        assert _parse(admin, pid).status_code == 202
        old = _cands(admin, pid)["items"][0]
        old_id = old["id"]
        old_snapshot = admin.get(f"/api/exam-bank/candidates/{old_id}").json()["parsed_snapshot"]

        # 重解析（新批次 2）：旧候选（非 approved）→ superseded，只读保留；原文页复用不重复
        state["stem"] = "Compute lim x->0 sin(3x)/x. (v2)"
        r = _parse(admin, pid, {"mode": "reparse", "reason": "调整 prompt 后重跑"})
        assert r.status_code == 202, r.text
        assert r.json()["batch"]["batch_no"] == 2
        assert r.json()["batch"]["purpose"] == "reparse"
        assert r.json()["batch"]["parent_batch_id"] is not None
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded"
        assert st["current_batch"]["batch_no"] == 2
        assert admin.get(f"/api/exam-bank/papers/{pid}/pages").json()["total"] == 1

        cur = _cands(admin, pid)
        assert cur["total"] == 1
        assert cur["items"][0]["batch_no"] == 2
        assert cur["items"][0]["stem"] == "Compute lim x->0 sin(3x)/x. (v2)"
        assert cur["items"][0]["batch_is_current"] is True

        hist = _cands(admin, pid, include_history="true")
        assert hist["total"] == 2
        old_now = next(c for c in hist["items"] if c["id"] == old_id)
        assert old_now["status"] == "superseded"
        assert old_now["superseded_by_batch_id"] == st["current_batch"]["id"]
        assert old_now["stem"] == old["stem"]
        assert old_now["batch_is_current"] is False
        old_detail = admin.get(f"/api/exam-bank/candidates/{old_id}").json()
        assert old_detail["parsed_snapshot"] == old_snapshot
        assert old_detail["revisions"][-1]["action"] == "supersede"
        # 旧候选只读
        assert admin.patch(f"/api/exam-bank/candidates/{old_id}", json={"score": 4}).status_code == 409
        assert admin.post(f"/api/exam-bank/candidates/{old_id}/reject").status_code == 409

        # 指定批次查看历史
        old_batch_id = old["batch_id"]
        assert _cands(admin, pid, batch_id=old_batch_id)["total"] == 1
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(ParseBatch)) == 2
            assert db.scalar(select(func.count()).select_from(QuestionCandidate)) == 2

        # 换模型重解析 → purpose=model_change（需模型在 AI 配置中）
        from app.services.ai import ModelSpec

        spec = ModelSpec(
            id="m1",
            label="模型1",
            provider="openai_compatible",
            base_url="http://x/v1",
            model="m1",
            api_key="k",
            vision=False,
        )
        monkeypatch.setattr(ai_service, "get_models", lambda db=None: [spec])
        r = _parse(
            admin, pid, {"mode": "reparse", "reason": "换模型", "model_id": "m1"}
        )
        assert r.status_code == 202, r.text
        assert r.json()["batch"]["purpose"] == "model_change"
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded"
        assert st["latest_batch"]["model_id"] == "m1"
        assert _cands(admin, pid)["total"] == 1
    finally:
        admin.__exit__(None, None, None)


def test_candidate_freeze_and_paper_guards(monkeypatch):
    from app.db.session import SessionLocal
    from app.models import ExamPaper, ParseBatch

    admin, sid, nid = _setup(monkeypatch, lambda m, k: "")
    try:
        def handle(messages, kwargs):
            if kwargs.get("require_vision"):
                return ""
            if _is_question_call(messages):
                return json.dumps(
                    {
                        "questions": [
                            _question(
                                "1",
                                "Compute lim x->0 sin(3x)/x.",
                                "1. Compute lim x->0 sin(3x)/x.",
                                nid=nid,
                                answer="A",
                                answer_raw="Answer: A",
                                answer_page=1,
                            )
                        ]
                    },
                    ensure_ascii=False,
                )
            raise AssertionError("unexpected")

        monkeypatch.setattr(ai_service, "complete", FakeAI(handle))
        pid = _upload(admin, sid, _make_pdf([PAGE_1]))
        assert _parse(admin, pid).status_code == 202
        cand = _cands(admin, pid)["items"][0]

        # 人为造一个 queued 批次 → 该卷候选编辑/忽略冻结 409，重复触发解析 409
        with SessionLocal() as db:
            qb = ParseBatch(
                paper_id=pid,
                batch_no=2,
                purpose="reparse",
                status="queued",
                is_current=False,
                prompt_version="v1",
                schema_version="v1",
            )
            db.add(qb)
            db.commit()
            qb_id = qb.id
        try:
            assert admin.patch(f"/api/exam-bank/candidates/{cand['id']}", json={"score": 4}).status_code == 409
            assert admin.post(f"/api/exam-bank/candidates/{cand['id']}/reject").status_code == 409
            assert _parse(admin, pid, {"mode": "reparse", "reason": "x"}).status_code == 409
            st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
            assert st["running"] is True
        finally:
            with SessionLocal() as db:
                db.query(ParseBatch).filter(ParseBatch.id == qb_id).delete()
                db.commit()

        # 归档卷不能解析；restricted 版权不能解析
        assert admin.post(f"/api/exam-bank/papers/{pid}/archive").status_code == 200
        assert _parse(admin, pid, {"mode": "reparse", "reason": "x"}).status_code == 409
        with SessionLocal() as db:
            p = db.get(ExamPaper, pid)
            p.status = "parsed"
            p.copyright_status = "restricted"
            db.commit()
        assert _parse(admin, pid, {"mode": "reparse", "reason": "x"}).status_code == 409
        assert _parse(admin, pid, {"mode": "initial"}).status_code == 409
    finally:
        admin.__exit__(None, None, None)


def test_vision_image_extraction_and_no_vision_failure(monkeypatch):
    from app.db.session import SessionLocal
    from app.models import ExamPaperFile

    state = {"vision_exc": None}
    vision_text = "1. Compute 2+2.\nA. 4\nB. 5\n"

    def handle(messages, kwargs):
        if kwargs.get("require_vision"):
            if state["vision_exc"] is not None:
                raise state["vision_exc"]
            return vision_text
        if _is_question_call(messages):
            return json.dumps(
                {
                    "questions": [
                        {
                            "seq": "1",
                            "type": "single",
                            "stem": "Compute 2+2.",
                            "options": [{"key": "A", "text": "4"}, {"key": "B", "text": "5"}],
                            "score": 2,
                            "difficulty": 1,
                            "node_ids": [state["nid"]],
                            "confidence": "high",
                            "stem_page_no": 1,
                            "raw_text": "1. Compute 2+2.",
                        }
                    ]
                },
                ensure_ascii=False,
            )
        raise AssertionError("unexpected")

    admin, sid, nid = _setup(monkeypatch, handle)
    state["nid"] = nid
    try:
        # 图片文件：视觉模型转写 → 写入原文页（vision_ocr）→ 正常解析
        r = admin.post(
            "/api/exam-bank/papers",
            data={
                "subject_id": str(sid),
                "title": "扫描图片卷",
                "paper_kind": "official",
                "source_note": "扫描件测试",
                "copyright_status": "internal_use",
            },
            files=[("files", ("scan.png", _make_png(), "image/png"))],
        )
        assert r.status_code == 201, r.text
        pid = r.json()["paper"]["id"]
        assert _parse(admin, pid).status_code == 202
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded", st["latest_batch"]["error"]
        pages = admin.get(f"/api/exam-bank/papers/{pid}/pages").json()["items"]
        assert len(pages) == 1
        assert pages[0]["extract_method"] == "vision_ocr"
        assert "Compute 2+2" in pages[0]["text_content"]
        with SessionLocal() as db:
            file = db.scalar(select(ExamPaperFile).where(ExamPaperFile.paper_id == pid))
            assert file.page_count == 1
        cand = _cands(admin, pid)["items"][0]
        assert cand["answer_origin"] == "missing"
        assert "答案卷未上传" in cand["review_flags"]

        # 无视觉模型：图片页记为 none，批次失败且不产生候选
        state["vision_exc"] = ai_service.AINoVision("no vision configured")
        r = admin.post(
            "/api/exam-bank/papers",
            data={
                "subject_id": str(sid),
                "title": "无视觉模型图片卷",
                "paper_kind": "official",
                "source_note": "扫描件测试",
                "copyright_status": "internal_use",
            },
            files=[("files", ("scan2.png", _make_png(), "image/png"))],
        )
        pid2 = r.json()["paper"]["id"]
        assert _parse(admin, pid2).status_code == 202
        st2 = admin.get(f"/api/exam-bank/papers/{pid2}/parse-status").json()
        assert st2["latest_batch"]["status"] == "failed"
        assert "未提取到可用文字" in (st2["latest_batch"]["error"] or "")
        assert st2["current_batch"] is None
        assert _cands(admin, pid2)["total"] == 0

        # 视觉调用失败（临时故障）：不落残缺原文页，批次失败可重试
        state["vision_exc"] = ai_service.AICallError("upstream timeout")
        r = admin.post(
            "/api/exam-bank/papers",
            data={
                "subject_id": str(sid),
                "title": "视觉故障图片卷",
                "paper_kind": "official",
                "source_note": "扫描件测试",
                "copyright_status": "internal_use",
            },
            files=[("files", ("scan3.png", _make_png(), "image/png"))],
        )
        pid3 = r.json()["paper"]["id"]
        assert _parse(admin, pid3).status_code == 202
        st3 = admin.get(f"/api/exam-bank/papers/{pid3}/parse-status").json()
        assert st3["latest_batch"]["status"] == "failed"
        assert "转写失败" in (st3["latest_batch"]["error"] or "")
        assert admin.get(f"/api/exam-bank/papers/{pid3}/pages").json()["total"] == 0
    finally:
        admin.__exit__(None, None, None)


def test_answer_not_in_options_and_missing_format_rejected(monkeypatch):
    holder = {"nid": 0}

    def handle(messages, kwargs):
        if _is_question_call(messages):
            return json.dumps(
                {
                    "questions": [
                        {
                            "seq": "1",
                            "type": "single",
                            "stem": "Compute lim x->0 sin(3x)/x.",
                            "options": [
                                {"key": "A", "text": "3"},
                                {"key": "B", "text": "1"},
                                {"key": "C", "text": "-1"},
                                {"key": "D", "text": "-3"},
                            ],
                            "answer": "E",
                            "answer_page_no": 1,
                            "answer_raw_text": "Answer: E",
                            "score": "3",  # 数字字符串容错
                            "difficulty": 2,
                            "node_ids": [holder["nid"]],
                            "confidence": "high",
                            "stem_page_no": 1,
                            "raw_text": "1. Compute lim x->0 sin(3x)/x.",
                        },
                        # 缺 questions 字段结构的另一题不可能单独存在；此处仅测试主流程
                    ]
                },
                ensure_ascii=False,
            )
        raise AssertionError("unexpected")

    admin, sid, nid = _setup(monkeypatch, handle)
    holder["nid"] = nid
    try:
        pid = _upload(admin, sid, _make_pdf([PAGE_1]))
        assert _parse(admin, pid).status_code == 202
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded", st["latest_batch"]["error"]
        cand = _cands(admin, pid)["items"][0]
        assert cand["answer"] is None
        assert cand["answer_origin"] == "missing"
        assert "答案不在选项内" in cand["review_flags"]
        assert cand["score"] == 3
        assert cand["status"] == "needs_review"

        # AI 返回缺少 questions 数组 → 整批失败，不落候选
        monkeypatch.setattr(
            ai_service,
            "complete",
            FakeAI(lambda m, k: json.dumps({"items": []})),
        )
        pid2 = _upload(admin, sid, _make_pdf([PAGE_1]))
        assert _parse(admin, pid2).status_code == 202
        st2 = admin.get(f"/api/exam-bank/papers/{pid2}/parse-status").json()
        assert st2["latest_batch"]["status"] == "failed"
        assert "questions" in (st2["latest_batch"]["error"] or "")
        assert _cands(admin, pid2)["total"] == 0
    finally:
        admin.__exit__(None, None, None)


def test_truncated_json_falls_back_to_page_level_chunks(monkeypatch):
    """题目卷/答案卷整卷调用返回被截断的非法 JSON 时，按页拆分重试，不整卷失败。"""
    from app.core.config import settings

    holder = {"nid": 0}
    # 让答案卷两页落进同一个初始分块，从而触发截断 → 拆分重试路径
    monkeypatch.setattr(settings, "exam_answer_chunk_chars", 6000)

    def q_item(seq: str, stem: str, raw_text: str, page_no: int) -> dict:
        return {
            "seq": seq,
            "section": "一、单项选择题",
            "type": "single",
            "stem": stem,
            "options": [
                {"key": "A", "text": "1"},
                {"key": "B", "text": "2"},
                {"key": "C", "text": "3"},
                {"key": "D", "text": "4"},
            ],
            "answer": None,
            "analysis": None,
            "score": 3,
            "difficulty": 2,
            "node_ids": [holder["nid"]],
            "confidence": "high",
            "stem_page_no": page_no,
            "raw_text": raw_text,
        }

    def handle(messages, kwargs):
        user = messages[1]["content"]
        two_pages = "原文页码 1" in user and "原文页码 2" in user
        if _is_question_call(messages):
            if two_pages:
                return '{"questions":[{"seq":"1","stem":'  # 模拟输出截断
            if "原文页码 1" in user:
                return json.dumps(
                    {"questions": [q_item("1", "Compute 1+1.", "1. Compute 1+1.", 1)]},
                    ensure_ascii=False,
                )
            return json.dumps(
                {"questions": [q_item("2", "Compute 2+2.", "2. Compute 2+2.", 2)]},
                ensure_ascii=False,
            )
        if _is_answer_call(messages):
            if two_pages:
                return '{"answers":[{"seq":"1","answer":'  # 模拟输出截断
            if "原文页码 1" in user:
                return json.dumps(
                    {"answers": [{"seq": "1", "answer": "A", "page_no": 1, "raw_text": "1. Answer: A"}]},
                    ensure_ascii=False,
                )
            return json.dumps(
                {"answers": [{"seq": "2", "answer": "B", "page_no": 2, "raw_text": "2. Answer: B"}]},
                ensure_ascii=False,
            )
        raise AssertionError("unexpected AI call")

    admin, sid, nid = _setup(monkeypatch, lambda m, k: "")
    holder["nid"] = nid
    fake = FakeAI(handle)
    monkeypatch.setattr(ai_service, "complete", fake)
    try:
        paper_pages = [
            "2024 Math Paper\n1. Compute 1+1.\nA. 1\nB. 2\nC. 3\nD. 4\n",
            "2024 Math Paper\n2. Compute 2+2.\nA. 2\nB. 3\nC. 4\nD. 5\n",
        ]
        answer_pages = [
            "Math Answers\n1. Answer: A\n",
            "Math Answers\n2. Answer: B\n",
        ]
        pid = _upload(admin, sid, _make_pdf(paper_pages), _make_pdf(answer_pages))
        assert _parse(admin, pid).status_code == 202
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded", st["latest_batch"]["error"]

        items = _cands(admin, pid)["items"]
        by_seq = {c["seq"]: c for c in items}
        assert set(by_seq) == {"1", "2"}
        assert by_seq["1"]["answer"] == "A"
        assert by_seq["1"]["answer_origin"] == "official"
        assert by_seq["1"]["answer_page_no"] == 1
        assert by_seq["2"]["answer"] == "B"
        assert by_seq["2"]["answer_origin"] == "official"
        assert by_seq["2"]["answer_page_no"] == 2
        assert "答案匹配不确定" not in by_seq["1"]["review_flags"]
        assert "答案匹配不确定" not in by_seq["2"]["review_flags"]

        # 截断后各多一次整卷调用 + 两次单页调用
        ans_calls = [c for c in fake.calls if _is_answer_call(c["messages"])]
        q_calls = [c for c in fake.calls if _is_question_call(c["messages"])]
        assert len(ans_calls) == 3
        assert len(q_calls) == 3
    finally:
        admin.__exit__(None, None, None)


def test_truncated_json_falls_back_to_page_level_chunks(monkeypatch):
    """题目卷/答案卷整卷调用返回被截断的非法 JSON 时，按页拆分重试，不整卷失败。"""
    from app.core.config import settings

    holder = {"nid": 0}
    # 让答案卷两页落进同一个初始分块，从而触发截断 → 拆分重试路径
    monkeypatch.setattr(settings, "exam_answer_chunk_chars", 6000)

    def q_item(seq: str, stem: str, raw_text: str, page_no: int) -> dict:
        return {
            "seq": seq,
            "section": "一、单项选择题",
            "type": "single",
            "stem": stem,
            "options": [
                {"key": "A", "text": "1"},
                {"key": "B", "text": "2"},
                {"key": "C", "text": "3"},
                {"key": "D", "text": "4"},
            ],
            "answer": None,
            "analysis": None,
            "score": 3,
            "difficulty": 2,
            "node_ids": [holder["nid"]],
            "confidence": "high",
            "stem_page_no": page_no,
            "raw_text": raw_text,
        }

    def handle(messages, kwargs):
        user = messages[1]["content"]
        two_pages = "原文页码 1" in user and "原文页码 2" in user
        if _is_question_call(messages):
            if two_pages:
                return '{"questions":[{"seq":"1","stem":'  # 模拟输出截断
            if "原文页码 1" in user:
                return json.dumps(
                    {"questions": [q_item("1", "Compute 1+1.", "1. Compute 1+1.", 1)]},
                    ensure_ascii=False,
                )
            return json.dumps(
                {"questions": [q_item("2", "Compute 2+2.", "2. Compute 2+2.", 2)]},
                ensure_ascii=False,
            )
        if _is_answer_call(messages):
            if two_pages:
                return '{"answers":[{"seq":"1","answer":'  # 模拟输出截断
            if "原文页码 1" in user:
                return json.dumps(
                    {"answers": [{"seq": "1", "answer": "A", "page_no": 1, "raw_text": "1. Answer: A"}]},
                    ensure_ascii=False,
                )
            return json.dumps(
                {"answers": [{"seq": "2", "answer": "B", "page_no": 2, "raw_text": "2. Answer: B"}]},
                ensure_ascii=False,
            )
        raise AssertionError("unexpected AI call")

    admin, sid, nid = _setup(monkeypatch, lambda m, k: "")
    holder["nid"] = nid
    fake = FakeAI(handle)
    monkeypatch.setattr(ai_service, "complete", fake)
    try:
        paper_pages = [
            "2024 Math Paper\n1. Compute 1+1.\nA. 1\nB. 2\nC. 3\nD. 4\n",
            "2024 Math Paper\n2. Compute 2+2.\nA. 2\nB. 3\nC. 4\nD. 5\n",
        ]
        answer_pages = [
            "Math Answers\n1. Answer: A\n",
            "Math Answers\n2. Answer: B\n",
        ]
        pid = _upload(admin, sid, _make_pdf(paper_pages), _make_pdf(answer_pages))
        assert _parse(admin, pid).status_code == 202
        st = admin.get(f"/api/exam-bank/papers/{pid}/parse-status").json()
        assert st["latest_batch"]["status"] == "succeeded", st["latest_batch"]["error"]

        items = _cands(admin, pid)["items"]
        by_seq = {c["seq"]: c for c in items}
        assert set(by_seq) == {"1", "2"}
        assert by_seq["1"]["answer"] == "A"
        assert by_seq["1"]["answer_origin"] == "official"
        assert by_seq["1"]["answer_page_no"] == 1
        assert by_seq["2"]["answer"] == "B"
        assert by_seq["2"]["answer_origin"] == "official"
        assert by_seq["2"]["answer_page_no"] == 2
        assert "答案匹配不确定" not in by_seq["1"]["review_flags"]
        assert "答案匹配不确定" not in by_seq["2"]["review_flags"]

        # 截断后各多一次整卷调用 + 两次单页调用
        ans_calls = [c for c in fake.calls if _is_answer_call(c["messages"])]
        q_calls = [c for c in fake.calls if _is_question_call(c["messages"])]
        assert len(ans_calls) == 3
        assert len(q_calls) == 3
    finally:
        admin.__exit__(None, None, None)
