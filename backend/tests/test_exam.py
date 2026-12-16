"""S4 验收：组卷 → 开考 → 作答（不给判分） → 交卷判分 → 报告 → 统计入账。

关键是被钉住的那几条"不像刷题"的行为：
- 考试中下发的题面不含答案，作答接口不返回对错；
- 答案可以改（真考可以改，刷题不行）；
- 交卷后才镜像成刷题 session，仪表盘题量才对得上。
"""

from __future__ import annotations

MATH_PAPER = [
    {
        "type": "single",
        "stem": "模考单选一：1+1 等于几？",
        "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}, {"key": "C", "text": "3"}, {"key": "D", "text": "4"}],
        "answer": "B",
        "score": 3,
        "difficulty": 1,
        "node_ids": [],
    },
    {
        "type": "single",
        "stem": "模考单选二：下列哪个是质数？",
        "options": [{"key": "A", "text": "4"}, {"key": "B", "text": "6"}, {"key": "C", "text": "7"}, {"key": "D", "text": "9"}],
        "answer": "C",
        "score": 3,
        "difficulty": 2,
    },
    {
        "type": "single",
        "stem": "模考单选三：sin(0) 的值是？",
        "options": [{"key": "A", "text": "0"}, {"key": "B", "text": "1"}, {"key": "C", "text": "-1"}, {"key": "D", "text": "无定义"}],
        "answer": "A",
        "score": 3,
        "difficulty": 2,
    },
    {
        "type": "single",
        "stem": "模考单选四：2 的 10 次方是？",
        "options": [{"key": "A", "text": "512"}, {"key": "B", "text": "1024"}, {"key": "C", "text": "2048"}, {"key": "D", "text": "256"}],
        "answer": "B",
        "score": 3,
        "difficulty": 2,
    },
    {
        "type": "multiple",
        "stem": "模考多选一：下列属于偶数的有？",
        "options": [{"key": "A", "text": "2"}, {"key": "B", "text": "3"}, {"key": "C", "text": "4"}, {"key": "D", "text": "5"}],
        "answer": "AC",
        "score": 4,
        "difficulty": 2,
    },
    {
        "type": "multiple",
        "stem": "模考多选二：下列属于初等函数的有？",
        "options": [{"key": "A", "text": "幂函数"}, {"key": "B", "text": "指数函数"}, {"key": "C", "text": "分段函数"}, {"key": "D", "text": "对数函数"}],
        "answer": "ABD",
        "score": 4,
        "difficulty": 3,
    },
    {
        "type": "multiple",
        "stem": "模考多选三：下列命题正确的有？",
        "options": [{"key": "A", "text": "0 是自然数"}, {"key": "B", "text": "负数没有平方根（实数范围）"}, {"key": "C", "text": "1 是质数"}, {"key": "D", "text": "π 是无理数"}],
        "answer": "ABD",
        "score": 4,
        "difficulty": 3,
    },
    {
        "type": "judge",
        "stem": "模考判断一：任何实数的平方都非负。",
        "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
        "answer": "T",
        "score": 2,
        "difficulty": 1,
    },
    {
        "type": "judge",
        "stem": "模考判断二：0 除以任何数都等于 0。",
        "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
        "answer": "F",
        "score": 2,
        "difficulty": 2,
    },
    {
        "type": "judge",
        "stem": "模考判断三：两个无理数之和一定是无理数。",
        "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
        "answer": "F",
        "score": 2,
        "difficulty": 3,
    },
    {
        "type": "fill",
        "stem": "模考填空一：3 的阶乘等于 ______。",
        "answer": "6",
        "score": 2,
        "difficulty": 1,
    },
    {
        "type": "fill",
        "stem": "模考填空二：一元二次方程的判别式是 b²-4ac，当它小于 0 时方程有 ______ 个实根。",
        "answer": "0",
        "answer_alt": "零",
        "score": 2,
        "difficulty": 2,
    },
]

ANSWERS = {
    "模考单选一：1+1 等于几？": "C",
    "模考单选二：下列哪个是质数？": "C",
    "模考单选三：sin(0) 的值是？": "A",
    "模考单选四：2 的 10 次方是？": "B",
    "模考多选一：下列属于偶数的有？": "AC",
    "模考多选二：下列属于初等函数的有？": "ABD",
    "模考多选三：下列命题正确的有？": "ABD",
    "模考判断一：任何实数的平方都非负。": "T",
    "模考判断二：0 除以任何数都等于 0。": "F",
    "模考判断三：两个无理数之和一定是无理数。": "F",
    "模考填空一：3 的阶乘等于 ______。": "6",
    "模考填空二：一元二次方程的判别式是 b²-4ac，当它小于 0 时方程有 ______ 个实根。": "0",
}


def _seed(client, subject_id: int) -> None:
    r = client.post(f"/api/questions/import?subject_id={subject_id}", json=MATH_PAPER)
    assert r.status_code == 200, r.text


def test_exam_full_flow(client, subjects):
    math = next(s for s in subjects if s["code"] == "math")
    _seed(client, math["id"])

    # 1. 建议蓝本：必须明确说明"不是官方卷面结构"
    r = client.get(f"/api/exams/suggest?subject_id={math['id']}")
    assert r.status_code == 200, r.text
    sug = r.json()
    assert sug["items"], "题库有题就该给出蓝本"
    assert sug["raw_total"] > 0
    assert any("不是官方卷面结构" in n for n in sug["notes"])
    if abs(sug["raw_total"] - sug["subject_full_score"]) >= 0.5:
        assert any("不一致" in n for n in sug["notes"]), "凑不满满分就必须说出来"

    blueprint = [
        {"type": i["type"], "count": i["count"], "per_score": i["per_score"]} for i in sug["items"]
    ]
    expect_total = sum(b["count"] * b["per_score"] for b in blueprint)

    # 2. 组卷
    r = client.post(
        "/api/exams",
        json={
            "subject_id": math["id"],
            "title": "模考验收卷",
            "duration_min": 60,
            "blueprint": blueprint,
        },
    )
    assert r.status_code == 201, r.text
    exam = r.json()
    exam_id = exam["id"]
    assert exam["status"] == "draft"
    assert abs(exam["total_score"] - expect_total) < 0.01
    assert exam["question_count"] == sum(b["count"] for b in blueprint)

    # 3. 未开考时题面已下发，但不含答案
    detail = client.get(f"/api/exams/{exam_id}").json()
    assert detail["items"]
    assert "answer" not in detail["items"][0]["question"]
    assert detail["reveal"] is None

    # 4. 开考
    r = client.post(f"/api/exams/{exam_id}/start")
    assert r.status_code == 200
    assert r.json()["status"] == "ongoing"
    assert r.json()["seconds_left"] is not None

    # 5. 作答只回"存上了"，不回对错；答案可改
    first_qid = detail["items"][0]["question_id"]
    r = client.post(f"/api/exams/{exam_id}/answer", json={"question_id": first_qid, "answer": "A"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] is True
    assert "is_correct" not in body
    assert "correct_answer" not in body

    r = client.post(f"/api/exams/{exam_id}/answer", json={"question_id": first_qid, "answer": "B"})
    assert r.status_code == 200, "考试中必须能改答案"
    assert r.json()["answered_count"] == 1

    # 6. 答完全卷（单选第一道故意错）
    for item in detail["items"]:
        q = item["question"]
        if item["question_id"] == first_qid:
            ans = "A"  # 正确答案是 B，制造一道错题
        else:
            ans = ANSWERS[q["stem"]]
        r = client.post(
            f"/api/exams/{exam_id}/answer", json={"question_id": item["question_id"], "answer": ans}
        )
        assert r.status_code == 200, (q["stem"], r.text)

    before = client.get("/api/stats/dashboard").json()["today_questions"]

    # 7. 交卷
    r = client.post(f"/api/exams/{exam_id}/submit")
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "graded"
    report = done["report"]
    assert report["wrong_items"], "有一道错题就必须出现在报告里"
    assert report["by_type"]
    assert report["advice"]
    assert report["score"] < report["total_score"]
    assert report["rate"] == round(report["score"] / report["total_score"] * 100, 1)

    # 8. 交卷后下发的答案才算数
    detail = client.get(f"/api/exams/{exam_id}").json()
    assert detail["reveal"]
    assert any(x["answer"] for x in detail["reveal"])

    # 9. 不能重复交卷
    assert client.post(f"/api/exams/{exam_id}/submit").status_code == 409

    # 10. 镜像 session：仪表盘题量必须对上
    after = client.get("/api/stats/dashboard").json()["today_questions"]
    assert after - before == exam["question_count"], f"模考 {exam['question_count']} 题没进统计"

    # 11. 出现在数据页的模考趋势里
    trend = client.get("/api/stats/overview?days=7").json()["exam_trend"]
    assert any(t["id"] == exam_id for t in trend)


def test_exam_rejects_over_count(client, subjects):
    math = next(s for s in subjects if s["code"] == "math")
    r = client.post(
        "/api/exams",
        json={
            "subject_id": math["id"],
            "blueprint": [{"type": "single", "count": 50, "per_score": 2}],
        },
    )
    assert r.status_code == 400
    assert "组不出" in r.json()["detail"]


def test_exam_abandon(client, subjects):
    math = next(s for s in subjects if s["code"] == "math")
    r = client.post(
        "/api/exams",
        json={
            "subject_id": math["id"],
            "blueprint": [{"type": "single", "count": 2, "per_score": 3}],
        },
    )
    exam_id = r.json()["id"]
    client.post(f"/api/exams/{exam_id}/start")
    r = client.post(f"/api/exams/{exam_id}/abandon")
    assert r.status_code == 200
    assert r.json()["status"] == "abandoned"
    assert client.post(f"/api/exams/{exam_id}/submit").status_code == 409
