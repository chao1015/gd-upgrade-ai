"""访问口令门禁的端到端验证。

重点不是"能登录"，而是"没票的时候真的拿不到数据"。
"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_pin_gate_flow(client):
    from app.main import app
    from app.core import security
    from app.db.session import SessionLocal

    # 1) 初始未设置口令、也没有账号：不拦，和之前行为一致
    s0 = client.get("/api/auth/status").json()
    assert s0["enabled"] is False and s0["authed"] is True and s0["has_users"] is False
    assert client.get("/api/subjects").status_code == 200

    # 2) 设置 4 位口令，设置者本人立刻拿到票
    res = client.post("/api/auth/pin", json={"new_pin": "8421"})
    assert res.status_code == 200, res.text
    assert res.cookies.get(security.COOKIE_NAME)
    assert client.get("/api/auth/status").json()["enabled"] is True
    assert client.get("/api/subjects").status_code == 200

    # 3) 全新的匿名客户端（等同于陌生手机）= 无票
    with TestClient(app) as anon:
        s1 = anon.get("/api/auth/status").json()
        assert s1["enabled"] is True and s1["authed"] is False
        # 数据接口一律 401
        assert anon.get("/api/subjects").status_code == 401
        assert anon.get("/api/stats/overview").status_code == 401
        assert anon.get("/api/mistakes").status_code == 401
        # 写操作也进不去，不能改数据
        assert anon.post("/api/subjects", json={"name": "入侵", "code": "x"}).status_code == 401
        # 静态页面放行（否则门禁页永远显示不出来）
        assert anon.get("/").status_code == 200

        # 错口令不给票
        assert anon.post("/api/auth/login", json={"pin": "0000"}).status_code == 401
        assert anon.get("/api/subjects").status_code == 401

        # 对口令才给票
        login = anon.post("/api/auth/login", json={"pin": "8421"})
        assert login.status_code == 200
        assert anon.get("/api/subjects").status_code == 200

        # 登出后立刻失效
        assert anon.post("/api/auth/logout").status_code == 200
        assert anon.get("/api/subjects").status_code == 401

    # 4) 改口令必须验旧口令
    assert client.post("/api/auth/pin", json={"new_pin": "9999", "current_pin": "0000"}).status_code == 403
    assert client.post("/api/auth/pin", json={"new_pin": "9999", "current_pin": "8421"}).status_code == 200
    assert security.verify_pin("9999") and not security.verify_pin("8421")

    # 5) 清理，避免影响其它测试
    with SessionLocal() as db:
        security.clear_pin(db)
    security.clear_fails("testclient")
    assert client.get("/api/auth/status").json()["enabled"] is False
    assert client.get("/api/auth/status").json()["has_users"] is False


def test_pin_rejects_too_short(client):
    res = client.post("/api/auth/pin", json={"new_pin": "12"})
    assert res.status_code == 422  # pydantic 长度校验


def test_lan_address_and_qr(client):
    lan = client.get("/api/system/lan").json()
    assert "lan_ip" in lan and "port" in lan
    assert isinstance(lan["reachable"], bool)

    qr = client.get("/api/system/qr", params={"text": "http://192.168.1.5:8000/"})
    assert qr.status_code == 200
    assert qr.headers["content-type"].startswith("image/svg+xml")
    # 缺 xmlns 的话 <img> 解析不了，这是踩过的坑
    assert b"xmlns" in qr.content

    # 不能让接口变成任意内容二维码生成器
    assert client.get("/api/system/qr", params={"text": "javascript:alert(1)"}).status_code == 400
    assert client.get("/api/system/qr", params={"text": ""}).status_code == 400
