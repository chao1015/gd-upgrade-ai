"""管理员账号与设备访问统计的端到端验证。

重点：管理员票据与 PIN 票互不通用；未授权时读不到访问统计；改密后旧票据失效。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

ADMIN_USER = "admin"
ADMIN_PWD = "Zb-Admin-2027"

WIN_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:162.0) Gecko/20100101 Firefox/162.0"
)
ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 16; 23127PN0CC Build/BP2A.250605.031.A3) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.7871.181 Mobile Safari/537.36"
)
IOS_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)
WECHAT_UA = (
    "Mozilla/5.0 (Linux; Android 16; 23127PN0CC Build/BP2A.250605.031.A3; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/150.0.7871.181 "
    "Mobile Safari/537.36 MicroMessenger/8.0.50"
)


def test_parse_ua_labels():
    from app.services.access_stats import parse_ua

    assert parse_ua(WIN_UA) == {
        "label": "Windows · Firefox 162",
        "kind": "desktop",
        "browser": "Firefox 162",
        "os": "Windows",
    }
    a = parse_ua(ANDROID_UA)
    assert a["kind"] == "phone"
    assert "Android 16" in a["label"] and "23127PN0CC" in a["label"] and "Chrome 150" in a["label"]
    i = parse_ua(IOS_UA)
    assert i["kind"] == "phone" and "iPhone" in i["label"] and "Safari 17" in i["label"]
    w = parse_ua(WECHAT_UA)
    assert "微信内置浏览器" in w["label"]
    assert parse_ua("curl/8.23.0")["kind"] == "script"
    assert parse_ua("Python-urllib/3.13")["kind"] == "script"
    assert parse_ua("")["kind"] == "script"


EDGE_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0"
)
IOS_CHROME_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) CriOS/150.0.7871.181 Mobile/15E148 Safari/604.1"
)


def test_device_fingerprint_merges_browsers():
    """同一设备换浏览器仍算同一台设备；不同设备/不同网络仍区分。"""
    from app.services.access_stats import device_id, device_label, device_signature

    # 同一台安卓手机：系统 Chrome 与微信内置浏览器合并
    assert device_id("119.143.210.4", ANDROID_UA) == device_id("119.143.210.4", WECHAT_UA)
    # 同一台 Windows 电脑：Firefox 与 Edge 合并
    assert device_signature(WIN_UA) == device_signature(EDGE_UA)
    # 同一台 iPhone：Safari 与 Chrome 合并
    assert device_id("1.2.3.4", IOS_UA) == device_id("1.2.3.4", IOS_CHROME_UA)
    # 同一 IP 下的安卓平板与 Windows 电脑仍是两台设备
    tablet_ua = (
        "Mozilla/5.0 (Linux; Android 16; TB710FU Build/BP2A.250605.031.A3) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
    )
    assert device_id("113.64.72.122", tablet_ua) != device_id("113.64.72.122", WIN_UA)
    assert device_id("113.64.72.122", tablet_ua) == device_id("113.64.72.122", WECHAT_UA.replace("23127PN0CC", "TB710FU"))
    # 换网络（IP 变化）仍算不同设备；脚本不合并
    assert device_id("1.2.3.4", ANDROID_UA) != device_id("5.6.7.8", ANDROID_UA)
    assert device_id("1.2.3.4", "curl/8.23.0") != device_id("1.2.3.4", "curl/8.24.0")
    # 列表标题只显示设备信息，不含浏览器
    assert device_label(ANDROID_UA) == "Android 16 · 23127PN0CC"
    assert device_label(WECHAT_UA) == "Android 16 · 23127PN0CC"
    assert device_label(WIN_UA) == "Windows"
    assert device_label(IOS_UA) == "iPhone · iOS 17.5"


def test_admin_flow(client):
    from app.core import security
    from app.db.session import SessionLocal
    from app.main import app

    with SessionLocal() as db:
        security.clear_admin(db)

    # 1) 未配置时：status 说没配置，登录被拒并给出指引
    assert client.get("/api/admin/status").json() == {
        "configured": False,
        "authed": False,
        "username": None,
    }
    assert client.post("/api/admin/login", json={"username": "admin", "password": "x" * 12}).status_code == 400
    assert client.get("/api/admin/overview").status_code == 401

    # 2) 设置管理员账号（非法输入被拒）
    with SessionLocal() as db:
        security.set_admin(db, ADMIN_USER, ADMIN_PWD)
        assert security.admin_configured(db)
        with pytest.raises(ValueError):
            security.set_admin(db, "admin", "short")
        with pytest.raises(ValueError):
            security.set_admin(db, "a d m i n", "Zb-Admin-2027")

    try:
        # 3) 没有任何管理员票时拿不到访问统计
        assert client.get("/api/admin/overview").status_code == 401

        # 4) 错密码 -> 401，对密码 -> 200 且带管理员 Cookie
        bad = client.post("/api/admin/login", json={"username": ADMIN_USER, "password": "wrong-password"})
        assert bad.status_code == 401
        ok = client.post("/api/admin/login", json={"username": ADMIN_USER, "password": ADMIN_PWD})
        assert ok.status_code == 200, ok.text
        token = ok.cookies.get(security.ADMIN_COOKIE_NAME)
        assert token
        assert client.get("/api/admin/status").json()["authed"] is True

        # 5) 两类票据互不通用（临时打开 PIN 验证，结束后在 finally 关掉）
        with SessionLocal() as db:
            security.set_pin(db, "8421")
        with TestClient(app, cookies={security.ADMIN_COOKIE_NAME: token}) as admin_only:
            assert admin_only.get("/api/subjects").status_code == 401
        with TestClient(app) as pin_only:
            assert pin_only.post("/api/auth/login", json={"pin": "8421"}).status_code == 200
            assert pin_only.get("/api/subjects").status_code == 200
            assert pin_only.get("/api/admin/overview").status_code == 401
        # 主 client 也补一张 PIN 票，供后续带登录态请求使用
        assert client.post("/api/auth/login", json={"pin": "8421"}).status_code == 200

        # 6) 设备统计：同一设备（同 IP）下不同浏览器合并为 1 台，脚本 UA 不计入设备
        test_ip = "198.51.100.7"
        for ua in (WIN_UA, EDGE_UA, ANDROID_UA, WECHAT_UA, IOS_UA):
            assert (
                client.get("/api/config", headers={"User-Agent": ua, "X-Real-IP": test_ip}).status_code
                == 200
            )
        assert client.get("/api/config", headers={"User-Agent": "curl/8.23.0"}).status_code == 200

        data = client.get("/api/admin/overview?days=7").json()
        labels = {d["label"]: d for d in data["devices"]}
        assert "Windows" in labels
        assert "Android 16 · 23127PN0CC" in labels
        assert "iPhone · iOS 17.5" in labels
        # 同一 IP 下：Windows（Firefox+Edge）、安卓（Chrome+微信）、iPhone 共 3 台设备
        same_ip = [d for d in data["devices"] if test_ip in d["ips"]]
        assert len(same_ip) == 3, [d["label"] for d in same_ip]
        by_label = {d["label"]: d for d in same_ip}
        win = by_label["Windows"]
        assert win["requests"] == 2 and set(win["browsers"]) == {"Firefox 162", "Edge 159"}
        android = by_label["Android 16 · 23127PN0CC"]
        assert android["requests"] == 2
        assert set(android["browsers"]) == {"Chrome 150", "微信内置浏览器 8.0.50"}
        assert data["summary"]["devices_window"] >= 3
        assert data["summary"]["requests_today"] >= 6
        assert len(data["daily"]) == 7
        assert data["daily"][-1]["date"] == data["today"]
        scripts = [d for d in data["devices"] if d["kind"] == "script"]
        assert scripts, "curl 请求应记录为脚本"

        # 7) 改密：旧票据立刻失效，当前会话拿到新票
        assert client.post(
            "/api/admin/password", json={"current_password": "wrong-old", "new_password": "NewPass-2027"}
        ).status_code == 403
        changed = client.post(
            "/api/admin/password",
            json={"current_password": ADMIN_PWD, "new_password": "NewPass-2027"},
        )
        assert changed.status_code == 200, changed.text
        new_token = changed.cookies.get(security.ADMIN_COOKIE_NAME)
        assert new_token and new_token != token
        assert client.get("/api/admin/overview").status_code == 200
        with TestClient(app, cookies={security.ADMIN_COOKIE_NAME: token}) as stale:
            assert stale.get("/api/admin/overview").status_code == 401
        assert client.post(
            "/api/admin/login", json={"username": ADMIN_USER, "password": ADMIN_PWD}
        ).status_code == 401
        assert client.post(
            "/api/admin/login", json={"username": ADMIN_USER, "password": "NewPass-2027"}
        ).status_code == 200

        # 8) 登出后立刻失效
        assert client.post("/api/admin/logout").status_code == 200
        assert client.get("/api/admin/overview").status_code == 401
    finally:
        # 9) 清理，避免影响其它测试
        with SessionLocal() as db:
            security.clear_admin(db)
            security.clear_pin(db)
        security.clear_fails("admin:testclient")
        client.post("/api/auth/logout")
    assert client.get("/api/admin/status").json()["configured"] is False
