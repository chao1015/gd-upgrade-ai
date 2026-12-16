"""把 CSV / XLSX 里的题目解析成统一结构。

真实现场是这样的：从别处拿来的题库，列名五花八门——「题型 / 类型 / type」、
「题干 / 题目 / 问题 / stem」；选项有的拆成 A/B/C/D 四列，有的全挤在一格写成
"A. xxx；B. yyy"；Excel 另存的 CSV 还常常是 GBK 不是 UTF-8；判断题答案写「对」
也写「√」也写「T」。

这些都得认。否则用户每导一次题库就要先手工洗一遍表，那还不如手输。
"""

from __future__ import annotations

import csv
import io
import re

MAX_ROWS = 2000

TYPE_ALIASES = {
    "single": "single",
    "单选": "single",
    "单选题": "single",
    "单项选择": "single",
    "选择": "single",
    "选择题": "single",
    "multiple": "multiple",
    "多选": "multiple",
    "多选题": "multiple",
    "多项选择": "multiple",
    "judge": "judge",
    "判断": "judge",
    "判断题": "judge",
    "对错": "judge",
    "fill": "fill",
    "填空": "fill",
    "填空题": "fill",
    "code": "code",
    "编程": "code",
    "编程题": "code",
    "代码": "code",
    "代码题": "code",
    "subjective": "subjective",
    "主观": "subjective",
    "主观题": "subjective",
    "简答": "subjective",
    "简答题": "subjective",
    "问答": "subjective",
    "论述": "subjective",
}

FIELD_ALIASES = {
    "type": {"type", "题型", "类型", "题目类型"},
    "stem": {"stem", "题干", "题目", "问题", "试题", "题目内容"},
    "answer": {"answer", "答案", "正确答案", "参考答案"},
    "answer_alt": {"answer_alt", "备选答案", "其他答案", "可接受答案", "同义答案"},
    "analysis": {"analysis", "解析", "答案解析", "说明", "解答"},
    "score": {"score", "分值", "分数", "每题分值", "得分"},
    "difficulty": {"difficulty", "难度", "难易度"},
    "source": {"source", "来源", "出处"},
    "node": {"node", "node_id", "知识点", "考点", "知识"},
    "options": {"options", "选项"},
}

TRUE_WORDS = {"T", "TRUE", "1", "对", "正确", "√", "是", "Y", "YES"}
FALSE_WORDS = {"F", "FALSE", "0", "错", "错误", "×", "否", "N", "NO"}

OPTION_RE = re.compile(r"^\s*([A-Fa-f])\s*[.、:：)）]\s*(.+?)\s*$")
SPLIT_RE = re.compile(r"[;；\n\|]+")


def _key(value: object) -> str:
    return str(value or "").strip().lower().replace(" ", "")


def _decode(content: bytes) -> str:
    # Excel 在中文 Windows 上"另存为 CSV"默认就是 GBK，不试它的话大半用户第一次就失败
    for enc in ("utf-8-sig", "gbk", "utf-8", "big5"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文件编码，请用 Excel 另存为「CSV UTF-8」或直接上传 .xlsx")


def _read_csv(content: bytes) -> list[dict]:
    text = _decode(content)
    sample = text[:4096]
    delimiter = ","
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        pass
    # 只从嗅探结果里取分隔符，引号规则一律按标准来。
    # Sniffer 在含转义引号（""）的 C 语言题上会给出 doublequote=False，
    # 字段里的 "" 就被当成结束引号，整行从中间裂开——题干串到解析列、
    # 来源列里冒出答案。所以这里自己造 dialect，不采信它的引号规则。
    dialect = csv.excel
    dialect.delimiter = delimiter
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    return [dict(r) for r in reader]


def _read_xlsx(content: bytes) -> list[dict]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError(
            "没装 openpyxl，读不了 .xlsx。两种办法：把表另存为 CSV，"
            "或在 backend 目录执行 pip install openpyxl"
        ) from exc

    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    out = []
    for r in rows[1:]:
        if all(c is None or str(c).strip() == "" for c in r):
            continue
        out.append({header[i]: r[i] for i in range(min(len(header), len(r)))})
    wb.close()
    return out


def _norm_options(low: dict, raw_row: dict) -> list[dict]:
    opts: list[dict] = []

    packed = None
    for k, v in low.items():
        if k in FIELD_ALIASES["options"]:
            packed = v
            break

    if packed:
        parts = [p.strip() for p in SPLIT_RE.split(str(packed)) if p.strip()]
        for part in parts:
            m = OPTION_RE.match(part)
            if m:
                opts.append({"key": m.group(1).upper(), "text": m.group(2).strip()})
        if not opts:
            for idx, part in enumerate(parts):
                opts.append({"key": "ABCDEF"[idx], "text": part})

    if not opts:
        for letter in "abcdef":
            candidates = [letter, f"option_{letter}", f"选项{letter.upper()}", f"选项{letter}"]
            for cand in candidates:
                if cand in low and str(low[cand] or "").strip():
                    opts.append({"key": letter.upper(), "text": str(low[cand]).strip()})
                    break

    return opts


def _norm_answer(qtype: str, answer: str) -> str:
    answer = (answer or "").strip()
    if not answer:
        return ""
    if qtype in ("single", "multiple"):
        letters = sorted({ch for ch in answer.upper() if ch in "ABCDEF"})
        return "".join(letters)
    if qtype == "judge":
        token = answer.upper()
        if token in TRUE_WORDS:
            return "T"
        if token in FALSE_WORDS:
            return "F"
        return answer
    return answer


def normalize(raw: dict, row_no: int) -> dict:
    low = {_key(k): v for k, v in raw.items() if k is not None}

    def field(name: str):
        for k, v in low.items():
            if k in FIELD_ALIASES[name]:
                return v
        return None

    stem = str(field("stem") or "").strip()
    if not stem:
        raise ValueError("题干为空")

    raw_type = _key(field("type"))
    qtype = TYPE_ALIASES.get(raw_type, "single")

    options = _norm_options(low, raw)
    if qtype == "judge" and not options:
        # 判断题在表格里通常不写选项，但作答界面需要按钮，这里补上默认的两个
        options = [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
    if qtype == "single" and not options:
        raise ValueError("单选题缺选项（需要 A/B/C/D 列或「选项」列）")

    answer = _norm_answer(qtype, str(field("answer") or ""))
    if not answer and qtype != "subjective":
        raise ValueError("答案为空")

    if qtype == "judge" and answer not in ("T", "F"):
        raise ValueError(f"判断题的答案认不出来：{answer!r}（写「对/错」或 T/F）")

    try:
        score = float(field("score") or 2.0)
    except (TypeError, ValueError):
        score = 2.0
    if score <= 0 or score > 50:
        score = 2.0

    try:
        difficulty = int(float(field("difficulty") or 3))
    except (TypeError, ValueError):
        difficulty = 3
    difficulty = max(1, min(5, difficulty))

    return {
        "row_no": row_no,
        "type": qtype,
        "stem": stem[:8000],
        "options": options or None,
        "answer": answer,
        "answer_alt": (str(field("answer_alt") or "").strip() or None),
        "analysis": (str(field("analysis") or "").strip() or None),
        "score": score,
        "difficulty": difficulty,
        "source": (str(field("source") or "").strip() or None),
        "node_hint": (str(field("node") or "").strip() or None),
    }


def parse(filename: str, content: bytes) -> tuple[list[dict], list[str]]:
    """返回 (规范化后的行, 错误信息)。坏行不中断整批导入。"""
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        raw_rows = _read_xlsx(content)
    elif name.endswith((".xls",)):
        raise ValueError("老式 .xls 读不了，请另存为 .xlsx 或 CSV")
    elif name.endswith((".csv", ".txt")):
        raw_rows = _read_csv(content)
    else:
        raise ValueError("只支持 .csv / .xlsx")

    if not raw_rows:
        raise ValueError("文件里没有数据行")
    if len(raw_rows) > MAX_ROWS:
        raise ValueError(f"一次最多导入 {MAX_ROWS} 行，这个文件有 {len(raw_rows)} 行，请拆开")

    rows: list[dict] = []
    errors: list[str] = []
    for idx, raw in enumerate(raw_rows, start=2):  # 第 1 行是表头
        try:
            rows.append(normalize(raw, idx))
        except ValueError as exc:
            if len(errors) < 30:
                errors.append(f"第 {idx} 行：{exc}")
    return rows, errors


CSV_TEMPLATE = (
    "题型,题干,选项A,选项B,选项C,选项D,答案,解析,分值,难度,来源,知识点\n"
    "单选,int 在常见平台上占几个字节？,1,2,4,8,C,标准只规定不小于 short，"
    "常见实现是 4 字节,2,2,自编,\n"
    "多选,下列属于 C 语言基本数据类型的有？,int,float,string,char,ABD,"
    "C 没有 string 类型,3,2,自编,\n"
    "判断,浮点数不能精确表示所有小数。,,,,,对,经典精度问题,1,1,自编,\n"
    "填空,C 语言中求字节数的运算符是 ______。,,,,,sizeof,sizeof 是编译期运算符,2,2,自编,\n"
)
