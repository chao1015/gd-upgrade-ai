"""回填存量题库的归一化查重指纹（norm_hash / simhash）。

启动时会自动执行（幂等，只补空值）；本脚本用于手工补跑或核对：

    python scripts/backfill_question_hashes.py

不修改题干/其他字段，只写 `questions.norm_hash` 与 `questions.simhash`。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import engine  # noqa: E402
from app.services.question_dedupe import backfill_question_hashes  # noqa: E402


def main() -> int:
    n = backfill_question_hashes(engine)
    print(f"已回填 {n} 道题的 norm_hash / simhash（重复执行不会重复更新）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
