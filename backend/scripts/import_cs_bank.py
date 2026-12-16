# -*- coding: utf-8 -*-
"""把计算机科题库（cs_bank.csv）导入到科目「计算机基础与程序设计」。

复用后台导入通道的同一套逻辑：
  - app.utils.question_import.parse  解析 + 题型归一 + 逐行报错
  - app.api.v1.questions._ingest     写入 + stem_hash 去重
  - app.api.v1.questions._resolve_node  知识点（按标题精确匹配）

走直连数据库是因为后台开着访问口令，脚本拿不到会话；走库里反而更稳，
出错能逐行统计，不至于半截数据落库。

用法：python scripts/import_cs_bank.py <csv路径>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.api.v1.questions import _ingest, _resolve_node  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import KnowledgeNode, Subject  # noqa: E402
from app.utils import question_import  # noqa: E402

SUBJECT_NAME = "计算机基础与程序设计"

# 三本教材 → 一级知识点，下面挂二级（章节）
TREE = {
    "计算机2000题": [
        "刷题1 程序设计与C语言", "刷题2 数据的存储与运算", "刷题3 顺序程序设计",
        "刷题4 选择结构程序设计", "刷题5 循环结构程序设计", "刷题6 利用数组处理批量数据",
        "刷题7 用函数实现模块化程序设计", "刷题8 善于使用指针",
        "刷题9 使用结构体类型处理组合数据", "刷题10 利用文件保存数据",
        "刷题11 数据结构绪论", "刷题12 线性表", "刷题13 栈和队列",
        "刷题14 串、数组和广义表", "刷题15 树和二叉树", "刷题16 图",
        "刷题17 查找", "刷题18 排序", "刷题19 算法及算法分析简介",
    ],
    "C语言习题集": [
        "第1章 认识C语言", "第2章 顺序结构", "第3章 选择结构", "第4章 循环结构",
        "第5章 数组", "第6章 函数", "第7章 结构体", "第8章 指针",
        "第9章 文件", "第10章 位运算", "第11章 面向对象的程序设计",
        "第12章 程序设计基础知识",
    ],
    "历年真题": [
        "2021年广东专升本计算机真题", "2022年广东专升本计算机真题",
    ],
    "综合课简答题": [
        "C语言·第1章 C语言概述", "C语言·第2章 数据的存储与运算", "C语言·第3章 顺序程序设计",
        "C语言·第4章 选择结构程序设计", "C语言·第5章 循环结构程序设计",
        "C语言·第6章 利用数组处理批量数据", "C语言·第7章 用函数实现模块化程序设计",
        "C语言·第8章 指针", "C语言·第9章 使用结构体类型处理组合数据",
        "C语言·第10章 利用文件保存数据",
        "数据结构·第1章 数据结构引论", "数据结构·第2章 线性表", "数据结构·第3章 栈",
        "数据结构·第4章 队", "数据结构·第5章 算法及复杂度", "数据结构·第6章 树",
        "数据结构·第7章 散列表", "数据结构·第8章 优先队列", "数据结构·第10章 图",
    ],
}


def ensure_nodes(db, subject_id: int) -> None:
    """建一级/二级知识点，已存在的按标题复用，保证脚本可重复执行。"""
    for book, chapters in TREE.items():
        parent = db.scalar(
            select(KnowledgeNode).where(
                KnowledgeNode.subject_id == subject_id,
                KnowledgeNode.level == 1,
                KnowledgeNode.title == book,
            )
        )
        if parent is None:
            parent = KnowledgeNode(
                subject_id=subject_id, level=1, title=book,
                importance=5, sort_order=len(TREE) and list(TREE).index(book) * 100,
                summary=f"{book} 章节知识树",
            )
            db.add(parent)
            db.flush()
        for i, title in enumerate(chapters, start=1):
            exists = db.scalar(
                select(KnowledgeNode).where(
                    KnowledgeNode.subject_id == subject_id,
                    KnowledgeNode.parent_id == parent.id,
                    KnowledgeNode.title == title,
                )
            )
            if exists is None:
                db.add(KnowledgeNode(
                    subject_id=subject_id, parent_id=parent.id, level=2,
                    title=title, importance=3, sort_order=i,
                ))
    db.commit()


def main() -> None:
    if len(sys.argv) > 1:
        csv_path = Path(sys.argv[1])
    else:
        root = Path(__file__).resolve().parents[2]
        candidates = [
            root / "datasets/cs_bank.csv",                       # 源码包内自带
            root / ".workbuddy/tmp/comp/cs_bank.csv",           # 本机解析产物
        ]
        csv_path = next((p for p in candidates if p.exists()), candidates[0])
    content = csv_path.read_bytes()
    rows, errors = question_import.parse(csv_path.name, content)
    print(f"CSV 解析：可用 {len(rows)} 行，解析失败 {len(errors)} 行")
    for e in errors[:10]:
        print("  解析错误：", e)

    with SessionLocal() as db:
        subject = db.scalar(select(Subject).where(Subject.name == SUBJECT_NAME))
        if not subject:
            raise SystemExit(f"找不到科目：{SUBJECT_NAME}")
        print("科目：", subject.name, "id =", subject.id)

        ensure_nodes(db, subject.id)

        created = skipped = failed = 0
        msgs: list[str] = []
        for row in rows:
            row["subject_id"] = subject.id
            row["node_ids"] = _resolve_node(db, subject.id, row.get("node_hint"))
            try:
                with db.begin_nested():
                    outcome = _ingest(db, row, subject.id)
            except Exception as exc:  # noqa: BLE001
                failed += 1
                if len(msgs) < 20:
                    msgs.append(f"第 {row['row_no']} 行：{exc}")
            else:
                if outcome == "skipped":
                    skipped += 1
                else:
                    created += 1
        db.commit()
        print(f"导入完成：新增 {created}，跳过（重复）{skipped}，失败 {failed}")
        for m in msgs:
            print("  写入失败：", m)

        total = db.scalar(
            select(__import__("sqlalchemy").func.count())
            .select_from(__import__("app.models", fromlist=["Question"]).Question)
            .where(__import__("app.models", fromlist=["Question"]).Question.subject_id == subject.id)
        )
        print(f"科目「{subject.name}」现有题目总数：{total}")


if __name__ == "__main__":
    main()
