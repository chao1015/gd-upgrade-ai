"""阅读训练 · 导入预览工具（只读，不写任何数据库）。

用途：把原始文章（JSON 或训练册 DOCX）转成内部结构化格式，跑本地词形匹配，输出
「预览 + 匹配报告」，供管理员在正式导入前审核。本脚本：
- 只调用 reading_service.preview_articles（纯只读，不 commit、不写表）；
- 建议指向本地/隔离库副本：DATABASE_URL=sqlite:///data/local_copy.db；
- 即使误指向生产库也不会写入，但为安全仍然建议用副本。

用法：
  # JSON：文章数组 [{title, paragraphs:[...]}, ...] 或 {"articles": [...]}
  DATABASE_URL=sqlite:///data/local_copy.db \
    python scripts/reading_import_preview.py articles.json -o report.json

  # DOCX 训练册：自动按固定六节格式解析；--only 可只预览指定篇号（如 01,02,03）
  DATABASE_URL=sqlite:///data/local_copy.db \
    python scripts/reading_import_preview.py 广东专升本考纲词汇阅读训练册.docx \
      --only 01,02,03 -o report.json --md report.md

原始字段名兼容中英文（title/标题、paragraphs/正文/body/content 等）。
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

# 允许直接 python scripts/xxx.py 运行
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import tenancy  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services import reading_docx  # noqa: E402
from app.services import reading_match as rm  # noqa: E402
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


def _parse_only(raw: str | None) -> set[int] | None:
    if not raw:
        return None
    vals: set[int] = set()
    for part in raw.split(","):
        s = part.strip()
        if s:
            vals.add(int(s))
    return vals


def _target_check(
    parsed: reading_docx.ParsedArticle,
    index: dict[str, int],
    wid2word: dict[int, str],
) -> dict[str, Any]:
    """把训练册自带的目标词表与本地匹配结果交叉核验（只读，阶段 2 B+ 口径）。

    目标词命中含「目标词原形 + 唯一屈折变形覆盖」（found→find 等）；
    后者会列出 `inflections` 供管理员在审核面板一键确认。
    """
    occs, report = rm.match_occurrences(
        article_id=-1,
        paragraphs=parsed.paragraphs,
        index=index,
        targets=parsed.target_words,
    )
    norm2word = {rm.normalize_target_word(t["word"]): t["word"] for t in parsed.target_words}
    target_ids = {index[n] for n in norm2word if n in index}
    target_occ = sum(
        1
        for o in occs
        if o.review_status in ("auto", "confirmed")
        and (o.word_id in target_ids or o.match_method == "target_inflection")
    )
    inflections: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for o in occs:
        if o.match_method != "target_inflection":
            continue
        base = wid2word.get(o.word_id) if o.word_id is not None else None
        key = (o.surface_norm, base or "")
        if key in seen:
            continue
        seen.add(key)
        inflections.append({
            "surface_form": o.surface_form,
            "surface_norm": o.surface_norm,
            "target_word": norm2word.get(base or "", base or ""),
            "target_word_id": o.word_id,
            "target_norm": base,
            "sentence_context": o.sentence_context[:160],
        })
    return {
        "target_total": report["target_count"],
        "confirmed_count": report["target_hit_count"],
        "missed_count": len(report["target_missed_words"]),
        "missed_words": report["target_missed_words"],
        "target_occurrence_count": target_occ,
        "inflection_count": report["target_inflection_count"],
        "inflections": inflections,
    }


def _structure_info(parsed: reading_docx.ParsedArticle) -> dict[str, Any]:
    q_bad = [
        q["no"]
        for q in parsed.questions
        if not all(k in q.get("options", {}) for k in ("A", "B", "C", "D"))
    ]
    answer_letters = Counter(a["answer"] for a in parsed.answers)
    return {
        "no": parsed.no,
        "title": parsed.title,
        "meta": parsed.meta,
        "paragraphs_count": len(parsed.paragraphs),
        "translation_count": len(parsed.translation),
        "target_count": len(parsed.target_words),
        "context_count": len(parsed.context_notes),
        "questions_count": len(parsed.questions),
        "questions_bad_options": q_bad,
        "answers_count": len(parsed.answers),
        "answer_distribution": dict(sorted(answer_letters.items())),
        "warnings": parsed.warnings,
    }


def _write_markdown(path: str, report: dict[str, Any]) -> None:
    lines: list[str] = []
    lines.append("# 阅读训练 · 导入预览与匹配报告（只读）")
    lines.append("")
    lines.append(f"- 数据源：`{report['source']['input']}`（{report['source']['format']}）")
    lines.append(
        f"- 词书：{report['book_name']}（book_id={report['book_id']}，{report['dictionary_size']} 词）"
    )
    lines.append(
        f"- 文章：{report['article_count']} 篇（重复 {report['duplicate_count']}，错误 {report['error_count']}）"
    )
    lines.append(
        f"- 合计：确认关联词（各篇去重求和）{report['total_confirmed_word_count']}，"
        f"确认出现 {report['total_confirmed_occurrence_count']} 次，"
        f"待审 {report['total_pending_count']} 次，未匹配 {report['total_unmatched_count']} 次"
    )
    lines.append(f"- 平均覆盖率：{report['average_coverage'] * 100:.1f}%")
    lines.append(
        f"- 平均考纲词可点密度：{report.get('highlight_density', 0) * 100:.1f}%（确认出现 / 词元）"
    )
    lines.append(
        f"- 平均目标词高亮密度：{report.get('target_highlight_density', 0) * 100:.1f}%（目标词确认出现 / 词元）"
    )
    lines.append("")
    if report.get("target_check_summary"):
        tc = report["target_check_summary"]
        lines.append("## 目标词交叉核验（B+：目标词原形 + 唯一屈折变形）")
        lines.append("")
        inf_distinct = len(report.get("target_inflections", []))
        lines.append(
            f"训练册目标词共 {tc['target_total']} 条，目标词命中（可高亮）{tc['confirmed_count']} 条，"
            f"未命中 {tc['missed_count']} 条；其中屈折变形覆盖 {tc.get('inflection_count', 0)} 次出现"
            f"（去重 {inf_distinct} 个词形，待管理员确认）。"
        )
        lines.append("")
    if report.get("target_inflections"):
        lines.append("## 目标词屈折变形待确认（审核面板「目标词变形」页签）")
        lines.append("")
        lines.append("| 篇号 | 文中词形 | 关联目标词 | 上下文 |")
        lines.append("|---|---|---|---|")
        for it in report["target_inflections"]:
            ctx = str(it.get("sentence_context") or "").replace("|", "\\|")
            lines.append(f"| {it.get('no', '')} | {it['surface_form']} | {it['target_word']} | {ctx} |")
        lines.append("")
    if report.get("warnings"):
        lines.append("## 结构提示")
        lines.append("")
        for w in report["warnings"]:
            lines.append(f"- 第 {w['no']} 篇：{'；'.join(w['warnings'])}")
        lines.append("")
    lines.append("## 各篇匹配结果")
    lines.append("")
    lines.append("| 篇号 | 标题 | 词元 | 考纲词 | 可点出现 | 待审 | 未匹配 | 覆盖率 | 目标词命中 | 目标词高亮密度 |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for it in report["items"]:
        if it.get("error"):
            lines.append(f"| {it.get('title', '')} | 解析失败 | | | | | | | | |")
            continue
        r = it["match_report"]
        tc = it.get("target_check") or {}
        target_density = (
            tc["target_occurrence_count"] / r["token_total"]
            if r["token_total"] and tc.get("target_occurrence_count") is not None
            else 0
        )
        lines.append(
            f"| {it.get('no') or ''} | {it['title']} | {r['token_total']} | "
            f"{r['confirmed_word_count']} | {r['confirmed_occurrence_count']} | "
            f"{r['pending_count']} | {r['unmatched_count']} | "
            f"{r['coverage'] * 100:.1f}% | "
            f"{tc.get('confirmed_count', '')}/{tc.get('target_total', '')} | {target_density * 100:.1f}% |"
        )
    lines.append("")
    ag = report.get("aggregate", {})
    if ag.get("low_confidence_words"):
        lines.append("## 低置信待审清单（全册聚合）")
        lines.append("")
        lines.append("| 归一化词形 | 次数 | 候选原形 |")
        lines.append("|---|---:|---|")
        for w in ag["low_confidence_words"]:
            norm = w["surface_norm"].replace("|", "\\|")
            lines.append(f"| {norm} | {w['count']} | {', '.join(w.get('candidate_words', []))} |")
        lines.append("")
    if ag.get("unmatched_words"):
        lines.append("## 未匹配词清单（全册聚合）")
        lines.append("")
        lines.append("、".join(f"{w['surface_norm']}({w['count']})" for w in ag["unmatched_words"]))
        lines.append("")
    missing = [
        (it.get("no"), it["target_check"])
        for it in report["items"]
        if (it.get("target_check") or {}).get("missed_count")
    ]
    if missing:
        lines.append("## 目标词未命中明细")
        lines.append("")
        for no, tc in missing:
            lines.append(f"- 第 {no} 篇：{', '.join(tc['missed_words'])}")
        lines.append("")
    lines.append(f"> {report['warning']}")
    lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main() -> int:
    ap = argparse.ArgumentParser(description="阅读文章导入预览（只读，不写库）")
    ap.add_argument("input", help="原始文章 JSON 文件，或训练册 DOCX 文件")
    ap.add_argument("-o", "--output", default="reading_preview_report.json", help="报告输出路径（JSON）")
    ap.add_argument("--md", default="", help="可选：同时输出 Markdown 摘要路径")
    ap.add_argument("--book-id", type=int, default=None, help="词书 id（默认取「广东专升本考纲词汇」）")
    ap.add_argument("--only", default="", help="仅预览指定篇号（DOCX 用，如 01,02,03）")
    args = ap.parse_args()

    db_url = os.environ.get("DATABASE_URL", "")
    print(f"[info] DATABASE_URL={db_url or '(默认配置)'}")

    is_docx = Path(args.input).suffix.lower() == ".docx"
    parsed: list[reading_docx.ParsedArticle] | None = None
    if is_docx:
        parsed = reading_docx.parse_book(args.input)
        wanted = _parse_only(args.only)
        if wanted is not None:
            parsed = [p for p in parsed if int(p.no) in wanted]
            if not parsed:
                raise SystemExit(f"--only 未匹配到任何篇号：{args.only}")
        articles = [reading_docx.to_article(p) for p in parsed]
        print(f"[info] 解析训练册 {len(parsed)} 篇（共 {sum(len(p.questions) for p in parsed)} 题）")
    else:
        articles = load_articles(args.input)
        print(f"[info] 读入 {len(articles)} 篇原始文章")

    with tenancy.as_admin():
        with SessionLocal() as db:
            result = svc.preview_articles(db, articles, args.book_id)
            book = svc.resolve_book(db, args.book_id)
            index = svc.word_index(db, book.id)
            wid2word = {wid: norm for norm, wid in index.items()}
            structure: list[dict[str, Any]] = []
            if parsed is not None:
                for i, p in enumerate(parsed):
                    tc = _target_check(p, index, wid2word)
                    info = _structure_info(p)
                    info["target_check"] = tc
                    structure.append(info)
                    item = result["items"][i]
                    item["target_check"] = tc
                    item["structure"] = {
                        k: info[k]
                        for k in (
                            "paragraphs_count",
                            "translation_count",
                            "target_count",
                            "context_count",
                            "questions_count",
                            "questions_bad_options",
                            "answers_count",
                            "answer_distribution",
                            "warnings",
                        )
                    }

    # 汇总
    dups = sum(1 for it in result["items"] if it.get("duplicate"))
    errors = sum(1 for it in result["items"] if it.get("error"))
    ok_items = [it for it in result["items"] if not it.get("error") and it.get("match_report")]
    total_confirmed = sum(it["match_report"]["confirmed_word_count"] for it in ok_items)
    total_confirmed_occ = sum(it["match_report"]["confirmed_occurrence_count"] for it in ok_items)
    total_pending = sum(it["match_report"]["pending_count"] for it in ok_items)
    total_unmatched = sum(it["match_report"]["unmatched_count"] for it in ok_items)
    total_tokens = sum(it["match_report"]["token_total"] for it in ok_items)
    avg_cov = statistics.mean(it["match_report"]["coverage"] for it in ok_items) if ok_items else 0.0

    # 全册聚合：未匹配词 / 低置信（按 surface_norm 合并）
    unmatched_counter: Counter[str] = Counter()
    pending_counter: Counter[tuple[str, tuple[int, ...]]] = Counter()
    for it in ok_items:
        mr = it["match_report"]
        for w in mr.get("unmatched_words", []):
            unmatched_counter[w["surface_norm"]] += w["count"]
        for w in mr.get("low_confidence_words", []):
            pending_counter[(w["surface_norm"], tuple(w.get("candidates", [])))] += w["count"]
    aggregate = {
        "unmatched_words": [
            {"surface_norm": w, "count": c} for w, c in unmatched_counter.most_common()
        ],
        "low_confidence_words": [
            {
                "surface_norm": norm,
                "count": cnt,
                "candidates": list(cands),
                "candidate_words": [wid2word.get(cid, str(cid)) for cid in cands],
            }
            for (norm, cands), cnt in pending_counter.most_common()
        ],
    }

    target_summary: dict[str, int] | None = None
    target_inflections: list[dict[str, Any]] = []
    if structure:
        target_summary = {
            "target_total": sum(s["target_check"]["target_total"] for s in structure),
            "confirmed_count": sum(s["target_check"]["confirmed_count"] for s in structure),
            "missed_count": sum(s["target_check"]["missed_count"] for s in structure),
            "target_occurrence_count": sum(s["target_check"]["target_occurrence_count"] for s in structure),
            "inflection_count": sum(s["target_check"]["inflection_count"] for s in structure),
        }
        for s in structure:
            for inf in s["target_check"]["inflections"]:
                target_inflections.append({"no": s["no"], **inf})

    report: dict[str, Any] = {
        "source": {
            "input": str(args.input),
            "format": "docx" if is_docx else "json",
        },
        "book_id": result["book_id"],
        "book_name": result["book_name"],
        "dictionary_size": result["dictionary_size"],
        "article_count": result["count"],
        "duplicate_count": dups,
        "error_count": errors,
        "total_confirmed_word_count": total_confirmed,
        "total_confirmed_occurrence_count": total_confirmed_occ,
        "total_pending_count": total_pending,
        "total_unmatched_count": total_unmatched,
        "total_token_count": total_tokens,
        "average_coverage": round(avg_cov, 4),
        "highlight_density": round(total_confirmed_occ / total_tokens, 4) if total_tokens else 0.0,
        "target_highlight_density": (
            round(target_summary["target_occurrence_count"] / total_tokens, 4)
            if total_tokens and target_summary else 0.0
        ),
        "target_check_summary": target_summary,
        "target_inflections": target_inflections,
        "warnings": [
            {"no": s["no"], "title": s["title"], "warnings": s["warnings"]}
            for s in structure
            if s["warnings"]
        ],
        "aggregate": aggregate,
        "warning": "本报告为只读预览，未写入任何数据库；正式导入需管理员确认后另行执行。",
        "items": result["items"],
    }
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    if args.md:
        _write_markdown(args.md, report)

    print(f"[done] 报告已写入 {args.output}" + (f"（摘要 {args.md}）" if args.md else ""))
    print(f"  词书: {result['book_name']} (book_id={result['book_id']}, {result['dictionary_size']} 词)")
    print(f"  文章: {result['count']} 篇（重复 {dups}，错误 {errors}）")
    print(
        f"  确认关联词合计: {total_confirmed}，确认出现: {total_confirmed_occ}，"
        f"待审: {total_pending}，未匹配出现: {total_unmatched}，平均覆盖率: {avg_cov * 100:.1f}%"
    )
    if target_summary:
        print(
            f"  目标词交叉核验: {target_summary['confirmed_count']}/{target_summary['target_total']} "
            f"自动命中（未命中 {target_summary['missed_count']}）"
        )
    if structure and report["warnings"]:
        print(f"  结构提示: {len(report['warnings'])} 篇（见报告 warnings / Markdown 摘要）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
