"""判分规则集中在这一个文件，任何地方都不许另写一套。"""

from __future__ import annotations

from dataclasses import dataclass

TRUE_TOKENS = {"T", "TRUE", "1", "对", "正确", "√", "A", "是", "Y", "YES"}
FALSE_TOKENS = {"F", "FALSE", "0", "错", "错误", "×", "B", "否", "N", "NO"}


@dataclass
class GradeResult:
    is_correct: bool | None
    ratio: float = 0.0


def _norm_choice(value: str | None) -> set[str]:
    if not value:
        return set()
    return {ch for ch in value.upper() if ch.isalnum()}


def _norm_text(value: str | None, ignore_case: bool = True, ignore_space: bool = True) -> str:
    s = (value or "").strip()
    if ignore_space:
        s = "".join(s.split())
    if ignore_case:
        s = s.lower()
    return s


def _norm_judge(value: str | None) -> bool | None:
    if not value:
        return None
    token = value.strip().upper()
    if token in TRUE_TOKENS:
        return True
    if token in FALSE_TOKENS:
        return False
    return None


def grade(
    qtype: str,
    answer: str,
    user_answer: str | None,
    answer_alt: str | None = None,
    cfg: dict | None = None,
) -> GradeResult:
    cfg = cfg or {}
    user_answer = (user_answer or "").strip()

    if qtype in ("single", "judge"):
        if not user_answer:
            return GradeResult(False, 0.0)
        if qtype == "judge":
            got = _norm_judge(user_answer)
            want = _norm_judge(answer)
            if want is None:
                return GradeResult(_norm_choice(user_answer) == _norm_choice(answer), 0.0)
            ok = got is not None and got == want
            return GradeResult(ok, 1.0 if ok else 0.0)
        ok = _norm_choice(user_answer) == _norm_choice(answer)
        return GradeResult(ok, 1.0 if ok else 0.0)

    if qtype == "multiple":
        want = _norm_choice(answer)
        got = _norm_choice(user_answer)
        if not got:
            return GradeResult(False, 0.0)
        mode = cfg.get("multiple_mode", "strict")
        if got == want:
            return GradeResult(True, 1.0)
        if mode == "partial" and got.issubset(want):
            return GradeResult(False, 0.5)
        return GradeResult(False, 0.0)

    if qtype == "fill":
        ignore_case = bool(cfg.get("fill_ignore_case", True))
        ignore_space = bool(cfg.get("fill_ignore_space", True))
        got = _norm_text(user_answer, ignore_case, ignore_space)
        if not got:
            return GradeResult(False, 0.0)
        candidates = [answer]
        if answer_alt:
            candidates += [t for t in answer_alt.split("|") if t.strip()]
        for cand in candidates:
            if got == _norm_text(cand, ignore_case, ignore_space):
                return GradeResult(True, 1.0)
        return GradeResult(False, 0.0)

    # code 由 code_runner 判，subjective 待自评
    return GradeResult(None, 0.0)
