"""英语阅读训练 · 本地词形匹配引擎。

硬性约束：
- 只用本地代码/规则，绝不调用 AI API；
- 固定按 (book_id, word_norm) 查询现有词库，不全局匹配、不新建词、不复制释义；
- 派生词不强绑（able 不自动关联 ability）；只做同词元的屈折变化（复数/时态/人称）；
- 匹配分层：高置信自动关联（auto）、歧义/低置信（pending，不高亮）、未匹配（none）。

设计：从词书构建 word_norm -> word_id 索引；对每个文章词元生成候选原形，
只有候选原形命中词库才关联。命中唯一候选=auto，多候选/低把握=pending。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable

# 文中词元：字母序列，可带一个 ' 缩写/所有格（如 don't / student's）
_TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

# 非复数 -s 词：禁止对其做去 s 还原（news≠new、means≠mean、its≠it 等）
_NON_PLURAL_S = {
    "news", "means", "series", "species", "physics", "politics", "economics",
    "mathematics", "maths", "its", "this", "his", "was", "is", "has", "less",
    "progress", "success", "address", "unless", "across", "always", "perhaps",
    "us", "yes", "plus", "minus", "bus", "status",
}

# 常见缩写/所有格：直接归到词元原形
_CONTRACTIONS = {
    "don't": "do", "doesn't": "does", "didn't": "did", "isn't": "is",
    "aren't": "are", "wasn't": "was", "weren't": "were", "can't": "can",
    "cannot": "can", "couldn't": "could", "won't": "will", "wouldn't": "would",
    "shouldn't": "should", "haven't": "have", "hasn't": "has", "hadn't": "had",
    "i'm": "i", "you're": "you", "we're": "we", "they're": "they",
    "it's": "it", "that's": "that", "there's": "there", "what's": "what",
    "let's": "let", "i've": "i", "we've": "we", "you've": "you", "they've": "they",
    "i'd": "i", "we'd": "we", "i'll": "i", "we'll": "we", "you'll": "you",
}

# 高频不规则动词：过去式/过去分词 -> 原形（只列常见，避免误伤）
_IRREGULAR: dict[str, str] = {}


def _seed_irregular(pairs: Iterable[tuple[str, ...]]) -> None:
    for group in pairs:
        base = group[0]
        for form in group[1:]:
            _IRREGULAR[form] = base


_seed_irregular([
    ("be", "am", "is", "are", "was", "were", "been", "being"),
    ("go", "went", "gone", "goes", "going"),
    ("have", "has", "had", "having"),
    ("do", "does", "did", "done", "doing"),
    ("get", "gets", "got", "gotten", "getting"),
    ("make", "makes", "made", "making"),
    ("take", "takes", "took", "taken", "taking"),
    ("come", "comes", "came", "coming"),
    ("see", "sees", "saw", "seen", "seeing"),
    ("know", "knows", "knew", "known", "knowing"),
    ("think", "thinks", "thought", "thinking"),
    ("say", "says", "said", "saying"),
    ("tell", "tells", "told", "telling"),
    ("find", "finds", "found", "finding"),
    ("give", "gives", "gave", "given", "giving"),
    ("eat", "eats", "ate", "eaten", "eating"),
    ("write", "writes", "wrote", "written", "writing"),
    ("read", "reads", "reading"),  # 过去式同形
    ("speak", "speaks", "spoke", "spoken", "speaking"),
    ("drive", "drives", "drove", "driven", "driving"),
    ("run", "runs", "ran", "running"),
    ("win", "wins", "won", "winning"),
    ("begin", "begins", "began", "begun", "beginning"),
    ("break", "breaks", "broke", "broken", "breaking"),
    ("build", "builds", "built", "building"),
    ("buy", "buys", "bought", "buying"),
    ("catch", "catches", "caught", "catching"),
    ("choose", "chooses", "chose", "chosen", "choosing"),
    ("draw", "draws", "drew", "drawn", "drawing"),
    ("fall", "falls", "fell", "fallen", "falling"),
    ("feel", "feels", "felt", "feeling"),
    ("forget", "forgets", "forgot", "forgotten", "forgetting"),
    ("grow", "grows", "grew", "grown", "growing"),
    ("hear", "hears", "heard", "hearing"),
    ("keep", "keeps", "kept", "keeping"),
    ("leave", "leaves", "left", "leaving"),
    ("lose", "loses", "lost", "losing"),
    ("meet", "meets", "met", "meeting"),
    ("pay", "pays", "paid", "paying"),
    ("put", "puts", "putting"),
    ("ride", "rides", "rode", "ridden", "riding"),
    ("rise", "rises", "rose", "risen", "rising"),
    ("send", "sends", "sent", "sending"),
    ("set", "sets", "setting"),
    ("sit", "sits", "sat", "sitting"),
    ("sleep", "sleeps", "slept", "sleeping"),
    ("spend", "spends", "spent", "spending"),
    ("stand", "stands", "stood", "standing"),
    ("teach", "teaches", "taught", "teaching"),
    ("understand", "understands", "understood", "understanding"),
    ("wear", "wears", "wore", "worn", "wearing"),
    ("bring", "brings", "brought", "bringing"),
    ("forget", "forgets", "forgot", "forgotten"),
])

# 人称代词/-be 的高频不规则名词复数
_IRREGULAR_NOUNS = {"men": "man", "women": "woman", "children": "child", "feet": "foot",
                    "teeth": "tooth", "mice": "mouse", "people": "person"}


@dataclass
class Token:
    surface: str
    norm: str
    start: int
    end: int
    context: str


@dataclass
class Occurrence:
    article_id: int
    word_id: int | None
    surface_form: str
    surface_norm: str
    para_index: int
    start_offset: int
    end_offset: int
    sentence_context: str
    match_method: str
    confidence: float
    review_status: str
    candidates: list[int] = field(default_factory=list)

    def to_row(self) -> dict[str, Any]:
        return {
            "article_id": self.article_id,
            "word_id": self.word_id,
            "surface_form": self.surface_form,
            "surface_norm": self.surface_norm,
            "para_index": self.para_index,
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "sentence_context": self.sentence_context,
            "match_method": self.match_method,
            "confidence": self.confidence,
            "review_status": self.review_status,
            "candidates_json": self.candidates,
        }


_SENT_SPLIT = re.compile(r"(?<=[.!?。！？])\s+")


def _sentence_at(text: str, start: int, end: int) -> str:
    """取词元所在句子作为上下文，最多 200 字，避免整段冗余。"""
    pos = 0
    for sent in _SENT_SPLIT.split(text):
        next_pos = pos + len(sent)
        if pos <= start < next_pos:
            ctx = sent.strip()
            return ctx[:200]
        pos = next_pos + (1 if next_pos < len(text) else 0)
    return text[max(0, start - 60): end + 60][:200]


def tokenize(paragraphs: list[str]) -> list[list[Token]]:
    """按段落切词，返回带字符偏移与句子上下文的词元；偏移为 Python 切片语义。"""
    result: list[list[Token]] = []
    for text in paragraphs:
        text = text or ""
        row: list[Token] = []
        for m in _TOKEN_RE.finditer(text):
            surface = m.group(0)
            row.append(
                Token(
                    surface=surface,
                    norm=normalize_surface(surface),
                    start=m.start(),
                    end=m.end(),
                    context=_sentence_at(text, m.start(), m.end()),
                )
            )
        result.append(row)
    return result


def normalize_surface(surface: str) -> str:
    """归一化：小写 + 缩写/所有格剥离 + 去尾部 's。不处理连字符（交给切词拆开）。"""
    s = (surface or "").strip().lower()
    if not s:
        return ""
    if s in _CONTRACTIONS:
        return _CONTRACTIONS[s]
    # 所有格 student's -> student（复数所有格 students' -> students）
    if s.endswith("'s"):
        s = s[:-2]
    elif s.endswith("'"):
        s = s[:-1]
    return s


def _rule_candidates(norm: str) -> tuple[list[str], bool]:
    """返回 (候选原形列表, 是否低把握)。低把握的候选不自动关联。"""
    cands: list[str] = []
    low = False
    n = norm
    # 不规则动词/名词优先
    if n in _IRREGULAR:
        cands.append(_IRREGULAR[n])
    if n in _IRREGULAR_NOUNS:
        cands.append(_IRREGULAR_NOUNS[n])

    # 复数 -s / -es / -ies / -ves
    if n.endswith("s") and not n.endswith("ss") and n not in _NON_PLURAL_S:
        if n.endswith("ies") and len(n) > 3:
            cands.append(n[:-3] + "y")
        elif n.endswith("ves") and len(n) > 3:
            cands.append(n[:-3] + "f")
            cands.append(n[:-3] + "fe")
        elif n.endswith(("ches", "shes", "xes", "zes")) and len(n) > 3:
            cands.append(n[:-2])
        elif n.endswith("es") and len(n) > 3:
            cands.append(n[:-2])
            cands.append(n[:-1])
        else:
            cands.append(n[:-1])

    # 规则动词 -ing / -ed
    if n.endswith("ing") and len(n) > 4:
        stem = n[:-3]
        cands.append(stem)                 # making -> mak(命中 make 需 +e)
        cands.append(stem + "e")           # making -> make
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "aeiou":
            cands.append(stem[:-1])        # running -> run
    elif n.endswith("ed") and len(n) > 3:
        stem = n[:-2]
        cands.append(stem)                 # worked -> work
        cands.append(stem + "e")           # liked -> like
        if stem.endswith("i"):
            cands.append(stem[:-1] + "y")  # studied -> study
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "aeiou":
            cands.append(stem[:-1])        # stopped -> stop

    # 比较级/最高级/副词：派生性质，低把握，只作候选不自动
    if n.endswith("ier") and len(n) > 4:
        cands.append(n[:-3] + "y"); low = True  # happier -> happy
    elif n.endswith("er") and len(n) > 4:
        cands.append(n[:-2]); low = True  # bigger -> big
    if n.endswith("iest") and len(n) > 5:
        cands.append(n[:-4] + "y"); low = True  # happiest -> happy
    elif n.endswith("est") and len(n) > 5:
        cands.append(n[:-3]); low = True  # biggest -> big
    if n.endswith("ly") and len(n) > 4:
        cands.append(n[:-2]); low = True

    # 去重保序
    seen: set[str] = set()
    uniq = [c for c in cands if not (c in seen or seen.add(c))]
    return uniq, low


def build_index(words: Iterable[Any]) -> dict[str, int]:
    """从 (word_norm, id) 可迭代对象构建索引。"""
    return {w.word_norm: w.id for w in words}


def match_occurrences(
    *,
    article_id: int,
    paragraphs: list[str],
    index: dict[str, int],
) -> tuple[list[Occurrence], dict[str, Any]]:
    """返回 (出现记录列表, 匹配报告摘要)。index 为 book_id 限定后的词表索引。"""
    tokens_by_para = tokenize(paragraphs)
    occurrences: list[Occurrence] = []
    surface_counter: Counter[str] = Counter()

    for pi, tokens in enumerate(tokens_by_para):
        for t in tokens:
            if not t.norm or not any(ch.isalpha() for ch in t.norm):
                continue
            surface_counter[t.norm] += 1
            word_id: int | None = None
            method = "none"
            confidence = 0.0
            status = "none"
            candidates: list[int] = []

            # 1) 精确命中
            if t.norm in index:
                word_id = index[t.norm]
                method = "exact"
                confidence = 1.0
                status = "auto"
            else:
                cands, low = _rule_candidates(t.norm)
                hit = sorted({index[c] for c in cands if c in index})
                if len(hit) == 1 and not low:
                    word_id = hit[0]
                    method = "rule"
                    confidence = 0.9
                    status = "auto"
                elif len(hit) >= 1 and (low or len(hit) > 1):
                    # 歧义/派生性质：留候选，pending，不高亮
                    candidates = hit
                    method = "rule" if hit else "none"
                    confidence = 0.45
                    status = "pending"

            occurrences.append(
                Occurrence(
                    article_id=article_id,
                    word_id=word_id,
                    surface_form=t.surface,
                    surface_norm=t.norm,
                    para_index=pi,
                    start_offset=t.start,
                    end_offset=t.end,
                    sentence_context=t.context,
                    match_method=method,
                    confidence=confidence,
                    review_status=status,
                    candidates=candidates,
                )
            )

    confirmed_ids = {o.word_id for o in occurrences if o.word_id and o.review_status == "auto"}
    pending = [o for o in occurrences if o.review_status == "pending"]
    unmatched = [o for o in occurrences if o.review_status == "none"]
    report = {
        "token_total": len(occurrences),
        "confirmed_word_count": len(confirmed_ids),
        "confirmed_occurrence_count": sum(1 for o in occurrences if o.word_id and o.review_status == "auto"),
        "coverage": round(len(confirmed_ids) / len(confirmed_ids.union({o.surface_norm for o in unmatched})), 4)
        if (confirmed_ids or unmatched) else 0.0,
        "pending_count": len(pending),
        "unmatched_count": len(unmatched),
        "unmatched_words": [
            {"surface_norm": w, "count": c}
            for w, c in surface_counter.most_common()
            if w not in index and all(o.surface_norm != w or o.review_status == "none" for o in occurrences)
        ],
        "low_confidence_words": [
            {"surface_norm": o.surface_norm, "candidates": o.candidates, "count": 1}
            for o in pending
        ],
    }
    return occurrences, report
