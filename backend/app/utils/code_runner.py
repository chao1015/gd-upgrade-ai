"""C 语言编程题：本机 gcc 真编译、真跑用例。

隔离级别说明：Windows 下没有容器可用，只能做进程级约束（超时、输出上限、危险调用静态拦截）。
够个人自测，不要拿去当公开评测机。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

DANGEROUS_PATTERNS = ("system(", "popen(", "exec", "fork(", "socket(", "WinExec", "ShellExecute")
MAX_OUTPUT = 64 * 1024


@dataclass
class CaseResult:
    index: int
    ok: bool
    input: str = ""
    expected: str = ""
    actual: str = ""
    error: str = ""


@dataclass
class RunResult:
    compiled: bool
    compile_output: str = ""
    cases: list[CaseResult] = field(default_factory=list)
    passed: int = 0
    total: int = 0

    @property
    def all_passed(self) -> bool:
        return self.compiled and self.total > 0 and self.passed == self.total


def gcc_available() -> bool:
    return shutil.which("gcc") is not None


def _normalize(text: str) -> str:
    return "\n".join(line.rstrip() for line in (text or "").replace("\r\n", "\n").strip().split("\n"))


def run_c(code: str, test_cases: list[dict], time_limit: float = 2.0) -> RunResult:
    if not gcc_available():
        return RunResult(compiled=False, compile_output="未检测到 gcc，请先安装 MinGW 或 w64devkit")

    lowered = code.lower()
    for pat in DANGEROUS_PATTERNS:
        if pat.lower() in lowered:
            return RunResult(
                compiled=False,
                compile_output=f"代码包含被禁止的调用 {pat}，为安全起见拒绝执行",
            )

    workdir = tempfile.mkdtemp(prefix="zbcode_")
    try:
        src = os.path.join(workdir, "main.c")
        exe = os.path.join(workdir, "main.exe")
        with open(src, "w", encoding="utf-8") as f:
            f.write(code)

        try:
            compiled = subprocess.run(
                ["gcc", "-O2", "-std=c11", "-o", exe, src, "-lm"],
                capture_output=True,
                text=True,
                timeout=20,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            return RunResult(compiled=False, compile_output="编译超时（20s）")

        if compiled.returncode != 0:
            return RunResult(compiled=False, compile_output=(compiled.stderr or "")[:4000])

        result = RunResult(compiled=True, compile_output=(compiled.stderr or "")[:2000])
        result.total = len(test_cases)
        for idx, case in enumerate(test_cases):
            stdin_data = str(case.get("input", ""))
            expected = _normalize(str(case.get("output", "")))
            try:
                proc = subprocess.run(
                    [exe],
                    input=stdin_data,
                    capture_output=True,
                    text=True,
                    timeout=time_limit,
                    encoding="utf-8",
                    errors="replace",
                )
            except subprocess.TimeoutExpired:
                result.cases.append(
                    CaseResult(index=idx + 1, ok=False, input=stdin_data, expected=expected,
                               error=f"运行超时（{time_limit}s）")
                )
                continue

            actual = _normalize(proc.stdout)[:MAX_OUTPUT]
            ok = actual == expected
            if ok:
                result.passed += 1
            result.cases.append(
                CaseResult(
                    index=idx + 1,
                    ok=ok,
                    input=stdin_data,
                    expected=expected,
                    actual=actual,
                    error=(proc.stderr or "")[:1000],
                )
            )
        return result
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
