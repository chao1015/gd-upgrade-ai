"""S1 验收：科目 → 知识点 → 题库 → 组卷 → 判分 → 错题 → 仪表盘，全链路对账。"""

from __future__ import annotations

from datetime import datetime, timedelta


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["db"] == "ok"


def test_seed_subjects(client):
    r = client.get("/api/subjects")
    assert r.status_code == 200
    names = [s["name"] for s in r.json()]
    assert "高等数学" in names
    assert len(names) >= 4


def test_knowledge_tree(client, subjects):
    cs = next(s for s in subjects if s["code"] == "cs")
    r = client.post("/api/knowledge", json={"subject_id": cs["id"], "title": "C 语言基础", "importance": 5})
    assert r.status_code == 201, r.text
    module = r.json()
    assert module["level"] == 1

    r = client.post(
        "/api/knowledge",
        json={"subject_id": cs["id"], "parent_id": module["id"], "title": "数据类型与运算符"},
    )
    assert r.status_code == 201
    chapter = r.json()
    assert chapter["level"] == 2

    r = client.post(
        "/api/knowledge",
        json={"subject_id": cs["id"], "parent_id": chapter["id"], "title": "整型与浮点型"},
    )
    assert r.status_code == 201
    leaf = r.json()
    assert leaf["level"] == 3

    r = client.post(
        "/api/knowledge",
        json={"subject_id": cs["id"], "parent_id": leaf["id"], "title": "四级不允许"},
    )
    assert r.status_code == 400

    tree = client.get(f"/api/subjects/{cs['id']}/tree").json()
    assert tree[0]["children"][0]["children"][0]["title"] == "整型与浮点型"


def test_questions_and_practice(client, subjects):
    cs = next(s for s in subjects if s["code"] == "cs")
    nodes = client.get(f"/api/knowledge?subject_id={cs['id']}&level=3").json()
    node_id = nodes[0]["id"]

    questions = [
        {
            "subject_id": cs["id"],
            "type": "single",
            "stem": "int 在一定平台上占几个字节？",
            "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}, {"key": "C", "text": "4"}, {"key": "D", "text": "8"}],
            "answer": "C",
            "analysis": "常见 C 实现中 int 为 4 字节，但标准只规定不小于 short。",
            "difficulty": 2,
            "score": 2,
            "node_ids": [node_id],
        },
        {
            "subject_id": cs["id"],
            "type": "multiple",
            "stem": "下列属于 C 语言基本数据类型的有？",
            "options": [{"key": "A", "text": "int"}, {"key": "B", "text": "float"}, {"key": "C", "text": "string"}, {"key": "D", "text": "char"}],
            "answer": "ABD",
            "analysis": "C 没有 string 类型，字符串用字符数组或指针表示。",
            "difficulty": 2,
            "score": 3,
            "node_ids": [node_id],
        },
        {
            "subject_id": cs["id"],
            "type": "judge",
            "stem": "浮点数在内存中不能精确表示所有小数。",
            "options": [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}],
            "answer": "T",
            "difficulty": 1,
            "score": 1,
            "node_ids": [node_id],
        },
        {
            "subject_id": cs["id"],
            "type": "fill",
            "stem": "C 语言中用于求字节数的运算符是 ______。",
            "answer": "sizeof",
            "answer_alt": "sizeof运算符",
            "difficulty": 2,
            "score": 2,
            "node_ids": [node_id],
        },
    ]
    created = []
    for q in questions:
        r = client.post("/api/questions", json=q)
        assert r.status_code == 201, r.text
        created.append(r.json())
    assert len(created) == 4

    # 组卷
    r = client.post("/api/practice/sessions", json={"subject_id": cs["id"], "count": 4, "order": "sequence"})
    assert r.status_code == 201, r.text
    session = r.json()
    assert len(session["items"]) == 4
    assert "answer" not in session["items"][0]["question"], "题面下发时不能带答案"

    # 3 对 1 错：单选故意答错
    before_q = client.get("/api/stats/dashboard").json()["today_questions"]
    answers = {"single": "A", "multiple": "ABD", "judge": "T", "fill": " sizeof "}
    for item in session["items"]:
        qtype = item["question"]["type"]
        r = client.post(
            f"/api/practice/sessions/{session['id']}/answer",
            json={"item_id": item["id"], "answer": answers[qtype], "time_spent_ms": 8000},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        if qtype == "single":
            assert body["is_correct"] is False
            assert body["mistake_created"] is True
            assert body["correct_answer"] == "C"
            assert body["analysis"]
        else:
            assert body["is_correct"] is True, (qtype, body)

    # 重复提交要被拦住
    last = session["items"][0]
    r = client.post(
        f"/api/practice/sessions/{session['id']}/answer",
        json={"item_id": last["id"], "answer": "C"},
    )
    assert r.status_code == 409

    detail = client.get(f"/api/practice/sessions/{session['id']}").json()
    assert detail["correct_count"] == 3

    # 刷题也要进仪表盘题量（practice_items 是统计唯一依据）
    after_q = client.get("/api/stats/dashboard").json()["today_questions"]
    assert after_q - before_q == 4, f"4 道练习没全进统计，实际 +{after_q - before_q}"

    # 错题本自动收录
    mistakes = client.get("/api/mistakes").json()
    assert any(m["question"]["id"] == created[0]["id"] for m in mistakes["items"]), (
        "答错的单选应进错题本"
    )

    # 答错即进复习队列
    due = client.get("/api/review/due").json()
    assert len(due) >= 1

    # 结束练习
    r = client.post(f"/api/practice/sessions/{session['id']}/finish")
    assert r.status_code == 200
    assert r.json()["status"] == "finished"


def test_duplicate_import_skipped(client, subjects):
    math = next(s for s in subjects if s["code"] == "math")
    payload = [
        {"type": "single", "stem": "lim(x→0) sinx/x = ?", "options": [{"key": "A", "text": "0"}, {"key": "B", "text": "1"}], "answer": "B", "score": 2}
    ]
    r = client.post(f"/api/questions/import?subject_id={math['id']}", json=payload)
    assert r.status_code == 200
    assert r.json()["created"] == 1
    r = client.post(f"/api/questions/import?subject_id={math['id']}", json=payload)
    assert r.json()["skipped"] == 1


def test_study_log_and_dashboard(client, subjects):
    cs = next(s for s in subjects if s["code"] == "cs")
    r = client.post("/api/study/sessions", json={"subject_id": cs["id"], "duration_sec": 1500, "source": "timer"})
    assert r.status_code == 201

    d = client.get("/api/stats/dashboard").json()
    assert d["exam_date"] == "2027-03-27"
    assert d["today_minutes"] >= 25
    # 题量的精确对账放在 test_questions_and_practice 里做（那里有明确的 before/after）；
    # 这里是共享库，别的测试也会写今天的数据，只能用下界。
    assert d["today_questions"] >= 4
    assert d["today_correct"] >= 3
    assert d["mistake_open"] >= 1
    assert d["days_left"] > 0
    assert any(p["questions_7d"] > 0 for p in d["subject_progress"])


def test_stats_overview(client):
    r = client.get("/api/stats/overview?days=14")
    assert r.status_code == 200
    body = r.json()
    assert len(body["trend"]) == 14
    assert body["mastery_distribution"]


def test_study_session_across_midnight_counts_today(client, subjects):
    """23:40 学到 00:05 这种跨零点的会话，应算在**结束**那天。

    统计口径按 started_at 时，深夜学完打开首页会看到"今日学习 0 分钟"，
    用户会以为没记上。这条测试就是钉住这个口径，防止以后被改回去。
    """
    cs = next(s for s in subjects if s["code"] == "cs")
    midnight = datetime.now().astimezone().replace(hour=0, minute=5, second=0, microsecond=0)
    started = midnight - timedelta(minutes=25)

    before = client.get("/api/study/summary").json()["today_minutes"]
    r = client.post(
        "/api/study/sessions",
        json={
            "subject_id": cs["id"],
            "duration_sec": 1500,
            "source": "timer",
            "started_at": started.isoformat(),
            "ended_at": midnight.isoformat(),
        },
    )
    assert r.status_code == 201
    after = client.get("/api/study/summary").json()["today_minutes"]
    assert after - before == 25, f"跨零点会话应计入结束日，实际差 {after - before}"

