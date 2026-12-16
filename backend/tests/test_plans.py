"""学习计划（S2）验收测试。

重点不在"接口能返回 200"，而在几条业务断言：
1. 掌握度缺口大的科目，拿到的任务更多
2. 到期复习项一定排在前面
3. 任务总时长不超过预算的 1.25 倍
4. 完成任务会写学习时长（否则仪表盘与计划对不上）
5. 学习类任务完成后知识点进复习队列
6. 未完成的顺延，逾期 7 天以上放弃
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

TODAY = date.today()


@pytest.fixture(scope="module")
def env(client):
    """两个科目：cs 有大量未掌握知识点，english 已基本掌握。"""
    tag = uuid.uuid4().hex[:6]
    cs = client.post(
        "/api/subjects",
        json={"name": f"计算机-{tag}", "color": "teal", "exam_weight": 1.5, "full_score": 200},
    ).json()
    en = client.post(
        "/api/subjects",
        json={"name": f"英语-{tag}", "color": "blue", "exam_weight": 1.0, "full_score": 100},
    ).json()

    # cs：5 个未掌握知识点（重要度 5）
    cs_nodes = []
    for i in range(5):
        node = client.post(
            "/api/knowledge",
            json={
                "subject_id": cs["id"],
                "title": f"CS考点{i}-{tag}",
                "level": 3,
                "importance": 5,
            },
        ).json()
        cs_nodes.append(node)

    # en：3 个已熟练掌握的知识点
    for i in range(3):
        node = client.post(
            "/api/knowledge",
            json={
                "subject_id": en["id"],
                "title": f"EN考点{i}-{tag}",
                "level": 3,
                "importance": 5,
            },
        ).json()
        client.patch(f"/api/knowledge/{node['id']}", json={"mastery": 3.8})

    return {"cs": cs, "en": en, "cs_nodes": cs_nodes, "tag": tag}


def test_generate_respects_budget_and_task_cap(client, env):
    res = client.post(
        "/api/plans/generate",
        json={"start": TODAY.isoformat(), "days": 1, "rebuild": True},
    )
    assert res.status_code == 200
    data = res.json()
    tasks = data["today"]["tasks"]
    assert tasks, "有知识点的情况下必须能排出任务"

    goal = client.get("/api/config").json()["goal"]
    budget = goal["daily_minutes_weekend"] if TODAY.weekday() >= 5 else goal["daily_minutes_weekday"]
    assert len(tasks) <= 6, "任务数超过 6 条就说明上限没生效"
    assert sum(t["target_minutes"] for t in tasks) <= budget * 1.25 + 1


def test_weak_subject_gets_more_work(client, env):
    """掌握度缺口大的科目应拿到更多任务/时长，这是按掌握度分配的核心断言。"""
    client.post("/api/plans/generate", json={"start": TODAY.isoformat(), "days": 1, "rebuild": True})
    tasks = client.get("/api/plans/today").json()["tasks"]
    cs_min = sum(t["target_minutes"] for t in tasks if t["subject_id"] == env["cs"]["id"])
    en_min = sum(t["target_minutes"] for t in tasks if t["subject_id"] == env["en"]["id"])
    assert cs_min > 0, "未掌握科目没拿到任务"
    assert cs_min > en_min, f"cs={cs_min} 应大于 en={en_min}（en 已熟练掌握）"


def test_mastered_subject_not_scheduled_for_learning(client, env):
    tasks = client.get("/api/plans/today").json()["tasks"]
    en_learn = [
        t for t in tasks if t["subject_id"] == env["en"]["id"] and t["task_type"] == "learn"
    ]
    assert en_learn == [], "已熟练掌握的知识点不该再排学习任务"


def test_complete_writes_study_session_and_pushes_to_review(client, env):
    tasks = client.get("/api/plans/today").json()["tasks"]
    learn = next(t for t in tasks if t["task_type"] == "learn")
    before = client.get("/api/study/summary").json()["today_minutes"]

    res = client.post(f"/api/plans/tasks/{learn['id']}/complete", json={"minutes": 25})
    assert res.status_code == 200
    done = res.json()
    assert done["status"] in ("done", "done_late")
    assert done["actual_minutes"] == 25

    after = client.get("/api/study/summary").json()["today_minutes"]
    assert after - before == 25, f"完成任务应写入 25 分钟学习时长，实际 {after - before}"

    # 重复完成必须拒绝，否则会重复记时长
    again = client.post(f"/api/plans/tasks/{learn['id']}/complete", json={"minutes": 25})
    assert again.status_code == 409

    # 知识点应进入复习队列（次日再见）
    nodes = client.get(f"/api/knowledge?subject_id={learn['subject_id']}").json()
    node = next(n for n in nodes if n["id"] == learn["node_id"])
    assert node["mastery"] >= 0.4, f"掌握度应被推进，实际 {node['mastery']}"
    assert node["status"] == "学习中"

    # 知识点必须进复习队列，否则"学完就忘"没有任何机制兜住
    from sqlalchemy import select

    from app.db.session import SessionLocal
    from app.models import ReviewItem

    with SessionLocal() as s:
        item = s.scalar(
            select(ReviewItem).where(
                ReviewItem.item_type == "kp", ReviewItem.ref_id == learn["node_id"]
            )
        )
        assert item is not None, "学习类任务完成后知识点应进复习队列"
        assert item.due_at > __import__("datetime").datetime.now(item.due_at.tzinfo), (
            "首次复习应排在明天，而不是立刻"
        )


def test_due_review_ranks_first(client, env):
    """有到期复习项时，review 任务必须排在最前。"""
    node = env["cs_nodes"][-1]
    client.post(
        "/api/review/enqueue",
        params={"item_type": "kp", "ref_id": node["id"], "subject_id": env["cs"]["id"]},
    )
    client.post("/api/plans/generate", json={"start": TODAY.isoformat(), "days": 1, "rebuild": True})
    tasks = client.get("/api/plans/today").json()["tasks"]
    assert tasks[0]["task_type"] == "review", f"首条应为复习，实际 {tasks[0]['task_type']}"
    assert "复习到期" in tasks[0]["title"]


def test_no_auto_rebuild_when_tasks_exist(client, env):
    """已有任务时普通读取不该覆盖，否则手工调整会被刷掉。"""
    manual = client.post(
        "/api/plans/tasks",
        json={"plan_date": TODAY.isoformat(), "title": "手写任务：背 50 个单词", "target_minutes": 30},
    ).json()
    ids_before = {t["id"] for t in client.get("/api/plans/today").json()["tasks"]}
    ids_after = {t["id"] for t in client.get("/api/plans/today").json()["tasks"]}
    assert manual["id"] in ids_after
    assert ids_before == ids_after, "重复读取不应重新生成"


def test_carry_over_and_expire(client, env):
    """昨天没做完的搬到今天；7 天前的直接放弃。"""
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    old_day = (TODAY - timedelta(days=9)).isoformat()
    fresh = client.post(
        "/api/plans/tasks",
        json={"plan_date": yesterday, "title": "昨天没做完的", "target_minutes": 20},
    ).json()
    zombie = client.post(
        "/api/plans/tasks",
        json={"plan_date": old_day, "title": "九天前的僵尸任务", "target_minutes": 20},
    ).json()

    client.post("/api/plans/generate", json={"start": TODAY.isoformat(), "days": 1, "rebuild": True})
    tasks = client.get("/api/plans/today").json()["tasks"]
    ids = {t["id"]: t for t in tasks}

    assert fresh["id"] in ids, "昨天的任务应顺延到今天"
    assert ids[fresh["id"]]["carry_over_from"] == yesterday, "应记录原始日期"
    assert zombie["id"] not in ids, "逾期 9 天的任务不该再出现"

    old = client.get(f"/api/plans/today?day={old_day}").json()
    assert any(t["id"] == zombie["id"] and t["status"] == "dropped" for t in old["tasks"])


def test_skip_and_manual_edit(client, env):
    tasks = client.get("/api/plans/today").json()["tasks"]
    target = tasks[-1]
    m = client.patch(f"/api/plans/tasks/{target['id']}", json={"target_minutes": 45, "title": "改过的标题"})
    assert m.status_code == 200
    assert m.json()["target_minutes"] == 45 and m.json()["title"] == "改过的标题"

    s = client.post(f"/api/plans/tasks/{target['id']}/skip")
    assert s.json()["status"] == "skipped"

    before = client.get("/api/study/summary").json()["today_minutes"]
    client.post(f"/api/plans/tasks/{target['id']}/complete", json={})
    # 跳过之后再完成，允许（用户可能是先跳过后补做），但仍然只记一次时长
    after = client.get("/api/study/summary").json()["today_minutes"]
    assert after - before == 45

    d = client.delete(f"/api/plans/tasks/{target['id']}")
    assert d.status_code == 200
    assert client.delete(f"/api/plans/tasks/{target['id']}").status_code == 404


def test_week_view(client, env):
    res = client.get("/api/plans/week")
    assert res.status_code == 200
    data = res.json()
    assert len(data["days"]) == 7
    assert data["days"][0]["date"] <= data["days"][6]["date"]
    assert data["total_minutes"] >= 0


def test_no_tasks_after_exam_date(client, env):
    """考试日之后不再生成计划，否则倒计时归零后系统还在催你学。"""
    exam = client.get("/api/config").json()["exam"]["date"]
    after_exam = (date.fromisoformat(exam) + timedelta(days=5)).isoformat()
    res = client.post("/api/plans/generate", json={"start": after_exam, "days": 3, "rebuild": True})
    assert res.status_code == 200
    assert res.json()["created"] == 0


def test_timer_uses_real_elapsed_not_estimate(client, env):
    """点过计时的任务，完成时长必须是真实耗时，不是预计的 30 分钟。

    这是"数据真实"的底线：估算值当实测写进统计，仪表盘的数字就是假的。
    """
    from app.core.time import now_utc
    from app.db.session import SessionLocal
    from app.models import PlanTask

    t = client.post(
        "/api/plans/tasks",
        json={"plan_date": TODAY.isoformat(), "title": "计时任务", "target_minutes": 30},
    ).json()

    r = client.post(f"/api/plans/tasks/{t['id']}/timer/start")
    assert r.status_code == 200
    assert r.json()["timer_started_at"] is not None

    # 重复点"开始"不能重置，否则会把已经计的时间偷掉
    first = r.json()["timer_started_at"]
    assert client.post(f"/api/plans/tasks/{t['id']}/timer/start").json()["timer_started_at"] == first

    # 把开始时间挪到 7 分钟前（测试里不可能真等）
    with SessionLocal() as s:
        row = s.get(PlanTask, t["id"])
        row.timer_started_at = now_utc() - timedelta(minutes=7)
        s.commit()

    before = client.get("/api/study/summary").json()["today_minutes"]
    res = client.post(f"/api/plans/tasks/{t['id']}/complete", json={})
    assert res.status_code == 200, res.text
    done = res.json()
    assert done["actual_minutes"] in (6, 7), f"应按真实 7 分钟计，实际 {done['actual_minutes']}"
    assert done["actual_minutes"] != 30, "退回预计时长就说明计时没生效"
    assert done["timer_started_at"] is None, "完成后要把计时清零"

    after = client.get("/api/study/summary").json()["today_minutes"]
    assert after - before == done["actual_minutes"]


def test_timer_stop_without_complete(client, env):
    t = client.post(
        "/api/plans/tasks",
        json={"plan_date": TODAY.isoformat(), "title": "只停表不完成", "target_minutes": 20},
    ).json()
    client.post(f"/api/plans/tasks/{t['id']}/timer/start")
    r = client.post(f"/api/plans/tasks/{t['id']}/timer/stop")
    assert r.status_code == 200
    assert r.json()["elapsed_sec"] >= 0
    assert client.get("/api/plans/today").json()["tasks"], "停表不应该把任务标成完成"


def test_timer_refuses_finished_task(client, env):
    t = client.post(
        "/api/plans/tasks",
        json={"plan_date": TODAY.isoformat(), "title": "已跳过的任务", "target_minutes": 20},
    ).json()
    client.post(f"/api/plans/tasks/{t['id']}/skip")
    assert client.post(f"/api/plans/tasks/{t['id']}/timer/start").status_code == 409


def test_month_view(client, env):
    r = client.get("/api/plans/monthly")
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["days"]) >= 28
    assert data["first_day"].endswith("-01")
    assert data["totals"]["task_count"] >= 1
    m = data["milestone"]
    assert m["days_left"] > 0
    assert m["leaf_total"] >= 8, "env 里建了 8 个叶子知识点"
    assert m["need_per_week"] >= 0
    assert data["advice"], "月度视图必须给一句人话建议"
    assert data["by_subject"], "应按科目汇总时间"


def test_month_view_rejects_bad_month(client, env):
    assert client.get("/api/plans/monthly?month=2026-13").status_code == 400
