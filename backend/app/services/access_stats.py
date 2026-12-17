"""设备访问统计：把 /api 请求按「设备」聚合，供管理员端的访问统计页使用。

设计取舍：
- 设备指纹 = IP + 设备签名（OS + 机型，不含浏览器）的哈希。同一台设备换浏览器
  （Chrome / Edge / 微信内置浏览器等）仍算同一台设备；同一台设备换网络
  （WiFi↔流量）会算成新设备，这是无登录体系下的固有限制，宁可多算也不引入追踪 Cookie。
- 只有浏览器算「设备」；curl / python 脚本等归为 script，默认不计入设备数。
- 只落库最小字段（时间、指纹、IP、UA、路径、状态码），不含请求体与任何密钥。
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.time import ensure_utc, now_utc
from app.db.session import SessionLocal
from app.models import AccessLog

RETENTION_DAYS = 180
ONLINE_SECONDS = 300  # 5 分钟内有请求就算「在线」

_SCRIPT_RE = re.compile(
    r"curl|wget|python|httpx|aiohttp|go-http-client|okhttp|java/|libwww|jakarta|scrapy"
    r"|headless|bot\b|spider|crawler|uptime|monitor|health",
    re.I,
)
_BROWSER_HINT_RE = re.compile(r"Mozilla/5\.0", re.I)


def _ver(ua: str, pattern: str) -> str:
    m = re.search(pattern, ua)
    return m.group(1) if m else ""


def _browser_name(ua: str, wv: bool = False) -> str:
    if "MicroMessenger/" in ua:
        v = _ver(ua, r"MicroMessenger/([\d.]+)")
        return "微信内置浏览器" + (f" {v}" if v else "")
    if "MQQBrowser/" in ua:
        return "QQ浏览器"
    if re.search(r"\bQQ/", ua):
        return "QQ内置浏览器"
    if re.search(r"EdgA?/|EdgiOS/", ua):
        v = _ver(ua, r"Edg(?:A|iOS)?/([\d.]+)")
        return "Edge" + (f" {v.split('.')[0]}" if v else "")
    if "CriOS/" in ua or "Chrome/" in ua:
        v = _ver(ua, r"(?:CriOS|Chrome)/([\d.]+)")
        if wv:
            return "应用内浏览器"
        return "Chrome" + (f" {v.split('.')[0]}" if v else "")
    if "FxiOS/" in ua or "Firefox/" in ua:
        v = _ver(ua, r"(?:Firefox|FxiOS)/([\d.]+)")
        return "Firefox" + (f" {v.split('.')[0]}" if v else "")
    if "Safari/" in ua:
        v = _ver(ua, r"Version/([\d.]+)")
        return "Safari" + (f" {v.split('.')[0]}" if v else "")
    return "浏览器"


@lru_cache(maxsize=256)
def parse_ua(ua: str | None) -> dict:
    """把 User-Agent 解析成人类可读的「设备标签」。

    返回 {label, kind, browser, os}，其中 kind ∈ phone | tablet | desktop | script。
    """
    ua = (ua or "").strip()
    if not ua:
        return {"label": "未知客户端", "kind": "script", "browser": "", "os": ""}

    if _SCRIPT_RE.search(ua) and not _BROWSER_HINT_RE.search(ua):
        name = ua.split("/")[0][:24] or "script"
        return {"label": f"脚本 · {name}", "kind": "script", "browser": name, "os": "脚本"}
    if not _BROWSER_HINT_RE.search(ua) and not ua.startswith(("Opera/", "Vivaldi/")):
        # 没有 Mozilla/5.0 前缀的基本都是脚本或未知客户端，不计入「设备」
        name = (ua.split("/")[0] if "/" in ua else ua[:20])[:24] or "未知"
        return {"label": f"未知客户端 · {name}", "kind": "script", "browser": name, "os": ""}

    browser = _browser_name(ua, wv="; wv" in ua)

    m = re.search(r"Android\s+([\d.]+)", ua)
    if m:
        ver = m.group(1)
        model = ""
        mm = re.search(r"Android\s+[\d.]+;\s*([^;)]+)", ua)
        if mm:
            model = re.sub(r"\s*Build/.*$", "", mm.group(1)).strip()
            if model.lower() in {"wv", "k", "mobile"} or model.lower().startswith("wv "):
                model = ""
        label = f"Android {ver}" + (f" · {model}" if model else "") + f" · {browser}"
        kind = "phone" if "Mobile" in ua else "tablet"
        return {"label": label, "kind": kind, "browser": browser, "os": f"Android {ver}"}

    if re.search(r"iPhone|iPad|iPod", ua):
        ios_ver = ""
        mv = re.search(r"OS (\d+)[_.](\d+)", ua)
        if mv:
            ios_ver = f"{mv.group(1)}.{mv.group(2)}"
        is_pad = "iPad" in ua
        device = "iPad" if is_pad else ("iPod" if "iPod" in ua else "iPhone")
        label = f"{device} · iOS {ios_ver}".rstrip() + f" · {browser}"
        return {
            "label": label,
            "kind": "tablet" if is_pad else "phone",
            "browser": browser,
            "os": f"iOS {ios_ver}".strip(),
        }

    if "OpenHarmony" in ua or "HarmonyOS" in ua:
        return {"label": f"HarmonyOS · {browser}", "kind": "phone", "browser": browser, "os": "HarmonyOS"}
    if "Windows" in ua:
        return {"label": f"Windows · {browser}", "kind": "desktop", "browser": browser, "os": "Windows"}
    if "Mac OS X" in ua or "Macintosh" in ua:
        return {"label": f"macOS · {browser}", "kind": "desktop", "browser": browser, "os": "macOS"}
    if "CrOS" in ua:
        return {"label": f"ChromeOS · {browser}", "kind": "desktop", "browser": browser, "os": "ChromeOS"}
    if "Linux" in ua:
        return {"label": f"Linux · {browser}", "kind": "desktop", "browser": browser, "os": "Linux"}

    return {"label": f"其他设备 · {browser}", "kind": "desktop", "browser": browser, "os": ""}


def _android_model(ua: str) -> str:
    m = re.search(r"Android\s+[\d.]+;\s*([^;)]+)", ua)
    if not m:
        return ""
    model = re.sub(r"\s*Build/.*$", "", m.group(1)).strip()
    if model.lower() in {"wv", "k", "mobile"} or model.lower().startswith("wv "):
        return ""
    return model


def device_signature(ua: str | None) -> str:
    """设备签名：只认设备本身（平台 + 机型），刻意忽略浏览器与浏览器版本。

    这样同一台设备用 Chrome、Edge 或应用内浏览器打开，得到的签名一致，合并为一个访客。
    脚本/未知客户端仍按完整 UA 区分，避免把不同工具混为一谈。
    """
    ua = (ua or "").strip()
    info = parse_ua(ua)
    if info["kind"] == "script":
        return f"script|{ua}"
    if re.search(r"Android\s+[\d.]+", ua):
        return f"android|{_android_model(ua) or info['kind']}"
    if re.search(r"iPhone|iPad|iPod", ua):
        device = "iPad" if "iPad" in ua else ("iPod" if "iPod" in ua else "iPhone")
        return f"ios|{device}"
    if "OpenHarmony" in ua or "HarmonyOS" in ua:
        return "harmony"
    if "Windows" in ua:
        return "windows"
    if "Mac OS X" in ua or "Macintosh" in ua:
        return "macos"
    if "CrOS" in ua:
        return "chromeos"
    if "Linux" in ua:
        return "linux"
    return f"other|{info['kind']}"


def device_label(ua: str | None) -> str:
    """设备列表里的标题：只显示设备信息，不再带浏览器（浏览器在 browsers 字段单独列）。"""
    ua = (ua or "").strip()
    info = parse_ua(ua)
    if info["kind"] == "script":
        return info["label"]
    m = re.search(r"Android\s+([\d.]+)", ua)
    if m:
        model = _android_model(ua)
        return f"Android {m.group(1)}" + (f" · {model}" if model else "")
    if re.search(r"iPhone|iPad|iPod", ua):
        ios_ver = ""
        mv = re.search(r"OS (\d+)[_.](\d+)", ua)
        if mv:
            ios_ver = f"{mv.group(1)}.{mv.group(2)}"
        device = "iPad" if "iPad" in ua else ("iPod" if "iPod" in ua else "iPhone")
        return f"{device} · iOS {ios_ver}".rstrip()
    if "OpenHarmony" in ua or "HarmonyOS" in ua:
        return "HarmonyOS"
    if "Windows" in ua:
        return "Windows"
    if "Mac OS X" in ua or "Macintosh" in ua:
        return "macOS"
    if "CrOS" in ua:
        return "ChromeOS"
    if "Linux" in ua:
        return "Linux"
    return "其他设备"


def device_id(ip: str | None, ua: str | None) -> str:
    raw = f"{ip or ''}|{device_signature(ua)}".encode("utf-8", "ignore")
    return hashlib.sha1(raw).hexdigest()[:12]


def ip_of(request) -> str:  # noqa: ANN001
    """Nginx 反代后真实来源在 X-Real-IP / X-Forwarded-For 里，取不到退回 socket 地址。"""
    for header in ("x-real-ip", "cf-connecting-ip"):
        value = request.headers.get(header)
        if value:
            return value.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def record(path: str, status: int, ip: str | None, ua: str | None, ts: datetime | None = None) -> None:
    """写一条访问流水。独立会话，失败由调用方吞掉，绝不影响正常请求。"""
    ua_s = (ua or "")[:400]
    ip_s = (ip or "")[:64]
    with SessionLocal() as db:
        db.add(
            AccessLog(
                ts=ts or now_utc(),
                device_id=device_id(ip_s, ua_s),
                ip=ip_s,
                ua=ua_s,
                path=(path or "")[:160],
                status=int(status),
            )
        )
        db.commit()


def purge_old(days: int = RETENTION_DAYS) -> int:
    cutoff = now_utc() - timedelta(days=days)
    with SessionLocal() as db:
        res = db.execute(delete(AccessLog).where(AccessLog.ts < cutoff))
        db.commit()
        return int(res.rowcount or 0)


def overview(db: Session, days: int = 7, now: datetime | None = None) -> dict:
    """聚合窗口内（含今天）的设备与请求统计。"""
    now = ensure_utc(now) if now else now_utc()
    local_tz = datetime.now().astimezone().tzinfo
    today: date = now.astimezone(local_tz).date()
    start_day = today - timedelta(days=days - 1)
    start_utc = datetime.combine(start_day, time.min, tzinfo=local_tz).astimezone(timezone.utc)

    rows = db.execute(
        select(
            AccessLog.ts,
            AccessLog.device_id,
            AccessLog.ip,
            AccessLog.ua,
            AccessLog.status,
        )
        .where(AccessLog.ts >= start_utc)
        .order_by(AccessLog.ts)
    ).all()

    daily: dict[date, dict] = {
        start_day + timedelta(days=i): {"devices": set(), "requests": 0} for i in range(days)
    }
    agg: dict[str, dict] = {}
    requests_today = 0
    blocked_today = 0

    for ts, _stored_did, ip, ua, status in rows:
        ts = ensure_utc(ts)
        day = ts.astimezone(local_tz).date()
        info = parse_ua(ua)
        is_script = info["kind"] == "script"
        # 用「IP + 设备签名」重新归并，历史流水同样按设备合并，无需迁移旧数据
        did = device_id(ip, ua)
        if day in daily:
            daily[day]["requests"] += 1
            if not is_script:
                daily[day]["devices"].add(did)
        if day == today:
            requests_today += 1
            if status in (401, 403, 429):
                blocked_today += 1

        d = agg.setdefault(
            did,
            {
                "device_id": did,
                "ua": ua or "",
                "label": device_label(ua),
                "browsers": {},
                "ips": {},
                "requests": 0,
                "days": set(),
                "first": ts,
                "last": ts,
                "info": info,
            },
        )
        if info["browser"]:
            d["browsers"][info["browser"]] = d["browsers"].get(info["browser"], 0) + 1
        d["ips"][ip] = d["ips"].get(ip, 0) + 1
        d["requests"] += 1
        d["days"].add(day)
        if ts < d["first"]:
            d["first"] = ts
        if ts > d["last"]:
            d["last"] = ts

    devices = []
    for d in agg.values():
        info = d["info"]
        age = (now - d["last"]).total_seconds()
        browsers = sorted(d["browsers"], key=lambda k: (-d["browsers"][k], k))
        devices.append(
            {
                "device_id": d["device_id"],
                "label": d["label"],
                "kind": info["kind"],
                "browser": " / ".join(browsers),
                "browsers": browsers,
                "os": info["os"],
                "ips": sorted(d["ips"], key=lambda k: -d["ips"][k])[:5],
                "requests": d["requests"],
                "days": len(d["days"]),
                "first_seen": d["first"].isoformat(),
                "last_seen": d["last"].isoformat(),
                "online": age <= ONLINE_SECONDS,
                "last_seen_ago": int(max(0, age)),
            }
        )
    devices.sort(key=lambda x: x["last_seen"], reverse=True)

    browser_devices = [d for d in devices if d["kind"] != "script"]
    today_bucket = daily[today]
    return {
        "days": days,
        "today": today.isoformat(),
        "generated_at": now.isoformat(),
        "summary": {
            "devices_today": len(today_bucket["devices"]),
            "devices_window": len(browser_devices),
            "requests_today": requests_today,
            "active_last_hour": sum(
                1 for d in browser_devices if d["last_seen_ago"] <= 3600
            ),
            "online": sum(1 for d in browser_devices if d["online"]),
            "blocked_today": blocked_today,
        },
        "daily": [
            {
                "date": day.isoformat(),
                "devices": len(v["devices"]),
                "requests": v["requests"],
            }
            for day, v in sorted(daily.items())
        ],
        "devices": devices,
    }
