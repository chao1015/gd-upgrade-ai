"""英语阅读训练 · DOCX 训练册解析适配。

只做格式转换：把《广东专升本考纲词汇阅读训练册.docx》这类固定编排的训练册
解析为阅读模块的原始文章结构（title / paragraphs / translation / questions /
answer / analysis），供 `reading_service` 归一化、查重、本地词形匹配与预览。

- 纯本地解析，不调用 AI，不写数据库，不修改 DOCX 源文件；
- 每篇固定六节：01 英文原文 / 02 中文翻译 / 03 本篇目标词汇 / 04 重点词汇语境讲解 /
  05 阅读理解 / 06 标准答案与详细解析；
- 阶段 2 起「03 本篇目标词汇」随文章输出 targets 字段（存 reading_article_targets 新表），
  用于区分目标词高亮与其他考纲词查词；语境讲解不进入阅读表，仅随解析结果返回供核验。

用法：
    from app.services import reading_docx
    parsed = reading_docx.parse_book("广东专升本考纲词汇阅读训练册.docx")
    raw_articles = [reading_docx.to_article(p) for p in parsed]
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph


class DocxParseError(ValueError):
    """训练册结构不符合约定格式时抛出（带篇号定位）。"""


_SECTION_RES: tuple[tuple[int, str, re.Pattern[str]], ...] = (
    (0, "英文原文", re.compile(r"^01\s+英文原文")),
    (1, "中文翻译", re.compile(r"^02\s+中文翻译")),
    (2, "本篇目标词汇", re.compile(r"^03\s+本篇目标词汇")),
    (3, "重点词汇语境讲解", re.compile(r"^04\s+重点词汇语境讲解")),
    (4, "阅读理解", re.compile(r"^05\s+阅读理解")),
    (5, "标准答案与详细解析", re.compile(r"^06\s+标准答案与详细解析")),
)
_PASSAGE_RE = re.compile(r"^PASSAGE\s+(\d+)\s*$")
_META_RE = re.compile(
    r"正文\s*(\d+)\s*词.*?目标词\s*(\d+)\s*个.*?覆盖\s*(\d+)\s*/\s*(\d+)"
)
_QUESTION_RE = re.compile(r"^(\d+)\.\s+(.+)$")
_OPTION_RE = re.compile(r"^([A-D])\.\s+(.+)$")
_ANSWER_RE = re.compile(r"^(\d+)\.\s*答案[:：]\s*([A-Da-d])[\s\u3000]*(.*)$")
_CONTEXT_HEAD_RE = re.compile(r"^(\d{1,2})\s+(.+)$")


def _clean(text: str) -> str:
    """折叠空白（含全角空格），去掉首尾空白。"""
    return re.sub(r"[\s\u3000]+", " ", str(text or "")).strip()


def _iter_blocks(doc: Any) -> Iterator[Paragraph | Table]:
    """按文档顺序遍历段落与表格（python-docx 不直接提供）。"""
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


@dataclass
class ParsedArticle:
    """一篇训练册文章的解析结果（含核验用元数据，不全部入库）。"""

    no: str
    title: str
    meta: dict[str, Any]
    paragraphs: list[str]
    translation: list[str]
    target_words: list[dict[str, str]] = field(default_factory=list)
    context_notes: list[dict[str, str]] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    answers: list[dict[str, Any]] = field(default_factory=list)
    analysis: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def to_article(parsed: ParsedArticle) -> dict[str, Any]:
    """转成 `reading_service.normalize_article` 接受的原始文章结构。"""
    return {
        "no": parsed.no,
        "title": parsed.title,
        "topic": None,
        "difficulty": None,
        "paragraphs": list(parsed.paragraphs),
        "translation": list(parsed.translation),
        "questions": list(parsed.questions),
        "answer": list(parsed.answers),
        "analysis": list(parsed.analysis),
        "targets": [dict(t) for t in parsed.target_words],
    }


def _section_heads(chunk: list[Paragraph | Table]) -> dict[int, int]:
    heads: dict[int, int] = {}
    for j, blk in enumerate(chunk):
        if not isinstance(blk, Paragraph):
            continue
        t = _clean(blk.text)
        for idx, _, rx in _SECTION_RES:
            if rx.match(t) and idx not in heads:
                heads[idx] = j
    return heads


def _paragraph_texts(blocks: list[Paragraph | Table]) -> list[str]:
    out: list[str] = []
    for blk in blocks:
        if isinstance(blk, Paragraph):
            t = _clean(blk.text)
            if t:
                out.append(t)
    return out


def _parse_target_words(blocks: list[Paragraph | Table], no: str) -> list[dict[str, str]]:
    tables = [b for b in blocks if isinstance(b, Table)]
    if not tables:
        raise DocxParseError(f"第 {no} 篇缺少目标词汇表")
    if len(tables) > 1:
        raise DocxParseError(f"第 {no} 篇目标词汇表不唯一（{len(tables)} 张）")
    table = tables[0]
    rows: list[dict[str, str]] = []
    for ri, row in enumerate(table.rows):
        cells = [c.text.strip() for c in row.cells]
        if ri == 0 and cells and "单词" in cells[0]:
            continue  # 表头
        # 标准为 4 列：单词/词性 | 释义 | 单词/词性 | 释义；兼容 2 列
        pairs = ((0, 1), (2, 3)) if len(cells) >= 4 else ((0, 1),)
        for wi, mi in pairs:
            if wi >= len(cells) or mi >= len(cells):
                continue
            raw_word = cells[wi]
            if not raw_word:
                continue
            parts = re.split(r"\s{2,}", raw_word, maxsplit=1)
            word = _clean(parts[0])
            pos = _clean(parts[1]) if len(parts) > 1 else ""
            if not word:
                continue
            rows.append({"word": word, "pos": pos, "meaning": _clean(cells[mi])})
    if not rows:
        raise DocxParseError(f"第 {no} 篇目标词汇表为空")
    return rows


def _parse_context_notes(blocks: list[Paragraph | Table]) -> list[dict[str, str]]:
    notes: list[dict[str, str]] = []
    cur: dict[str, str] | None = None
    for blk in blocks:
        if not isinstance(blk, Paragraph):
            continue
        # 标题行保留原始多空格，用于切分「词条  词性+释义」（_clean 会折叠空格）
        raw = str(blk.text or "").strip()
        t = _clean(raw)
        if not t:
            continue
        if t.startswith("讲解"):
            if cur is not None:
                cur["explanation"] = re.sub(r"^讲解[:：]\s*", "", t)
            continue
        m = _CONTEXT_HEAD_RE.match(raw)
        if m and not raw.startswith("“"):
            rest = m.group(2)
            parts = re.split(r"\s{2,}", rest, maxsplit=1)
            headword = parts[0].strip().split(" ")[0] if parts else rest.strip()
            detail = _clean(parts[1]) if len(parts) > 1 else ""
            cur = {
                "no": m.group(1),
                "headword": _clean(headword),
                "detail": detail,
                "quote": "",
                "explanation": "",
            }
            notes.append(cur)
            continue
        if cur is not None and not cur.get("quote"):
            cur["quote"] = t
    return notes


def _parse_questions(blocks: list[Paragraph | Table]) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    questions: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    last_option: str | None = None
    for t in _paragraph_texts(blocks):
        m = _QUESTION_RE.match(t)
        if m:
            cur = {"no": int(m.group(1)), "stem": m.group(2).strip(), "options": {}}
            questions.append(cur)
            last_option = None
            continue
        m = _OPTION_RE.match(t)
        if m and cur is not None:
            key = m.group(1)
            cur["options"][key] = m.group(2).strip()
            last_option = key
            continue
        # 意外续行：并入上一选项或题干，避免丢内容
        warnings.append(f"题目区出现未识别的续行，已并入上一项：{t[:40]}")
        if cur is not None:
            if last_option is not None:
                cur["options"][last_option] += " " + t
            else:
                cur["stem"] += " " + t
    for q in questions:
        missing = [k for k in ("A", "B", "C", "D") if k not in q["options"]]
        if missing:
            warnings.append(f"第 {q['no']} 题缺少选项 {'/'.join(missing)}")
    return questions, warnings


def _parse_answers(
    blocks: list[Paragraph | Table],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    answers: list[dict[str, Any]] = []
    analysis: list[dict[str, Any]] = []
    warnings: list[str] = []
    for t in _paragraph_texts(blocks):
        # 书末附录（如「APPENDIX / 附录：词汇覆盖核验说明」）不属于答案区，遇到即停止
        if t.upper().startswith("APPENDIX") or t.startswith("附录"):
            break
        m = _ANSWER_RE.match(t)
        if not m:
            warnings.append(f"答案区无法解析：{t[:40]}")
            continue
        no = int(m.group(1))
        letter = m.group(2).upper()
        text = m.group(3).strip()
        answers.append({"no": no, "answer": letter})
        analysis.append({"no": no, "text": text})
    return answers, analysis, warnings


def _parse_passage(chunk: list[Paragraph | Table]) -> ParsedArticle:
    if not chunk or not isinstance(chunk[0], Paragraph):
        raise DocxParseError("PASSAGE 标题块缺失")
    hm = _PASSAGE_RE.match(_clean(chunk[0].text))
    if not hm:
        raise DocxParseError(f"无法识别 PASSAGE 标题：{chunk[0].text!r}")
    no = hm.group(1).zfill(2)

    # 标题与元信息：PASSAGE 标题后的前两个非空段落
    head_texts: list[str] = []
    for blk in chunk[1:]:
        if isinstance(blk, Paragraph):
            t = _clean(blk.text)
            if t:
                head_texts.append(t)
            if len(head_texts) >= 2:
                break
    if len(head_texts) < 2:
        raise DocxParseError(f"第 {no} 篇缺少标题或元信息行")
    title, meta_line = head_texts[0], head_texts[1]
    mm = _META_RE.search(meta_line)
    meta: dict[str, Any] = {"raw": meta_line}
    if mm:
        meta.update({
            "word_count": int(mm.group(1)),
            "target_count": int(mm.group(2)),
            "coverage_hit": int(mm.group(3)),
            "coverage_total": int(mm.group(4)),
        })

    heads = _section_heads(chunk)
    missing = [name for idx, name, _ in _SECTION_RES if idx not in heads]
    if missing:
        raise DocxParseError(f"第 {no} 篇缺少章节：{'、'.join(missing)}")

    def _slice(idx: int) -> list[Paragraph | Table]:
        start = heads[idx] + 1
        end = len(chunk)
        for other in range(idx + 1, len(_SECTION_RES)):
            if other in heads:
                end = heads[other]
                break
        return chunk[start:end]

    paragraphs = _paragraph_texts(_slice(0))
    translation = _paragraph_texts(_slice(1))
    target_words = _parse_target_words(_slice(2), no)
    context_notes = _parse_context_notes(_slice(3))
    questions, q_warn = _parse_questions(_slice(4))
    answers, analysis, a_warn = _parse_answers(_slice(5))

    warnings: list[str] = []
    if not title:
        warnings.append("标题为空")
    if not paragraphs:
        warnings.append("英文正文为空")
    if len(paragraphs) != len(translation):
        warnings.append(f"英文段落 {len(paragraphs)} 段与译文 {len(translation)} 段数量不一致")
    if meta.get("target_count") and meta["target_count"] != len(target_words):
        warnings.append(f"目标词表 {len(target_words)} 条与元信息 {meta['target_count']} 个不一致")
    if len(questions) != 5:
        warnings.append(f"阅读理解题 {len(questions)} 题（约定 5 题）")
    if len(answers) != len(questions):
        warnings.append(f"答案 {len(answers)} 条与题目 {len(questions)} 条不一致")
    if len(context_notes) != 8:
        warnings.append(f"语境讲解 {len(context_notes)} 条（约定 8 条）")
    warnings.extend(q_warn)
    warnings.extend(a_warn)

    return ParsedArticle(
        no=no,
        title=title,
        meta=meta,
        paragraphs=paragraphs,
        translation=translation,
        target_words=target_words,
        context_notes=context_notes,
        questions=questions,
        answers=answers,
        analysis=analysis,
        warnings=warnings,
    )


def parse_book(path: str | Path) -> list[ParsedArticle]:
    """解析整本训练册，返回按书中顺序排列的文章列表。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"训练册不存在：{p}")
    doc = Document(str(p))
    blocks = list(_iter_blocks(doc))
    starts: list[int] = []
    for i, blk in enumerate(blocks):
        if isinstance(blk, Paragraph) and _PASSAGE_RE.match(_clean(blk.text)):
            starts.append(i)
    if not starts:
        raise DocxParseError("未找到任何 PASSAGE 标题，可能不是约定的训练册格式")
    starts.append(len(blocks))
    parsed = [_parse_passage(blocks[starts[i]:starts[i + 1]]) for i in range(len(starts) - 1)]
    # 编号查重
    seen: set[str] = set()
    for art in parsed:
        if art.no in seen:
            raise DocxParseError(f"篇号重复：{art.no}")
        seen.add(art.no)
    return parsed
