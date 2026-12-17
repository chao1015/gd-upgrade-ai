"""阅读训练 · 导入预览工具（只读，不写任何数据库）。

用途：把原始文章 JSON 转成内部结构化格式，跑本地词形匹配，输出
「预览 + 匹配报告」，供管理员在正式导入前审核。本脚本：
- 只调用 reading_service.preview_articles（纯只读，不 commit、不写表）；
- 建议指向本地/隔离库副本：DATABASE_URL=sqlite:///data/local_copy.db；
- 即使误指向生产库也不会写入，但为安全仍然建议用副本。

用法：
  DATABASE_URL=sqlite:///data/local_copy.db \
    python scripts/reading_import_preview.py articles.json -o report.json

articles.json 可为：
  1) 文章对象数组：[{title, no, topic, difficulty, paragraphs:[...], ...}, ...]
  2) 单个对象：{"articles": [ ... ]}

原始字段名兼容中英文（title/标题、paragraphs/正文/body/content 等）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

# 允许直接 python scripts/xxx.py 运行
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import tenancy  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services import reading_service as svc  # noqa: E402


def load_articles(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        arts = data.get("articles")
        if isinstance(arts, list):
            return arts
    raise ValueError("JSON 顶层必须是文章数组，或含 articles 数组的对象")


def main() -> int:
    ap = argparse.ArgumentParser(description="阅读文章导入预览（只读，不写库）")
    ap.add_argument("input", help="原始文章 JSON 文件")
    ap.add_argument("-o", "--output", default="reading_preview_report.json", help="报告输出路径")
    ap.add_argument("--book-id", type=int, default=None, help="词书 id（默认取「广东专升本考纲词汇」）")
    args = ap.parse_args()

    db_url = os.environ.get("DATABASE_URL", "")
    print(f"[info] DATABASE_URL={db_url or '(默认配置)'}")

    articles = load_articles(args.input)
    print(f"[info] 读入 {len(articles)} 篇原始文章")

    with tenancy.as_admin():
        with SessionLocal() as db:
            result = svc.preview_articles(db, articles, args.book_id)

    # 汇总
    dups = sum(1 for it in result["items"] if it.get("duplicate"))
    errors = sum(1 for it in result["items"] if it.get("error"))
    total_confirmed = sum(
        (it.get("match_report") or {}).get("confirmed_word_count", 0)
        for it in result["items"]
    )
    total_pending = sum(
        (it.get("match_report") or {}).get("pending_count", 0)
        for it in result["items"]
    )
    total_unmatched = sum(
        (it.get("match_report") or {}).get("unmatched_count", 0)
        for it in result["items"]
    )

    report = {
        "book_id": result["book_id"],
        "book_name": result["book_name"],
        "dictionary_size": result["dictionary_size"],
        "article_count": result["count"],
        "duplicate_count": dups,
        "error_count": errors,
        "total_confirmed_word_count": total_confirmed,
        "total_pending_count": total_pending,
        "total_unmatched_count": total_unmatched,
        "warning": "本报告为只读预览，未写入任何数据库；正式导入需管理员确认后另行执行。",
        "items": result["items"],
    }
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"[done] 报告已写入 {args.output}")
    print(f"  词书: {result['book_name']} ({result['dictionary_size']} 词)")
    print(f"  文章: {result['count']} 篇（重复 {dups}，错误 {errors}）")
    print(f"  确认关联词: {total_confirmed}，待审核: {total_pending}，未匹配出现: {total_unmatched}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
