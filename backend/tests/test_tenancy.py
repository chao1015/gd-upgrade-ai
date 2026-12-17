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
        AICustomModel, AIThread, AIMessage, AIUsageLog, VocabAiNote, StudyMaterial,
    )

    with SessionLocal() as db:
        for model in (
            AIMessage, AIThread, AIUsageLog, VocabAiNote,
            ReviewLog, ReviewItem, ExamQuestion, Exam, PracticeItem, PracticeSession,
            PlanTask, Plan, Mistake, Question, AICustomModel, StudyMaterial, UserConfig, User,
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


def test_login_lockout_after_repeated_failures():
    """连续错误密码达到上限后锁定，锁定期内即便密码正确也返回 429。"""
    from app.main import app
    from app.services import accounts

    with TestClient(app) as c:
        _reg(c, "lockme")
        accounts._fails.clear()
        for i in range(accounts.MAX_FAILS - 1):
            r = c.post("/api/auth/login", json={"username": "lockme", "password": "wrong-password"})
            assert r.status_code == 401, (i, r.text)
        # 第 MAX_FAILS 次错误触发锁定
        r = c.post("/api/auth/login", json={"username": "lockme", "password": "wrong-password"})
        assert r.status_code == 429, r.text
        # 锁定期内正确密码也不能通过
        r = c.post("/api/auth/login", json={"username": "lockme", "password": "Passw0rd!"})
        assert r.status_code == 429, r.text
    accounts._fails.clear()


def test_cross_user_write_is_forbidden():
    """普通账号不能修改/删除管理员的全局题，也不能动别人的私有题。"""
    from app.main import app
    from app.db.session import SessionLocal
    from app.models import Question, Subject
    from app.core import tenancy
    from sqlalchemy import select

    with tenancy.as_admin(), SessionLocal() as db:
        subj = db.scalar(select(Subject).limit(1))
        g = Question(subject_id=subj.id, type="single", stem="全局题越权用例", answer="A", owner_id=None)
        db.add(g)
        db.commit()
        gid = g.id

    with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob:
        _reg(admin, "admin")
        _reg(alice, "alice")
        _reg(bob, "bob")
        aid = alice.get("/api/auth/me").json()["id"]

        with tenancy.as_admin(), SessionLocal() as db:
            p = Question(subject_id=subj.id, type="single", stem="alice私有越权用例", answer="B", owner_id=aid)
            db.add(p)
            db.commit()
            pid = p.id

        # 普通账号不能改/删管理员的全局题
        assert alice.patch(f"/api/questions/{gid}", json={"stem": "篡改"}).status_code == 403
        assert alice.delete(f"/api/questions/{gid}").status_code == 403
        # bob 不能改/删 alice 的私有题（看不到 -> 403 或 404）
        assert bob.patch(f"/api/questions/{pid}", json={"stem": "篡改"}).status_code in (403, 404)
        assert bob.delete(f"/api/questions/{pid}").status_code in (403, 404)
        # alice 可以改自己的私有题
        assert alice.patch(f"/api/questions/{pid}", json={"stem": "alice改写"}).status_code == 200
        # 全局题仍对 bob 可见
        stems_bob = {q["stem"] for q in bob.get("/api/questions?size=100").json()["items"]}
        assert "全局题越权用例" in stems_bob


def test_backup_endpoints_admin_only():
    """备份含全库用户数据：普通账号不能列出/创建/下载备份，管理员可以列出。"""
    from app.main import app

    with TestClient(app) as admin, TestClient(app) as normal:
        _reg(admin, "admin")
        _reg(normal, "normal")

        # 普通账号一律 403
        assert normal.get("/api/system/backups").status_code == 403
        assert normal.post("/api/system/backup").status_code == 403
        assert normal.get("/api/system/backups/app-20260101-000000-auto.db").status_code == 403

        # 管理员可以列出（只读，不创建新快照，避免污染真实 data/backups）
        r = admin.get("/api/system/backups")
        assert r.status_code == 200 and "items" in r.json()


def test_user_cannot_add_words_to_admin_global_book():
    """普通账号不能在管理员全局词书里加词/导入，也不能改全局词书。"""
    from app.main import app
    from app.db.session import SessionLocal
    from app.models import VocabBook, VocabWord
    from app.core import tenancy
    from sqlalchemy import select

    with tenancy.as_admin(), SessionLocal() as db:
        gb = VocabBook(name="全局词书-越权测试", owner_id=None)
        db.add(gb)
        db.commit()
        gbid = gb.id

    try:
        with TestClient(app) as admin, TestClient(app) as alice:
            _reg(admin, "admin")
            _reg(alice, "alice")

            # 全局词书对 alice 可见
            assert alice.get(f"/api/vocab/books/{gbid}").status_code == 200
            # 但不能往里加词 / 改词书
            r = alice.post("/api/vocab/words", json={"book_id": gbid, "word": "hackword", "meaning": "x"})
            assert r.status_code == 403, r.text
            assert alice.patch(f"/api/vocab/books/{gbid}", json={"name": "篡改"}).status_code == 403

            # 导入提交也要被拦（先生成一个预览 token）
            prev = alice.post(
                "/api/vocab/import/preview",
                params={"book_id": gbid},
                files={"file": ("w.csv", "word,meaning\napple,苹果\n".encode("utf-8"), "text/csv")},
            )
            assert prev.status_code == 200, prev.text
            token = prev.json().get("token")
            assert token
            commit = alice.post(
                "/api/vocab/import/commit",
                json={"token": token, "book_id": gbid, "mapping": {"word": 0, "meaning": 1}},
            )
            assert commit.status_code == 403, commit.text

            # 管理员自己可以往全局词书加词
            r = admin.post(
                "/api/vocab/words", json={"book_id": gbid, "word": "adminword", "meaning": "管理员词"}
            )
            assert r.status_code == 201, r.text
    finally:
        # 清理测试词书与单词，避免污染后续 test_vocab
        with tenancy.as_admin(), SessionLocal() as db:
            for w in db.scalars(select(VocabWord).where(VocabWord.book_id == gbid)).all():
                db.delete(w)
            db.flush()
            b = db.get(VocabBook, gbid)
            if b is not None:
                db.delete(b)
            db.commit()


def test_user_list_and_reset_password_admin_only():
    """管理员可查看账号列表（不含密码）并重置他人密码；普通账号/未登录不可越权。"""
    from app.main import app
    from app.services import accounts

    accounts._fails.clear()
    with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob:
        a = _reg(admin, "admin")
        au = _reg(alice, "alice")
        bu = _reg(bob, "bob")
        assert a["role"] == "admin" and au["role"] == "user" and bu["role"] == "user"

        # 普通账号不能查看账号列表，也不能重置他人/自己密码
        assert alice.get("/api/auth/users").status_code == 403
        assert alice.post(
            f"/api/auth/users/{bu['id']}/reset-password", json={"new_password": "Hacked-123"}
        ).status_code == 403
        assert alice.post(
            f"/api/auth/users/{au['id']}/reset-password", json={"new_password": "Hacked-123"}
        ).status_code == 403

        # 未登录不能访问
        with TestClient(app) as anon:
            assert anon.get("/api/auth/users").status_code == 401
            assert anon.post(
                f"/api/auth/users/{au['id']}/reset-password", json={"new_password": "Hacked-123"}
            ).status_code == 401

        # 管理员可列出全部账号，且响应只含基本资料，绝不含密码 / 哈希 / 盐
        r = admin.get("/api/auth/users")
        assert r.status_code == 200, r.text
        body = r.json()
        usernames = {u["username"] for u in body["users"]}
        assert {"admin", "alice", "bob"} <= usernames
        expected_keys = {"id", "username", "nickname", "role", "is_active", "created_at", "last_login_at"}
        for u in body["users"]:
            assert set(u) == expected_keys
        assert "pwd_hash" not in r.text and "salt" not in r.text

        # 管理员不能通过该接口改自己的密码（应走「修改密码」）
        assert admin.post(
            f"/api/auth/users/{a['id']}/reset-password", json={"new_password": "NewPass-2027"}
        ).status_code == 400

        # 参数校验与不存在账号
        assert admin.post(
            f"/api/auth/users/{au['id']}/reset-password", json={"new_password": "short"}
        ).status_code == 422
        assert admin.post(
            "/api/auth/users/999999/reset-password", json={"new_password": "NewPass-2027"}
        ).status_code == 404

        # 管理员重置 alice 密码：旧会话立即失效，旧密码不能登录，新密码可以
        old_cookie = alice.cookies.get("zb_session")
        reset = admin.post(
            f"/api/auth/users/{au['id']}/reset-password", json={"new_password": "Reset-2027"}
        )
        assert reset.status_code == 200, reset.text
        with TestClient(app, cookies={"zb_session": old_cookie}) as stale:
            assert stale.get("/api/auth/me").status_code == 401
        assert alice.post(
            "/api/auth/login", json={"username": "alice", "password": "Passw0rd!"}
        ).status_code == 401
        assert alice.post(
            "/api/auth/login", json={"username": "alice", "password": "Reset-2027"}
        ).status_code == 200
        # bob 不受影响
        assert bob.get("/api/auth/me").status_code == 200
    accounts._fails.clear()


def test_materials_admin_write_users_read_only():
    """复习资料（网盘链接）：管理员增删改，所有账号只读；普通账号写入 403；非法链接被拒。"""
    from app.main import app
    from app.db.session import SessionLocal
    from app.models import StudyMaterial
    from app.core import tenancy
    from sqlalchemy import select

    with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob:
        _reg(admin, "admin")
        _reg(alice, "alice")
        _reg(bob, "bob")

        payload = {"title": "政治冲刺资料", "url": "https://pan.quark.cn/s/abc123"}

        # 普通账号不能新增；未登录不能读也不能写
        assert alice.post("/api/materials", json=payload).status_code == 403
        with TestClient(app) as anon:
            assert anon.get("/api/materials").status_code == 401
            assert anon.post("/api/materials", json=payload).status_code == 401

        # 非法链接与空标题被拒（协议白名单：仅 http/https）
        assert admin.post(
            "/api/materials", json={"title": "坏链接", "url": "javascript:alert(1)"}
        ).status_code == 422
        assert admin.post(
            "/api/materials", json={"title": "坏链接", "url": "ftp://pan.quark.cn/x"}
        ).status_code == 422
        assert admin.post(
            "/api/materials", json={"title": "   ", "url": "https://pan.quark.cn/x"}
        ).status_code == 422

        # 管理员新增：自动识别网盘类型，响应不含归属字段
        r = admin.post("/api/materials", json=payload)
        assert r.status_code == 201, r.text
        created = r.json()
        assert created["provider"] == "夸克网盘"
        assert "owner_id" not in created and "user_id" not in created
        mid = created["id"]

        # 管理员创建的记录 owner_id 为空（全局共享，所有账号可见）
        with tenancy.as_admin(), SessionLocal() as db:
            row = db.scalar(select(StudyMaterial).where(StudyMaterial.id == mid))
            assert row is not None and row.owner_id is None

        r2 = admin.post(
            "/api/materials",
            json={
                "title": "英语真题",
                "url": "https://pan.baidu.com/s/xyz",
                "category": "英语",
                "description": "含解析",
            },
        )
        assert r2.status_code == 201, r2.text
        assert r2.json()["provider"] == "百度网盘"
        bid = r2.json()["id"]

        # 普通账号都能看到，且不能新增/修改/删除
        for c in (alice, bob):
            items = c.get("/api/materials").json()
            assert {m["title"] for m in items} == {"政治冲刺资料", "英语真题"}
            assert c.post(
                "/api/materials", json={"title": "x", "url": "https://pan.quark.cn/x"}
            ).status_code == 403
            assert c.patch(f"/api/materials/{mid}", json={"title": "篡改"}).status_code == 403
            assert c.delete(f"/api/materials/{mid}").status_code == 403

        # 管理员修改：改链接且不指定网盘类型时按新链接重新识别
        r = admin.patch(
            f"/api/materials/{mid}",
            json={"url": "https://www.aliyundrive.com/s/abc", "title": "政治冲刺资料（新）"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["provider"] == "阿里云盘"
        assert r.json()["title"] == "政治冲刺资料（新）"
        # 手动指定网盘类型
        r = admin.patch(f"/api/materials/{mid}", json={"provider": "其他网盘"})
        assert r.status_code == 200 and r.json()["provider"] == "其他网盘"

        # 下架：普通账号看不到（即使带 include_inactive），管理员仍可见
        assert admin.patch(f"/api/materials/{bid}", json={"is_active": False}).status_code == 200
        assert [m["id"] for m in alice.get("/api/materials").json()] == [mid]
        assert [m["id"] for m in alice.get("/api/materials?include_inactive=true").json()] == [mid]
        assert {m["id"] for m in admin.get("/api/materials?include_inactive=true").json()} == {
            mid,
            bid,
        }

        # 管理员删除：再删 404；普通账号立即看不到
        assert admin.delete(f"/api/materials/{bid}").status_code == 200
        assert admin.delete(f"/api/materials/{bid}").status_code == 404
        assert [m["id"] for m in bob.get("/api/materials?include_inactive=true").json()] == [mid]


def test_account_switch_ring_flow():
    """本机已登录账号免密切换：签名 Cookie 列表、退出保留列表、失效账号剔除、伪造无效。"""
    from app.main import app
    from app.services import accounts as accounts_mod

    with TestClient(app) as c:
        admin = _reg(c, "admin")
        alice_r = c.post("/api/auth/register", json={"username": "alice", "password": "Passw0rd!"})
        assert alice_r.status_code == 201, alice_r.text
        alice = alice_r.json()["user"]

        # 本机账号列表 Cookie 必须是 HttpOnly（前端 JS 读不到票据）
        cookie_headers = c.cookies.jar
        assert any(
            ck.name == accounts_mod.RING_COOKIE_NAME for ck in cookie_headers
        ), "登录后应写入本机账号列表 Cookie"
        login_resp = c.post("/api/auth/login", json={"username": "alice", "password": "Passw0rd!"})
        set_cookies = login_resp.headers.get_list("set-cookie")
        assert any(
            f"{accounts_mod.RING_COOKIE_NAME}=" in v and "HttpOnly" in v for v in set_cookies
        ), set_cookies

        # 当前登录 alice，本机记住两个账号（最近登录在前）
        st = c.get("/api/auth/status").json()
        assert st["user"]["username"] == "alice"
        assert [a["username"] for a in st["accounts"]] == ["alice", "admin"]
        assert all(set(a) == {"id", "username", "nickname", "role"} for a in st["accounts"])

        # 切回 admin，无需密码
        r = c.post("/api/auth/switch", json={"user_id": admin["id"]})
        assert r.status_code == 200, r.text
        assert r.json()["user"]["username"] == "admin"
        assert c.get("/api/auth/me").json()["username"] == "admin"
        # 再切回 alice 也正常
        assert c.post("/api/auth/switch", json={"user_id": alice["id"]}).status_code == 200
        assert c.get("/api/auth/me").json()["username"] == "alice"
        # 未在本机登录过的账号不可切换
        assert c.post("/api/auth/switch", json={"user_id": 999999}).status_code == 401

        # 退出登录：当前会话失效，但本机账号列表仍保留，登录页可一键切回
        assert c.post("/api/auth/logout").status_code == 200
        assert c.get("/api/auth/me").status_code == 401
        st = c.get("/api/auth/status").json()
        assert st["authed"] is False
        assert {a["username"] for a in st["accounts"]} == {"admin", "alice"}
        assert c.post("/api/auth/switch", json={"user_id": admin["id"]}).status_code == 200
        assert c.get("/api/auth/me").json()["username"] == "admin"

    # 伪造 / 篡改本机账号列表 Cookie 一律被拒
    with TestClient(app) as forged:
        forged.cookies.set(accounts_mod.RING_COOKIE_NAME, "v1.eyJmYWtlIjoxfQ.deadbeef")
        assert forged.post("/api/auth/switch", json={"user_id": admin["id"]}).status_code == 401
        assert forged.get("/api/auth/status").json()["accounts"] == []

    # 管理员重置密码后，本机保存的旧票立刻失效，需要重新登录
    with TestClient(app) as c3:
        assert c3.post("/api/auth/login", json={"username": "alice", "password": "Passw0rd!"}).status_code == 200
        assert c3.post("/api/auth/login", json={"username": "admin", "password": "Passw0rd!"}).status_code == 200
        assert {a["username"] for a in c3.get("/api/auth/status").json()["accounts"]} == {"admin", "alice"}
        r = c3.post(f"/api/auth/users/{alice['id']}/reset-password", json={"new_password": "NewPass-2027"})
        assert r.status_code == 200, r.text
        st = c3.get("/api/auth/status").json()
        assert [a["username"] for a in st["accounts"]] == ["admin"], "被重置密码的账号应自动从本机列表剔除"
        assert c3.post("/api/auth/switch", json={"user_id": alice["id"]}).status_code == 401

        # 移除本机账号：从列表消失；移除的是当前账号时同时登出
        assert c3.post("/api/auth/forget", json={"user_id": admin["id"]}).status_code == 200
        assert c3.get("/api/auth/me").status_code == 401
        assert c3.get("/api/auth/status").json()["accounts"] == []
        assert c3.post("/api/auth/switch", json={"user_id": admin["id"]}).status_code == 401
