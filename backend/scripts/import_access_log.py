"""把已有的 Nginx 访问日志导入 access_logs，让「访问统计」页一上线就有历史数据。

用法（只导一次即可，重复执行会自动跳过相同记录）：
    python scripts/import_access_log.py /var/log/nginx/access.log
    docker compose exec -T app python scripts/import_access_log.py - < /var/log/nginx/access.log

只读取 Nginx 标准 combined 格式，跳过 /api/health 探活记录。
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.time import ensure_utc  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import AccessLog  # noqa: E402
from app.seed import init_db  # noqa: E402
from app.services.access_stats import device_id  # noqa: E402

_LINE = re.compile(
    r'^(\S+) \S+ \S+ \[([^\]]+)\] "(\S+) ([^"]*?) [^"]*" (\d{3}) \S+ "[^"]*" "([^"]*)"'
)


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 1
    src = args[0]
    stream = sys.stdin if src == "-" else open(src, encoding="utf-8", errors="replace")

    init_db()

    with SessionLocal() as db:
        existing = set()
        for ts, ip, path in db.execute(select(AccessLog.ts, AccessLog.ip, AccessLog.path)):
            existing.add((ensure_utc(ts).isoformat(timespec="seconds"), ip, path))

        added = skipped = bad = 0
        for line in stream:
            m = _LINE.match(line.strip())
            if not m:
                continue
            ip, when, method, path, status, ua = m.groups()
            if method != "GET" or path.startswith("/api/health"):
                skipped += 1
                continue
            try:
                dt = datetime.strptime(when, "%d/%b/%Y:%H:%M:%S %z").astimezone(timezone.utc)
            except ValueError:
                bad += 1
                continue
            key = (dt.isoformat(timespec="seconds"), ip, path)
            if key in existing:
                skipped += 1
                continue
            existing.add(key)
            db.add(
                AccessLog(
                    ts=dt,
                    device_id=device_id(ip, ua),
                    ip=ip,
                    ua=(ua or "")[:400],
                    path=path[:160],
                    status=int(status),
                )
            )
            added += 1
        db.commit()

    if stream is not sys.stdin:
        stream.close()
    print(f"导入完成：新增 {added} 条，跳过 {skipped} 条，无法解析 {bad} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
