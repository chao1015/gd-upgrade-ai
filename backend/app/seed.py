from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.migrate import ensure_schema
from app.db.session import engine
from app.models import AppConfig, Subject

# 2027 年广东普通专升本（省考试院 粤招办普〔2026〕48号，2026-11-25 印发）
EXAM_DATE = "2027-03-27"
DEFAULT_SUBJECTS = [
    # name, code, color, 卷面满分, 考试时长(分钟), 权重
    ("政治理论", "politics", "red", 100, 120, 1.0),
    ("英语", "english", "blue", 100, 120, 1.0),
    ("高等数学", "math", "amber", 100, 120, 1.2),
    ("计算机基础与程序设计", "cs", "teal", 200, 150, 1.5),
]

DEFAULT_CONFIG = {
    "exam": {
        "date": EXAM_DATE,
        "name": "2027 年广东省普通专升本",
        "total_score": 500,
        "source": "广东省教育考试院《广东省2027年普通高等学校专升本招生工作规定》（粤招办普〔2026〕48号）",
        "note": "考试日期与科目以官方文件为准，可在此修改",
    },
    "goal": {
        "daily_minutes_weekday": 180,
        "daily_minutes_weekend": 300,
        "target_school": "",
    },
    "grading": {
        "multiple_mode": "strict",  # strict 全对得分 / partial 漏选半分
        "fill_ignore_case": True,
        "fill_ignore_space": True,
    },
}


def create_all() -> None:
    Base.metadata.create_all(bind=engine)
    # 已有库缺新列时补上（create_all 只管新表）
    added = ensure_schema(engine)
    if added:
        print(f"[db] 已补列与索引: {', '.join(added)}")
    # 历年真题资料库：回填存量题目的归一化查重指纹（只补空值、幂等；失败不阻塞启动）
    try:
        from app.services.question_dedupe import backfill_question_hashes

        n = backfill_question_hashes(engine)
        if n:
            print(f"[db] 已回填题目归一化指纹: {n} 条")
    except Exception as exc:  # noqa: BLE001
        print(f"[db] 题目指纹回填失败（不影响启动）：{exc}")


def seed_if_empty(db: Session) -> None:
    has_subject = db.scalar(select(Subject.id).limit(1))
    if not has_subject:
        for idx, (name, code, color, full, minutes, weight) in enumerate(DEFAULT_SUBJECTS):
            db.add(
                Subject(
                    name=name,
                    code=code,
                    color=color,
                    full_score=full,
                    exam_duration_min=minutes,
                    exam_weight=weight,
                    sort_order=idx,
                    note="由系统按 2027 年广东普通专升本统考科目预置，可在科目设置中修改",
                )
            )
    for key, value in DEFAULT_CONFIG.items():
        if not db.get(AppConfig, key):
            db.add(AppConfig(key=key, value=value))
    db.commit()


def init_db() -> None:
    create_all()
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        seed_if_empty(db)
