"""历年真题资料库（阶段一）端到端测试。

覆盖：权限（匿名 401 / 普通账号 403 / 管理员 200）、来源与版权必填校验、
上传校验（白名单/magic/配额/同卷去重/跨卷提示）、鉴权读取与审计、
归档/软删除与数据库 ON DELETE RESTRICT、存储抽象层、迁移补列与指纹回填。
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError

PDF_2024 = (
    b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    b"% test payload for exam bank stage 1 "
)
PDF_ANS = b"%PDF-1.4\n% answer sheet placeholder\n%%EOF\n"


def _purge():
    from app.db.session import SessionLocal
    from app.models import (
        User,
        UserConfig,
    )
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
        for model in (UserConfig, User):
            db.query(model).delete()
        db.commit()


@pytest.fixture(autouse=True)
def _isolated(client, tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_disabled", False)
    monkeypatch.setattr(settings, "upload_root", tmp_path / "uploads")
    monkeypatch.setattr(settings, "exam_audit_log", tmp_path / "logs" / "exam_bank_audit.jsonl")
    # 撤回可能被其他用例改过的配额/大小配置
    monkeypatch.setattr(settings, "exam_upload_max_mb", 50)
    monkeypatch.setattr(settings, "exam_paper_max_mb", 200)
    monkeypatch.setattr(settings, "exam_paper_max_files", 30)
    monkeypatch.setattr(settings, "exam_storage_quota_mb", 5120)
    monkeypatch.setattr(settings, "storage_backend", "local")
    _purge()
    yield
    _purge()


def _register(client: TestClient, username: str, password: str = "Passw0rd!"):
    r = client.post("/api/auth/register", json={"username": username, "password": password})
    assert r.status_code == 201, r.text
    return r.json()["user"]


def _clients():
    from app.main import app

    return TestClient(app), TestClient(app), TestClient(app)


def _meta(subject_id: int, **overrides) -> dict[str, str]:
    data = {
        "subject_id": str(subject_id),
        "title": "2024 年广东省普通专升本 高等数学 真题",
        "paper_kind": "official",
        "year": "2024",
        "source_note": "广东省教育考试院公开发布（内部学习使用）",
        "copyright_status": "internal_use",
        "source_org": "广东省教育考试院",
    }
    data.update({k: str(v) for k, v in overrides.items()})
    return data


def _upload(client: TestClient, subject_id: int, *, answer: bool = True, extra_files=None, **meta):
    data = _meta(subject_id, **meta)
    files = [("files", ("2024-gaoshu.pdf", PDF_2024, "application/pdf"))]
    if answer:
        files.append(("answer_files", ("2024-gaoshu-ans.pdf", PDF_ANS, "application/pdf")))
    if extra_files:
        files.extend(extra_files)
    return client.post("/api/exam-bank/papers", data=data, files=files)


def _subject_id(client: TestClient) -> int:
    subs = client.get("/api/subjects").json()
    assert subs
    return subs[0]["id"]


def test_exam_bank_auth_roles():
    admin, user, anon = _clients()
    with admin, user, anon:
        _register(admin, "admin")
        _register(user, "alice")
        assert anon.get("/api/exam-bank/papers").status_code == 401
        assert user.get("/api/exam-bank/papers").status_code == 403
        assert user.post("/api/exam-bank/papers", data=_meta(1)).status_code == 403
        assert admin.get("/api/exam-bank/papers").status_code == 200
        assert anon.get("/api/exam-bank/storage").status_code == 401
        assert user.get("/api/exam-bank/storage").status_code == 403
        assert admin.get("/api/exam-bank/storage").status_code == 200


def test_normalization_dedupe_and_simhash():
    from app.services.question_dedupe import (
        compute_question_hashes,
        hamming_distance,
        norm_hash_of,
        normalize_stem,
        simhash_of,
        trigram_jaccard,
    )

    base = "已知函数 f(x)=x+1，求 f(2) 的值。"
    variants = [
        "12. 已知函数 f(x)=x+1, 求 f(2) 的值",
        "**已知函数**f(x)＝x＋1，求f（2）的值。",
        "（3）已知函数 f(x)=x+1、求 f(2) 的值！",
        "已知函数\nF(X)=x+1\n求f(2)的值",
        "第5题 已知函数 f(x) = x+1；求 f(2) 的值",
    ]
    base_norm = normalize_stem(base)
    assert base_norm, "归一化结果不应为空"
    for v in variants:
        assert normalize_stem(v) == base_norm, v
        assert norm_hash_of(v) == norm_hash_of(base)
        assert simhash_of(v) == simhash_of(base)

    other = "已知函数 f(x)=x+3，求 f(2) 的值。"
    assert norm_hash_of(other) != norm_hash_of(base)
    # 相似题：SimHash 汉明距离小、3-gram Jaccard 高
    na, nb = compute_question_hashes(base)[0], compute_question_hashes(other)[0]
    assert na and nb and na != nb
    sim = compute_question_hashes(base)
    assert sim == (norm_hash_of(base), simhash_of(base))
    assert hamming_distance(simhash_of("求函数 y=sinx 的导数"), simhash_of("求函数 y=sinx 的导数。")) == 0
    assert hamming_distance(simhash_of(base), simhash_of(other)) <= 20
    assert trigram_jaccard(base, other) > 0.6
    assert compute_question_hashes("") == (None, None)
    assert compute_question_hashes(None) == (None, None)
    assert norm_hash_of("   ") is None


def test_upload_metadata_validation():
    admin, _, _ = _clients()
    with admin:
        _register(admin, "admin")
        sid = _subject_id(admin)

        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid, source_note=""),
            files=[("files", ("a.pdf", PDF_2024, "application/pdf"))],
        )
        assert r.status_code == 422
        assert "source_note" in r.text

        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid, copyright_status=""),
            files=[("files", ("a.pdf", PDF_2024, "application/pdf"))],
        )
        assert r.status_code == 422

        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid, copyright_status="authorized"),
            files=[("files", ("a.pdf", PDF_2024, "application/pdf"))],
        )
        assert r.status_code == 422
        assert "rights_holder" in r.text

        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid, source_url="javascript:alert(1)"),
            files=[("files", ("a.pdf", PDF_2024, "application/pdf"))],
        )
        assert r.status_code == 422

        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid, paper_kind="fake_kind"),
            files=[("files", ("a.pdf", PDF_2024, "application/pdf"))],
        )
        assert r.status_code == 422

        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid, title="   "),
            files=[("files", ("a.pdf", PDF_2024, "application/pdf"))],
        )
        assert r.status_code == 422

        # 没有文件
        r = admin.post("/api/exam-bank/papers", data=_meta(sid))
        assert r.status_code == 422

        # 扩展名不允许
        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid),
            files=[("files", ("a.txt", b"hello", "text/plain"))],
        )
        assert r.status_code == 400

        # 扩展名是 pdf 但 magic 不符
        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid),
            files=[("files", ("a.pdf", b"not a pdf content", "application/pdf"))],
        )
        assert r.status_code == 400

        # 科目不存在
        r = _upload(admin, 999999)
        assert r.status_code == 404

        # 合法上传（题目卷 + 答案卷）
        r = _upload(admin, sid)
        assert r.status_code == 201, r.text
        body = r.json()
        paper = body["paper"]
        assert paper["publish_status"] == "pilot"
        assert paper["status"] == "uploaded"
        assert paper["paper_kind"] == "official"
        assert paper["copyright_status"] == "internal_use"
        assert paper["file_count"] == 2
        assert {f["role"] for f in body["files"]} == {"paper", "answer"}
        for f in body["files"]:
            assert f["storage_key"].startswith(f"exam_papers/{paper['id']}/")
            assert f["storage_backend"] == "local"
            assert len(f["sha256"]) == 64
            assert f["file_kind"] == "pdf"
        assert body["warnings"] == []


def test_upload_limits_and_duplicates():
    admin, _, _ = _clients()
    with admin:
        _register(admin, "admin")
        sid = _subject_id(admin)

        # 同卷重复文件（同一次上传里两份相同内容）→ 409
        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid),
            files=[
                ("files", ("a.pdf", PDF_2024, "application/pdf")),
                ("files", ("b.pdf", PDF_2024, "application/pdf")),
            ],
        )
        assert r.status_code == 409

        # 正常建卷
        r = _upload(admin, sid, answer=False)
        assert r.status_code == 201
        pid = r.json()["paper"]["id"]
        fid = r.json()["files"][0]["id"]

        # 同卷再次追加同内容 → 409
        r = admin.post(
            f"/api/exam-bank/papers/{pid}/files",
            data={"role": "answer"},
            files=[("files", ("ans.pdf", PDF_2024, "application/pdf"))],
        )
        assert r.status_code == 409

        # 非法角色
        r = admin.post(
            f"/api/exam-bank/papers/{pid}/files",
            data={"role": "secret"},
            files=[("files", ("ans.pdf", PDF_ANS, "application/pdf"))],
        )
        assert r.status_code == 422

        # 追加新答案卷成功
        r = admin.post(
            f"/api/exam-bank/papers/{pid}/files",
            data={"role": "answer"},
            files=[("files", ("ans.pdf", PDF_ANS, "application/pdf"))],
        )
        assert r.status_code == 201, r.text
        assert r.json()["files"][0]["role"] == "answer"

        # 跨卷重复：只提示、不拦截
        r = _upload(admin, sid, answer=False, title="另一份试卷")
        assert r.status_code == 201
        assert r.json()["warnings"], "跨卷同 sha256 应给出提示"
        assert "已有试卷" in r.json()["warnings"][0]
        assert fid > 0


def test_size_count_quota_limits(monkeypatch):
    from app.core.config import settings

    admin, _, _ = _clients()
    with admin:
        _register(admin, "admin")
        sid = _subject_id(admin)

        # 单文件超限 → 413
        monkeypatch.setattr(settings, "exam_upload_max_mb", 1)
        big = b"%PDF-1.7\n" + b"x" * (1024 * 1024)
        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid),
            files=[("files", ("big.pdf", big, "application/pdf"))],
        )
        assert r.status_code == 413
        monkeypatch.setattr(settings, "exam_upload_max_mb", 50)

        # 单卷总大小超限 → 413
        monkeypatch.setattr(settings, "exam_paper_max_mb", 1)
        f1 = b"%PDF-1.7\n" + b"a" * (600 * 1024)
        f2 = b"%PDF-1.7\n" + b"b" * (600 * 1024)
        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid),
            files=[
                ("files", ("a.pdf", f1, "application/pdf")),
                ("files", ("b.pdf", f2, "application/pdf")),
            ],
        )
        assert r.status_code == 413
        monkeypatch.setattr(settings, "exam_paper_max_mb", 200)

        # 单卷文件数超限 → 400
        monkeypatch.setattr(settings, "exam_paper_max_files", 1)
        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid),
            files=[
                ("files", ("p.pdf", PDF_2024, "application/pdf")),
                ("answer_files", ("a.pdf", PDF_ANS, "application/pdf")),
            ],
        )
        assert r.status_code == 400
        monkeypatch.setattr(settings, "exam_paper_max_files", 30)

        # 全库配额 → 413
        monkeypatch.setattr(settings, "exam_storage_quota_mb", 1)
        r = admin.post(
            "/api/exam-bank/papers",
            data=_meta(sid),
            files=[("files", ("q.pdf", b"%PDF-1.7\n" + b"q" * (1024 * 1024), "application/pdf"))],
        )
        assert r.status_code == 413


def test_download_audit_patch_archive_and_soft_delete():
    from app.core.time import now_utc
    from app.db.session import SessionLocal
    from app.models import Question, Subject
    from app.models.exam_bank import ParseBatch

    admin, user, anon = _clients()
    with admin, user, anon:
        admin_user = _register(admin, "admin")
        _register(user, "alice")
        sid = _subject_id(admin)

        r = _upload(admin, sid)
        assert r.status_code == 201, r.text
        body = r.json()
        pid = body["paper"]["id"]
        paper_fid = next(f["id"] for f in body["files"] if f["role"] == "paper")
        answer_fid = next(f["id"] for f in body["files"] if f["role"] == "answer")

        # 原始文件存储到磁盘且权限 600
        import stat

        from app.core.config import settings

        import os

        stored_keys = list(settings.upload_root.rglob("*.pdf"))
        assert len(stored_keys) == 2
        if os.name != "nt":  # Windows 不支持 POSIX 权限位
            for p in stored_keys:
                assert stat.S_IMODE(p.stat().st_mode) == 0o600

        # 鉴权流式读取：匿名 401 / 普通 403 / 管理员 200
        assert anon.get(f"/api/exam-bank/files/{paper_fid}").status_code == 401
        assert user.get(f"/api/exam-bank/files/{paper_fid}").status_code == 403
        r = admin.get(f"/api/exam-bank/files/{paper_fid}")
        assert r.status_code == 200
        assert r.content == PDF_2024
        assert r.headers["content-disposition"].startswith("attachment;")
        assert r.headers["x-content-type-options"] == "nosniff"
        r = admin.get(f"/api/exam-bank/files/{answer_fid}?inline=1")
        assert r.status_code == 200 and r.content == PDF_ANS
        assert r.headers["content-disposition"].startswith("inline;")

        # 审计时间线：上传 + 下载 + 预览
        r = admin.get(f"/api/exam-bank/papers/{pid}/audit")
        assert r.status_code == 200
        actions = [e["action"] for e in r.json()["events"]]
        assert "upload" in actions and "download" in actions and "preview" in actions
        dl = next(e for e in r.json()["events"] if e["action"] == "download")
        assert dl["file_id"] == paper_fid
        assert dl["actor_id"] == admin_user["id"]
        assert dl["actor_name"] == "admin"

        # 改来源类型需 confirm=true
        r = admin.patch(f"/api/exam-bank/papers/{pid}", json={"paper_kind": "mock"})
        assert r.status_code == 400
        r = admin.patch(
            f"/api/exam-bank/papers/{pid}", json={"paper_kind": "mock", "confirm": True}
        )
        assert r.status_code == 200 and r.json()["paper_kind"] == "mock"

        # authorized 必须有权利人
        r = admin.patch(f"/api/exam-bank/papers/{pid}", json={"copyright_status": "authorized"})
        assert r.status_code == 422
        r = admin.patch(
            f"/api/exam-bank/papers/{pid}",
            json={"copyright_status": "authorized", "rights_holder": "某教育考试院"},
        )
        assert r.status_code == 200
        assert r.json()["rights_holder"] == "某教育考试院"

        # 归档：该卷题目全部 is_active=False
        with SessionLocal() as db:
            q = Question(
                subject_id=sid,
                type="single",
                stem=f"归档测试题-{uuid.uuid4().hex}",
                answer="A",
                paper_id=pid,
                is_active=True,
                source_type="official",
                source_year=2024,
            )
            db.add(q)
            db.commit()
            qid = q.id

        r = admin.post(f"/api/exam-bank/papers/{pid}/archive")
        assert r.status_code == 200 and r.json()["status"] == "archived"
        with SessionLocal() as db:
            assert db.get(Question, qid).is_active is False

        # 有已转正题的卷不能软删
        r = admin.delete(f"/api/exam-bank/papers/{pid}")
        assert r.status_code == 409

        # 干净卷（只有文件）可以软删，列表默认隐藏
        r = _upload(admin, sid, answer=False, title="待删除的干净试卷")
        assert r.status_code == 201
        p2 = r.json()["paper"]["id"]
        f2 = r.json()["files"][0]["id"]
        r = admin.delete(f"/api/exam-bank/papers/{p2}")
        assert r.status_code == 200
        assert r.json() == {"deleted": True, "soft_deleted": True}
        assert admin.get(f"/api/exam-bank/papers/{p2}").status_code == 404
        assert admin.get(f"/api/exam-bank/files/{f2}").status_code == 404
        titles = [p["title"] for p in admin.get("/api/exam-bank/papers").json()["items"]]
        assert "待删除的干净试卷" not in titles
        titles_all = [
            p["title"]
            for p in admin.get("/api/exam-bank/papers?include_deleted=true").json()["items"]
        ]
        assert "待删除的干净试卷" in titles_all
        # 软删后文件仍在磁盘、审计仍可查
        r = admin.get(f"/api/exam-bank/papers/{p2}/audit")
        assert r.status_code == 200
        assert any(e["action"] == "soft_delete" for e in r.json()["events"])

        # 有批次记录的卷不能软删；且数据库层 ON DELETE RESTRICT 阻止级联删除
        r = _upload(admin, sid, answer=False, title="有解析批次的试卷")
        p3 = r.json()["paper"]["id"]
        with SessionLocal() as db:
            db.add(
                ParseBatch(
                    paper_id=p3,
                    batch_no=1,
                    purpose="initial",
                    prompt_version="v1",
                    schema_version="v1",
                    created_at=now_utc(),
                )
            )
            db.commit()
        r = admin.delete(f"/api/exam-bank/papers/{p3}")
        assert r.status_code == 409 and "解析批次" in r.text

        with SessionLocal() as db:
            with pytest.raises(IntegrityError):
                db.execute(text("DELETE FROM exam_papers WHERE id = :pid"), {"pid": p3})
            db.rollback()

        # 归档卷不能再追加文件
        r = admin.post(
            f"/api/exam-bank/papers/{pid}/files",
            data={"role": "paper"},
            files=[("files", ("more.pdf", b"%PDF-1.7\n%%EOF\n", "application/pdf"))],
        )
        assert r.status_code == 409


def test_pages_empty_and_storage_overview():
    admin, _, _ = _clients()
    with admin:
        _register(admin, "admin")
        sid = _subject_id(admin)
        r = _upload(admin, sid)
        pid = r.json()["paper"]["id"]
        r = admin.get(f"/api/exam-bank/papers/{pid}/pages")
        assert r.status_code == 200
        assert r.json()["total"] == 0 and r.json()["items"] == []

        r = admin.get("/api/exam-bank/storage")
        assert r.status_code == 200
        s = r.json()
        assert s["backend"] == "local"
        assert s["paper_count"] == 1 and s["file_count"] == 2
        assert s["storage_usage_bytes"] >= len(PDF_2024) + len(PDF_ANS)
        assert s["quota_bytes"] == 5120 * 1024 * 1024
        assert s["quota_exceeded"] is False

        # 列表筛选
        assert admin.get(f"/api/exam-bank/papers?subject_id={sid}&year=2024").json()["total"] == 1
        assert admin.get("/api/exam-bank/papers?publish_status=pilot").json()["total"] == 1
        assert admin.get("/api/exam-bank/papers?publish_status=published").json()["total"] == 0
        assert admin.get("/api/exam-bank/papers?paper_kind=mock").json()["total"] == 0


def test_storage_abstraction(tmp_path, monkeypatch):
    from app.core.config import settings
    from app.services import storage as st

    root = tmp_path / "store"
    s = st.LocalStorage(root)
    s.save("exam_papers/1/abc.pdf", b"%PDF-1.7 data", "application/pdf")
    assert s.exists("exam_papers/1/abc.pdf")
    assert s.size("exam_papers/1/abc.pdf") == len(b"%PDF-1.7 data")
    assert b"".join(s.open("exam_papers/1/abc.pdf")) == b"%PDF-1.7 data"
    assert s.presign_get("exam_papers/1/abc.pdf") is None
    s.delete("exam_papers/1/abc.pdf")
    assert not s.exists("exam_papers/1/abc.pdf")
    s.delete("exam_papers/1/abc.pdf")  # 幂等

    for bad in ("../secret.txt", "/etc/passwd", "a/../../b", "a\\b", ""):
        with pytest.raises(st.StorageError):
            s.save(bad, b"x")
    with pytest.raises(st.StorageError):
        s.open("../x")

    # 通过配置切换根目录（业务代码不改）
    monkeypatch.setattr(settings, "storage_backend", "local")
    monkeypatch.setattr(settings, "upload_root", root)
    got = st.get_storage()
    assert got.name == "local"
    assert root.resolve() == got.root

    with pytest.raises(ValueError):
        st.get_storage("unknown")

    # S3 骨架：未就绪时明确报错（不静默降级）
    s3 = st.S3Storage(bucket="b")
    with pytest.raises(NotImplementedError):
        s3.save("k", b"v")
    with pytest.raises(NotImplementedError):
        s3.open("k")
    try:
        res = st.get_storage("s3")
    except RuntimeError as exc:
        assert "boto3" in str(exc)
    else:  # 若环境恰好装了 boto3，应返回骨架对象
        assert res.name == "s3"


def test_migration_adds_columns_and_backfill_idempotent(tmp_path):
    from app.db.migrate import ensure_schema
    from app.services.question_dedupe import backfill_question_hashes

    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE questions (id INTEGER PRIMARY KEY, stem TEXT, stem_hash VARCHAR(64))"))
        c.execute(text("INSERT INTO questions (id, stem, stem_hash) VALUES (1, '12. 已知函数 f(x)=x+1，求 f(2) 的值', 'h1')"))
        c.execute(text("INSERT INTO questions (id, stem, stem_hash) VALUES (2, '（3）已知函数 f(x)=x+1、求 f(2) 的值！', 'h2')"))
        c.execute(text("INSERT INTO questions (id, stem, stem_hash) VALUES (3, '   ', 'h3')"))

    done = ensure_schema(engine)
    for col in ("source_type", "paper_id", "source_year", "norm_hash", "simhash"):
        assert f"questions.{col}" in done
        assert col in {c["name"] for c in inspect(engine).get_columns("questions")}
    assert "idx_q_normhash" in done and "idx_q_simhash" in done
    again = ensure_schema(engine)
    assert "questions.norm_hash" not in again

    n = backfill_question_hashes(engine)
    assert n == 2
    with engine.connect() as c:
        rows = c.execute(text("SELECT id, norm_hash, simhash FROM questions ORDER BY id")).fetchall()
    assert rows[0][1] and rows[0][2] is not None
    assert rows[0][1] == rows[1][1], "排版/标点变体应得到相同 norm_hash"
    assert rows[2][1] is None and rows[2][2] is None
    # 幂等：再跑不更新任何行，指纹不变
    assert backfill_question_hashes(engine) == 0
    with engine.connect() as c:
        rows2 = c.execute(text("SELECT id, norm_hash, simhash FROM questions ORDER BY id")).fetchall()
    assert rows2 == rows
    # 存量题新列保持 NULL（未被误标来源）
    with engine.connect() as c:
        st = c.execute(text("SELECT source_type, paper_id, source_year FROM questions WHERE id=1")).one()
    assert tuple(st) == (None, None, None)


def test_question_create_and_import_write_hashes(client):
    """新增/导入题目时同步写入 norm_hash / simhash（旧题库逻辑行为不变）。"""
    from app.api.v1.questions import _ingest
    from app.db.session import SessionLocal
    from app.models import Question, Subject
    from app.services.question_dedupe import compute_question_hashes

    stem = f"函数 y=x^2 在 x=1 处的导数-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        sid = db.scalar(select(Subject.id).limit(1))
        assert sid is not None
        try:
            outcome = _ingest(
                db,
                {"subject_id": sid, "stem": stem, "answer": "2", "type": "fill", "options": None},
                sid,
            )
            assert outcome == "created"
            db.commit()
            q = db.scalar(select(Question).where(Question.stem_hash.is_not(None)).order_by(Question.id.desc()))
            assert q is not None
            nh, sh = compute_question_hashes(stem)
            assert q.norm_hash == nh and q.simhash == sh
        finally:
            q = db.scalar(select(Question).where(Question.stem == stem))
            if q:
                db.delete(q)
            db.commit()
