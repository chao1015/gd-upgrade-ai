"""忘记访问口令时用：清掉口令，恢复免口令状态。

用法：在 backend 目录下运行  python scripts/reset_pin.py
（也可以在项目根目录用  python backend/scripts/reset_pin.py）
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import security  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.seed import init_db  # noqa: E402


def main() -> int:
    init_db()
    with SessionLocal() as db:
        changed = security.enabled()
        security.clear_pin(db)

    if changed:
        print("已清除访问口令。所有已登录设备的票据同时失效。")
    else:
        print("当前没有设置访问口令，无需清除。")
    print("重启服务后生效；之后可在网页「设置 → 访问口令」重新设置。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
