"""创建或重置管理员账号（用于 /admin 访问统计页）。

用法（在 backend 目录下）：
    python scripts/set_admin.py admin                # 交互输入密码（推荐）
    python scripts/set_admin.py admin MyPass1234     # 直接指定密码
    python scripts/set_admin.py admin --remove       # 删除管理员账号

Docker 部署环境（在 /opt/zb2027 下）：
    docker compose exec app python scripts/set_admin.py admin
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import security  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.seed import init_db  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 1

    username = args[0].strip()
    init_db()

    with SessionLocal() as db:
        if len(args) > 1 and args[1] == "--remove":
            security.clear_admin(db)
            print(f"已删除管理员账号（{username}）。已登录的管理员会话同时失效。")
            return 0

        if len(args) > 1:
            password = args[1]
        else:
            password = getpass.getpass(f"为管理员 {username} 设置密码（至少 {security.ADMIN_PWD_MIN_LEN} 位）: ")
            confirm = getpass.getpass("再输一次确认: ")
            if password != confirm:
                print("两次输入不一致，已取消。")
                return 1

        try:
            security.set_admin(db, username, password)
        except ValueError as exc:
            print(f"设置失败：{exc}")
            return 1

    print(f"管理员账号已设置：{username}（密码已哈希保存，无法找回；忘记可重新运行本脚本重置）")
    print("登录地址：https://<你的站点>/admin （本机为 http://127.0.0.1:8000/admin）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
