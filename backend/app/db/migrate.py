"""SQLite 轻量结构迁移。

`create_all` 只建新表：不会给已存在的表补列，也不会补索引。
项目仍在快速迭代期，上 Alembic 的成本大于收益，所以用一份显式的清单：
每次启动检查一次，缺列就 `ALTER TABLE ADD COLUMN`，缺索引就 `CREATE INDEX`。

约束：只增不改。不删列、不改类型、不删索引，所以这里永远不会丢数据。
新增列必须在模型里可空（或有默认值）。
"""

from __future__ import annotations

from sqlalchemy import Engine, inspect, text

# 新增列：表名 -> {列名: SQLite 类型}
# 多租户：归属列一律可空。NULL 的语义按表分两类：
#   - 个人表（user_id）：NULL = 管理员/历史数据，普通账号看不到；
#   - 共享内容表（owner_id）：NULL = 管理员导入的全局内容，所有账号可见。
# 历史数据保持 NULL，正好实现"现有题目/知识点归管理员、全局共享"。
_OWNED_TABLES = (
    "review_items", "review_logs", "study_sessions", "plans", "plan_tasks",
    "practice_sessions", "practice_items", "code_submissions", "mistakes",
    "exams", "exam_questions", "notes", "attachments", "ai_threads",
    "ai_messages", "ai_usage_logs", "vocab_progress", "vocab_review_logs",
    "vocab_mistakes", "vocab_ai_notes",
)
_SHARED_TABLES = ("questions", "vocab_books", "vocab_words", "ai_custom_models", "study_materials")

# 先铺归属列，再把历史遗留的补列合并进去（同一张表不能写成两个键）。
ADDED_COLUMNS: dict[str, dict[str, str]] = {
    **{t: {"user_id": "INTEGER"} for t in _OWNED_TABLES},
    **{t: {"owner_id": "INTEGER"} for t in _SHARED_TABLES},
}

def _merge(table: str, cols: dict[str, str]) -> None:
    ADDED_COLUMNS.setdefault(table, {}).update(cols)


# plan_tasks 的历史补列
_merge("plan_tasks", {"completed_at": "DATETIME", "timer_started_at": "DATETIME"})
# 模考要按科目聚合"上次同科目考了多少"，而 S1 建模时漏了这个字段。
# SQLite 的 ADD COLUMN 带不了外键约束，旧库这一列就是裸 INTEGER，
# 建新库时仍由模型里的 ForeignKey 建出完整约束。
_merge("exams", {"subject_id": "INTEGER"})
# 多模型 AI 模块：会话挂接题目/错题快照，消息带结构化摘要
_merge(
    "ai_threads",
    {
        "kind": "VARCHAR(16) DEFAULT 'solve'",
        "question_id": "INTEGER",
        "mistake_id": "INTEGER",
        "model_id": "VARCHAR(64)",
        "context": "JSON",
    },
)
_merge("ai_messages", {"meta": "JSON"})
# 历年真题资料库（v3）：questions 只增 5 个可空列，存量题保持 NULL（未标注来源）
_merge(
    "questions",
    {
        "source_type": "VARCHAR(16)",
        "paper_id": "INTEGER",
        "source_year": "INTEGER",
        "norm_hash": "VARCHAR(64)",
        "simhash": "INTEGER",
    },
)

# 新增索引：表名 -> {索引名: (列, ...)}
ADDED_INDEXES: dict[str, dict[str, tuple[str, ...]]] = {
    # 统计口径改为按 ended_at 归属后补的索引
    "study_sessions": {"idx_study_ended": ("ended_at", "subject_id")},
    # 多租户：归属列索引（模型里 Mapped index=True 只对新库生效，旧库在此补）
    **{
        t: {f"idx_{t}_uid": ("user_id",)}
        for t in _OWNED_TABLES
    },
    **{
        t: {f"idx_{t}_owner": ("owner_id",)}
        for t in _SHARED_TABLES
    },
    # 历年真题资料库：新增来源/查重列的索引（旧库补建）
    "questions": {
        "idx_q_source": ("source_type", "source_year"),
        "idx_q_paper": ("paper_id",),
        "idx_q_normhash": ("norm_hash",),
        "idx_q_simhash": ("simhash",),
    },
}


def ensure_schema(engine: Engine) -> list[str]:
    """返回本次实际补上的列/索引，便于启动日志核对。"""
    done: list[str] = []
    try:
        insp = inspect(engine)
        tables = set(insp.get_table_names())
    except Exception:  # pragma: no cover - 库不可用时交给上层报错
        return done

    with engine.begin() as conn:
        for table, columns in ADDED_COLUMNS.items():
            if table not in tables:
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            for name, ddl_type in columns.items():
                if name in have:
                    continue
                conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {ddl_type}'))
                done.append(f"{table}.{name}")

        for table, indexes in ADDED_INDEXES.items():
            if table not in tables:
                continue
            have_idx = {i["name"] for i in insp.get_indexes(table)}
            for name, cols in indexes.items():
                if name in have_idx:
                    continue
                joined = ", ".join(f'"{c}"' for c in cols)
                conn.execute(text(f'CREATE INDEX IF NOT EXISTS "{name}" ON "{table}" ({joined})'))
                done.append(name)
    done.extend(_rebuild_multi_tenant_uniques(engine))
    return done


# 多租户唯一约束重建：旧库的错题/复习项是"全局唯一"，导致两个账号
# 无法收藏同一道共享题、复习同一知识点。SQLite 无法 ALTER 删除约束，
# 只能建新表 -> 拷贝全量数据 -> 换名。全程在事务内，任何一步失败都回滚，
# 不丢一行数据。检测依据是原建表 SQL 里有没有旧的单列 UNIQUE，故可重复执行。
_REBUILD_SPECS = (
    {
        "table": "mistakes",
        "old_marker": "UNIQUE (question_id)",
        "cols": (
            "id", "question_id", "subject_id", "node_id", "last_wrong_answer",
            "error_reason", "status", "wrong_count", "first_wrong_at",
            "last_wrong_at", "resolved_at", "note", "user_id",
        ),
        "unique": ("user_id", "question_id"),
        "indexes": (
            ('idx_mistake_status', ("status", "subject_id", "last_wrong_at")),
        ),
        "fks": (
            ("question_id", "questions", "id", "CASCADE"),
            ("subject_id", "subjects", "id", "CASCADE"),
            ("node_id", "knowledge_nodes", "id", "SET NULL"),
        ),
    },
    {
        "table": "review_items",
        "old_marker": "uq_review_ref UNIQUE (item_type, ref_id)",
        "cols": (
            "id", "item_type", "ref_id", "subject_id", "ease", "interval_days",
            "reps", "lapses", "due_at", "last_rating", "last_reviewed_at",
            "state", "created_at", "user_id",
        ),
        "unique": ("user_id", "item_type", "ref_id"),
        "indexes": (
            ('idx_review_due', ("due_at", "subject_id")),
        ),
        "fks": (
            ("subject_id", "subjects", "id", "CASCADE"),
        ),
    },
)


def _rebuild_multi_tenant_uniques(engine: Engine) -> list[str]:
    done: list[str] = []
    try:
        insp = inspect(engine)
        names = set(insp.get_table_names())
    except Exception:  # pragma: no cover
        return done

    for spec in _REBUILD_SPECS:
        table = spec["table"]
        if table not in names:
            continue
        have = {c["name"] for c in insp.get_columns(table)}
        if "user_id" not in have:
            continue  # 补列阶段还没跑，下一轮再处理
        with engine.connect() as c:
            ddl = c.execute(
                text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:t"), {"t": table}
            ).scalar()
        if not ddl or spec["old_marker"] not in ddl:
            continue  # 已是复合唯一结构（新库或已迁移）

        # 用原表的真实列类型拼建表语句，绝不硬编码猜测
        types = {c["name"]: str(c["type"]) for c in insp.get_columns(table)}
        col_defs = [
            f'"{col}" {types.get(col, "TEXT")}' + (" PRIMARY KEY" if col == "id" else "")
            for col in spec["cols"]
        ]
        uq_cols = ", ".join(f'"{c}"' for c in spec["unique"])
        fk_defs = [
            f'FOREIGN KEY("{col}") REFERENCES {ref}({rc}) ON DELETE {act}'
            for col, ref, rc, act in spec["fks"]
        ]
        create_sql = (
            f'CREATE TABLE "{table}_new" (\n  '
            + ",\n  ".join(col_defs + [f"UNIQUE ({uq_cols})", *fk_defs])
            + "\n)"
        )
        cols = ", ".join(f'"{c}"' for c in spec["cols"])
        try:
            with engine.begin() as conn:
                conn.execute(text("PRAGMA foreign_keys=OFF"))
                conn.execute(text(f'DROP TABLE IF EXISTS "{table}_new"'))
                conn.execute(text(create_sql))
                conn.execute(text(f'INSERT INTO "{table}_new" ({cols}) SELECT {cols} FROM "{table}"'))
                conn.execute(text(f'DROP TABLE "{table}"'))
                conn.execute(text(f'ALTER TABLE "{table}_new" RENAME TO "{table}"'))
                for idx_name, idx_cols in spec["indexes"]:
                    joined = ", ".join(f'"{c}"' for c in idx_cols)
                    conn.execute(text(f'CREATE INDEX "{idx_name}" ON "{table}" ({joined})'))
            done.append(f"{table}.composite_unique_rebuilt")
        except Exception as exc:  # pragma: no cover
            print(f"[migrate] {table} 唯一约束重建失败：{exc}")
    return done
