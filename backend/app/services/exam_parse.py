"""历年真题资料库（阶段二）：解析批次 + AI 拆题 + 答案卷匹配 + 确定性校验。

核心边界（docs/13-历年真题资料库方案.md v3 §11）：
- 一次解析 = 一个 `parse_batches` 批次；重解析/换模型永远新建批次，不覆盖旧候选与快照；
- AI 只做「抽取」：只提取原文明确出现的内容，不补全、不编分值、不冒充官方答案；
- 服务端确定性校验：选项/答案出处/题号匹配在本地复核，校验不过的答案移入
  `ai_suggested_answer` 并标 `answer_origin='inferred'`，绝不写 `answer`；
- 候选题只写入 `question_candidates`（待审），**绝不自动写入 questions 正式题库**；
- 失败时整批不落候选（`status='failed'`），旧生效批次与旧候选零变动。
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import OrderedDict
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import now_utc
from app.db.session import SessionLocal
from app.models import (
    ExamPaper,
    ExamPaperFile,
    ExamPaperPage,
    KnowledgeNode,
    ParseBatch,
    QuestionCandidate,
)
from app.models.exam_bank import CandidateRevision
from app.services import ai as ai_service
from app.services.exam_extract import ExtractionError, extract_paper_pages
from app.services.question_dedupe import compute_question_hashes
import hashlib

PROMPT_VERSION = "v1"
SCHEMA_VERSION = "v1"
PROMPT_VERSIONS = (PROMPT_VERSION,)
PARSE_MODES = ("initial", "retry", "reparse")

VALID_TYPES = {"single", "multiple", "judge", "fill", "code", "subjective", "unknown"}
TYPE_ALIASES = {
    "single_choice": "single",
    "multiple_choice": "multiple",
    "单选": "single",
    "单选题": "single",
    "多选": "multiple",
    "多选题": "multiple",
    "判断": "judge",
    "判断题": "judge",
    "填空": "fill",
    "填空题": "fill",
    "编程": "code",
    "编程题": "code",
    "解答": "subjective",
    "解答题": "subjective",
    "计算题": "subjective",
    "综合题": "subjective",
    "证明题": "subjective",
    "应用题": "subjective",
}
CHOICE_TYPES = ("single", "multiple")


class ParseFormatError(RuntimeError):
    """AI 返回格式不符合约定（整批不入库，不猜测性容错）。"""


class ParseSetupError(RuntimeError):
    """解析前置条件不满足。"""


# ---------------------------------------------------------------------------
# AI 结构化输出模型（严格校验；只收紧字段，不补内容）
# ---------------------------------------------------------------------------


def _coerce_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _coerce_int(v: Any) -> int | None:
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else None
    s = str(v).strip()
    try:
        return int(s)
    except ValueError:
        return None


class _AIOption(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str = ""
    text: str = ""

    @model_validator(mode="before")
    @classmethod
    def _from_string(cls, v: Any) -> Any:
        """允许 AI 把选项写成 "A. 内容" 这类字符串（只做机械拆字母，不改内容）。"""
        if isinstance(v, str):
            m = re.match(r"^\s*([A-Za-z])\s*[.、:：)）]?\s*(.*)$", v, flags=re.S)
            if m:
                return {"key": m.group(1), "text": m.group(2)}
            return {"key": "", "text": v}
        return v

    @field_validator("key", "text", mode="before")
    @classmethod
    def _to_str(cls, v: Any) -> str:
        return "" if v is None else str(v)


class _AIQuestion(BaseModel):
    model_config = ConfigDict(extra="ignore")

    seq: str | None = None
    section: str | None = None
    type: str = "unknown"
    stem: str = ""
    options: list[_AIOption] = Field(default_factory=list)
    answer: str | None = None
    answer_page_no: int | None = None
    answer_raw_text: str | None = None
    answer_suggested: str | None = None
    analysis: str | None = None
    score: float | None = None
    difficulty: int | None = None
    node_ids: list[int] = Field(default_factory=list)
    confidence: str = "low"
    stem_page_no: int | None = None
    raw_text: str | None = None

    @field_validator("seq", "section", "answer", "answer_raw_text", "answer_suggested", "analysis", "raw_text", mode="before")
    @classmethod
    def _opt_str(cls, v: Any) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        return s or None

    @field_validator("type", "stem", "confidence", mode="before")
    @classmethod
    def _str(cls, v: Any) -> str:
        return "" if v is None else str(v).strip()

    @field_validator("options", mode="before")
    @classmethod
    def _opt_list(cls, v: Any) -> Any:
        return [] if v is None else v

    @field_validator("seq", "stem_page_no", "answer_page_no", mode="before")
    @classmethod
    def _seq_or_int(cls, v: Any) -> Any:
        # 只接受数字或字符串，避免把题号 1 误变 None（seq 单独处理）
        return v

    @field_validator("score", mode="before")
    @classmethod
    def _v_score(cls, v: Any) -> float | None:
        return _coerce_float(v)

    @field_validator("difficulty", mode="before")
    @classmethod
    def _v_diff(cls, v: Any) -> int | None:
        return _coerce_int(v)

    @field_validator("stem_page_no", "answer_page_no", mode="before")
    @classmethod
    def _v_page(cls, v: Any) -> int | None:
        return _coerce_int(v)

    @field_validator("node_ids", mode="before")
    @classmethod
    def _v_nodes(cls, v: Any) -> list[int]:
        if v is None:
            return []
        if isinstance(v, (str, int)):
            v = [v]
        out: list[int] = []
        if isinstance(v, list):
            for item in v:
                iv = _coerce_int(item)
                if iv is not None:
                    out.append(iv)
        return out


class _AIAnswerItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    seq: str = ""
    answer: str = ""
    analysis: str | None = None
    page_no: int | None = None
    raw_text: str | None = None

    @field_validator("seq", "answer", mode="before")
    @classmethod
    def _to_str(cls, v: Any) -> str:
        return "" if v is None else str(v).strip()

    @field_validator("analysis", "raw_text", mode="before")
    @classmethod
    def _opt_str(cls, v: Any) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        return s or None

    @field_validator("page_no", mode="before")
    @classmethod
    def _v_page(cls, v: Any) -> int | None:
        return _coerce_int(v)


# ---------------------------------------------------------------------------
# 文本归一化与校验辅助
# ---------------------------------------------------------------------------

_WS_PUNCT_RE = re.compile(r"[\s\u3000，。；：、,.;:!?！？\"'“”‘’（）()\[\]【】《》<>·—\-–_~`]+")
_SEQ_STRIP_RE = re.compile(r"[\s.．、,，:：;；()（）\[\]【】第题号]+")


def _norm_text(s: str | None) -> str:
    """归一化用于原文包含校验：NFKC + 小写 + 去空白与常见标点。"""
    if not s:
        return ""
    text = unicodedata.normalize("NFKC", s).lower()
    text = _WS_PUNCT_RE.sub("", text)
    return text


def _contains(haystack: str | None, needle: str | None) -> bool:
    n = _norm_text(needle)
    if not n:
        return False
    return n in _norm_text(haystack)


def _seq_key(seq: str | None) -> str:
    """题号归一化键：全半角统一、去空白/标点/「第…题」前后缀，保留字母数字与汉字。"""
    if not seq:
        return ""
    text = unicodedata.normalize("NFKC", str(seq)).strip()
    text = _SEQ_STRIP_RE.sub("", text).lower()
    return text


def _norm_type(raw: str | None) -> str:
    t = (raw or "").strip().lower()
    t = TYPE_ALIASES.get(t, t)
    return t if t in VALID_TYPES else "unknown"


def _norm_confidence(raw: str | None) -> str:
    c = (raw or "").strip().lower()
    return c if c in ("high", "medium", "low") else "low"


def _extract_json_object(content: str) -> dict[str, Any]:
    """从 AI 返回中解析 JSON 对象；只有代码围栏/首尾定位这类格式容错，不做内容猜测。"""
    text = (content or "").strip()
    if not text:
        raise ParseFormatError("AI 返回内容为空")
    candidates: list[str] = [text]
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S | re.I)
    if fence:
        candidates.insert(0, fence.group(1).strip())
    first, last = text.find("{"), text.rfind("}")
    if first != -1 and last > first:
        candidates.append(text[first : last + 1])
    last_err: Exception | None = None
    for cand in candidates:
        if not cand:
            continue
        try:
            data = json.loads(cand)
        except ValueError as exc:
            last_err = exc
            continue
        if isinstance(data, dict):
            return data
        raise ParseFormatError("AI 返回的 JSON 顶层必须是对象")
    raise ParseFormatError(f"AI 返回格式不是合法 JSON：{type(last_err).__name__ if last_err else '未知'}")


# ---------------------------------------------------------------------------
# 提示词
# ---------------------------------------------------------------------------

QUESTION_SYSTEM_PROMPT = """你是「广东专升本历年真题」结构化抽取器。只做「抽取」，严禁答题、改写或补全。
硬性规则：
1. 只抽取原文中明确出现的题目；题干、选项、答案、解析、分值、题号、大题标题必须忠实原文，不得推测或编造。
2. 输出必须是单个 JSON 对象：{"questions":[...]}，不要输出 JSON 之外的任何解释文字。
3. 每道题的字段：
   - seq：题号原文（如 "1"、"12"）；section：大题标题原文（如 "一、单项选择题"）；
   - type：single(单选) / multiple(多选) / judge(判断) / fill(填空) / code(编程) / subjective(计算·解答·证明·综合) / unknown；
   - stem：题干原文（保留数学符号/公式，可用纯文本或 LaTeX）；options：[{"key":"A","text":"..."}]，无选项填 []；
   - answer：仅当原文明确给出本题答案时填写（题目卷末尾的参考答案区/解析中的答案），否则填 null；
   - answer_page_no：答案所在页的「原文页码」（必须使用下面标注的页码数字）；answer_raw_text：包含答案的原文片段（必须逐字来自原文，含答案字符本身）；
   - answer_suggested：仅当原文完全没有答案、而你能够推导时填写（服务端会标记为 AI 推测，绝不会作为官方答案）；无则 null；
   - analysis：原文给出的解析/解题过程（忠实原文，没有则 null）；
   - score：原文明确标注的分值（数字）；未标注填 null，不得按经验编造；difficulty：1-5 整数估计；node_ids：从给定知识点清单中选择最匹配的 id（可多个，无匹配填 []）；
   - confidence：high / medium / low；raw_text：本题对应的原文片段（逐字，从题号到本题末尾）；
   - stem_page_no：题干所在页的「原文页码」。
4. 答案未在原文出现时必须填 null，禁止把推导结果写进 answer。
5. 知识点清单（只能从中选择 node_ids，不得编造 id）：
{catalog}
"""

ANSWER_SYSTEM_PROMPT = """你是参考答案抽取器。只抽取原文中明确出现的题号、答案与解析，严禁推测或补全。
硬性规则：
1. 输出必须是单个 JSON 对象：{"answers":[{"seq":"1","answer":"A","analysis":"...或null","page_no":1,"raw_text":"逐字原文片段"}]}，不要输出 JSON 之外的解释文字。
2. 本页出现的每一道题都要输出一条记录（选择题、填空题、计算题、解答题、证明题都要），不得只抽选择题，也不得因答案是公式/推导而省略该题。
3. seq 为题号原文；page_no 使用下面标注的「原文页码」数字。
4. answer 必须是原文中表示该题最终结论/结果的那一小段文字（选择题为 "A" / "AB" 等；其他题型从原文中逐字截取最终结果，保持原有符号与 LaTeX 写法，不要改写成等价形式，也不要自行推导）。
5. raw_text 必须是包含该题题号、answer 字面内容及推导过程的逐字原文片段（必须能在原文中逐字找到，且其中包含 answer 本身）。
6. analysis 填原文的解析/推导（忠实原文；较长时可只保留关键步骤，但不得改写结论）。
7. 原文没有答案或看不清的题不要输出，不得猜测答案，也不要输出原文中不存在的题号。
"""


def _knowledge_catalog(db: Session, subject_id: int) -> tuple[str, set[int]]:
    rows = db.execute(
        select(KnowledgeNode.id, KnowledgeNode.title, KnowledgeNode.level)
        .where(KnowledgeNode.subject_id == subject_id)
        .order_by(KnowledgeNode.level, KnowledgeNode.sort_order, KnowledgeNode.id)
        .limit(600)
    ).all()
    ids = {int(r[0]) for r in rows}
    lines = [f"- {r[0]}: {r[1]}（第{r[2]}级）" for r in rows]
    return ("\n".join(lines) if lines else "（该科目暂无知识点，node_ids 填 []）"), ids


# ---------------------------------------------------------------------------
# 页面组装
# ---------------------------------------------------------------------------


def _page_rows(db: Session, paper_id: int, role: str) -> list[dict[str, Any]]:
    """按文件顺序取出某角色（题目卷/答案卷）的页面，赋予 1..N 的「原文页码」标签。"""
    rows = db.execute(
        select(ExamPaperPage, ExamPaperFile.filename)
        .join(ExamPaperFile, ExamPaperFile.id == ExamPaperPage.file_id)
        .where(ExamPaperPage.paper_id == paper_id, ExamPaperFile.role == role)
        .order_by(ExamPaperFile.sort_order, ExamPaperFile.id, ExamPaperPage.page_no)
    ).all()
    out: list[dict[str, Any]] = []
    for page, filename in rows:
        out.append({"page": page, "filename": filename})
    for idx, item in enumerate(out, start=1):
        item["label"] = idx
    return out


def _render_pages(items: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for it in items:
        page = it["page"]
        text = (page.text_content or "").strip() or "（本页无可识别文本）"
        parts.append(f"===== 原文页码 {it['label']}（文件：{it['filename']} 第{page.page_no}页）=====\n{text}")
    return "\n\n".join(parts)


def _chunk_items(items: list[dict[str, Any]], max_chars: int) -> list[list[dict[str, Any]]]:
    """按字符数把页面分组（不拆页），保证单次请求不超上下文。"""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    size = 0
    for it in items:
        text_len = len(it["page"].text_content or "")
        if current and size + text_len > max_chars:
            chunks.append(current)
            current, size = [], 0
        current.append(it)
        size += text_len + 80
    if current:
        chunks.append(current)
    return chunks


def _locate_item(items: list[dict[str, Any]], snippet: str | None) -> dict[str, Any] | None:
    if not snippet:
        return None
    for it in items:
        if _contains(it["page"].text_content, snippet):
            return it
    return None


# ---------------------------------------------------------------------------
# AI 调用
# ---------------------------------------------------------------------------


async def _call_ai(
    db: Session,
    messages: list[dict[str, Any]],
    *,
    model_id: str | None,
    purpose: str,
    max_tokens: int | None = None,
) -> tuple[dict[str, Any], str | None, str | None]:
    res = await ai_service.complete(
        messages,
        db=db,
        model_id=model_id or None,
        purpose=purpose,
        temperature=0.1,
        max_tokens=max_tokens or settings.exam_parse_max_tokens,
    )
    data = _extract_json_object(res.content)
    return data, res.model_id, res.model


async def _parse_question_chunk(
    db: Session,
    chunk: list[dict[str, Any]],
    *,
    system: str,
    model_id: str | None,
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], str | None]:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "以下是试卷原文，请按规则逐题抽取：\n\n" + _render_pages(chunk)},
    ]
    data, used_model, _ = await _call_ai(
        db, messages, model_id=model_id, purpose="exam_parse"
    )
    if "questions" not in data or not isinstance(data["questions"], list):
        raise ParseFormatError("AI 返回缺少 questions 数组")
    items: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for idx, item in enumerate(data["questions"]):
        if not isinstance(item, dict):
            raise ParseFormatError(f"questions[{idx}] 不是对象")
        try:
            q = _AIQuestion.model_validate(item)
        except ValidationError as exc:
            raise ParseFormatError(
                f"questions[{idx}] 字段校验失败：{exc.errors()[0].get('msg', '格式错误')}"
            ) from exc
        items.append((item, q.model_dump()))
    return items, used_model


async def _parse_questions(
    db: Session,
    paper_chunks: list[list[dict[str, Any]]],
    *,
    catalog: str,
    model_id: str | None,
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], str | None]:
    """返回 [(raw_question, validated_question)]；任何格式异常抛 ParseFormatError。

    单块返回非法 JSON（常见于输出被 max_tokens 截断）时，把该块按页对半拆开重试；
    只有单页仍失败才向上抛错，避免整卷因一处超长输出而作废。
    """
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    used_model: str | None = None
    system = QUESTION_SYSTEM_PROMPT.replace("{catalog}", catalog)
    for chunk in paper_chunks:
        try:
            items, chunk_model = await _parse_question_chunk(
                db, chunk, system=system, model_id=model_id
            )
        except ParseFormatError:
            if len(chunk) <= 1:
                raise
            mid = len(chunk) // 2
            left, lm_left = await _parse_questions(
                db, [chunk[:mid]], catalog=catalog, model_id=model_id
            )
            right, lm_right = await _parse_questions(
                db, [chunk[mid:]], catalog=catalog, model_id=model_id
            )
            out.extend(left)
            out.extend(right)
            used_model = lm_right or lm_left or used_model
            continue
        out.extend(items)
        used_model = chunk_model or used_model
    return out, used_model


async def _parse_answer_chunk(
    db: Session,
    chunk: list[dict[str, Any]],
    *,
    model_id: str | None,
) -> list[tuple[dict[str, Any], _AIAnswerItem]]:
    messages = [
        {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
        {"role": "user", "content": "以下是答案卷原文，请抽取每道题的答案：\n\n" + _render_pages(chunk)},
    ]
    data, _used_model, _ = await _call_ai(
        db, messages, model_id=model_id, purpose="exam_answer"
    )
    if "answers" not in data or not isinstance(data["answers"], list):
        raise ParseFormatError("AI 返回缺少 answers 数组")
    items: list[tuple[dict[str, Any], _AIAnswerItem]] = []
    for idx, item in enumerate(data["answers"]):
        if not isinstance(item, dict):
            raise ParseFormatError(f"answers[{idx}] 不是对象")
        try:
            a = _AIAnswerItem.model_validate(item)
        except ValidationError as exc:
            raise ParseFormatError(
                f"answers[{idx}] 字段校验失败：{exc.errors()[0].get('msg', '格式错误')}"
            ) from exc
        items.append((item, a))
    return items


async def _parse_answers(
    db: Session,
    answer_chunks: list[list[dict[str, Any]]],
    *,
    model_id: str | None,
) -> list[tuple[dict[str, Any], _AIAnswerItem]]:
    """抽取答案卷；非法 JSON（如输出截断）时按页对半拆分重试，单页仍失败才抛错。"""
    out: list[tuple[dict[str, Any], _AIAnswerItem]] = []
    for chunk in answer_chunks:
        try:
            out.extend(await _parse_answer_chunk(db, chunk, model_id=model_id))
        except ParseFormatError:
            if len(chunk) <= 1:
                raise
            mid = len(chunk) // 2
            out.extend(await _parse_answers(db, [chunk[:mid]], model_id=model_id))
            out.extend(await _parse_answers(db, [chunk[mid:]], model_id=model_id))
    return out


# ---------------------------------------------------------------------------
# 确定性校验与候选构造
# ---------------------------------------------------------------------------


def _validate_choice_answer(qtype: str, answer: str, option_keys: set[str]) -> tuple[bool, str | None]:
    """选择题答案必须是选项内字母（单选恰好 1 个；多选可多个）。"""
    if qtype not in CHOICE_TYPES:
        return True, None
    letters = [c.upper() for c in re.findall(r"[A-Za-z]", answer)]
    if not letters:
        return False, "答案不在选项内"
    if any(c not in option_keys for c in letters):
        return False, "答案不在选项内"
    uniq = list(dict.fromkeys(letters))
    if qtype == "single" and len(uniq) != 1:
        return False, "答案格式异常"
    return True, None


def _build_answer_index(
    raw_answers: list[tuple[dict[str, Any], _AIAnswerItem]],
    answer_items: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """按归一化题号建立答案索引；同一题号多个不同答案 → conflict（不选用）。"""
    index: dict[str, dict[str, Any]] = {}
    for raw, item in raw_answers:
        if not item.seq or not item.answer:
            continue
        key = _seq_key(item.seq)
        if not key:
            continue
        entry: dict[str, Any] = {
            "seq": item.seq,
            "answer": item.answer.strip(),
            "analysis": item.analysis,
            "raw": raw,
            "conflict": False,
            "verifiable": False,
            "page": None,
            "raw_text": None,
            "source_label": None,
        }
        page_item = None
        if item.page_no is not None:
            for it in answer_items:
                if it["label"] == item.page_no:
                    page_item = it
                    break
        if page_item is None:
            page_item = _locate_item(answer_items, item.raw_text)
        if page_item is not None:
            ok_snippet = bool(item.raw_text) and _contains(page_item["page"].text_content, item.raw_text)
            ok_answer = bool(item.raw_text) and _contains(item.raw_text, entry["answer"])
            if ok_snippet and ok_answer:
                entry["verifiable"] = True
                entry["page"] = page_item["page"]
                entry["raw_text"] = item.raw_text
                entry["source_label"] = page_item
            else:
                entry["source_label"] = page_item
        existing = index.get(key)
        if existing is None:
            index[key] = entry
        else:
            if _norm_text(existing["answer"]) != _norm_text(entry["answer"]):
                existing["conflict"] = True
            elif entry["verifiable"] and not existing["verifiable"]:
                # 重复条目中有一条可通过出处校验：保留可验证的那条
                index[key] = entry
    return index


def _option_keys(options: list[dict[str, str]] | None) -> set[str]:
    return {o["key"] for o in (options or []) if o.get("key")}


def _normalize_options(payload: list[_AIOption] | list[dict[str, Any]] | None) -> list[dict[str, str]] | None:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for opt in payload or []:
        if isinstance(opt, dict):
            key = str(opt.get("key") or "").strip().upper()
            text = str(opt.get("text") or "").strip()
        else:
            key = str(opt.key or "").strip().upper()
            text = str(opt.text or "").strip()
        if not key and not text:
            continue
        if not key:
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append({"key": key, "text": text})
    return out or None


def _make_flags(flags: list[str]) -> list[str]:
    return list(dict.fromkeys(flags))


def _build_candidates(
    paper: ExamPaper,
    batch: ParseBatch,
    raw_questions: list[tuple[dict[str, Any], dict[str, Any]]],
    paper_items: list[dict[str, Any]],
    answer_items: list[dict[str, Any]],
    answer_index: dict[str, dict[str, Any]],
    valid_node_ids: set[int],
    model_id: str | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """把 AI 输出转换为候选行（不写库），并套用全部确定性校验。"""
    paper_page_by_label = {it["label"]: it for it in paper_items}
    has_answer_volume = len(answer_items) > 0
    candidates: list[dict[str, Any]] = []
    dropped = 0
    seen_seq: dict[str, int] = {}
    seen_hash: dict[str, int] = {}
    stats = {"parsed_items": len(raw_questions), "dropped": 0, "flags": {}}

    for raw, q in raw_questions:
        stem = (q.get("stem") or "").strip()
        if not stem:
            dropped += 1
            continue

        qtype = _norm_type(q.get("type"))
        options = _normalize_options(q.get("options"))
        keys = _option_keys(options)
        confidence = _norm_confidence(q.get("confidence"))
        flags: list[str] = []

        # ---- 题面证据 ----
        raw_text = (q.get("raw_text") or "").strip() or None
        stem_page = paper_page_by_label.get(q.get("stem_page_no"))
        if stem_page is None and raw_text:
            stem_page = _locate_item(paper_items, raw_text)
        if raw_text:
            if stem_page is None or not _contains(stem_page["page"].text_content, raw_text):
                located = _locate_item(paper_items, raw_text)
                if located is not None:
                    stem_page = located
                else:
                    flags.append("原文片段未核实")
                    if stem_page is None:
                        stem_page = paper_items[0] if len(paper_items) == 1 else None
        else:
            flags.append("缺少原文片段")
            if stem_page is None and len(paper_items) == 1:
                stem_page = paper_items[0]
        if stem_page is None:
            flags.append("题面页码未识别")

        # ---- 题型/选项/分值/难度/知识点/置信度 ----
        if qtype == "unknown":
            flags.append("题型未识别")
        if qtype in CHOICE_TYPES and (not options or len(options) < 2):
            flags.append("选项缺失")
        score = q.get("score")
        if score is not None and score <= 0:
            score = None
        if score is None:
            flags.append("分值缺失")
        difficulty = q.get("difficulty")
        if difficulty is not None and not (1 <= difficulty <= 5):
            difficulty = None
        if difficulty is None:
            flags.append("难度未标注")
        raw_node_ids = [int(n) for n in (q.get("node_ids") or []) if int(n) in valid_node_ids]
        node_ids = list(dict.fromkeys(raw_node_ids))
        if not node_ids:
            flags.append("知识点未标注")
        if confidence == "low":
            flags.append("低置信")

        # ---- 答案与出处校验 ----
        seq = (q.get("seq") or "").strip() or None
        answer = (q.get("answer") or "").strip() or None
        answer_suggestion = (q.get("answer_suggested") or "").strip() or None
        answer_origin = "missing"
        answer_file_id = None
        answer_page_no = None
        answer_seq = None
        answer_raw_text = None
        answer_evidence: dict[str, Any] | None = None
        ai_suggested: str | None = None

        # 1) 试卷原文自带答案（题目卷答案区/解析）
        if answer:
            ans_page = paper_page_by_label.get(q.get("answer_page_no")) or stem_page
            snippet = (q.get("answer_raw_text") or "").strip() or None
            if snippet and ans_page and not _contains(ans_page["page"].text_content, snippet):
                located = _locate_item(paper_items, snippet)
                if located is not None:
                    ans_page = located
            ok_choice, choice_flag = _validate_choice_answer(qtype, answer, keys)
            if not ok_choice:
                flags.append(choice_flag or "答案不在选项内")
                answer = None
            elif (
                snippet
                and ans_page is not None
                and _contains(ans_page["page"].text_content, snippet)
                and _contains(snippet, answer)
            ):
                answer_origin = "official"
                answer_file_id = ans_page["page"].file_id
                answer_page_no = ans_page["page"].page_no
                answer_seq = seq
                answer_raw_text = snippet
                answer_evidence = {
                    "file_id": ans_page["page"].file_id,
                    "page_no": ans_page["page"].page_no,
                    "source_label": ans_page["label"],
                    "seq": seq,
                    "raw_text": snippet,
                    "origin": "paper",
                }
            else:
                # 原文找不到答案出处：不写 answer，只作为 AI 推测保留
                flags.append("答案未在原文找到")
                ai_suggested = answer
                answer = None
                answer_origin = "inferred"
            # 答案卷存在时做交叉核对（以题目卷答案为准，不一致提示人工确认）
            if answer_origin == "official" and has_answer_volume and seq:
                entry = answer_index.get(_seq_key(seq))
                if entry and not entry["conflict"] and _norm_text(entry["answer"]) != _norm_text(
                    answer or ""
                ):
                    flags.append("答案卷与题目卷不一致")
        else:
            # 2) 独立答案卷按题号匹配
            if has_answer_volume:
                entry = answer_index.get(_seq_key(seq)) if seq else None
                if entry is None:
                    flags.append("答案匹配不确定")
                elif entry["conflict"]:
                    flags.append("答案匹配不确定")
                else:
                    vol_answer = entry["answer"]
                    ok_choice, choice_flag = _validate_choice_answer(qtype, vol_answer, keys)
                    if not ok_choice:
                        flags.append(choice_flag or "答案不在选项内")
                    elif entry["verifiable"] and entry["page"] is not None:
                        answer = vol_answer
                        answer_origin = "official"
                        answer_file_id = entry["page"].file_id
                        answer_page_no = entry["page"].page_no
                        answer_seq = entry["seq"]
                        answer_raw_text = entry["raw_text"]
                        answer_evidence = {
                            "file_id": entry["page"].file_id,
                            "page_no": entry["page"].page_no,
                            "source_label": entry["source_label"]["label"] if entry["source_label"] else None,
                            "seq": entry["seq"],
                            "raw_text": entry["raw_text"],
                            "origin": "answer_volume",
                        }
                        if q.get("analysis") is None and entry.get("analysis"):
                            q["analysis"] = entry["analysis"]
                    else:
                        flags.append("答案未在原文找到")
                        ai_suggested = vol_answer
                        answer_origin = "inferred"
            else:
                if answer_suggestion:
                    ai_suggested = answer_suggestion
                    answer_origin = "inferred"
                    flags.append("AI推测答案")
                else:
                    answer_origin = "missing"
                    flags.append("答案卷未上传")

        # 若已有官方答案但 AI 同时给出了建议答案：忽略建议（快照保留原始输出）
        if answer_origin != "inferred" and answer_suggestion and not ai_suggested:
            # 官方答案存在时不使用建议
            pass

        analysis = (q.get("analysis") or "").strip() or None
        analysis_origin: str | None = None
        if analysis:
            source_pages: list[dict[str, Any]] = []
            if stem_page is not None:
                source_pages.append(stem_page)
            source_pages.extend(paper_items)
            if has_answer_volume:
                source_pages.extend(answer_items)
            analysis_origin = (
                "official"
                if any(_contains(sp["page"].text_content, analysis) for sp in source_pages)
                else "ai_assisted"
            )

        norm_hash, simhash = compute_question_hashes(stem)
        stem_hash = hashlib.sha256("".join(stem.split()).encode("utf-8")).hexdigest()

        # ---- 同批次去重：同题号（或同题干）只保留首条，并标记「重复输出」 ----
        dedupe_key = _seq_key(seq) if seq else ""
        dup_index = None
        if dedupe_key:
            dup_index = seen_seq.get(dedupe_key)
        elif norm_hash:
            dup_index = seen_hash.get(norm_hash)
        if dup_index is not None:
            kept = candidates[dup_index]
            kept_flags = list(kept["review_flags"] or [])
            if "重复输出" not in kept_flags:
                kept_flags.append("重复输出")
            kept["review_flags"] = kept_flags
            kept["status"] = "needs_review"
            dropped += 1
            continue

        flags = _make_flags(flags)
        status = "needs_review" if flags else "pending"
        snapshot = {
            "raw_question": raw,
            "answer_evidence": answer_evidence,
            "review_flags": flags,
            "batch_id": batch.id,
            "batch_no": batch.batch_no,
            "model_id": model_id,
            "prompt_version": batch.prompt_version,
            "schema_version": batch.schema_version,
        }
        row: dict[str, Any] = {
            "paper_id": paper.id,
            "batch_id": batch.id,
            "batch_no": batch.batch_no,
            "stem_file_id": stem_page["page"].file_id if stem_page else None,
            "stem_page_no": stem_page["page"].page_no if stem_page else None,
            "answer_file_id": answer_file_id,
            "answer_page_no": answer_page_no,
            "answer_seq": answer_seq,
            "seq": seq,
            "subject_id": paper.subject_id,
            "section": (q.get("section") or "").strip() or None,
            "question_type": qtype,
            "stem": stem,
            "options": options,
            "answer": answer,
            "answer_origin": answer_origin,
            "ai_suggested_answer": ai_suggested,
            "analysis": analysis,
            "analysis_origin": analysis_origin,
            "score": score,
            "difficulty": difficulty,
            "node_ids": node_ids or None,
            "confidence": confidence,
            "review_flags": flags,
            "parsed_snapshot": snapshot,
            "status": status,
            "norm_hash": norm_hash,
            "simhash": simhash,
            "stem_hash": stem_hash,
            "raw_text": raw_text,
            "answer_raw_text": answer_raw_text,
        }
        idx = len(candidates)
        candidates.append(row)
        if dedupe_key:
            seen_seq[dedupe_key] = idx
        if norm_hash:
            seen_hash[norm_hash] = idx
        for f in flags:
            stats["flags"][f] = stats["flags"].get(f, 0) + 1

    stats["dropped"] = dropped
    stats["built"] = len(candidates)
    return candidates, stats


# ---------------------------------------------------------------------------
# 批次执行（后台任务）
# ---------------------------------------------------------------------------


def _fail_batch(db: Session, batch_id: int, stage: str, message: str) -> None:
    """把批次置为 failed 并把试卷状态恢复；失败不会改动旧生效批次。"""
    try:
        db.rollback()
        batch = db.get(ParseBatch, batch_id)
        if not batch:
            return
        paper = db.get(ExamPaper, batch.paper_id)
        batch.status = "failed"
        batch.is_current = False
        batch.finished_at = now_utc()
        batch.error = message[:1200]
        stats = dict(batch.stats or {})
        stats["failed_stage"] = stage
        batch.stats = stats
        if paper is not None:
            if paper.status != "archived":
                if paper.current_batch_id:
                    paper.status = "parsed"
                else:
                    paper.status = "failed"
            meta = dict(paper.parse_meta or {})
            meta.update(
                {
                    "last_batch_no": batch.batch_no,
                    "last_status": "failed",
                    "finished_at": batch.finished_at.isoformat(),
                    "error": message[:400],
                }
            )
            paper.parse_meta = meta
        db.commit()
    except Exception:  # noqa: BLE001 - 兜底，不让后台任务抛未捕获异常
        db.rollback()


async def run_parse_batch(batch_id: int) -> None:
    """执行一个解析批次（后台任务入口；失败写回 batch.error，不向上抛）。"""
    db = SessionLocal()
    stage = "init"
    try:
        batch = db.get(ParseBatch, batch_id)
        if not batch:
            return
        paper = db.get(ExamPaper, batch.paper_id)
        if not paper:
            _fail_batch(db, batch_id, stage, "试卷不存在")
            return
        if paper.deleted_at is not None:
            _fail_batch(db, batch_id, stage, "试卷已删除")
            return
        if paper.copyright_status == "restricted":
            _fail_batch(db, batch_id, stage, "版权状态为 restricted（受限）的试卷不执行解析")
            return
        batch.status = "running"
        batch.started_at = now_utc()
        if paper.status != "archived":
            paper.status = "extracting"
        db.commit()

        config = dict(batch.config or {})
        check_model = config.get("model_id") or batch.model_id or settings.exam_parse_model or None
        vision_model_id = config.get("vision_model_id") or None

        # 1) 原文提取（按文件幂等；已提取过则复用）
        stage = "extract"
        extract_stats = await extract_paper_pages(db, paper, vision_model_id=vision_model_id)
        batch = db.get(ParseBatch, batch_id)
        paper = db.get(ExamPaper, batch.paper_id)
        if paper.status != "archived":
            paper.status = "parsing"
        db.commit()

        # 2) 组装题目卷 / 答案卷页面
        stage = "prepare"
        paper_items = _page_rows(db, paper.id, "paper")
        answer_items = _page_rows(db, paper.id, "answer")
        text_paper_items = [it for it in paper_items if (it["page"].text_content or "").strip()]
        if not text_paper_items:
            raise ExtractionError("题目卷没有可解析的文本页（请检查是否上传了题目卷或需配置视觉模型）")
        catalog, valid_node_ids = _knowledge_catalog(db, paper.subject_id)
        chunk_chars = max(1000, int(settings.exam_parse_chunk_chars))
        answer_chunk_chars = max(
            1000, min(chunk_chars, int(settings.exam_answer_chunk_chars or chunk_chars))
        )
        paper_chunks = _chunk_items(text_paper_items, chunk_chars)
        answer_chunks = _chunk_items(
            [it for it in answer_items if (it["page"].text_content or "").strip()],
            answer_chunk_chars,
        )
        if answer_items and not answer_chunks:
            raise ExtractionError("答案卷未提取到可用文字（若为扫描件请配置视觉模型后重试）")

        # 3) AI 拆题（题目卷）
        stage = "parse_questions"
        raw_questions, used_model = await _parse_questions(
            db, paper_chunks, catalog=catalog, model_id=check_model
        )
        if not raw_questions:
            raise ParseFormatError("AI 未从题目卷中识别到任何题目，批次按失败处理")

        # 4) AI 抽答案（独立答案卷，可选）
        stage = "parse_answers"
        raw_answers: list[tuple[dict[str, Any], _AIAnswerItem]] = []
        if answer_chunks:
            raw_answers = await _parse_answers(db, answer_chunks, model_id=check_model)
        answer_index = _build_answer_index(raw_answers, answer_items)

        # 5) 确定性校验 + 构造候选
        stage = "build"
        batch = db.get(ParseBatch, batch_id)
        paper = db.get(ExamPaper, batch.paper_id)
        candidates, cand_stats = _build_candidates(
            paper,
            batch,
            raw_questions,
            text_paper_items,
            answer_items,
            answer_index,
            valid_node_ids,
            used_model or check_model,
        )

        # 6) 单事务落库：写候选 + 旧批次替代 + 切换当前批次
        stage = "persist"
        old_current = db.scalar(
            select(ParseBatch).where(
                ParseBatch.paper_id == paper.id,
                ParseBatch.is_current.is_(True),
                ParseBatch.id != batch.id,
            )
        )
        if old_current is not None:
            old_current.is_current = False
            superseded_rows = db.scalars(
                select(QuestionCandidate).where(
                    QuestionCandidate.batch_id == old_current.id,
                    QuestionCandidate.status.notin_(("approved", "superseded")),
                )
            ).all()
            for old_cand in superseded_rows:
                prev_status = old_cand.status
                old_cand.status = "superseded"
                old_cand.superseded_by_batch_id = batch.id
                old_cand.superseded_at = now_utc()
                db.add(
                    CandidateRevision(
                        candidate_id=old_cand.id,
                        paper_id=paper.id,
                        batch_id=old_current.id,
                        action="supersede",
                        actor_id=None,
                        actor_name=None,
                        diff={"status": {"before": prev_status, "after": "superseded"}},
                        note=f"被批次 #{batch.batch_no} 替代（旧候选只读保留）",
                    )
                )

        from app.services.exam_dedupe import apply_duplicate_marks

        dup_stats = {"exact": 0, "similar": 0}
        for row in candidates:
            cand = QuestionCandidate(**row)
            db.add(cand)
            db.flush()
            matches = apply_duplicate_marks(db, cand)
            if matches.get("exact"):
                dup_stats["exact"] += 1
            elif matches.get("similar"):
                dup_stats["similar"] += 1
            db.add(
                CandidateRevision(
                    candidate_id=cand.id,
                    paper_id=paper.id,
                    batch_id=batch.id,
                    action="parse",
                    actor_id=None,
                    actor_name=None,
                    diff=None,
                    note=f"AI 解析批次 #{batch.batch_no}（模型：{used_model or check_model or '默认'}）",
                )
            )

        finished = now_utc()
        batch.status = "succeeded"
        batch.is_current = True
        batch.finished_at = finished
        batch.model_id = used_model or check_model
        batch.error = None
        batch.stats = {
            "extract": {k: v for k, v in extract_stats.items() if k != "warnings"},
            "warnings": extract_stats.get("warnings", []),
            "candidates": cand_stats,
            "duplicates": dup_stats,
            "answer_items": len(raw_answers),
            "answer_index": len(answer_index),
        }
        paper.current_batch_id = batch.id
        paper.question_count = len(candidates)
        if paper.status != "archived":
            paper.status = "parsed"
        meta = dict(paper.parse_meta or {})
        meta.update(
            {
                "last_batch_no": batch.batch_no,
                "last_status": "succeeded",
                "model_id": used_model or check_model,
                "prompt_version": batch.prompt_version,
                "schema_version": batch.schema_version,
                "finished_at": finished.isoformat(),
                "warnings": extract_stats.get("warnings", []),
                "error": None,
            }
        )
        paper.parse_meta = meta
        db.commit()
    except (ExtractionError, ParseFormatError, ai_service.AIError) as exc:
        _fail_batch(db, batch_id, stage, str(exc) or type(exc).__name__)
    except Exception as exc:  # noqa: BLE001 - 后台任务兜底，错误写回批次
        _fail_batch(db, batch_id, stage, f"{type(exc).__name__}: {exc}")
    finally:
        db.close()
