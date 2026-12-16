"""AI 智能解题 / 分科目解析 / 错题分析 / 图片识题 的提示词与结果解析。

原则（也写进了提示词）：
- 不编造知识点、教材出处、公式与步骤；
- 题目不清、条件不全、答案有争议时必须明说；
- 不声称任何知识点“一定属于 2027 广东专升本考纲/考试范围”。
"""

from __future__ import annotations

import json
import re
from typing import Any

SUBJECT_NAMES = {
    "politics": "政治理论",
    "english": "英语",
    "math": "高等数学",
    "cs": "计算机基础与程序设计",
}

TYPE_NAMES = {
    "single": "单项选择题",
    "multiple": "多项选择题",
    "judge": "判断题",
    "fill": "填空题",
    "code": "编程题",
    "subjective": "简答/主观题",
}


def subject_key(code: str | None, name: str | None = None) -> str:
    if code in SUBJECT_NAMES:
        return code
    n = (name or "").lower()
    if "政治" in (name or "") or "politics" in n:
        return "politics"
    if "英语" in (name or "") or "english" in n:
        return "english"
    if "数学" in (name or "") or "math" in n:
        return "math"
    if "计算机" in (name or "") or "c" in n or "cs" in n:
        return "cs"
    return "general"


def subject_name(key: str) -> str:
    return SUBJECT_NAMES.get(key, "专升本考试科目")


# ---------------------------------------------------------------- 基础规则

RULES = """【硬性规则（必须遵守，优先级高于一切格式要求）】
1. 只依据题目本身给出的条件和你确知的学科知识推理，不编造知识点、公式、教材页码、真题出处或政策文件。
2. 如果题干、选项、代码或图片文字模糊、缺条件、自相矛盾，或答案存在争议：必须在 caveats 里明确指出缺什么/模糊在哪、你的结论受何影响，并把 confidence 降为 "low"；条件不足时宁可回答“按现有条件无法唯一确定”，也不要硬凑答案。
3. 严禁声称某个知识点“一定属于 2027 年广东专升本考试范围/考纲/必考”。如涉及考试范围或命题趋势，只能写“请以广东省教育考试院最新公布为准”，或表述为一般性的学习建议。
4. 如果下方提供了“题库参考答案”：请先独立推导，再与它核对。不一致时不得盲从，也不得为了迎合而篡改推理；请在“正确答案”部分和 caveats 里说明分歧与你的判断依据。一致时可在 caveats 里注明“与题库参考答案一致”。
5. 看不清/不确定的地方不要猜。若是图片识别文本，提醒用户核对识别结果（例如符号、上下标、代码缩进）。
6. 数学公式用 LaTeX（行内 $...$，独立 $$...$$）；代码用 ``` 代码块。全文用简体中文、Markdown 输出。
7. 结尾必须附一个 ```json 代码块（只含一个 JSON 对象），用于程序读取结构化摘要；正文里的分析要完整，不要只写摘要。"""


SUBJECT_GUIDES: dict[str, str] = {
    "math": """【本学科（高等数学）额外要求】
正文必须包含以下小节（按顺序）：
- 考查知识点
- 难度判断
- 解题思路
- 公式讲解（列出用到的公式/定理：名称、公式、适用条件；没有公式则写“本题主要考查概念，无需公式”）
- 推导过程（从已知到结论的完整推导，每一步注明依据）
- 计算步骤（代入数值的逐步计算，关键中间结果要写出来）
- 解题方法比较（若有多种解法：比较 1–2 种方法的思路、计算量、易错点；若只有一种，说明为什么其他方法不适用）
- 详细分析（对关键步骤的解释）
- 正确答案
- 常见错误与原因
- 知识点总结
- 举一反三（2–3 道同类型练习题，附答案与简要解析）""",
    "english": """【本学科（英语）额外要求】
正文必须包含以下小节（按顺序，按题目实际需要取舍，但不得省略“单词解释/语法分析/选项辨析”中与题目相关的项，确实不涉及的写“本题不涉及”）：
- 考查知识点
- 难度判断
- 解题思路
- 单词解释（题目及选项中的关键词/短语：词性、释义、搭配、常见考点）
- 语法分析（句子成分与语法结构；如涉及从句、非谓语、时态语态等要点明）
- 长难句拆解（若题干或选项含长难句：主干 → 修饰成分 → 逐层翻译；无长难句则写“本题无长难句”）
- 阅读理解分析（若为阅读/完形/七选五等：段落主旨、指代关系、逻辑关系；非阅读题写“不适用”）
- 选项辨析（逐项说明 A/B/C/D 为什么对或错，错误选项错在哪类陷阱）
- 详细分析
- 正确答案
- 常见错误与原因
- 知识点总结
- 举一反三（2–3 道同类型练习，附答案与解析）""",
    "politics": """【本学科（政治理论）额外要求】
正文必须包含以下小节（按顺序）：
- 考查知识点
- 难度判断
- 解题思路
- 概念解释（题目涉及的核心概念：内涵、外延、易错点）
- 知识点归纳（相关原理/论断的体系化梳理，可用列表）
- 易混淆概念对比（用 Markdown 表格对比 2–4 组易混概念：区别、联系、判断技巧；没有合适的对比对象可写“本题暂无典型易混点”）
- 材料分析思路（选择题写“如何从题干抓关键词定位考点”；材料/简答题写：审设问→找材料关键词→对应原理→组织答案角度）
- 详细分析（逐项分析选项或分点展开答案要点）
- 正确答案
- 常见错误与原因
- 知识点总结
- 举一反三（2–3 道同类型练习，附答案与解析）
注意：政治理论表述要与现行权威教材/文件一致；不确定的提法不要臆造，可说明“以现行教材表述为准”。""",
    "cs": """【本学科（C 语言 / 数据结构 / 程序设计）额外要求】
正文必须包含以下小节（按顺序，按题目类型取舍，确实不涉及的写“本题不涉及”）：
- 考查知识点
- 难度判断
- 解题思路
- 逐行代码分析（若题干含代码：逐行/逐段说明含义与作用；若为概念题，分析题干关键语句）
- 变量变化追踪（用 Markdown 表格按执行步/循环轮次列出关键变量的值；无变量变化则写“不涉及”）
- 循环执行过程（说明循环次数、每次进入/退出条件、break/continue 的影响；无循环写“不涉及”）
- 输出结果（程序的最终输出，注明格式；若不是程序阅读题写“不涉及”）
- 详细分析（逐项分析选项或推导过程）
- 正确答案
- 常见错误与原因（含常见语法错误、边界条件、类型转换、数组越界、指针等易错点）
- 示例代码（提供可编译运行的完整 C 代码：包含 #include <stdio.h> 等，使用标准 C（C99）语法，并在代码块后给出预期输出；若无法验证输出，请注明“预期输出，建议本地 gcc 验证”）
- 知识点总结
- 举一反三（2–3 道同类型练习，附答案与解析）""",
    "general": """【本学科额外要求】
正文必须包含：考查知识点、难度判断、解题思路、详细分析、正确答案、常见错误与原因、知识点总结、举一反三（2–3 道练习附答案）。""",
}


def subject_guide(subject_code: str | None) -> str:
    return SUBJECT_GUIDES.get(subject_code or "general", SUBJECT_GUIDES["general"])


JSON_CONTRACT = """【结尾的 JSON 摘要块（必须严格输出，字段不得缺失；不确定的字段用 null）】
```json
{
  "subject": "math|english|politics|cs|general",
  "knowledge_points": ["题目考查的知识点，2-6 条"],
  "difficulty": 3,
  "difficulty_reason": "一句话说明难度判断依据（1 最易 - 5 最难）",
  "answer": "最终答案；选择题给字母（多选如 ABD），填空题给答案文本，主观题给要点",
  "answer_consistent_with_bank": null,
  "confidence": "high|medium|low",
  "caveats": ["需要用户注意的问题：条件不全/图片模糊/答案有争议/与题库答案不一致等；没有就给空数组"],
  "weak_node_ids": [知识树节点 id，如无法对应就给空数组],
  "common_mistakes": [{"mistake": "典型错误", "reason": "错因"}],
  "similar_questions": [{"stem": "变式题题干", "answer": "答案", "explanation": "简要解析"}],
  "subject_specific": {"按学科填写的结构化要点，可为空对象": ""}
}
```
说明：
- answer_consistent_with_bank：有题库参考答案且一致填 true，不一致填 false，没有参考答案或无法判断填 null。
- difficulty 必须是 1–5 的整数。
- weak_node_ids 只能从题目下方给出的“可选知识点 id”里选，没有把握就给 []。
- 若题目信息不足以判断（如图片模糊、题干残缺），confidence 必须为 "low"，并在 caveats 中写明原因。"""


def _fmt_options(options: Any) -> str:
    if not options:
        return "（无选项）"
    lines = []
    if isinstance(options, list):
        for o in options:
            if isinstance(o, dict):
                lines.append(f"{o.get('key', '')}. {o.get('text', '')}")
            else:
                lines.append(str(o))
    elif isinstance(options, dict):
        for k, v in options.items():
            lines.append(f"{k}. {v}")
    return "\n".join(lines) or "（无选项）"


def question_block(ctx: dict[str, Any]) -> str:
    """把题目快照拼成给模型看的文本。"""
    parts = []
    subj = ctx.get("subject_name") or subject_name(ctx.get("subject_code") or "general")
    parts.append(f"【科目】{subj}")
    qtype = ctx.get("type") or "single"
    parts.append(f"【题型】{TYPE_NAMES.get(qtype, qtype)}")
    if ctx.get("source"):
        parts.append(f"【来源】{ctx['source']}")
    parts.append(f"【题干】\n{ctx.get('stem') or '（空）'}")
    if ctx.get("options"):
        parts.append(f"【选项】\n{_fmt_options(ctx['options'])}")
    if ctx.get("answer"):
        parts.append(f"【题库参考答案】{ctx['answer']}")
    if ctx.get("answer_alt"):
        parts.append(f"【可接受的其他答案】{ctx['answer_alt']}")
    if ctx.get("analysis"):
        parts.append(f"【题库解析（供参考，可能有误或不完整）】\n{str(ctx['analysis'])[:1500]}")
    if ctx.get("user_answer") not in (None, ""):
        parts.append(f"【用户作答】{ctx['user_answer']}")
    else:
        parts.append("【用户作答】未提供（用户尚未作答或只要求分析题目）")
    if ctx.get("node_titles"):
        parts.append("【题目关联知识点】" + "；".join(ctx["node_titles"]))
    if ctx.get("ocr_note"):
        parts.append(f"【识别说明】{ctx['ocr_note']}")
    return "\n".join(parts)


def nodes_block(candidate_nodes: list[dict[str, Any]] | None) -> str:
    if not candidate_nodes:
        return "【可选知识点 id】（当前科目知识树暂无可选知识点，weak_node_ids 请给 []）"
    lines = ["【可选知识点 id】（只能从中选择 weak_node_ids，最多 4 个）"]
    for n in candidate_nodes[:120]:
        lines.append(f"- id={n['id']}：{n.get('path') or n.get('title')}")
    return "\n".join(lines)


def solve_system_prompt(subject_code: str) -> str:
    return (
        "你是一位严谨、耐心的广东专升本考前辅导老师，擅长把题目讲清楚，也敢于指出题目本身的问题。\n"
        f"{RULES}\n\n{subject_guide(subject_code)}\n\n{JSON_CONTRACT}"
    )


def solve_user_prompt(ctx: dict[str, Any], candidate_nodes: list[dict[str, Any]] | None) -> str:
    return (
        "请分析下面这道题，按系统要求的全部小节与结尾 JSON 摘要输出。\n\n"
        f"{question_block(ctx)}\n\n{nodes_block(candidate_nodes)}\n\n"
        "如果条件不足或存在歧义，请先在 caveats 中指出，再给出在现有条件下最可靠的结论。"
    )


def followup_system_prompt(subject_code: str, ctx: dict[str, Any]) -> str:
    return (
        "你是一位严谨、耐心的广东专升本考前辅导老师，正在和学生就一道题连续讨论。\n"
        f"{RULES}\n\n{subject_guide(subject_code)}\n\n"
        "【当前题目信息（完整上下文）】\n"
        f"{question_block(ctx)}\n\n"
        "【本轮是追问环节】\n"
        "- 必须结合上面的题目信息和之前的对话回答，不要说“我们重新来看这道题”这种把上下文丢掉的话。\n"
        "- 直接回答学生的问题，简洁清楚；可以用小标题、公式或代码片段，但不需要重复整份八股分析。\n"
        "- 如果学生的追问让你发现之前的分析有误，或题目信息本身不足，要明确承认并说明修正依据；不得为了自洽而编造。\n"
        "- 追问不需要输出 JSON 摘要块（除非学生明确要求生成练习题，可用 Markdown 列出）。"
    )


def mistake_system_prompt(subject_code: str) -> str:
    return (
        "你是一位严谨的广东专升本辅导老师，擅长根据学生的错题做诊断。\n"
        f"{RULES}\n\n"
        "【错题分析必须包含以下小节】\n"
        "## 一、错因分析（结合学生实际作答与正确答案，指出是概念不清、审题失误、计算错误、知识点混淆还是蒙猜；不要泛泛而谈）\n"
        "## 二、正确思路纠正（给出正确解法，并指出学生思路在哪一步走偏）\n"
        "## 三、薄弱知识点（列出 1–4 个具体知识点，并尽量对应下面的可选知识点 id）\n"
        "## 四、针对性复习建议（可执行：看什么、练什么、怎么自查，3–5 条）\n"
        "## 五、举一反三（2–3 道同类型练习，附答案与简要解析）\n"
        f"{subject_guide(subject_code)}\n\n"
        "【结尾 JSON 摘要块】\n"
        "```json\n"
        "{\n"
        '  "error_categories": ["概念不清|审题错误|计算失误|知识混淆|方法不当|蒙猜|其他"],\n'
        '  "error_summary": "一句话概括错因",\n'
        '  "weak_points": ["薄弱知识点名称"],\n'
        '  "weak_node_ids": [可选知识点 id],\n'
        '  "review_advice": ["复习建议，按优先级"],\n'
        '  "confidence": "high|medium|low",\n'
        '  "caveats": ["需要用户注意的问题"]\n'
        "}\n"
        "```"
    )


def mistake_user_prompt(ctx: dict[str, Any], candidate_nodes: list[dict[str, Any]] | None, meta: dict[str, Any]) -> str:
    lines = [
        "请分析下面这道错题。",
        "",
        question_block(ctx),
        "",
        f"【错题记录】累计答错 {meta.get('wrong_count', 1)} 次；学生标记的错误原因：{meta.get('error_reason') or '未标记'}；错题备注：{meta.get('note') or '无'}",
        "",
        nodes_block(candidate_nodes),
    ]
    return "\n".join(lines)


OCR_SYSTEM = (
    "你是一个题目截图识别助手，负责把图片中的题目原样转成结构化文本。只输出一个 JSON 对象，不要输出解释文字。\n"
    "【规则】\n"
    "1. 逐字识别图片中的题干、选项、代码、公式；公式用 LaTeX（$...$）。\n"
    "2. 代码题必须保留缩进与换行（用 \\n 表示换行，不要压成一行）。\n"
    "3. 看不清、被截断或不确定的文字不要猜测编造：在 caveats 里注明位置和原因，相应位置保留原文或留空，confidence 设为 low。\n"
    "4. 如果图片不是题目或几乎没有可识别文字：stem 留空并在 caveats 中说明。\n"
    "5. 不要解题，不要补全选项或答案；只有图片中明确印出的答案/解析才提取。\n"
    "【输出 JSON 字段】\n"
    '{"stem": "题干", "type": "single|multiple|judge|fill|code|subjective|unknown", '
    '"options": [{"key": "A", "text": "选项内容"}], "answer": null, "analysis": null, '
    '"subject_guess": "politics|english|math|cs|unknown", "raw_text": "按原顺序识别出的全文", '
    '"confidence": "high|medium|low", "caveats": ["模糊/截断/无法确认的地方"]}'
)

OCR_STRUCT_SYSTEM = (
    "你是一个题目整理助手：下面是通过 OCR 从题目截图中提取的原始文字（可能有错字、顺序错乱、公式丢失）。"
    "请把它整理成结构化题目 JSON。只输出一个 JSON 对象。\n"
    "规则：1) 不要解题，不要补全缺失的选项或答案，不确定就留空；2) 保留代码缩进与换行；"
    "3) 无法确认的内容写入 caveats，并降低 confidence；4) 若原文明显不是题目，stem 留空并说明。\n"
    + OCR_SYSTEM[OCR_SYSTEM.index("【输出 JSON 字段】"):]
)


def ocr_user_content(b64: str, mime: str, hint: str | None = None) -> list[dict[str, Any]]:
    text = "请识别这张图片中的题目，按要求只输出 JSON。"
    if hint:
        text += f"\n补充提示：{hint[:200]}"
    return [
        {"type": "text", "text": text},
        {"type": "image", "mime": mime, "b64": b64},
    ]


# ---------------------------------------------------------------- 结果解析


def _strip_json_blocks(text: str) -> tuple[str, dict[str, Any] | None]:
    """抽取最后一个 ```json ... ``` 代码块；返回 (去掉该块后的 Markdown, 解析出的 dict)。"""
    matches = list(re.finditer(r"```(?:json|JSON)?\s*\n(.*?)```", text, flags=re.S))
    # 从后往前找第一个能解析成 dict 的块
    for m in reversed(matches):
        raw = m.group(1).strip()
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict):
            cleaned = (text[: m.start()] + text[m.end():]).rstrip()
            return cleaned.strip(), data
    # 没有围栏时，尝试在全文末尾找平衡的 {...}
    decoder = json.JSONDecoder()
    idx = text.rfind("{")
    while idx != -1:
        try:
            data, end = decoder.raw_decode(text[idx:])
            if isinstance(data, dict) and end >= len(text[idx:].strip()) - 2:
                return text[:idx].rstrip(), data
        except ValueError:
            pass
        idx = text.rfind("{", 0, idx)
    return text.strip(), None


def _str_list(v: Any, limit: int = 12) -> list[str]:
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    out = []
    for x in v:
        if x is None:
            continue
        s = str(x).strip()
        if s:
            out.append(s[:400])
        if len(out) >= limit:
            break
    return out


def _int_list(v: Any, limit: int = 8) -> list[int]:
    if not isinstance(v, list):
        return []
    out: list[int] = []
    for x in v:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n not in out:
            out.append(n)
        if len(out) >= limit:
            break
    return out


def normalize_solution(data: dict[str, Any]) -> dict[str, Any]:
    """校验并归一化解题 JSON 摘要。"""
    diff = data.get("difficulty")
    if isinstance(diff, dict):
        diff = diff.get("level")
    try:
        diff_i = int(diff)
    except (TypeError, ValueError):
        diff_i = None
    if diff_i is not None:
        diff_i = max(1, min(5, diff_i))
    conf = str(data.get("confidence") or "").lower()
    if conf not in ("high", "medium", "low"):
        conf = "low" if data.get("caveats") else "medium"
    consistent = data.get("answer_consistent_with_bank")
    if not isinstance(consistent, bool):
        consistent = None
    mistakes = []
    for m in data.get("common_mistakes") or []:
        if isinstance(m, dict) and (m.get("mistake") or m.get("reason")):
            mistakes.append({"mistake": str(m.get("mistake") or "")[:200], "reason": str(m.get("reason") or "")[:300]})
        elif isinstance(m, str) and m.strip():
            mistakes.append({"mistake": "", "reason": m.strip()[:300]})
    similar = []
    for s in data.get("similar_questions") or []:
        if isinstance(s, dict) and s.get("stem"):
            similar.append(
                {
                    "stem": str(s.get("stem"))[:600],
                    "answer": str(s.get("answer") or "")[:300],
                    "explanation": str(s.get("explanation") or "")[:600],
                }
            )
        elif isinstance(s, str) and s.strip():
            similar.append({"stem": s.strip()[:600], "answer": "", "explanation": ""})
    ss = data.get("subject_specific")
    if not isinstance(ss, dict):
        ss = {}
    ans = data.get("answer")
    return {
        "subject": str(data.get("subject") or "general")[:20],
        "knowledge_points": _str_list(data.get("knowledge_points")),
        "difficulty": diff_i,
        "difficulty_reason": str(data.get("difficulty_reason") or "")[:300],
        "answer": ("" if ans is None else str(ans))[:500],
        "answer_consistent_with_bank": consistent,
        "confidence": conf,
        "caveats": _str_list(data.get("caveats")),
        "weak_node_ids": _int_list(data.get("weak_node_ids")),
        "common_mistakes": mistakes[:8],
        "similar_questions": similar[:5],
        "subject_specific": ss,
    }


def normalize_mistake(data: dict[str, Any]) -> dict[str, Any]:
    conf = str(data.get("confidence") or "").lower()
    if conf not in ("high", "medium", "low"):
        conf = "medium"
    return {
        "error_categories": _str_list(data.get("error_categories"), 6),
        "error_summary": str(data.get("error_summary") or "")[:300],
        "weak_points": _str_list(data.get("weak_points"), 6),
        "weak_node_ids": _int_list(data.get("weak_node_ids")),
        "review_advice": _str_list(data.get("review_advice"), 8),
        "confidence": conf,
        "caveats": _str_list(data.get("caveats"), 6),
    }


OCR_TYPES = {"single", "multiple", "judge", "fill", "code", "subjective", "unknown"}
OCR_SUBJECTS = {"politics", "english", "math", "cs", "unknown"}


def normalize_ocr(data: dict[str, Any]) -> dict[str, Any]:
    qtype = str(data.get("type") or "unknown").lower()
    if qtype not in OCR_TYPES:
        qtype = "unknown"
    subj = str(data.get("subject_guess") or "unknown").lower()
    if subj not in OCR_SUBJECTS:
        subj = "unknown"
    options = []
    raw_opts = data.get("options")
    if isinstance(raw_opts, list):
        for o in raw_opts[:8]:
            if isinstance(o, dict) and (o.get("text") is not None or o.get("key")):
                key = str(o.get("key") or "").strip().upper()[:4] or chr(65 + len(options))
                options.append({"key": key, "text": str(o.get("text") or "").strip()[:600]})
            elif isinstance(o, str) and o.strip():
                options.append({"key": chr(65 + len(options)), "text": o.strip()[:600]})
    conf = str(data.get("confidence") or "").lower()
    if conf not in ("high", "medium", "low"):
        conf = "low"
    stem = str(data.get("stem") or "").strip()
    answer = data.get("answer")
    analysis = data.get("analysis")
    return {
        "stem": stem[:6000],
        "type": qtype,
        "options": options,
        "answer": None if answer in (None, "") else str(answer)[:500],
        "analysis": None if analysis in (None, "") else str(analysis)[:1500],
        "subject_guess": subj,
        "raw_text": str(data.get("raw_text") or "")[:8000],
        "confidence": conf,
        "caveats": _str_list(data.get("caveats"), 8),
    }


def parse_solution(content: str) -> tuple[str, dict[str, Any] | None]:
    md, data = _strip_json_blocks(content)
    if data is None:
        return md or content, None
    return md or content, normalize_solution(data)


def parse_mistake(content: str) -> tuple[str, dict[str, Any] | None]:
    md, data = _strip_json_blocks(content)
    if data is None:
        return md or content, None
    return md or content, normalize_mistake(data)


def parse_ocr_json(content: str) -> dict[str, Any] | None:
    _, data = _strip_json_blocks(content)
    if data is None:
        # 有些模型直接输出裸 JSON（无围栏）
        try:
            data = json.loads(content.strip())
        except ValueError:
            return None
    if not isinstance(data, dict):
        return None
    return normalize_ocr(data)
