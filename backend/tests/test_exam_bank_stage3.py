"""历年真题资料库（阶段三 / 阶段五）端到端测试。

覆盖：权限门禁、核定答案、转正（版权/答案门槛/幂等/精确与近似重复 force）、
批量通过、发布/取消发布与可见性、溯源证据链、抽样核验与双口径质量统计
（严格正确率 + Wilson / 加权得分无区间 / 题级全对率 / 按批次分组）、
官方统计口径排除试点/mock/存量/归档/inferred、检索、考纲上传。
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n% stage3 test payload\n"
STEM_A = "设函数f(x)=x+2，求f(1)的值。"
STEM_B = "设函数g(x)=x-5，求g(0)的值。"
STEM_NEAR = "设函数f(x)在区间[0,1]上连续，且满足f(x)=x^2+2x+1，求定积分∫f(x)dx在区间[0,1]上的值。"
STEM_NEAR2 = "设函数f(x)在区间[0,1]上连续，且满足f(x)=x^2+3x+1，求定积分∫f(x)dx在区间[0,1]上的值。"
OPTIONS = [{"key": "A", "text": "3"}, {"key": "B", "text": "2"}, {"key": "C", "text": "1"}, {"key": "D", "text": "4"}]


def _purge():
    from app.db.session import SessionLocal
    from app.models import Question, User, UserConfig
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
            ParseQualityReview,
            CandidateRevision,
            QuestionCandidate,
            ParseBatch,
            ExamPaperPage,
            ExamPaperFile,
            ExamPaper,
            SyllabusDocument,
        ):
            db.query(model).delete()
        rows = db.query(Question).filter(
            (Question.paper_id.isnot(None)) | (Question.stem == "存量历史题")
        ).all()
        for q in rows:
            db.delete(q)
        db.flush()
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
    monkeypatch.setattr(settings, "exam_sample_ratio", 0.1)
    monkeypatch.setattr(settings, "exam_sample_min", 5)
    monkeypatch.setattr(settings, "exam_dup_hamming", 3)
    monkeypatch.setattr(settings, "exam_dup_jaccard", 0.82)
    _purge()
    yield
    _purge()


def _register(client: TestClient, name: str):
    r = client.post("/api/auth/register", json={"username": name, "password": "Passw0rd!"})
    assert r.status_code == 201, r.text
    return r.json()["user"]


NODE_TITLE = "阶段三测试知识点"


def _subject_and_node(client: TestClient) -> tuple[int, int]:
    subs = client.get("/api/subjects").json()
    sid = subs[0]["id"]
    from app.db.session import SessionLocal
    from app.models import KnowledgeNode
    from sqlalchemy import select

    with SessionLocal() as db:
        node = db.scalar(
            select(KnowledgeNode).where(
                KnowledgeNode.subject_id == sid, KnowledgeNode.title == NODE_TITLE
            )
        )
        if node is None:
            module = KnowledgeNode(subject_id=sid, level=1, title="阶段三测试模块", parent_id=None)
            db.add(module)
            db.flush()
            chapter = KnowledgeNode(subject_id=sid, level=2, title="阶段三测试章节", parent_id=module.id)
            db.add(chapter)
            db.flush()
            node = KnowledgeNode(subject_id=sid, level=3, title=NODE_TITLE, parent_id=chapter.id)
            db.add(node)
            db.commit()
            db.refresh(node)
        return sid, node.id


def _upload(client: TestClient, subject_id: int, **meta) -> dict:
    data = {
        "subject_id": str(subject_id),
        "title": "2024 年广东专升本 高等数学 真题",
        "paper_kind": "official",
        "year": "2024",
        "source_note": "广东省教育考试院公开（内部学习使用）",
        "copyright_status": "internal_use",
        "source_org": "广东省教育考试院",
    }
    data.update({k: str(v) for k, v in meta.items()})
    files = [
        ("files", ("paper.pdf", PDF, "application/pdf")),
        ("answer_files", ("answer.pdf", PDF + b"answer-file", "application/pdf")),
    ]
    r = client.post("/api/exam-bank/papers", data=data, files=files)
    assert r.status_code == 201, r.text
    body = r.json()
    flat = dict(body["paper"])
    flat["files"] = body["files"]
    return flat


def _add_pages(paper: dict, text: str = "1. 题目原文\n1. Answer: A\n") -> tuple[int, int]:
    """为题目卷/答案卷各写一页原文，返回 (stem_file_id, answer_file_id)。"""
    from app.db.session import SessionLocal
    from app.models.exam_bank import ExamPaperFile, ExamPaperPage

    paper_files = paper["files"]
    stem_file = next(f for f in paper_files if f["role"] == "paper")
    ans_file = next(f for f in paper_files if f["role"] == "answer")
    with SessionLocal() as db:
        if not db.scalar(
            __import__("sqlalchemy").select(ExamPaperPage.id).where(
                ExamPaperPage.file_id == ans_file["id"], ExamPaperPage.page_no == 1
            )
        ):
            db.add(
                ExamPaperPage(
                    paper_id=paper["id"],
                    file_id=ans_file["id"],
                    page_no=1,
                    text_content=text,
                    extract_method="text",
                    char_count=len(text),
                )
            )
            db.add(
                ExamPaperPage(
                    paper_id=paper["id"],
                    file_id=stem_file["id"],
                    page_no=1,
                    text_content=text,
                    extract_method="text",
                    char_count=len(text),
                )
            )
            db.commit()
    return stem_file["id"], ans_file["id"]


def _mk_batch(paper_id: int, *, batch_no: int = 1, is_current: bool = True, model_id: str = "fake-model", prompt_version: str = "v1"):
    from app.db.session import SessionLocal
    from app.models import ExamPaper, ParseBatch

    with SessionLocal() as db:
        if is_current:
            for b in db.query(ParseBatch).filter(ParseBatch.paper_id == paper_id).all():
                b.is_current = False
            db.flush()
        batch = ParseBatch(
            paper_id=paper_id,
            batch_no=batch_no,
            purpose="initial" if batch_no == 1 else "model_change",
            status="succeeded",
            is_current=is_current,
            model_id=model_id,
            model_name=model_id,
            prompt_version=prompt_version,
            schema_version="1",
        )
        db.add(batch)
        db.flush()
        if is_current:
            paper = db.get(ExamPaper, paper_id)
            paper.current_batch_id = batch.id
            paper.status = "parsed"
        db.commit()
        return batch.id


def _mk_candidate(
    paper: dict,
    subject_id: int,
    node_id: int,
    batch_id: int,
    *,
    stem: str = STEM_A,
    status: str = "pending",
    answer: str | None = "A",
    answer_origin: str = "official",
    answer_raw_text: str | None = "1. Answer: A",
    ai_suggested: str | None = None,
    flags: list[str] | None = None,
    seq: str = "1",
    snapshot_raw: dict | None = None,
    files: tuple[int, int] | None = None,
    qtype: str = "single",
    options: list | None = None,
    difficulty: int | None = 3,
    score: float | None = 2.0,
):
    from app.db.session import SessionLocal
    from app.models.exam_bank import QuestionCandidate
    from app.services.question_dedupe import compute_question_hashes

    stem_file_id, ans_file_id = files or (None, None)
    norm_hash, simhash = compute_question_hashes(stem)
    raw = snapshot_raw if snapshot_raw is not None else {
        "stem": stem,
        "options": options if options is not None else OPTIONS,
        "answer": answer or ai_suggested or "",
        "analysis": None,
    }
    with SessionLocal() as db:
        cand = QuestionCandidate(
            paper_id=paper["id"],
            batch_id=batch_id,
            batch_no=1,
            seq=seq,
            subject_id=subject_id,
            question_type=qtype,
            stem=stem,
            options=options if options is not None else OPTIONS,
            answer=answer,
            answer_origin=answer_origin,
            ai_suggested_answer=ai_suggested,
            analysis="由原式代入可得结果。",
            analysis_origin="ai_assisted",
            score=score,
            difficulty=difficulty,
            node_ids=[node_id],
            confidence="high",
            review_flags=flags or [],
            parsed_snapshot={
                "raw_question": raw,
                "answer_evidence": None,
                "batch_no": 1,
                "model_id": "fake-model",
                "prompt_version": "v1",
            },
            status=status,
            norm_hash=norm_hash,
            simhash=simhash,
            stem_hash=hashlib.sha256("".join(stem.split()).encode()).hexdigest(),
            stem_file_id=stem_file_id,
            stem_page_no=1 if stem_file_id else None,
            answer_file_id=ans_file_id if answer_origin in ("official", "manual") else None,
            answer_page_no=1 if ans_file_id and answer_origin in ("official", "manual") else None,
            answer_raw_text=answer_raw_text if answer_origin in ("official", "manual") else None,
            raw_text="1. 题目原文",
        )
        db.add(cand)
        db.commit()
        db.refresh(cand)
        return cand.id


def _setup(client: TestClient, **paper_meta):
    admin = TestClient(client.app)
    _register(admin, "admin")
    sid, node_id = _subject_and_node(admin)
    paper = _upload(admin, sid, **paper_meta)
    files = _add_pages(paper)
    batch_id = _mk_batch(paper["id"])
    return admin, sid, node_id, paper, files, batch_id


def test_stage3_auth_roles(client):
    admin, user, anon = TestClient(client.app), TestClient(client.app), TestClient(client.app)
    with admin, user, anon:
        _register(admin, "admin")
        _register(user, "alice")
        assert anon.post("/api/exam-bank/retrieve", json={"subject_id": 1}).status_code == 401
        assert user.post("/api/exam-bank/retrieve", json={"subject_id": 1}).status_code == 403
        assert anon.get("/api/exam-bank/quality/stats").status_code == 401
        assert user.get("/api/exam-bank/quality/stats").status_code == 403
        assert user.get("/api/exam-bank/stats/overview").status_code == 403
        assert user.get("/api/exam-bank/stats/pilot").status_code == 403
        assert user.get("/api/exam-bank/syllabus").status_code == 403
        assert user.post("/api/exam-bank/papers/1/publish", json={"confirm": True}).status_code == 403
        assert admin.get("/api/exam-bank/quality/stats").status_code == 200
        assert admin.get("/api/exam-bank/stats/overview").status_code == 200
        assert admin.get("/api/exam-bank/syllabus").status_code == 200


def test_resolve_answer_approve_trace_and_visibility(client):
    admin, sid, node_id, paper, files, batch_id = _setup(client)
    with admin:
        # AI 推测答案不能直接转正
        cand_inferred = _mk_candidate(
            paper, sid, node_id, batch_id, seq="9", stem="设函数f(x)=x+5，求f(2)的值。",
            answer=None, answer_origin="inferred", ai_suggested="B", flags=[], files=files,
            snapshot_raw={"stem": "设函数f(x)=x+5，求f(2)的值。", "options": OPTIONS, "answer": "", "analysis": None},
        )
        r = admin.post(f"/api/exam-bank/candidates/{cand_inferred}/approve", json={})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "answer_not_verified"

        # 核定答案：必须填依据；答案不在选项内拒绝
        r = admin.post(f"/api/exam-bank/candidates/{cand_inferred}/resolve-answer", json={"answer": "B", "note": ""})
        assert r.status_code == 422
        r = admin.post(f"/api/exam-bank/candidates/{cand_inferred}/resolve-answer", json={"answer": "Z", "note": "核对答案卷"})
        assert r.status_code == 422
        r = admin.post(
            f"/api/exam-bank/candidates/{cand_inferred}/resolve-answer",
            json={"answer": "B", "note": "核对答案卷第 1 页"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["answer_origin"] == "manual" and r.json()["answer"] == "B"
        r = admin.post(f"/api/exam-bank/candidates/{cand_inferred}/approve", json={})
        assert r.status_code == 200, r.text
        qid1 = r.json()["question_id"]
        assert r.json()["created"] is True
        assert r.json()["is_active"] is False  # pilot 卷默认不可见

        # 幂等：重复通过返回同一题，不重复建题
        r2 = admin.post(f"/api/exam-bank/candidates/{cand_inferred}/approve", json={})
        assert r2.status_code == 200 and r2.json()["question_id"] == qid1 and r2.json()["created"] is False

        # official 答案通过
        cand_ok = _mk_candidate(paper, sid, node_id, batch_id, seq="1", files=files)
        r = admin.post(f"/api/exam-bank/candidates/{cand_ok}/approve", json={})
        assert r.status_code == 200, r.text
        qid2 = r.json()["question_id"]

        # 溯源：题面/答案证据分列、修订时间线、批次与版权
        tr = admin.get(f"/api/exam-bank/trace/question/{qid2}")
        assert tr.status_code == 200, tr.text
        data = tr.json()
        assert data["paper"]["publish_status"] == "pilot"
        assert data["batch"]["model_id"] == "fake-model"
        assert data["stem_evidence"]["page_no"] == 1 and data["stem_evidence"]["raw_text"]
        assert data["answer_evidence"]["origin"] == "official"
        assert data["answer_evidence"]["page_no"] == 1
        assert data["answer_evidence"]["raw_text"] == "1. Answer: A"
        actions = [t["action"] for t in data["timeline"]]
        assert "approve" in actions
        tc = admin.get(f"/api/exam-bank/trace/candidate/{cand_inferred}")
        assert tc.status_code == 200
        assert "resolve_answer" in [t["action"] for t in tc.json()["timeline"]]
        assert tc.json()["answer_evidence"]["origin"] == "manual"

        # 普通用户看不到试点题（is_active=False），管理员题库可带 include_inactive 查看
        pub = admin.get(f"/api/questions?subject_id={sid}&size=100").json()
        assert all(it["id"] != qid2 for it in pub["items"])
        admin_view = admin.get(f"/api/questions?subject_id={sid}&size=100&include_inactive=1").json()
        found = next(it for it in admin_view["items"] if it["id"] == qid2)
        assert found["source_type"] == "official" and found["source_year"] == 2024
        assert found["answer"] == "A"
        assert admin_view["total"] >= 2

        # 已转正候选题编辑 → 同步正式题目
        r = admin.patch(f"/api/exam-bank/candidates/{cand_ok}", json={"stem": "设函数f(x)=x+2，求f(1)的值（已校对）。"})
        assert r.status_code == 200, r.text
        assert any(rev["action"] == "sync_question" for rev in r.json()["revisions"])
        q = admin.get(f"/api/questions/{qid2}").json()
        assert "已校对" in q["stem"]

        # 发布：需二次确认；发布后普通用户可见；取消发布后不可见
        r = admin.post(f"/api/exam-bank/papers/{paper['id']}/publish", json={"confirm": False})
        assert r.status_code == 422
        r = admin.post(f"/api/exam-bank/papers/{paper['id']}/publish", json={"confirm": True})
        assert r.status_code == 200, r.text
        assert r.json()["publish_status"] == "published"
        assert admin.get(f"/api/questions/{qid2}").json()["is_active"] is True
        pub_after = admin.get(f"/api/questions?subject_id={sid}&size=100").json()
        assert any(it["id"] == qid2 for it in pub_after["items"])

        # 发布后官方统计与检索可见（已转正 2 题）
        ov = admin.get(f"/api/exam-bank/stats/overview?subject_id={sid}").json()
        assert ov["question_count"] == 2 and ov["total_score"] == 4.0
        ret = admin.post("/api/exam-bank/retrieve", json={"subject_id": sid}).json()
        assert {it["question_id"] for it in ret["items"]} == {qid1, qid2}
        assert all(it["publish_status"] == "published" for it in ret["items"])

        # 取消发布：回到 pilot 并下架，不删题
        r = admin.post(f"/api/exam-bank/papers/{paper['id']}/unpublish")
        assert r.status_code == 200 and r.json()["publish_status"] == "pilot"
        assert admin.get(f"/api/questions/{qid2}").json()["is_active"] is False
        assert admin.get(f"/api/exam-bank/stats/overview?subject_id={sid}").json()["question_count"] == 0
        ret = admin.post("/api/exam-bank/retrieve", json={"subject_id": sid}).json()
        assert ret["total"] == 0
        ret_p = admin.post("/api/exam-bank/retrieve", json={"subject_id": sid, "include_pilot": True}).json()
        assert {it["question_id"] for it in ret_p["items"]} == {qid1, qid2}
        assert all(it["publish_status"] == "pilot" for it in ret_p["items"])
        # 溯源保留发布/取消发布记录
        actions = [t["action"] for t in admin.get(f"/api/exam-bank/trace/question/{qid2}").json()["timeline"]]
        assert "publish" in actions and "unpublish" in actions


def test_duplicate_blocks_and_force_override(client):
    admin, sid, node_id, paper, files, batch_id = _setup(client)
    with admin:
        from app.db.session import SessionLocal
        from app.models import Question
        from app.services.question_dedupe import compute_question_hashes

        # 用一个已有题库题制造精确重复
        norm_hash, simhash = compute_question_hashes(STEM_A)
        with SessionLocal() as db:
            q = Question(
                subject_id=sid, type="single", stem=STEM_A, options=OPTIONS, answer="A",
                difficulty=3, score=2.0, source_type="official", paper_id=paper["id"],
                source_year=2024, norm_hash=norm_hash, simhash=simhash, is_active=True, owner_id=None,
            )
            db.add(q)
            db.commit()

        c_dup = _mk_candidate(paper, sid, node_id, batch_id, seq="2", files=files)
        r = admin.post(f"/api/exam-bank/candidates/{c_dup}/approve", json={"force": True, "reason": "硬塞"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "exact_duplicate"
        assert admin.get(f"/api/exam-bank/candidates/{c_dup}/similar").json()["exact"]

        # 近似重复：不 force 409；force 无理由 422；force + 理由成功
        c_near = _mk_candidate(paper, sid, node_id, batch_id, seq="3", stem=STEM_NEAR, files=files)
        r = admin.post(f"/api/exam-bank/candidates/{c_near}/approve", json={})
        assert r.status_code == 200, r.text  # 先转正近似的原题
        c_near2 = _mk_candidate(paper, sid, node_id, batch_id, seq="4", stem=STEM_NEAR2, files=files)
        r = admin.post(f"/api/exam-bank/candidates/{c_near2}/approve", json={})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "similar_exists"
        assert r.json()["detail"]["similar"]
        r = admin.post(f"/api/exam-bank/candidates/{c_near2}/approve", json={"force": True})
        assert r.status_code == 422
        r = admin.post(
            f"/api/exam-bank/candidates/{c_near2}/approve",
            json={"force": True, "reason": "题干参数不同，确认不是同一题"},
        )
        assert r.status_code == 200, r.text
        detail = admin.get(f"/api/exam-bank/candidates/{c_near2}").json()
        assert detail["status"] == "approved"
        revs = [rev for rev in detail["revisions"] if rev["action"] == "approve"]
        assert revs and revs[-1]["diff"]["force_override"]["reason"]


def test_batch_approve_clean_and_copyright_gate(client):
    admin, sid, node_id, paper, files, batch_id = _setup(client)
    with admin:
        _mk_candidate(paper, sid, node_id, batch_id, seq="1", files=files)
        _mk_candidate(paper, sid, node_id, batch_id, seq="2", stem=STEM_B, files=files, options=[{"key": "A", "text": "1"}, {"key": "B", "text": "2"}], answer="A", answer_raw_text="1. Answer: A")
        _mk_candidate(paper, sid, node_id, batch_id, seq="3", stem="第三题：求极限。", files=files, answer=None, answer_origin="inferred", ai_suggested="A", status="needs_review", flags=["答案未在原文找到"])
        r = admin.post(f"/api/exam-bank/papers/{paper['id']}/approve-clean")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["approved_count"] == 2 and body["skipped_count"] == 0
        assert len(body["question_ids"]) == 2
        assert body["question_ids"]

        # 版权 unknown 试卷：候选通过被 409 copyright_blocked
        paper2 = _upload(admin, sid, title="版权未知卷", copyright_status="unknown")
        files2 = _add_pages(paper2)
        batch2 = _mk_batch(paper2["id"])
        c2 = _mk_candidate(paper2, sid, node_id, batch2, seq="1", stem="版权未知卷题目", files=files2)
        r = admin.post(f"/api/exam-bank/candidates/{c2}/approve", json={})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "copyright_blocked"
        r = admin.post(f"/api/exam-bank/papers/{paper2['id']}/approve-clean")
        assert r.status_code == 409


def test_sampling_and_quality_stats(client):
    admin, sid, node_id, paper, files, batch_id = _setup(client)
    with admin:
        # 批次 1（旧）与批次 2（当前）：同卷不同批次可对比
        from app.db.session import SessionLocal
        from app.models import ParseBatch

        with SessionLocal() as db:
            b1 = db.get(ParseBatch, batch_id)
            b1.is_current = False
            b1.batch_no = 1
            b2 = ParseBatch(
                paper_id=paper["id"], batch_no=2, purpose="model_change", status="succeeded",
                is_current=True, model_id="model-b", model_name="model-b",
                prompt_version="v1", schema_version="1",
            )
            db.add(b2)
            db.flush()
            from app.models import ExamPaper

            p = db.get(ExamPaper, paper["id"])
            p.current_batch_id = b2.id
            db.commit()
            batch2 = b2.id

        c1 = _mk_candidate(
            paper, sid, node_id, batch2, seq="1", files=files,
            snapshot_raw={"stem": STEM_A, "options": OPTIONS, "answer": "A", "analysis": None},
        )
        c2 = _mk_candidate(
            paper, sid, node_id, batch2, seq="2", stem=STEM_B, files=files, options=[{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
            snapshot_raw={"stem": "AI 原文有错", "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}], "answer": "B", "analysis": None},
        )
        # 旧批次已通过候选（不参与当前批次抽样，但参与质量统计分组）
        c_old = _mk_candidate(
            paper, sid, node_id, batch_id, seq="8", stem="旧批次已通过题", files=files, status="approved",
            snapshot_raw={"stem": "旧批次已通过题", "options": OPTIONS, "answer": "A", "analysis": None},
        )
        r1 = admin.post(f"/api/exam-bank/candidates/{c1}/approve", json={})
        r2 = admin.post(f"/api/exam-bank/candidates/{c2}/approve", json={})
        assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)

        # 默认抽样：max(min=5, 10%) 但只有 2 题 → 抽 2 题（只抽当前批次已通过）
        s = admin.post(f"/api/exam-bank/papers/{paper['id']}/sample", json={})
        assert s.status_code == 200, s.text
        sample = s.json()
        assert sample["sampled"] == 2 and sample["total_approved"] == 2
        reviews = admin.get("/api/exam-bank/quality/reviews?paper_id=%d&status=pending" % paper["id"]).json()
        assert reviews["total"] == 2
        rid_stem, rid_2 = reviews["items"][0]["id"], reviews["items"][1]["id"]

        # 提交核验：非法结论 422；合法后不可重复提交
        r = admin.post(f"/api/exam-bank/quality/reviews/{rid_stem}", json={"stem": "bad", "answer": "correct"})
        assert r.status_code == 422
        r = admin.post(
            f"/api/exam-bank/quality/reviews/{rid_stem}",
            json={"stem": "correct", "options": "correct", "answer": "correct"},
        )
        assert r.status_code == 200 and r.json()["status"] == "done"
        r = admin.post(
            f"/api/exam-bank/quality/reviews/{rid_stem}",
            json={"stem": "correct", "options": "correct", "answer": "correct"},
        )
        assert r.status_code == 409
        r = admin.post(
            f"/api/exam-bank/quality/reviews/{rid_2}",
            json={"stem": "partial", "options": "wrong", "answer": "correct", "note": "选项解析有误"},
        )
        assert r.status_code == 200

        stats = admin.get(f"/api/exam-bank/quality/stats?paper_id={paper['id']}").json()
        summary = stats["summary"]
        assert summary["candidates"] == 3
        assert summary["approved_count"] == 3
        # 修订率：stem 3 题 AI 有输出，c2 被改动 → 1/3
        rev = summary["revision"]["stem"]
        assert rev["ai_output"] == 3 and rev["changed"] == 1
        assert rev["revision_rate"] == round(1 / 3, 4)
        assert rev["accuracy"] == round(1 - rev["revision_rate"], 4)
        assert "accuracy_wilson_low" in rev and rev["low_sample"] is True
        # answer 字段 c2 从 B 改成 A → 被修改
        assert summary["revision"]["answer"]["changed"] >= 1

        # 抽样指标：严格遵守 correct/(correct+partial+wrong)，加权得分无区间
        sampling = summary["sampling"]
        stem = sampling["fields"]["stem"]
        assert stem["counts"] == {"correct": 1, "partial": 1, "wrong": 0, "na": 0}
        assert stem["strict_accuracy"]["n"] == 2 and stem["strict_accuracy"]["correct"] == 1
        assert stem["strict_accuracy"]["rate"] == 0.5
        assert stem["strict_accuracy"]["wilson_low"] is not None
        assert stem["weighted_score"]["score"] == 0.75
        assert set(stem["weighted_score"].keys()) == {"n", "score"}  # 加权得分不配区间
        opts = sampling["fields"]["options"]
        assert opts["counts"]["wrong"] == 1
        assert sampling["all_correct_rate"]["n"] == 2 and sampling["all_correct_rate"]["correct"] == 1
        # 分组：批次 2 组与批次 1 组并列，可对比模型
        batches = stats["groups"]["batches"]
        assert len(batches) == 2
        models = {g["model_id"] for g in stats["groups"]["models"]}
        assert {"model-b", "fake-model"}.issubset(models)
        assert stats["definitions"]["weighted_score"]
        assert admin.get("/api/exam-bank/quality/stats?model=model-b").json()["summary"]["candidates"] == 2


def test_official_stats_caliber_and_pilot_isolation(client):
    admin, sid, node_id, paper, files, batch_id = _setup(client)
    with admin:
        # 1) 官方已发布卷 + 已审 official 题（计入）
        c_ok = _mk_candidate(paper, sid, node_id, batch_id, seq="1", files=files)
        assert admin.post(f"/api/exam-bank/candidates/{c_ok}/approve", json={}).status_code == 200
        assert admin.post(f"/api/exam-bank/papers/{paper['id']}/publish", json={"confirm": True}).status_code == 200

        # 2) 官方试点卷 + 已审题（不计入，试点单列）
        p_pilot = _upload(admin, sid, title="2025 试点卷", year=2025)
        f_pilot = _add_pages(p_pilot)
        b_pilot = _mk_batch(p_pilot["id"])
        c_pilot = _mk_candidate(p_pilot, sid, node_id, b_pilot, seq="1", stem="试点卷题目", files=f_pilot)
        assert admin.post(f"/api/exam-bank/candidates/{c_pilot}/approve", json={}).status_code == 200

        # 3) mock 卷 + 已审题（不计入官方）
        p_mock = _upload(admin, sid, title="2024 模拟卷", paper_kind="mock")
        f_mock = _add_pages(p_mock)
        b_mock = _mk_batch(p_mock["id"])
        c_mock = _mk_candidate(p_mock, sid, node_id, b_mock, seq="1", stem="模拟卷题目", files=f_mock)
        assert admin.post(f"/api/exam-bank/candidates/{c_mock}/approve", json={}).status_code == 200
        assert admin.post(f"/api/exam-bank/papers/{p_mock['id']}/publish", json={"confirm": True}).status_code == 200

        # 4) 官方已发布卷但答案 inferred 未转正 → 不产生正式题，不计入
        p_inf = _upload(admin, sid, title="2025 待定答案卷", year=2025)
        f_inf = _add_pages(p_inf)
        b_inf = _mk_batch(p_inf["id"])
        c_inf = _mk_candidate(p_inf, sid, node_id, b_inf, seq="1", stem="待定答案题目", answer=None, answer_origin="inferred", ai_suggested="A", files=f_inf)
        assert admin.post(f"/api/exam-bank/candidates/{c_inf}/approve", json={}).status_code == 409

        # 5) 存量未标注来源题（不计入官方；来源对比单列）
        from app.db.session import SessionLocal
        from app.models import KnowledgeNode, Question, question_nodes
        from app.models.exam_bank import ExamPaper
        from app.services.question_dedupe import compute_question_hashes

        with SessionLocal() as db:
            legacy = Question(
                subject_id=sid, type="single", stem="存量历史题", options=OPTIONS, answer="A",
                difficulty=3, score=2.0, source_type=None, paper_id=None, is_active=True, owner_id=None,
            )
            db.add(legacy)
            db.flush()
            # 给官方已发布题的候选题挂一个知识点用于考点统计
            from app.models import QuestionCandidate

            cand_ok = db.get(QuestionCandidate, c_ok)
            official_q = db.get(Question, cand_ok.approved_question_id)
            node = db.get(KnowledgeNode, node_id)
            if node not in official_q.nodes:
                official_q.nodes.append(node)
            # 6) 归档卷：手动造一个 archived 的 official 卷题目也应被排除
            arch_paper = ExamPaper(
                subject_id=sid, title="已归档卷", year=2023, paper_kind="official",
                source_note="归档测试", copyright_status="internal_use", status="archived",
                publish_status="published", question_count=1, approved_count=1,
            )
            db.add(arch_paper)
            db.flush()
            nh, sh = compute_question_hashes("归档卷题目")
            arch_q = Question(
                subject_id=sid, type="single", stem="归档卷题目", options=OPTIONS, answer="A",
                difficulty=3, score=3.0, source_type="official", paper_id=arch_paper.id,
                source_year=2023, norm_hash=nh, simhash=sh, is_active=True, owner_id=None,
            )
            db.add(arch_q)
            db.commit()

        ov = admin.get(f"/api/exam-bank/stats/overview?subject_id={sid}").json()
        assert ov["question_count"] == 1 and ov["total_score"] == 2.0
        assert ov["years"] == [2024]

        nodes = admin.get(f"/api/exam-bank/stats/nodes?subject_id={sid}").json()
        assert nodes["question_count"] == 1
        assert sum(n["count"] for n in nodes["nodes"]) == 1
        assert nodes["question_with_nodes"] == 1

        types = admin.get(f"/api/exam-bank/stats/types?subject_id={sid}").json()
        assert types["question_count"] == 1 and types["items"][0]["type"] == "single"

        diff = admin.get(f"/api/exam-bank/stats/difficulty?subject_id={sid}").json()
        assert diff["question_count"] == 1
        total_count = sum(it["count"] for it in diff["items"])
        assert total_count == 1

        trend = admin.get(f"/api/exam-bank/stats/trend?subject_id={sid}").json()
        assert [it["year"] for it in trend["items"]] == [2024]

        # 试点数据单列，标注不计入官方统计
        pilot = admin.get(f"/api/exam-bank/stats/pilot?subject_id={sid}").json()
        assert pilot["caliber"] == "pilot_not_counted"
        assert any(it["title"] == "2025 试点卷" for it in pilot["items"])
        assert pilot["questions"] >= 1

        # 来源对比各自独立
        src = admin.get(f"/api/exam-bank/stats/sources?subject_id={sid}").json()
        by_type = {g["source_type"]: g for g in src["groups"]}
        assert by_type["official"]["question_count"] == 1
        assert by_type["mock"]["question_count"] == 1
        assert by_type[None]["question_count"] == 1

        # 检索默认排除试点/存量，按来源筛选；include_pilot 才返回试点并单独标记
        ret = admin.post("/api/exam-bank/retrieve", json={"subject_id": sid, "source_type": "official"}).json()
        assert ret["total"] == 1 and ret["items"][0]["source_type"] == "official"
        ret_all = admin.post("/api/exam-bank/retrieve", json={"subject_id": sid}).json()
        assert all(it["source_type"] != "official" or it["publish_status"] == "published" for it in ret_all["items"])
        assert ret_all["total"] == 2  # official + mock（都已发布且启用），不含试点与存量
        ret2 = admin.post("/api/exam-bank/retrieve", json={"subject_id": sid, "include_pilot": True}).json()
        pub_statuses = {it["publish_status"] for it in ret2["items"]}
        assert "pilot" in pub_statuses and "published" in pub_statuses
        ret3 = admin.post("/api/exam-bank/retrieve", json={"subject_id": sid, "keyword": "不存在的关键词"}).json()
        assert ret3["total"] == 0
        ret4 = admin.post("/api/exam-bank/retrieve", json={"subject_id": sid, "include_pilot": True, "limit": 100})
        assert ret4.status_code == 200
        # 越权：普通用户不能调用检索
        user = TestClient(client.app)
        with user:
            _register(user, "bob")
            assert user.post("/api/exam-bank/retrieve", json={"subject_id": sid}).status_code == 403


def test_syllabus_upload_and_list(client):
    admin = TestClient(client.app)
    with admin:
        _register(admin, "admin")
        sid, _ = _subject_and_node(admin)
        r = admin.post(
            "/api/exam-bank/syllabus",
            data={"subject_id": str(sid), "title": "2027 高等数学考试大纲", "year": "2027", "source_note": "考试院公开"},
            files=[("file", ("syllabus.txt", "一、函数与极限\n二、导数与微分".encode("utf-8"), "text/plain"))],
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["content_md"] and "导数与微分" in body["content_md"]
        assert body["storage_key"].startswith("syllabus/")
        r = admin.get(f"/api/exam-bank/syllabus?subject_id={sid}").json()
        assert r["total"] == 1 and r["items"][0]["title"] == "2027 高等数学考试大纲"
        # authorized 必须有权利人
        r = admin.post(
            "/api/exam-bank/syllabus",
            data={"subject_id": str(sid), "title": "授权大纲", "copyright_status": "authorized"},
        )
        assert r.status_code == 422
