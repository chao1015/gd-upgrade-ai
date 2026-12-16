"""演示数据脚本 —— 只对 demo.db 使用，别对着真实库跑。

用法：
    DATABASE_URL=sqlite:///.../data/demo.db python -m uvicorn app.main:app --port 8010
    python backend/scripts/seed_demo.py --port 8010
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

import httpx

QUESTIONS = {
    "math": [
        {
            "type": "single",
            "stem": r"$\lim_{x \to 0}\dfrac{\sin x}{x}$ 的值是？",
            "options": [{"key": "A", "text": "0"}, {"key": "B", "text": "1"}, {"key": "C", "text": "∞"}, {"key": "D", "text": "不存在"}],
            "answer": "B",
            "analysis": "这是第一个重要极限。用单位圆面积夹逼可证：当 x→0 时 sinx 与 x 是等价无穷小，比值为 1。\n\n**易错点**：分母不能换成别的量，否则结论不成立。",
            "difficulty": 2,
            "score": 2,
            "node": "重要极限",
        },
        {
            "type": "judge",
            "stem": "若函数 $f(x)$ 在 $x_0$ 处可导，则 $f(x)$ 在 $x_0$ 处一定连续。",
            "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
            "answer": "T",
            "analysis": "可导必连续，连续不一定可导（如 $y=|x|$ 在 0 处连续但不可导）。\n反向记：连续是可导的必要条件。",
            "difficulty": 2,
            "score": 2,
            "node": "导数与连续的关系",
        },
        {
            "type": "fill",
            "stem": r"$\dfrac{d}{dx}(x^2) = $ ______",
            "answer": "2x",
            "answer_alt": "2*x",
            "analysis": "幂函数求导公式 $(x^n)' = nx^{n-1}$，取 n=2 得 2x。",
            "difficulty": 1,
            "score": 2,
            "node": "基本求导公式",
        },
    ],
    "english": [
        {
            "type": "single",
            "stem": "He ______ to school by bike every day.",
            "options": [{"key": "A", "text": "go"}, {"key": "B", "text": "goes"}, {"key": "C", "text": "going"}, {"key": "D", "text": "gone"}],
            "answer": "B",
            "analysis": "主语 He 是第三人称单数，一般现在时动词加 -s。every day 是现在时的标志词。",
            "difficulty": 1,
            "score": 2,
            "node": "主谓一致",
        },
        {
            "type": "fill",
            "stem": "I have been learning English ______ 2019.",
            "answer": "since",
            "analysis": "现在完成进行时 + since + 时间点，表示动作从过去持续到现在。for 后面要接时间段。",
            "difficulty": 2,
            "score": 2,
            "node": "介词与时间表达",
        },
    ],
    "politics": [
        {
            "type": "single",
            "stem": "中国特色社会主义最本质的特征是？",
            "options": [{"key": "A", "text": "共同富裕"}, {"key": "B", "text": "中国共产党领导"}, {"key": "C", "text": "以经济建设为中心"}, {"key": "D", "text": "人民当家作主"}],
            "answer": "B",
            "analysis": "教材原文表述：中国特色社会主义最本质的特征是中国共产党领导。\n**易混**：人民当家作主是社会主义民主政治的本质特征，别记串。",
            "difficulty": 2,
            "score": 2,
            "node": "中国特色社会主义",
        },
        {
            "type": "judge",
            "stem": "矛盾的普遍性寓于特殊性之中。",
            "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
            "answer": "T",
            "analysis": "普遍性不能脱离特殊性单独存在，共性存在于个性之中。反过来表述就错了——不是特殊性寓于普遍性。",
            "difficulty": 3,
            "score": 2,
            "node": "矛盾学说",
        },
    ],
    "cs": [
        {
            "type": "single",
            "stem": "在常见的 32/64 位 C 实现中，`int` 类型通常占几个字节？",
            "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}, {"key": "C", "text": "4"}, {"key": "D", "text": "8"}],
            "answer": "C",
            "analysis": "C 标准只规定 `sizeof(int) >= sizeof(short)`，常见实现为 4 字节。考试按常见实现答 C。\n**易错**：不要和 `long`（Windows 下 4 字节、Linux 64 位下 8 字节）混淆。",
            "difficulty": 2,
            "score": 2,
            "node": "整型与浮点型",
        },
        {
            "type": "multiple",
            "stem": "下列属于 C 语言基本数据类型的是？",
            "options": [{"key": "A", "text": "int"}, {"key": "B", "text": "float"}, {"key": "C", "text": "string"}, {"key": "D", "text": "char"}],
            "answer": "ABD",
            "analysis": "C 没有 `string` 类型，字符串用 `char` 数组或指针表示。基本类型：整型、浮点型、字符型。",
            "difficulty": 2,
            "score": 3,
            "node": "数据类型概述",
        },
        {
            "type": "judge",
            "stem": "浮点数在计算机中能精确表示所有十进制小数。",
            "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
            "answer": "F",
            "analysis": "二进制无法精确表示 0.1 这类十进制小数，所以 `0.1 + 0.2 != 0.3`。\n比较浮点数要用误差范围，不能直接 `==`。",
            "difficulty": 2,
            "score": 2,
            "node": "浮点数精度",
        },
        {
            "type": "fill",
            "stem": "C 语言中用于求某个类型/变量所占字节数的运算符是 ______。",
            "answer": "sizeof",
            "answer_alt": "sizeof运算符",
            "analysis": "`sizeof` 是编译期运算符，不是函数。注意括号用法：`sizeof(int)`、`sizeof x` 都可以。",
            "difficulty": 2,
            "score": 2,
            "node": "运算符",
        },
        {
            "type": "code",
            "stem": "读入两个整数（以空格分隔），输出它们的和。\n\n**输入示例**：`3 5`  **输出示例**：`8`",
            "options": {
                "test_cases": [
                    {"input": "3 5\n", "output": "8\n"},
                    {"input": "-10 4\n", "output": "-6\n"},
                    {"input": "0 0\n", "output": "0\n"},
                ]
            },
            "answer": "#include <stdio.h>\nint main(void){int a,b;scanf(\"%d %d\",&a,&b);printf(\"%d\\n\",a+b);return 0;}",
            "analysis": "用 `scanf` 读两个整数，`printf` 输出。注意 `&` 取地址不能漏，输出后加换行。",
            "difficulty": 1,
            "score": 10,
            "node": "顺序结构",
        },
    ],
}

TREE = {
    "math": ("函数与极限", ["极限计算", "导数基础"], {"极限计算": ["重要极限"], "导数基础": ["基本求导公式", "导数与连续的关系"]}),
    "english": ("语法基础", ["句子成分", "时态与介词"], {"句子成分": ["主谓一致"], "时态与介词": ["介词与时间表达"]}),
    "politics": ("马克思主义基本原理", ["唯物辩证法", "中国特色社会主义"], {"唯物辩证法": ["矛盾学说"], "中国特色社会主义": ["中国特色社会主义理论体系"]}),
    "cs": ("C 语言程序设计", ["数据类型与运算", "程序结构"], {"数据类型与运算": ["数据类型概述", "整型与浮点型", "浮点数精度", "运算符"], "程序结构": ["顺序结构"]}),
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    c = httpx.Client(base_url=f"http://127.0.0.1:{args.port}/api", timeout=60)

    health = c.get("/health").json()
    print("health:", health)

    subjects = {s["code"]: s for s in c.get("/subjects").json()}
    node_ids: dict[str, int] = {}

    for code, (module, chapters, leaves) in TREE.items():
        subject = subjects.get(code)
        if not subject:
            print("缺少科目", code)
            continue
        existing = {n["title"]: n for n in c.get(f"/knowledge?subject_id={subject['id']}").json()}
        if module not in existing:
            r = c.post("/knowledge", json={"subject_id": subject["id"], "title": module, "importance": 5})
            r.raise_for_status()
            existing[module] = r.json()
        module_id = existing[module]["id"]
        for ch in chapters:
            if ch not in existing:
                r = c.post(
                    "/knowledge",
                    json={"subject_id": subject["id"], "parent_id": module_id, "title": ch},
                )
                r.raise_for_status()
                existing[ch] = r.json()
            chapter_id = existing[ch]["id"]
            for leaf in leaves[ch]:
                if leaf not in existing:
                    r = c.post(
                        "/knowledge",
                        json={"subject_id": subject["id"], "parent_id": chapter_id, "title": leaf},
                    )
                    r.raise_for_status()
                    existing[leaf] = r.json()
                node_ids[f"{code}:{leaf}"] = existing[leaf]["id"]

    created = 0
    for code, items in QUESTIONS.items():
        subject = subjects.get(code)
        if not subject:
            continue
        for item in items:
            payload = {**item}
            node_key = f"{code}:{payload.pop('node')}"
            payload["subject_id"] = subject["id"]
            payload["source"] = "演示数据"
            payload["node_ids"] = [node_ids[node_key]] if node_key in node_ids else []
            r = c.post("/questions", json=payload)
            if r.status_code == 201:
                created += 1
            elif r.status_code != 409:
                print("建题失败", r.status_code, r.text[:160])
    print("新建题目", created)

    # 一条学习记录 + 一轮刷题
    cs = subjects.get("cs")
    if cs:
        c.post(
            "/study/sessions",
            json={"subject_id": cs["id"], "duration_sec": 2700, "source": "timer", "note": "演示：C 语言基础"},
        )
        session = c.post(
            "/practice/sessions",
            json={"subject_id": cs["id"], "count": 6, "order": "sequence"},
        )
        if session.status_code == 201:
            detail = session.json()
            for i, item in enumerate(detail["items"]):
                qtype = item["question"]["type"]
                if qtype == "single":
                    ans = "C" if i % 2 == 0 else "A"
                elif qtype == "multiple":
                    ans = "ABD" if i % 2 else "AB"
                elif qtype == "judge":
                    ans = "T" if i % 2 == 0 else "F"
                elif qtype == "fill":
                    ans = "sizeof" if i % 2 == 0 else "wrong"
                else:
                    ans = "#include <stdio.h>\nint main(void){int a,b;scanf(\"%d %d\",&a,&b);printf(\"%d\\n\",a+b);return 0;}"
                c.post(
                    f"/practice/sessions/{detail['id']}/answer",
                    json={"item_id": item["id"], "answer": ans, "time_spent_ms": 20000 + i * 5000},
                )
            c.post(f"/practice/sessions/{detail['id']}/finish")
            print("演示刷题完成", detail["id"])

    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
