"""数据库快照。

不用 `cp app.db`：WAL 模式下 .db 文件本身可能落后于 .db-wal，
单拷主文件会拿到一个缺最新数据、甚至结构看着正常但内容是旧的状态
（README 里让人连 -wal/-shm 一起拷就是这个原因）。
`sqlite3.Connection.backup()` 会自己处理 WAL，落出来的是一致快照。

策略：启动时如果距上次快照超过 24 小时就自动做一份，自动的留 7 份，
手动的留 20 份。备份失败绝不能让服务起不来，所以所有异常都在这里吞掉。
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from pathlib import Path

from app.core.config import BACKUP_DIR, DATA_DIR, settings

NAME_RE = re.compile(r"^app-\d{8}-\d{6}-(auto|manual)\.db$")
KEEP_AUTO = 7
KEEP_MANUAL = 20
AUTO_INTERVAL_HOURS = 24


def db_path() -> Path | None:
    url = settings.database_url
    if not url.startswith("sqlite:///"):
        return None
    return Path(url[len("sqlite:///") :])


def _snapshots() -> list[Path]:
    if not BACKUP_DIR.exists():
        return []
    return [p for p in BACKUP_DIR.glob("app-*.db") if NAME_RE.match(p.name)]


def list_snapshots() -> list[dict]:
    rows = []
    for p in _snapshots():
        st = p.stat()
        rows.append(
            {
                "name": p.name,
                "size": st.st_size,
                "created_at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                "kind": "manual" if "-manual" in p.name else "auto",
            }
        )
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return rows


def _prune() -> None:
    for kind, keep in (("auto", KEEP_AUTO), ("manual", KEEP_MANUAL)):
        files = sorted(
            [p for p in _snapshots() if f"-{kind}." in p.name],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in files[keep:]:
            try:
                old.unlink()
            except OSError:
                pass


def create(kind: str = "auto") -> dict:
    src_path = db_path()
    if src_path is None:
        return {"ok": False, "message": "当前不是 SQLite 数据库，不做快照"}
    if not src_path.exists():
        return {"ok": False, "message": "数据库文件还不存在"}

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = BACKUP_DIR / f"app-{datetime.now():%Y%m%d-%H%M%S}-{kind}.db"
    if target.exists():
        return {"ok": False, "message": "同一秒内已经备份过一次了"}

    try:
        with sqlite3.connect(str(src_path)) as src, sqlite3.connect(str(target)) as dst:
            src.backup(dst)
    except Exception as exc:  # noqa: BLE001
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "message": f"备份失败：{exc}"}

    _prune()
    return {
        "ok": True,
        "name": target.name,
        "size": target.stat().st_size,
        "message": f"已备份到 data/backups/{target.name}",
    }


def maybe_auto() -> dict | None:
    """距上次自动快照超过一天就补一份。返回 None 表示这次不用做。"""
    # 只给主库做自动备份：测试库、演示库在临时目录里，别把它们的快照
    # 混进用户的 data/backups，那会让人以为自己的数据被备份了
    src = db_path()
    if src is None:
        return None
    try:
        src.resolve().relative_to(DATA_DIR.resolve())
    except ValueError:
        return None

    autos = [p for p in _snapshots() if "-auto." in p.name]
    if autos:
        newest = max(p.stat().st_mtime for p in autos)
        age_hours = (datetime.now().timestamp() - newest) / 3600
        if age_hours < AUTO_INTERVAL_HOURS:
            return None
    result = create("auto")
    return result if result.get("ok") else None


def resolve(name: str) -> Path | None:
    """只认自己生成的文件名，挡掉 ../ 之类的路径穿越。"""
    if not NAME_RE.match(name):
        return None
    path = BACKUP_DIR / name
    return path if path.is_file() else None
