"""数据库迁移（ensure_schema）自动化测试。

在一次性临时 SQLite 文件上构造"旧版"表结构，验证：
- 缺失的归属列/索引被补齐；
- 旧式全局唯一约束被无损重建为按用户复合唯一；
- 数据行数/字段值不变，迁移可重复执行（幂等）。

只操作 tmp_path 下的临时库，不触碰任何正式数据库。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.migrate import ensure_schema


def _old_db(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE subjects (id INTEGER PRIMARY KEY, name VARCHAR(64))"))
        c.execute(text("CREATE TABLE knowledge_nodes (id INTEGER PRIMARY KEY, title VARCHAR(64))"))
        c.execute(text("CREATE TABLE questions (id INTEGER PRIMARY KEY, stem VARCHAR(64))"))
        c.execute(
            text(
                """CREATE TABLE mistakes (
                id INTEGER PRIMARY KEY,
                question_id INTEGER NOT NULL,
                subject_id INTEGER,
                node_id INTEGER,
                last_wrong_answer TEXT,
                error_reason TEXT,
                status VARCHAR(16) DEFAULT 'open',
                wrong_count INTEGER DEFAULT 1,
                first_wrong_at DATETIME,
                last_wrong_at DATETIME,
                resolved_at DATETIME,
                note TEXT,
                UNIQUE (question_id)
            )"""
            )
        )
        c.execute(
            text(
                """CREATE TABLE review_items (
                id INTEGER PRIMARY KEY,
                item_type VARCHAR(16) NOT NULL,
                ref_id INTEGER NOT NULL,
                subject_id INTEGER,
                ease FLOAT DEFAULT 2.5,
                interval_days INTEGER DEFAULT 0,
                reps INTEGER DEFAULT 0,
                lapses INTEGER DEFAULT 0,
                due_at DATETIME,
                last_rating INTEGER,
                last_reviewed_at DATETIME,
                state VARCHAR(16) DEFAULT 'new',
                created_at DATETIME,
                CONSTRAINT uq_review_ref UNIQUE (item_type, ref_id)
            )"""
            )
        )
        c.execute(text("CREATE TABLE plan_tasks (id INTEGER PRIMARY KEY, title TEXT)"))
        c.execute(text("CREATE TABLE ai_threads (id INTEGER PRIMARY KEY, title TEXT)"))
        c.execute(text("CREATE TABLE ai_messages (id INTEGER PRIMARY KEY, content TEXT)"))
        c.execute(text("CREATE TABLE exams (id INTEGER PRIMARY KEY, title TEXT)"))
        c.execute(text("CREATE TABLE study_sessions (id INTEGER PRIMARY KEY, ended_at DATETIME)"))

        # 旧数据（用于验证迁移不丢数据）
        c.execute(text("INSERT INTO subjects (id, name) VALUES (1, '数学')"))
        c.execute(text("INSERT INTO knowledge_nodes (id, title) VALUES (1, '极限')"))
        c.execute(text("INSERT INTO questions (id, stem) VALUES (1, '旧题')"))
        c.execute(
            text(
                "INSERT INTO mistakes (id, question_id, subject_id, node_id, wrong_count) "
                "VALUES (1, 1, 1, 1, 3)"
            )
        )
        c.execute(
            text(
                "INSERT INTO review_items (id, item_type, ref_id, subject_id, reps) "
                "VALUES (1, 'node', 1, 1, 2)"
            )
        )
        c.execute(text("INSERT INTO plan_tasks (id, title) VALUES (1, '旧任务')"))
    return engine


def test_ensure_schema_adds_columns_and_rebuilds_uniques(tmp_path):
    engine = _old_db(tmp_path)

    done = ensure_schema(engine)
    assert "questions.owner_id" in done
    assert "mistakes.user_id" in done
    assert "review_items.user_id" in done
    assert "plan_tasks.completed_at" in done
    assert "mistakes.composite_unique_rebuilt" in done
    assert "review_items.composite_unique_rebuilt" in done

    insp = inspect(engine)
    assert "owner_id" in {c["name"] for c in insp.get_columns("questions")}
    assert "user_id" in {c["name"] for c in insp.get_columns("mistakes")}

    with engine.connect() as c:
        m_ddl = c.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='mistakes'")
        ).scalar()
        r_ddl = c.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='review_items'")
        ).scalar()
    assert 'UNIQUE ("user_id", "question_id")' in m_ddl
    assert "UNIQUE (question_id)" not in m_ddl
    assert 'UNIQUE ("user_id", "item_type", "ref_id")' in r_ddl
    assert "uq_review_ref" not in r_ddl

    # 数据无损
    with engine.connect() as c:
        assert c.execute(text("SELECT wrong_count FROM mistakes WHERE id=1")).scalar() == 3
        assert c.execute(text("SELECT reps FROM review_items WHERE id=1")).scalar() == 2
        assert c.execute(text("SELECT stem FROM questions WHERE id=1")).scalar() == "旧题"

    # 幂等：再跑一次不再重建
    again = ensure_schema(engine)
    assert "mistakes.composite_unique_rebuilt" not in again
    assert "review_items.composite_unique_rebuilt" not in again

    # 新唯一约束生效：不同用户可以收藏同一题，同一用户不能重复
    with engine.begin() as c:
        c.execute(text("INSERT INTO mistakes (id, question_id, subject_id, user_id) VALUES (2, 1, 1, 7)"))
        c.execute(text("INSERT INTO mistakes (id, question_id, subject_id, user_id) VALUES (3, 1, 1, 8)"))
    with pytest.raises(IntegrityError):
        with engine.begin() as c:
            c.execute(text("INSERT INTO mistakes (id, question_id, subject_id, user_id) VALUES (4, 1, 1, 7)"))
