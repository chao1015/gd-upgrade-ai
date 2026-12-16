"""多租户隔离端到端验证：两个账号各建数据，互不看见；管理员看全部。

走真实 HTTP（TestClient），同时验证 main.py 里 ContextVar 中间件确实把当前
账号传到了 ORM 作用域（中间件与端点不在同一 task 的风险点）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def _purge():
    """清空账号及个人数据；子表先删，避免外键约束。"""
    from app.db.session import SessionLocal
    from app.models import (
        User, UserConfig, Plan, PlanTask, Mistake, Question, ReviewItem, ReviewLog,
        StudySession, PracticeSession, PracticeItem, Exam, ExamQuestion,
        AICustomModel, AIThread, AIMessage, AIUsageLog, VocabAiNote,
    )

    with SessionLocal() as db:
        for model in (
            AIMessage, AIThread, AIUsageLog, VocabAiNote,
            ReviewLog, ReviewItem, ExamQuestion, Exam, PracticeItem, PracticeSession,
            PlanTask, Plan, Mistake, Question, AICustomModel, UserConfig, User,
        ):
            try:
                db.query(model).delete()
            except Exception:  # noqa: BLE001 - 表不存在时忽略
                db.rollback()
        db.commit()


@pytest.fixture(autouse=True)
def _isolated(client, monkeypatch):
    """依赖 client 确保 lifespan 已建表；用例前后各清一次，避免账号泄漏到其它用例。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_disabled", False)
    _purge()
    yield
    _purge()


def _reg(client: TestClient, username: str, password: str = "Passw0rd!"):
    r = client.post("/api/auth/register", json={"username": username, "password": password})
    assert r.status_code == 201, r.text
    return r.json()["user"]


def test_two_accounts_isolated():
    from app.main import app

    with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob:
        a = _reg(admin, "admin")
        assert a["role"] == "admin"
        au = _reg(alice, "alice")
        bu = _reg(bob, "bob")
        assert au["role"] == "user" and bu["role"] == "user"

        from datetime import date

        r = alice.post(
            "/api/plans/tasks",
            json={"plan_date": date.today().isoformat(), "title": "alice 私有任务", "target_minutes": 20},
        )
        assert r.status_code == 201, r.text

        def task_count(c):
            wk = c.get("/api/plans/week").json()
            return sum(len(d["tasks"]) for d in wk["days"])

        assert task_count(alice) > 0, "alice 应有任务"
        assert task_count(bob) == 0, "bob 不应看到 alice 的任务"
        assert task_count(admin) > 0, "管理员应看见全部任务"

        with TestClient(app) as anon:
            assert anon.get("/api/plans/week").status_code == 401


def test_global_questions_shared_private_import_isolated():
    from app.main import app
    from app.db.session import SessionLocal
    from app.models import Question, Subject
    from app.core import tenancy
    from sqlalchemy import select

    with tenancy.as_admin(), SessionLocal() as db:
        subj = db.scalar(select(Subject).limit(1))
        db.add(Question(subject_id=subj.id, type="single", stem="全局题", answer="A", owner_id=None))
        db.add(Question(subject_id=subj.id, type="single", stem="alice私有", answer="B", owner_id=999))
        db.commit()

    with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob:
        _reg(admin, "admin")
        _reg(alice, "alice")
        _reg(bob, "bob")
        aid = alice.get("/api/auth/me").json()["id"]
        with tenancy.as_admin(), SessionLocal() as db:
            q = db.scalar(select(Question).where(Question.stem == "alice私有"))
            q.owner_id = aid
            db.commit()

        def stems(c):
            return {q["stem"] for q in c.get("/api/questions?size=100").json()["items"]}

        assert "全局题" in stems(alice) and "全局题" in stems(bob), "全局题应共享"
        assert "alice私有" in stems(alice), "alice 应见自己私有题"
        assert "alice私有" not in stems(bob), "bob 不应见 alice 私有题"
        assert "alice私有" in stems(admin), "管理员应见全部"


def test_wrong_password_and_tampered_cookie():
    from app.main import app

    with TestClient(app) as c:
        _reg(c, "user1")
        assert c.post("/api/auth/login", json={"username": "user1", "password": "bad"}).status_code == 401
        assert c.get("/api/plans/week").status_code == 200
        assert c.post("/api/auth/logout").status_code == 200
        assert c.get("/api/plans/week").status_code == 401
        c.cookies.set("zb_session", "999.9999999999.fake")
        assert c.get("/api/plans/week").status_code == 401


def test_change_password_invalidates_old_session():
    from app.main import app

    with TestClient(app) as c:
        _reg(c, "changer")
        assert c.post(
            "/api/auth/password",
            json={"current_password": "wrong", "new_password": "NewPass123"},
        ).status_code == 400
        assert c.post(
            "/api/auth/password",
            json={"current_password": "Passw0rd!", "new_password": "NewPass123"},
        ).status_code == 200
        assert c.get("/api/plans/week").status_code == 200
        assert c.post(
            "/api/auth/login", json={"username": "changer", "password": "Passw0rd!"}
        ).status_code == 401
        assert c.post(
            "/api/auth/login", json={"username": "changer", "password": "NewPass123"}
        ).status_code == 200


def test_mastery_is_per_user():
    """一个用户答题推进的掌握度，不影响另一个用户看到的进度。"""
    from app.main import app
    from app.db.session import SessionLocal
    from app.models import KnowledgeNode, Subject
    from app.core import tenancy
    from sqlalchemy import select

    with tenancy.as_admin(), SessionLocal() as db:
        subj = db.scalar(select(Subject).limit(1))
        node = KnowledgeNode(subject_id=subj.id, level=3, title="共享知识点", importance=4)
        db.add(node)
        db.commit()
        node_id = node.id

    with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob:
        _reg(admin, "admin")
        _reg(alice, "alice")
        _reg(bob, "bob")

        from app.services.review import apply_mastery

        with tenancy.as_user(alice.get("/api/auth/me").json()["id"]), SessionLocal() as db:
            node = db.get(KnowledgeNode, node_id)
            for _ in range(4):
                apply_mastery(db, node, True)
            db.commit()

        # alice 掌握度上升，bob 仍为 0
        alice_nodes = alice.get(f"/api/knowledge?subject_id={subj.id if False else 1}&level=3").json()
        alice_m = next((n["mastery"] for n in alice_nodes if n["id"] == node_id), None)
        bob_nodes = bob.get("/api/knowledge?level=3").json()
        bob_m = next((n["mastery"] for n in bob_nodes if n["id"] == node_id), None)
        assert alice_m is not None and alice_m > 0, f"alice 掌握度应上升: {alice_m}"
        assert bob_m == 0, f"bob 不应受 alice 影响: {bob_m}"


def test_custom_ai_models_isolated_and_admin_global_readonly():
    """自定义模型：管理员导入的全局共享只读；普通账号只能改自己的。"""
    from app.main import app
    from app.db.session import SessionLocal
    from app.models import AICustomModel
    from app.core import tenancy
    from sqlalchemy import select

    # 管理员导入一个全局模型
    with tenancy.as_admin(), SessionLocal() as db:
        db.add(AICustomModel(
            slug="user-global", label="全局模型", provider="openai_compatible",
            base_url="https://api.example.com/v1", model="global-x",
            api_key_enc="enc-global", key_masked="sk-***global", enabled=True,
        ))
        db.commit()

    with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob:
        _reg(admin, "admin")
        _reg(alice, "alice")
        _reg(bob, "bob")

        # 全局模型对普通账号可见
        assert any(m["label"] == "全局模型" for m in alice.get("/api/ai/custom-models").json()["items"])

        # 普通账号不能改/删管理员全局模型
        with tenancy.as_admin(), SessionLocal() as db:
            gid = db.scalar(select(AICustomModel.id).where(AICustomModel.slug == "user-global"))
        assert alice.patch(f"/api/ai/custom-models/{gid}", json={"label": "篡改"}).status_code == 403
        assert alice.delete(f"/api/ai/custom-models/{gid}").status_code == 403

        # alice 导入私有模型
        r = alice.post("/api/ai/custom-models", json={
            "label": "alice私有", "provider": "openai_compatible",
            "base_url": "https://api.example.com/v1", "model": "alice-x",
            "api_key": "sk-alice-private-123456",
        })
        assert r.status_code == 200, r.text
        aid = r.json()["item"]["id"]

        # bob 看不到 alice 私有模型，也不能改
        assert all(m["id"] != aid for m in bob.get("/api/ai/custom-models").json()["items"])
        assert bob.patch(f"/api/ai/custom-models/{aid}", json={"label": "篡改"}).status_code in (403, 404)
        assert alice.patch(f"/api/ai/custom-models/{aid}", json={"label": "alice改"}).status_code == 200

        # 管理员看全部
        assert any(m["id"] == aid for m in admin.get("/api/ai/custom-models").json()["items"])


def test_global_settings_admin_only_personal_config_isolated():
    """判分策略/AI 设置为全局（仅管理员可改）；考试日期按账号隔离。"""
    from app.main import app

    with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob:
        _reg(admin, "admin")
        _reg(alice, "alice")
        _reg(bob, "bob")

        # 普通账号不能改全局判分策略，也不能改 AI 运行参数
        assert alice.put("/api/config", json={"grading": {"multiple_mode": "loose"}}).status_code == 403
        assert alice.put("/api/ai/settings", json={"daily_token_limit": 999999}).status_code == 403

        # 考试日期按账号各自设置
        assert alice.put("/api/config", json={"exam": {"date": "2030-01-01"}}).status_code == 200
        assert bob.get("/api/config").json()["exam"]["date"] != "2030-01-01"
        assert alice.get("/api/config").json()["exam"]["date"] == "2030-01-01"

        # 管理员改的判分策略对所有账号可见
        assert admin.put("/api/config", json={"grading": {"multiple_mode": "loose"}}).status_code == 200
        assert alice.get("/api/config").json()["grading"]["multiple_mode"] == "loose"
        assert bob.get("/api/config").json()["grading"]["multiple_mode"] == "loose"
