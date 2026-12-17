"""英语阅读训练服务层：文章归一化、查重、导入、统计、审核。

只写 reading_* 新表；读取现有 vocab_words（按 book_id 限定）用于匹配与查词，
绝不修改/新建 vocab_words / vocab_progress / vocab_mistakes。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import tenancy
from app.models import (
    ReadingArticle,
    ReadingArticleTarget,
    ReadingUserProgress,
    ReadingWordOccurrence,
    VocabBook,
    VocabWord,
)
from app.services import reading_match as rm

READING_BOOK_NAME = "广东专升本考纲词汇"
CONFIRMED_STATUSES = ("auto", "confirmed")


def resolve_book(db: Session, book_id: int | None) -> VocabBook:
    """阶段 1 固定考纲词书：优先显式 book_id，否则按名字定位。"""
    if book_id is not None:
        book = db.get(VocabBook, book_id)
        if not book:
            raise ValueError(f"词书 {book_id} 不存在")
        return book
    book = db.scalar(select(VocabBook).where(VocabBook.name == READING_BOOK_NAME).order_by(VocabBook.id))
    if not book:
        raise ValueError(f"未找到词书「{READING_BOOK_NAME}」")
    return book


def word_index(db: Session, book_id: int) -> dict[str, int]:
    rows = db.scalars(select(VocabWord).where(VocabWord.book_id == book_id)).all()
    return rm.build_index(rows)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return []
        try:
            parsed = json.loads(s)
            return parsed if isinstance(parsed, list) else [parsed]
        except (ValueError, TypeError):
            return [s]
    return [value]


def _normalize_targets(raw: Any) -> list[dict[str, str]]:
    """归一化本篇目标词表：支持 dict 列表或字符串列表，按归一化词形去重保序。"""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in _as_list(raw):
        if isinstance(item, dict):
            word = str(item.get("word") or item.get("target") or item.get("target_word") or item.get("单词") or "").strip()
            pos = str(item.get("pos") or item.get("词性") or "").strip()
            meaning = str(item.get("meaning") or item.get("释义") or "").strip()
        else:
            word = str(item or "").strip()
            pos = meaning = ""
        norm = rm.normalize_target_word(word)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        out.append({"word": word, "surface_norm": norm, "pos": pos, "meaning": meaning})
    return out


def normalize_article(raw: dict[str, Any]) -> dict[str, Any]:
    """把原始 JSON 统一成内部结构化格式（阶段 2 起支持 targets 目标词表）。"""
    title = str(raw.get("title") or raw.get("标题") or "").strip()
    paragraphs = _as_list(raw.get("paragraphs") or raw.get("正文") or raw.get("body") or raw.get("content"))
    paragraphs = [str(p).strip() for p in paragraphs if str(p).strip()]
    targets_raw = raw.get("targets") or raw.get("target_words") or raw.get("目标词") or raw.get("目标词汇")
    return {
        "no": str(raw.get("no") or raw.get("编号") or "").strip() or None,
        "title": title,
        "topic": str(raw.get("topic") or raw.get("主题") or "").strip() or None,
        "difficulty": str(raw.get("difficulty") or raw.get("难度") or "").strip() or None,
        "paragraphs": paragraphs,
        "translation": _as_list(raw.get("translation") or raw.get("翻译")),
        "questions": _as_list(raw.get("questions") or raw.get("题目")),
        "answer": _as_list(raw.get("answer") or raw.get("答案")),
        "analysis": _as_list(raw.get("analysis") or raw.get("解析")),
        "targets": _normalize_targets(targets_raw),
    }


def fingerprint(article: dict[str, Any]) -> str:
    """标题 + 正文指纹：标题归一 + 正文拼接后 SHA256，防止重复导入。"""
    title = "".join(str(article.get("title") or "").split()).lower()
    body = "".join("".join(str(p).split()) for p in article.get("paragraphs", [])).lower()
    return hashlib.sha256(f"{title}||{body}".encode("utf-8")).hexdigest()


def preview_articles(
    db: Session, raw_articles: list[dict[str, Any]], book_id: int | None
) -> dict[str, Any]:
    """预览：归一化 + 匹配 + 查重，不写任何表。"""
    book = resolve_book(db, book_id)
    index = word_index(db, book.id)
    existing = set(db.scalars(select(ReadingArticle.content_fingerprint)).all())

    previews: list[dict[str, Any]] = []
    fp_seen: set[str] = set()
    for idx, raw in enumerate(raw_articles):
        art = normalize_article(raw)
        fp = fingerprint(art)
        duplicate = fp in existing or fp in fp_seen
        fp_seen.add(fp)
        if not art["title"] or not art["paragraphs"]:
            previews.append({"index": idx, "error": "标题或正文为空", "title": art["title"]})
            continue
        occs, report = rm.match_occurrences(
            article_id=-1, paragraphs=art["paragraphs"], index=index, targets=art["targets"]
        )
        art_out = dict(art)
        art_out.update({
            "index": idx,
            "fingerprint": fp,
            "duplicate": duplicate,
            "word_count": sum(len(p.replace(" ", "")) for p in art["paragraphs"]),
            "match_report": report,
            "targets": art["targets"],
            "sample_highlights": [
                {"surface_form": o.surface_form, "word_id": o.word_id, "review_status": o.review_status}
                for o in occs[:8]
            ],
        })
        previews.append(art_out)

    return {
        "book_id": book.id,
        "book_name": book.name,
        "dictionary_size": len(index),
        "count": len(previews),
        "items": previews,
    }


def commit_articles(
    db: Session, raw_articles: list[dict[str, Any]], book_id: int | None, publish: bool = False
) -> dict[str, Any]:
    """确认导入：只写 reading_* 表。重复指纹跳过；匹配规则与预览一致。"""
    book = resolve_book(db, book_id)
    index = word_index(db, book.id)
    existing = set(db.scalars(select(ReadingArticle.content_fingerprint)).all())

    created: list[int] = []
    skipped: list[dict[str, str]] = []
    total_occ = 0
    total_confirmed = 0
    total_pending = 0
    total_inflection = 0

    for raw in raw_articles:
        art = normalize_article(raw)
        fp = fingerprint(art)
        if not art["title"] or not art["paragraphs"]:
            skipped.append({"title": art["title"], "reason": "标题或正文为空"})
            continue
        if fp in existing:
            skipped.append({"title": art["title"], "reason": "重复指纹，已跳过"})
            continue
        existing.add(fp)

        article_obj = ReadingArticle(
            no=art["no"],
            title=art["title"],
            topic=art["topic"],
            difficulty=art["difficulty"],
            book_id=book.id,
            paragraphs_json=art["paragraphs"],
            translation_json=art["translation"],
            questions_json=art["questions"],
            answer_json=art["answer"],
            analysis_json=art["analysis"],
            content_fingerprint=fp,
            publish_status="published" if publish else "draft",
            word_count=sum(len(p.replace(" ", "")) for p in art["paragraphs"]),
        )
        db.add(article_obj)
        db.flush()  # 取 id

        # 目标词表（只写 reading_article_targets 新表，不建词/不改词库）
        for t in art["targets"]:
            db.add(
                ReadingArticleTarget(
                    article_id=article_obj.id,
                    word_id=index.get(t["surface_norm"]),
                    word=t["word"],
                    surface_norm=t["surface_norm"],
                    pos=t["pos"] or None,
                    meaning=t["meaning"] or None,
                )
            )

        occs, report = rm.match_occurrences(
            article_id=article_obj.id,
            paragraphs=art["paragraphs"],
            index=index,
            targets=art["targets"],
        )
        total_inflection += report.get("target_inflection_count", 0)
        for occ in occs:
            db.add(ReadingWordOccurrence(**occ.to_row()))
            total_occ += 1
            if occ.review_status in CONFIRMED_STATUSES:
                total_confirmed += 1
            elif occ.review_status == "pending":
                total_pending += 1
        created.append(article_obj.id)

    db.commit()
    return {
        "book_id": book.id,
        "created": created,
        "created_count": len(created),
        "skipped": skipped,
        "occurrence_count": total_occ,
        "confirmed_count": total_confirmed,
        "pending_count": total_pending,
        "target_inflection_count": total_inflection,
    }


def article_targets(db: Session, article_id: int) -> list[ReadingArticleTarget]:
    """本篇目标词表（按词库顺序）。只读，用于详情/列表统计与前端高亮分层。"""
    return list(
        db.scalars(
            select(ReadingArticleTarget)
            .where(ReadingArticleTarget.article_id == article_id)
            .order_by(ReadingArticleTarget.id)
        ).all()
    )


def target_hit_norms(confirmed_surfaces: set[str]) -> set[str]:
    """目标词命中口径：已确认出现的词形本身 + 其保守屈折变形原形。

    这样第 33 篇目标词表同时列出 left/leave、lay/lie 时，leave/lie 也能凭
    left/lay 的屈折覆盖记为命中；-er/-ly 派生（teacher/owner/poster）不计入。
    """
    covered = set(confirmed_surfaces)
    for sn in confirmed_surfaces:
        covered.update(rm.inflection_bases(sn))
    return covered


def article_stats(db: Session, article_id: int) -> dict[str, int]:
    rows = db.execute(
        select(ReadingWordOccurrence.review_status, func.count(ReadingWordOccurrence.id))
        .where(ReadingWordOccurrence.article_id == article_id)
        .group_by(ReadingWordOccurrence.review_status)
    ).all()
    counts = {status: n for status, n in rows}
    confirmed_rows = db.execute(
        select(ReadingWordOccurrence.word_id, ReadingWordOccurrence.surface_norm).where(
            ReadingWordOccurrence.article_id == article_id,
            ReadingWordOccurrence.word_id.is_not(None),
            ReadingWordOccurrence.review_status.in_(CONFIRMED_STATUSES),
        )
    ).all()
    confirmed_ids = {wid for wid, _ in confirmed_rows if wid is not None}
    covered = target_hit_norms({sn for _, sn in confirmed_rows})
    targets = article_targets(db, article_id)
    target_hit_count = sum(
        1
        for t in targets
        if (t.word_id is not None and t.word_id in confirmed_ids) or t.surface_norm in covered
    )
    return {
        "confirmed_word_count": len(confirmed_ids),
        "occurrence_count": sum(counts.values()),
        "confirmed_occurrence_count": sum(counts.get(s, 0) for s in CONFIRMED_STATUSES),
        "pending_count": counts.get("pending", 0),
        "unmatched_count": counts.get("none", 0),
        "target_count": len(targets),
        "target_hit_count": target_hit_count,
    }


def read_status_for(db: Session, article_id: int) -> str:
    p = db.scalar(
        select(ReadingUserProgress).where(ReadingUserProgress.article_id == article_id)
    )
    return p.status if p else "unread"


def mark_read(db: Session, article_id: int, status: str) -> dict[str, Any]:
    from app.core.time import now_utc

    p = db.scalar(select(ReadingUserProgress).where(ReadingUserProgress.article_id == article_id))
    if p is None:
        p = ReadingUserProgress(article_id=article_id, status=status)
        db.add(p)
    else:
        p.status = status
    p.last_read_at = now_utc()
    db.commit()
    return {"article_id": article_id, "status": p.status}


def visible_articles_stmt(publish_filter: bool = True):
    stmt = select(ReadingArticle)
    if publish_filter:
        stmt = stmt.where(ReadingArticle.publish_status == "published")
    return stmt
