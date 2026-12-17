"""资料库应用审计日志（JSON Lines）。

记录原始文件上传/预览/下载、试卷编辑/归档/软删等关键动作，供
`GET /api/exam-bank/papers/{id}/audit` 按卷导出审计时间线。
只追加、不提供删除；写日志失败绝不影响业务请求。
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import settings

_lock = threading.Lock()


def _log_path() -> Path:
    return Path(settings.exam_audit_log)


def log_event(
    action: str,
    paper_id: int | None,
    *,
    actor_id: int | None = None,
    actor_name: str | None = None,
    ip: str | None = None,
    **extra: Any,
) -> None:
    record = {
        "at": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "paper_id": paper_id,
        "actor_id": actor_id,
        "actor_name": actor_name,
        "ip": ip,
        **extra,
    }
    try:
        path = _log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, default=str)
        with _lock, path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:  # noqa: BLE001 - 审计失败不阻断业务
        pass


def list_events(paper_id: int | None = None) -> list[dict[str, Any]]:
    """读取审计事件（按写入顺序）；paper_id 给定时只返回该卷事件。"""
    path = _log_path()
    if not path.is_file():
        return []
    events: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if paper_id is not None and item.get("paper_id") != paper_id:
                    continue
                events.append(item)
    except OSError:
        return []
    return events
