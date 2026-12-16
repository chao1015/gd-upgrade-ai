"""单词导入/导出解析：CSV、XLSX、TXT、Anki APKG。

职责：
- 格式检测（扩展名 + 文件魔数）
- 自动识别表头字段 / 无表头时按内容猜测列含义
- 生成前端预览数据（表头、前 50 行、映射建议、重复与格式校验统计）
- 导出 CSV / XLSX 与空白模板
"""

from __future__ import annotations

import csv
import html
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

WORD_FIELDS = (
    "word",
    "phonetic",
    "meaning",
    "definition",
    "part_of_speech",
    "example",
    "example_translation",
    "synonyms",
    "antonyms",
    "audio_url",
)

FIELD_LABELS = {
    "word": "英文单词",
    "phonetic": "音标",
    "meaning": "中文释义",
    "definition": "英文释义",
    "part_of_speech": "词性",
    "example": "英文例句",
    "example_translation": "例句翻译",
    "synonyms": "同义词",
    "antonyms": "反义词",
    "audio_url": "发音音频链接",
}

ALIASES: dict[str, list[str]] = {
    "word": [
        "word", "words", "单词", "英文", "英文单词", "词汇", "单词拼写", "拼写", "english",
        "englishword", "vocabulary", "term", "spelling", "wordlist", "单词表",
    ],
    "phonetic": ["phonetic", "phonetics", "音标", "读音", "ipa", "pronunciation", "发音"],
    "meaning": [
        "meaning", "中文", "中文释义", "释义", "词义", "含义", "意思", "翻译", "中文意思",
        "中文翻译", "chinese", "translation", "translate", "cn", "词义解释", "中文解释",
    ],
    "definition": ["definition", "英文释义", "英文解释", "英译", "英文意思", "englishdefinition", "def"],
    "part_of_speech": ["part_of_speech", "partofspeech", "pos", "词性", "词类", "词性缩写"],
    "example": [
        "example", "examples", "例句", "英文例句", "例句英文", "sentence", "examplesentence",
        "sentences", "example_sentence",
    ],
    "example_translation": [
        "example_translation", "例句翻译", "例句中文", "例句译文", "例句翻译中文",
        "sentence_translation", "sentence_translate", "exampletranslate", "中文例句",
    ],
    "synonyms": ["synonyms", "synonym", "同义词", "近义词"],
    "antonyms": ["antonyms", "antonym", "反义词"],
    "audio_url": [
        "audio_url", "audiourl", "audio", "音频", "音频链接", "发音链接", "发音音频",
        "audiolink", "音频地址", "发音",
    ],
}

PHONETIC_CHARS = set("ɑɒɔəɛɜɪʊʌæθðʃʒŋˈˌːɚɝɐɤɨʉɯɰɾɹɫʎɲɳʈɖɕʑ")
POS_RE = re.compile(r"^(n|v|vt|vi|adj|adv|prep|conj|pron|num|art|int|aux|abbr|phr)\.", re.I)
AUDIO_RE = re.compile(r"^(https?://|/.*\.(mp3|wav|ogg|m4a)$)|\.(mp3|wav|ogg|m4a)(\?.*)?$", re.I)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PHONETIC_RE = re.compile(r"^[/\[][^/\[\]]{1,80}[/\]]$")


def _norm(s: str) -> str:
    return re.sub(r"[\s_\-()（）\[\]【】:：/]+", "", (s or "").strip().lower())


_ALIAS_INDEX: dict[str, str] = {}
for _field, _names in ALIASES.items():
    for _name in _names:
        _ALIAS_INDEX[_norm(_name)] = _field


@dataclass
class ParsedFile:
    format: str
    headers: list[str]
    rows: list[list[str]]
    has_header: bool
    mapping: dict[str, int | None] = field(default_factory=dict)
    total_rows: int = 0
    notes: list[str] = field(default_factory=list)


class ImportError_(ValueError):
    """导入文件格式错误（用户可读提示）。"""


def _decode_text(content: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "big5"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return str(v)
    return str(v).strip()


def _is_blank_row(row: list[str]) -> bool:
    return all(not str(c).strip() for c in row)


def _clean_html(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(div|p|li|tr)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def _looks_phonetic(s: str) -> bool:
    s = s.strip()
    if not s or len(s) > 80:
        return False
    if PHONETIC_RE.match(s):
        return True
    return bool(PHONETIC_CHARS & set(s))


def _is_audio(s: str) -> bool:
    s = s.strip()
    return bool(s) and len(s) <= 300 and bool(AUDIO_RE.search(s))


def _column_values(rows: list[list[str]], ncols: int, limit: int = 200) -> list[list[str]]:
    cols: list[list[str]] = [[] for _ in range(ncols)]
    for row in rows[:limit]:
        for i in range(min(ncols, len(row))):
            v = str(row[i]).strip()
            if v:
                cols[i].append(v)
    return cols


def _guess_from_content(columns: list[list[str]]) -> dict[str, int | None]:
    mapping: dict[str, int | None] = {f: None for f in WORD_FIELDS}
    if not columns:
        return mapping
    non_empty = [i for i, c in enumerate(columns) if c]
    if not non_empty:
        return mapping

    # 第一列有英文的列视为单词列
    word_col = None
    for i in non_empty:
        sample = columns[i][:30]
        eng = sum(1 for v in sample if re.search(r"[A-Za-z]", v) and len(v) <= 40)
        if eng >= max(1, len(sample) * 0.6) and not any(_looks_phonetic(v) for v in sample[:5]):
            word_col = i
            break
    if word_col is None:
        word_col = non_empty[0]
    mapping["word"] = word_col

    for i in non_empty:
        if i == word_col:
            continue
        vals = columns[i][:80]
        n = max(1, len(vals))
        phonetic_ratio = sum(1 for v in vals if _looks_phonetic(v)) / n
        pos_ratio = sum(1 for v in vals if POS_RE.match(v)) / n
        cjk_ratio = sum(1 for v in vals if CJK_RE.search(v)) / n
        audio_ratio = sum(1 for v in vals if _is_audio(v)) / n
        avg_len = sum(len(v) for v in vals) / n

        if audio_ratio >= 0.6 and mapping["audio_url"] is None:
            mapping["audio_url"] = i
        elif phonetic_ratio >= 0.5 and mapping["phonetic"] is None:
            mapping["phonetic"] = i
        elif cjk_ratio >= 0.3:
            if mapping["meaning"] is None:
                mapping["meaning"] = i
            elif mapping["example_translation"] is None and avg_len >= 8:
                mapping["example_translation"] = i
        elif pos_ratio >= 0.5 and mapping["part_of_speech"] is None:
            mapping["part_of_speech"] = i
        elif re.search(r"[A-Za-z]", " ".join(vals[:5])) and avg_len >= 10:
            if mapping["example"] is None:
                mapping["example"] = i
            elif mapping["definition"] is None:
                mapping["definition"] = i
    return mapping


def _guess_from_headers(headers: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    used: set[int] = set()
    norm_headers = [_norm(h) for h in headers]
    # 先精确命中，再包含命中；"例句翻译" 这类更长的字段优先
    for field_name in (
        "word", "example_translation", "part_of_speech", "phonetic", "meaning",
        "definition", "example", "synonyms", "antonyms", "audio_url",
    ):
        names = {_norm(a) for a in ALIASES[field_name]}
        for idx, nh in enumerate(norm_headers):
            if idx in used or not nh:
                continue
            if nh in names:
                mapping[field_name] = idx
                used.add(idx)
                break
    for field_name in (
        "word", "example_translation", "part_of_speech", "phonetic", "meaning",
        "definition", "example", "synonyms", "antonyms", "audio_url",
    ):
        if field_name in mapping:
            continue
        names = {_norm(a) for a in ALIASES[field_name]}
        for idx, nh in enumerate(norm_headers):
            if idx in used or not nh:
                continue
            if any(len(alias) >= 2 and alias in nh for alias in names):
                mapping[field_name] = idx
                used.add(idx)
                break
    return mapping


def _first_row_looks_like_header(first_row: list[str], has_alias_hit: bool) -> bool:
    if has_alias_hit:
        return True
    cells = [c.strip() for c in first_row if c.strip()]
    if len(cells) < 2:
        return False
    first = cells[0]
    data_like = bool(re.fullmatch(r"[A-Za-z][A-Za-z'’\- ]{0,39}", first))
    others_data = any(
        CJK_RE.search(c) or _looks_phonetic(c) or POS_RE.match(c) for c in cells[1:]
    )
    if data_like and others_data:
        return False
    return True


def _detect_mapping(headers: list[str], rows: list[list[str]], has_header: bool) -> dict[str, int | None]:
    ncols = max([len(headers)] + [len(r) for r in rows[:50]]) if (headers or rows) else 0
    columns = _column_values(rows, ncols)
    mapping = _guess_from_content(columns)
    if has_header:
        header_map = _guess_from_headers(headers)
        for field_name, col in header_map.items():
            for other, other_col in mapping.items():
                if other != field_name and other_col == col:
                    mapping[other] = None
            mapping[field_name] = col
    return mapping


# ---------------------------------------------------------------- 各格式解析


def _parse_csv(text: str) -> tuple[list[str], list[list[str]], bool]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ImportError_("CSV 文件是空的")
    sample = "\n".join(lines[:30])
    best_delim = ","
    best_score = -1.0
    for delim in (",", "\t", ";", "|"):
        try:
            parsed = list(csv.reader(io.StringIO(sample), delimiter=delim))
        except csv.Error:
            continue
        counts = [len(r) for r in parsed if not _is_blank_row(r)]
        if not counts:
            continue
        mode_count = Counter(counts).most_common(1)[0][0]
        if mode_count < 2:
            continue
        consistency = sum(1 for c in counts if c == mode_count) / len(counts)
        score = consistency * mode_count
        if score > best_score:
            best_score = score
            best_delim = delim
    reader = csv.reader(io.StringIO(text), delimiter=best_delim)
    table: list[list[str]] = []
    for row in reader:
        if _is_blank_row(row):
            continue
        table.append([_cell_str(c) for c in row])
    if not table:
        raise ImportError_("CSV 文件里没有有效数据")
    ncols = max(len(r) for r in table)
    table = [r + [""] * (ncols - len(r)) for r in table]
    first = table[0]
    has_alias_hit = any(c.strip() and _norm(c) in _ALIAS_INDEX for c in first)
    has_header = _first_row_looks_like_header(first, has_alias_hit)
    headers = [c.strip() or f"列{i + 1}" for i, c in enumerate(table[0])] if has_header else [
        f"列{i + 1}" for i in range(ncols)
    ]
    rows = table[1:] if has_header else table
    if not rows:
        raise ImportError_("只有表头，没有单词数据")
    return headers, rows, has_header


def _parse_xlsx(content: bytes) -> tuple[list[str], list[list[str]], bool]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise ImportError_("服务器缺少 openpyxl，无法读取 XLSX") from exc
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ImportError_(f"无法读取 XLSX 文件：{exc}") from exc
    try:
        ws = wb.worksheets[0]
        table: list[list[str]] = []
        for idx, row in enumerate(ws.iter_rows(values_only=True)):
            if idx > 100000:
                raise ImportError_("单次最多导入 100000 行")
            cells = [_cell_str(v) for v in row]
            while cells and not cells[-1]:
                cells.pop()
            if not cells or _is_blank_row(cells):
                continue
            table.append(cells)
    finally:
        wb.close()
    if not table:
        raise ImportError_("XLSX 文件里没有有效数据")
    ncols = max(len(r) for r in table)
    table = [r + [""] * (ncols - len(r)) for r in table]
    first = table[0]
    has_alias_hit = any(c.strip() and _norm(c) in _ALIAS_INDEX for c in first)
    has_header = _first_row_looks_like_header(first, has_alias_hit)
    headers = [c.strip() or f"列{i + 1}" for i, c in enumerate(table[0])] if has_header else [
        f"列{i + 1}" for i in range(ncols)
    ]
    rows = table[1:] if has_header else table
    if not rows:
        raise ImportError_("只有表头，没有单词数据")
    return headers, rows, has_header


def _parse_txt(text: str) -> tuple[list[str], list[list[str]], bool]:
    raw_lines = [ln.rstrip("\r\n") for ln in text.splitlines()]
    raw_lines = [ln for ln in raw_lines if ln.strip() and not ln.lstrip().startswith("#")]
    if not raw_lines:
        raise ImportError_("TXT 文件是空的")
    table: list[list[str]] = []
    for line in raw_lines:
        if "\t" in line:
            parts = line.split("\t")
        elif re.search(r"\s{2,}", line):
            parts = re.split(r"\s{2,}", line.strip())
        elif " - " in line:
            parts = line.split(" - ", 1)
        elif "：" in line:
            parts = line.split("：", 1)
        elif ":" in line and re.match(r"^[A-Za-z][A-Za-z'’\- ]*:", line):
            parts = line.split(":", 1)
        else:
            parts = [line.strip()]
        table.append([p.strip() for p in parts])
    ncols = max(len(r) for r in table)
    table = [r + [""] * (ncols - len(r)) for r in table]
    first = table[0]
    has_alias_hit = any(c.strip() and _norm(c) in _ALIAS_INDEX for c in first)
    has_header = ncols >= 2 and has_alias_hit
    headers = [c.strip() or f"列{i + 1}" for i, c in enumerate(table[0])] if has_header else [
        f"列{i + 1}" for i in range(ncols)
    ]
    rows = table[1:] if has_header else table
    if not rows:
        raise ImportError_("只有表头，没有单词数据")
    return headers, rows, has_header


def _parse_apkg(content: bytes) -> tuple[list[str], list[list[str]], bool, list[str]]:
    notes_txt: list[str] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ImportError_("APKG 文件损坏或不是有效的 Anki 卡包") from exc
    with zf:
        names = set(zf.namelist())
        cand = None
        for name in ("collection.anki21", "collection.anki2"):
            if name in names:
                cand = name
                break
        if cand is None:
            if "collection.anki21b" in names:
                raise ImportError_("该 APKG 使用了新版 zstd 压缩格式，暂不支持；请在 Anki 中导出为 CSV 或旧版 APKG")
            raise ImportError_("APKG 中找不到 collection 数据库")
        db_bytes = zf.read(cand)
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".anki2")
    try:
        os.close(tmp_fd)
        Path(tmp_path).write_bytes(db_bytes)
        conn = sqlite3.connect(tmp_path)
        try:
            rows = conn.execute("SELECT flds FROM notes").fetchall()
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise ImportError_(f"APKG 数据库无法读取（可能是加密或压缩格式）：{exc}") from exc
    finally:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except OSError:
            pass

    if not rows:
        raise ImportError_("APKG 里没有笔记")

    table: list[list[str]] = []
    for (flds,) in rows:
        fields = [_clean_html(part) for part in str(flds).split("\x1f")]
        # 去掉 Anki 音频标签包裹后残留的方括号标记
        fields = [re.sub(r"\[sound:[^\]]*\]", "", f).strip() for f in fields]
        table.append(fields)
    ncols = max(len(r) for r in table)
    table = [r + [""] * (ncols - len(r)) for r in table]
    headers = [f"字段{i + 1}" for i in range(ncols)]
    return headers, table, False, ["APKG 按笔记字段顺序自动识别列；如字段错位可在预览中手动调整映射"]


def detect_format(filename: str, content: bytes) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext == ".apkg":
        return "apkg"
    if ext in (".xlsx", ".xlsm"):
        return "xlsx"
    if ext == ".xls":
        raise ImportError_("不支持旧版 .xls，请在 Excel 中另存为 .xlsx 或 CSV 后再导入")
    if ext == ".csv":
        return "csv"
    if ext in (".txt", ".tsv"):
        return "txt"
    # 无扩展名或未知扩展名：看魔数
    if content[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                names = set(zf.namelist())
                if "xl/workbook.xml" in names:
                    return "xlsx"
                if any(n.startswith("collection.anki") for n in names):
                    return "apkg"
        except zipfile.BadZipFile:
            pass
    if b"\x00" in content[:2048]:
        raise ImportError_("无法识别文件格式，请上传 CSV / XLSX / TXT / APKG")
    return "txt"


def parse_bytes(filename: str, content: bytes) -> ParsedFile:
    fmt = detect_format(filename, content)
    notes: list[str] = []
    if fmt == "xlsx":
        headers, rows, has_header = _parse_xlsx(content)
    elif fmt == "apkg":
        headers, rows, has_header, notes = _parse_apkg(content)
    elif fmt == "csv":
        headers, rows, has_header = _parse_csv(_decode_text(content))
    else:
        headers, rows, has_header = _parse_txt(_decode_text(content))

    if len(rows) > 100000:
        raise ImportError_("单次最多导入 100000 行，请拆分文件后重试")
    mapping = _detect_mapping(headers, rows, has_header)
    return ParsedFile(
        format=fmt,
        headers=headers,
        rows=rows,
        has_header=has_header,
        mapping=mapping,
        total_rows=len(rows),
        notes=notes,
    )


# ---------------------------------------------------------------- 记录校验


def clean_text(value: Any, limit: int = 2000) -> str:
    if value is None:
        return ""
    return str(value).replace("\x00", "").strip()[:limit]


def normalize_word(word: str) -> str:
    return re.sub(r"\s+", " ", (word or "").strip()).lower()


def build_record(row: list[str], mapping: dict[str, Any]) -> tuple[dict[str, str] | None, str | None]:
    """按字段映射取出一行 → 标准记录；返回 (record, error)。"""
    record: dict[str, str] = {}
    for field_name in WORD_FIELDS:
        raw_idx = mapping.get(field_name)
        if raw_idx is None or raw_idx == "":
            record[field_name] = ""
            continue
        try:
            idx = int(raw_idx)
        except (TypeError, ValueError):
            record[field_name] = ""
            continue
        record[field_name] = clean_text(row[idx] if 0 <= idx < len(row) else "")
    word = re.sub(r"\s+", " ", record.get("word", "")).strip()
    if not word:
        return None, "单词为空"
    if len(word) > 120:
        return None, "单词超过 120 个字符"
    if not re.search(r"[A-Za-z]", word):
        return None, "单词不含英文字母"
    record["word"] = word
    if len(record.get("phonetic", "")) > 120:
        record["phonetic"] = record["phonetic"][:120]
    if len(record.get("part_of_speech", "")) > 64:
        record["part_of_speech"] = record["part_of_speech"][:64]
    if len(record.get("audio_url", "")) > 300:
        record["audio_url"] = record["audio_url"][:300]
    return record, None


# ---------------------------------------------------------------- 导出 / 模板

EXPORT_HEADERS = list(WORD_FIELDS)


def _word_to_row(w: Any) -> list[str]:
    return [getattr(w, f, "") or "" for f in WORD_FIELDS]


def words_to_csv(words: list[Any]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(EXPORT_HEADERS)
    for w in words:
        writer.writerow(_word_to_row(w))
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def words_to_xlsx(words: list[Any]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "words"
    ws.append(EXPORT_HEADERS)
    for w in words:
        ws.append(_word_to_row(w))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def build_template(fmt: str) -> tuple[bytes, str, str]:
    rows = [
        ["abandon", "/əˈbændən/", "v. 放弃；抛弃", "to leave sb/sth completely", "v.",
         "He decided to abandon the plan.", "他决定放弃这个计划。", "give up; desert", "keep; retain", ""],
        ["benefit", "/ˈbenɪfɪt/", "n. 益处 v. 受益", "an advantage or profit", "n./v.",
         "Reading brings many benefits.", "阅读带来很多益处。", "advantage; gain", "harm; damage", ""],
    ]
    buf_words = [_SimpleWord(r) for r in rows]
    if fmt == "xlsx":
        return words_to_xlsx(buf_words), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "vocab_template.xlsx"
    return words_to_csv(buf_words), "text/csv; charset=utf-8", "vocab_template.csv"


class _SimpleWord:
    def __init__(self, row: list[str]):
        for f, v in zip(WORD_FIELDS, row):
            setattr(self, f, v)


def sample_apkg_info() -> str:  # pragma: no cover - 文档用
    return json.dumps({"formats": ["csv", "xlsx", "txt", "apkg"]})
