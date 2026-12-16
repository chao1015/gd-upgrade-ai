from __future__ import annotations

import io
import socket
import time

import httpx
import segno
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.config import BACKUP_DIR, FRONTEND_DIST, settings
from app.db.session import get_db
from app.schemas.system import AIProbeOut, ConfigOut, ConfigUpdate
from app.services import ai as ai_service
from app.services import backup, config_service
from app.utils.code_runner import gcc_available

router = APIRouter(tags=["system"])


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}****{key[-4:]}"


def _ai_view() -> dict:
    models = ai_service.get_models()
    configured = [m for m in models if m.configured]
    primary = configured[0] if configured else (models[0] if models else None)
    return {
        "provider": primary.provider if primary else settings.ai_provider,
        "base_url": primary.base_url if primary else settings.ai_base_url,
        "model": primary.model if primary else settings.ai_model,
        "has_key": bool(configured),
        "key_masked": _mask(primary.api_key) if primary else "",
        "temperature": settings.ai_temperature,
        "model_count": len(models),
        "configured_count": len(configured),
    }


def _config_out(db: Session) -> ConfigOut:
    return ConfigOut(
        exam=config_service.get_section(db, "exam"),
        goal=config_service.get_section(db, "goal"),
        grading=config_service.get_section(db, "grading"),
        ai=_ai_view(),
    )


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "db": "ok" if db_ok else "error",
        "version": settings.version,
        "gcc": gcc_available(),
        "frontend_built": FRONTEND_DIST.exists(),
        "ai_configured": ai_service.is_configured(),
    }


def _lan_ip() -> str:
    """取本机在局域网里的地址：连一个外网地址但不发数据，只看路由选了哪张网卡。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


@router.get("/system/lan")
def lan_info(request: Request) -> dict:
    port = request.url.port or settings.port
    ip = _lan_ip()
    reachable = not ip.startswith("127.")
    return {
        "lan_ip": ip,
        "port": port,
        "url": f"http://{ip}:{port}/" if reachable else "",
        "reachable": reachable,
    }


@router.get("/system/qr")
def qr(text: str) -> Response:
    """把访问地址画成二维码，省得在手机上手敲 IP。"""
    if not text or len(text) > 300:
        raise HTTPException(400, "内容长度不合法")
    if not text.startswith(("http://", "https://")):
        raise HTTPException(400, "只支持 http/https 链接")
    # 必须走 save(kind="svg")：svg_inline 省略 xmlns，作为 <img> 独立资源会解析失败
    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="svg", scale=4, border=2, dark="#1a1a1a")
    return Response(
        content=buf.getvalue(),
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/config", response_model=ConfigOut)
def get_config(db: Session = Depends(get_db)) -> ConfigOut:
    return _config_out(db)


@router.put("/config", response_model=ConfigOut)
def update_config(payload: ConfigUpdate, db: Session = Depends(get_db)) -> ConfigOut:
    if payload.exam is not None:
        config_service.update_section(db, "exam", payload.exam)
    if payload.goal is not None:
        config_service.update_section(db, "goal", payload.goal)
    if payload.grading is not None:
        tenancy.require_admin()  # 判分策略全局生效，只有管理员能改
        config_service.update_section(db, "grading", payload.grading)
    if payload.ai is not None:
        raise HTTPException(
            400,
            "AI 的地址与密钥请改 backend/.env 后重启服务，接口不接收密钥，避免出现在日志与前端请求里",
        )
    return _config_out(db)


@router.post("/config/ai/probe", response_model=AIProbeOut)
def probe_ai() -> AIProbeOut:
    models = ai_service.get_models()
    configured = [m for m in models if m.configured]
    if not configured:
        return AIProbeOut(ok=False, model=settings.ai_model, latency_ms=0, message="未配置 AI_API_KEY")
    spec = configured[0]
    url = spec.base_url.rstrip("/") + "/models"
    started = time.perf_counter()
    try:
        resp = httpx.get(
            url,
            headers={"Authorization": f"Bearer {spec.api_key}"},
            timeout=15,
        )
        latency = int((time.perf_counter() - started) * 1000)
        if resp.status_code >= 400:
            return AIProbeOut(
                ok=False,
                model=spec.model,
                latency_ms=latency,
                message=f"HTTP {resp.status_code}: {resp.text[:200]}",
            )
        return AIProbeOut(
            ok=True, model=spec.model, latency_ms=latency, message="连接正常"
        )
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - started) * 1000)
        return AIProbeOut(ok=False, model=spec.model, latency_ms=latency, message=str(exc)[:200])


# ---------------------------------------------------------------- 备份


@router.get("/system/backups")
def list_backups() -> dict:
    tenancy.require_admin()  # 备份含全库用户数据，仅管理员可见
    return {
        "dir": "backend/data/backups",
        "auto_keep": backup.KEEP_AUTO,
        "manual_keep": backup.KEEP_MANUAL,
        "items": backup.list_snapshots(),
    }


@router.post("/system/backup")
def create_backup() -> dict:
    tenancy.require_admin()
    return backup.create("manual")


@router.get("/system/backups/{name}")
def download_backup(name: str) -> FileResponse:
    tenancy.require_admin()
    path = backup.resolve(name)
    if path is None:
        raise HTTPException(404, "备份不存在")
    return FileResponse(
        path, filename=name, media_type="application/octet-stream"
    )
