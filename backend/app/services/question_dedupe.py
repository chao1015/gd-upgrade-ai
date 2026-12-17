"""题目文本归一化与相似度指纹（归一化精确 hash + 64-bit SimHash）。

用于历年真题资料库的查重与存量回填：
- `normalize_stem`：统一全半角、大小写，去掉 Markdown/HTML 标记、行首题号、
  空白与中英文标点（保留汉字/字母/数字/数学运算符/下划线）；
- `norm_hash`：归一化题干的 SHA-256（精确重复判定）；
- `simhash`：归一化题干 2-gram + 3-gram 特征的 64-bit SimHash（近似重复提示）。

本模块只做纯文本计算，不访问数据库；`backfill_question_hashes` 用于迁移回填。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter

MASK64 = (1 << 64) - 1

# 行首题号：第12题 / 【例3】 / 【2】 / 12. / 12、 / (3) / （三） / 二. / 一、
_PREFIX_RE = re.compile(
    r"^(?:"
    r"第\s*\d+\s*题"
    r"|【\s*例?\s*\d+\s*】"
    r"|\(\s*\d+\s*\)"
    r"|（\s*\d+\s*）"
    r"|\d+\s*[.、．)）]"
    r"|[一二三四五六七八九十]+\s*[、.．)]"
    r"|[A-Za-z]\s*[.、．)]"
    r")\s*"
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_MARKS_RE = re.compile(r"(\*\*|__|~~|`+|\\\(|\\\)|\\\[|\\\]|\$)")
# 保留：数字、拉丁字母、汉字、希腊字母、数学运算符与下划线；其余（空白/标点/控制符）全去
_NON_KEEP_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff\u0370-\u03ff+\-*/=<>^'_]+")
_WS_RE = re.compile(r"\s+")


def normalize_stem(stem: str | None) -> str:
    """返回归一化后的题干文本；空题干返回空串。"""
    text = unicodedata.normalize("NFKC", stem or "")
    text = _HTML_TAG_RE.sub("", text)
    text = _MD_MARKS_RE.sub("", text)
    text = text.lower()
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        # 行首可能叠加「12. (3)」之类，循环剥掉题号前缀
        for _ in range(3):
            new_line = _PREFIX_RE.sub("", line, count=1)
            if new_line == line:
                break
            line = new_line.lstrip()
        if line:
            lines.append(line)
    joined = "".join(lines)
    joined = _WS_RE.sub("", joined)
    return _NON_KEEP_RE.sub("", joined)


def norm_hash_of(stem: str | None) -> str | None:
    """归一化题干的 SHA-256；空题干返回 None（不作为重复依据）。"""
    norm = normalize_stem(stem)
    if not norm:
        return None
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _simhash_text(norm: str) -> int:
    """对归一化文本做 64-bit SimHash（2-gram + 3-gram 频次）。"""
    if not norm:
        return 0
    grams: Counter[str] = Counter()
    if len(norm) == 1:
        grams[norm] = 1
    else:
        for i in range(len(norm) - 1):
            grams[norm[i : i + 2]] += 1
        for i in range(len(norm) - 2):
            grams[norm[i : i + 3]] += 1
    vec = [0] * 64
    for gram, weight in grams.items():
        h = int.from_bytes(hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest(), "big")
        for bit in range(64):
            if (h >> bit) & 1:
                vec[bit] += weight
            else:
                vec[bit] -= weight
    val = 0
    for bit in range(64):
        if vec[bit] > 0:
            val |= 1 << bit
    return to_signed64(val)


def to_signed64(val: int) -> int:
    val &= MASK64
    return val - (1 << 64) if val >= (1 << 63) else val


def to_unsigned64(val: int | None) -> int:
    return (val or 0) & MASK64


def simhash_of(stem: str | None) -> int | None:
    """归一化题干的 SimHash（有符号 64 位整数，便于 SQLite 存储）；空题干返回 None。"""
    norm = normalize_stem(stem)
    if not norm:
        return None
    return _simhash_text(norm)


def compute_question_hashes(stem: str | None) -> tuple[str | None, int | None]:
    """一次归一化同时返回 (norm_hash, simhash)。"""
    norm = normalize_stem(stem)
    if not norm:
        return None, None
    return hashlib.sha256(norm.encode("utf-8")).hexdigest(), _simhash_text(norm)


def hamming_distance(a: int | None, b: int | None) -> int:
    """64-bit SimHash 汉明距离（按无符号位比较）。"""
    return (to_unsigned64(a) ^ to_unsigned64(b)).bit_count()


def trigram_jaccard(a: str | None, b: str | None) -> float:
    """归一化文本 3-gram Jaccard 相似度（0–1）。"""
    na, nb = normalize_stem(a), normalize_stem(b)
    if not na or not nb:
        return 0.0
    sa = {na[i : i + 3] for i in range(max(1, len(na) - 2))} if len(na) >= 3 else {na}
    sb = {nb[i : i + 3] for i in range(max(1, len(nb) - 2))} if len(nb) >= 3 else {nb}
    union = sa | sb
    return len(sa & sb) / len(union) if union else 0.0


def backfill_question_hashes(engine) -> int:  # noqa: ANN001
    """回填存量 questions 的 norm_hash / simhash（只补空值、幂等）。

    返回本次实际更新的行数；任何异常由调用方决定是否记录日志。
    """
    from sqlalchemy import text

    updated = 0
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT id, stem FROM questions "
                "WHERE norm_hash IS NULL AND stem IS NOT NULL AND trim(stem) != ''"
            )
        ).fetchall()
        for qid, stem in rows:
            nh, sh = compute_question_hashes(stem)
            if nh is None:
                continue
            conn.execute(
                text("UPDATE questions SET norm_hash = :nh, simhash = :sh WHERE id = :qid"),
                {"nh": nh, "sh": sh, "qid": qid},
            )
            updated += 1
    return updated
