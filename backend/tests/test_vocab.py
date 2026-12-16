import io
import zipfile

from openpyxl import Workbook


def _new_book(client, name):
    r = client.post("/api/vocab/books", json={"name": name, "description": "测试词书", "color": "teal"})
    assert r.status_code == 201, r.text
    return r.json()


def _preview_commit(client, book_id, filename, content, *, mapping=None, dedupe="skip"):
    r = client.post(
        f"/api/vocab/import/preview?book_id={book_id}",
        files={"file": (filename, content, "application/octet-stream")},
    )
    assert r.status_code == 200, r.text
    pv = r.json()
    body = {
        "token": pv["token"],
        "book_id": book_id,
        "mapping": mapping or pv["mapping"],
        "dedupe": dedupe,
        "has_header": pv["has_header"],
    }
    res = client.post("/api/vocab/import/commit", json=body)
    assert res.status_code == 200, res.text
    return pv, res.json()


def test_vocab_book_and_word_crud(client):
    book = _new_book(client, "词汇测试词书A")
    bid = book["id"]
    assert book["word_count"] == 0 and book["progress"] == 0

    # 创建词书重名拦截
    assert client.post("/api/vocab/books", json={"name": "词汇测试词书A"}).status_code == 409

    # 改名与描述
    r = client.patch(f"/api/vocab/books/{bid}", json={"name": "词汇测试词书A改", "description": "新描述"})
    assert r.status_code == 200 and r.json()["name"] == "词汇测试词书A改"

    # 手动添加单词
    r = client.post(
        "/api/vocab/words",
        json={
            "book_id": bid, "word": "abandon", "phonetic": "/əˈbændən/",
            "meaning": "v. 放弃", "definition": "leave behind", "part_of_speech": "v.",
            "example": "He abandoned the plan.", "example_translation": "他放弃了计划。",
        },
    )
    assert r.status_code == 201, r.text
    w = r.json()
    assert w["word"] == "abandon" and w["progress"]["state"] == "new"

    # 同书重复（大小写不同也算重复）
    r = client.post("/api/vocab/words", json={"book_id": bid, "word": "Abandon", "meaning": "x"})
    assert r.status_code == 409

    # 不同词书同一单词允许存在，且进度独立
    book2 = _new_book(client, "词汇测试词书B")
    r = client.post("/api/vocab/words", json={"book_id": book2["id"], "word": "abandon", "meaning": "v. 放弃"})
    assert r.status_code == 201

    # 列表 / 搜索 / 状态筛选
    r = client.get(f"/api/vocab/books/{bid}/words?keyword=band")
    assert r.status_code == 200 and r.json()["total"] == 1
    assert client.get(f"/api/vocab/books/{bid}/words?status=new").json()["total"] == 1
    assert client.get(f"/api/vocab/books/{bid}/words?status=mastered").json()["total"] == 0

    # 收藏
    r = client.post(f"/api/vocab/words/{w['id']}/favorite", json={"is_favorite": True})
    assert r.status_code == 200 and r.json()["is_favorite"] is True
    assert client.get(f"/api/vocab/books/{bid}/words?status=favorite").json()["total"] == 1

    # 编辑 / 删除
    r = client.patch(f"/api/vocab/words/{w['id']}", json={"meaning": "v. 放弃；抛弃"})
    assert r.status_code == 200 and r.json()["meaning"] == "v. 放弃；抛弃"
    r = client.delete(f"/api/vocab/words/{w['id']}")
    assert r.status_code == 200 and r.json()["deleted"] is True
    assert client.get(f"/api/vocab/books/{bid}/words").json()["total"] == 0

    # 删除词书级联清理
    r = client.delete(f"/api/vocab/books/{book2['id']}")
    assert r.status_code == 200
    assert client.get(f"/api/vocab/books/{book2['id']}").status_code == 404


def test_vocab_import_csv_xlsx_txt_apkg(client):
    book = _new_book(client, "导入测试词书")
    bid = book["id"]

    # CSV 预览 + 映射 + 提交
    csv_data = (
        "单词,音标,释义,例句,例句翻译,词性\n"
        "abandon,/əˈbændən/,v. 放弃,He abandoned it.,他放弃了。,v.\n"
        "benefit,/ˈbenɪfɪt/,n. 益处,Reading has benefits.,阅读有益。,n.\n"
        "abandon,/əˈbændən/,v. 放弃,重复行,重复行,v.\n"
        ",/x/,空单词,无词,无词,n.\n"
    ).encode("utf-8")
    pv = client.post(
        f"/api/vocab/import/preview?book_id={bid}",
        files={"file": ("deck.csv", csv_data, "text/csv")},
    )
    assert pv.status_code == 200, pv.text
    p = pv.json()
    assert p["format"] == "csv" and p["total_rows"] == 4 and p["has_header"] is True
    assert p["duplicate_in_file"] == 1 and len(p["invalid"]) == 1
    assert p["mapping"]["word"] == 0 and p["mapping"]["meaning"] == 2 and p["mapping"]["phonetic"] == 1
    res = client.post(
        "/api/vocab/import/commit",
        json={"token": p["token"], "book_id": bid, "mapping": p["mapping"], "dedupe": "skip"},
    ).json()
    assert res["created"] == 2 and res["failed"] == 1 and res["skipped"] == 1
    # token 一次性，重复提交被拒
    assert client.post(
        "/api/vocab/import/commit",
        json={"token": p["token"], "book_id": bid, "mapping": p["mapping"]},
    ).status_code == 400

    # 再次导入：全部重复 → skip 模式 skipped=2；update 模式可更新释义
    pv2 = client.post(
        f"/api/vocab/import/preview?book_id={bid}",
        files={"file": ("deck2.csv", "word,meaning\nabandon,v. 遗弃\nnewbie,n. 新手\n".encode(), "text/csv")},
    ).json()
    assert pv2["duplicate_existing"] == 1
    res_skip = client.post(
        "/api/vocab/import/commit",
        json={"token": pv2["token"], "book_id": bid, "mapping": pv2["mapping"], "dedupe": "skip"},
    ).json()
    assert res_skip["created"] == 1 and res_skip["skipped"] == 1 and res_skip["updated"] == 0

    pv3 = client.post(
        f"/api/vocab/import/preview?book_id={bid}",
        files={"file": ("deck3.csv", "word,meaning\nabandon,v. 遗弃\n".encode(), "text/csv")},
    ).json()
    res_upd = client.post(
        "/api/vocab/import/commit",
        json={"token": pv3["token"], "book_id": bid, "mapping": pv3["mapping"], "dedupe": "update"},
    ).json()
    assert res_upd["updated"] == 1 and res_upd["created"] == 0
    words = {w["word"]: w for w in client.get(f"/api/vocab/books/{bid}/words?size=100").json()["items"]}
    assert words["abandon"]["meaning"] == "v. 遗弃"

    # XLSX
    wb = Workbook()
    ws = wb.active
    ws.append(["word", "phonetic", "meaning"])
    ws.append(["apple", "/ˈæpl/", "n. 苹果"])
    ws.append(["orange", "/ˈɒrɪndʒ/", "n. 橙子"])
    buf = io.BytesIO()
    wb.save(buf)
    pvx, resx = _preview_commit(client, bid, "deck.xlsx", buf.getvalue())
    assert pvx["format"] == "xlsx" and resx["created"] == 2
    assert pvx["mapping"]["word"] == 0 and pvx["mapping"]["meaning"] == 2

    # TXT（无表头，tab 分隔）
    txt = "apple\t/ˈæpl/\tn. 苹果\ngrape\t/ɡreɪp/\tn. 葡萄\n".encode()
    pvt, rest = _preview_commit(client, bid, "deck.txt", txt)
    assert pvt["format"] == "txt" and pvt["has_header"] is False
    assert pvt["mapping"]["word"] == 0 and pvt["mapping"]["phonetic"] == 1 and pvt["mapping"]["meaning"] == 2
    assert rest["created"] == 1 and rest["skipped"] == 1  # apple 已存在，grape 新增

    # APKG
    import sqlite3
    import tempfile
    from pathlib import Path

    tmpdb = Path(tempfile.mkdtemp()) / "collection.anki2"
    conn = sqlite3.connect(tmpdb)
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT)")
    conn.execute(
        "INSERT INTO notes (flds) VALUES (?)",
        ("unique1\x1f/ˈjuːnɪk/\x1fn. 独一无二\x1fExample here.<br>这里例句。",),
    )
    conn.commit()
    conn.close()
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.write(tmpdb, "collection.anki2")
    pva = client.post(
        f"/api/vocab/import/preview?book_id={bid}",
        files={"file": ("deck.apkg", zbuf.getvalue(), "application/octet-stream")},
    )
    assert pva.status_code == 200, pva.text
    a = pva.json()
    assert a["format"] == "apkg" and a["mapping"]["word"] == 0
    assert a["mapping"]["meaning"] == 2 and a["mapping"]["phonetic"] == 1
    resa = client.post(
        "/api/vocab/import/commit",
        json={"token": a["token"], "book_id": bid, "mapping": a["mapping"]},
    ).json()
    assert resa["created"] == 1

    # 导出 CSV 可重新导入
    exp = client.get(f"/api/vocab/books/{bid}/export?format=csv")
    assert exp.status_code == 200 and "word,phonetic,meaning" in exp.content.decode("utf-8-sig")
    expx = client.get(f"/api/vocab/books/{bid}/export?format=xlsx")
    assert expx.status_code == 200 and len(expx.content) > 100
    tpl = client.get("/api/vocab/import/template?format=csv")
    assert tpl.status_code == 200 and b"abandon" in tpl.content
    # 不支持的格式
    assert client.post(
        "/api/vocab/import/preview",
        files={"file": ("a.xls", b"abc", "application/octet-stream")},
    ).status_code == 400
    # 预览缺词列 → 提交被拒
    pv_bad = client.post(
        "/api/vocab/import/preview",
        files={"file": ("bad.csv", "abandon,v. 放弃\n".encode(), "text/csv")},
    ).json()
    r = client.post(
        "/api/vocab/import/commit",
        json={"token": pv_bad["token"], "book_id": bid, "mapping": {"word": None}},
    )
    assert r.status_code == 400


def _seed_book(client, name, n=6):
    book = _new_book(client, name)
    bid = book["id"]
    lines = ["word,phonetic,meaning,example"]
    words = [("apple", "n. 苹果"), ("banana", "n. 香蕉"), ("orange", "n. 橙子"),
             ("grape", "n. 葡萄"), ("peach", "n. 桃子"), ("pear", "n. 梨")]
    for w, m in words[:n]:
        lines.append(f"{w},/{w}/,{m},This is {w}.")
    _, res = _preview_commit(client, bid, f"{name}.csv", "\n".join(lines).encode())
    assert res["created"] == n
    return bid


def test_vocab_study_srs_and_mistakes(client):
    bid = _seed_book(client, "学习流程词书")

    # 每日额度设置
    r = client.put("/api/vocab/settings", json={"daily_new": 3, "daily_review": 10})
    assert r.status_code == 200 and r.json() == {"daily_new": 3, "daily_review": 10}

    # 智能队列：每日新学上限 3
    r = client.post("/api/vocab/study/queue", json={"book_id": bid, "mode": "en2zh", "count": 20, "scope": "smart"})
    q = r.json()
    assert r.status_code == 200 and q["count"] == 3, q
    item = q["items"][0]
    assert len(item["options"]) == 4 and len({o["key"] for o in item["options"]}) == 4
    assert len({o["text"] for o in item["options"]}) == 4
    correct_text = item["meaning"]
    assert correct_text in {o["text"] for o in item["options"]}

    # 答对：进入 review，interval=1 天，不进错词本
    ans = client.post("/api/vocab/study/answer", json={
        "word_id": item["word_id"], "mode": "en2zh", "user_answer": correct_text, "response_ms": 1200,
    }).json()
    assert ans["is_correct"] is True and ans["rating"] == 2
    assert ans["progress"]["state"] == "review" and ans["progress"]["interval_days"] == 1.0
    assert ans["progress"]["due_at"] is not None and ans["mistake"] is None

    # 答错：自动进错词本，state=learning，间隔归零
    item2 = q["items"][1]
    ans2 = client.post("/api/vocab/study/answer", json={
        "word_id": item2["word_id"], "mode": "en2zh", "user_answer": "错误答案",
    }).json()
    assert ans2["is_correct"] is False and ans2["rating"] == 0
    assert ans2["progress"]["state"] == "learning" and ans2["progress"]["interval_days"] == 0.0
    assert ans2["mistake"] is not None and ans2["mistake"]["wrong_count"] == 1

    # 额度用尽（新学 2/3? 实际队列 3 题都答了 → 新学 3/3）→ 智能队列新词为空
    for it in q["items"][2:]:
        client.post("/api/vocab/study/answer", json={"word_id": it["word_id"], "mode": "en2zh", "user_answer": "x"})
    plan = client.get(f"/api/vocab/study/plan?book_id={bid}").json()
    assert plan["today_new"] == 3 and plan["new_remaining"] == 0
    assert plan["counts"]["words"] == 6 and plan["counts"]["mistakes"] == 2
    assert client.post("/api/vocab/study/queue", json={"book_id": bid, "mode": "en2zh", "count": 10, "scope": "smart"}).json()["count"] == 0

    # 自评模式（卡片）用 rating 直接推进
    word_ids = [w["id"] for w in client.get(f"/api/vocab/books/{bid}/words?size=50").json()["items"]]
    free_word = next(wid for wid in word_ids if wid not in {x["word_id"] for x in q["items"]})
    r = client.post("/api/vocab/study/answer", json={"word_id": free_word, "mode": "card", "rating": 3})
    a3 = r.json()
    assert a3["is_correct"] is True and a3["rating"] == 3 and a3["progress"]["interval_days"] == 3.0

    # 错词本：筛选/排序/历史
    ms = client.get(f"/api/vocab/mistakes?book_id={bid}&status=open").json()
    assert ms["total"] == 2
    m0 = ms["items"][0]
    assert m0["word"] and m0["wrong_count"] >= 1 and len(m0["history"]) >= 1
    assert client.get(f"/api/vocab/mistakes?book_id={bid}&sort=last_wrong").status_code == 200

    # 错词重测队列
    r = client.post("/api/vocab/mistakes/retest", json={"book_id": bid, "count": 10})
    rt = r.json()
    assert r.status_code == 200 and rt["count"] == 2
    assert all(it["mode"] in ("en2zh", "zh2en", "spell") for it in rt["items"])

    # 手动添加生词（词书中不存在 → 自动建词）
    r = client.post("/api/vocab/mistakes", json={"book_id": bid, "word": "lemon", "meaning": "n. 柠檬", "note": "总记不住"})
    assert r.status_code == 201, r.text
    new_m = r.json()
    assert new_m["word"] == "lemon" and new_m["source"] == "manual" and new_m["note"] == "总记不住"

    # 标记掌握 → 同步词书进度 state=mastered
    r = client.post(f"/api/vocab/mistakes/{new_m['id']}/master")
    assert r.status_code == 200
    mastered = r.json()
    assert mastered["status"] == "mastered" and mastered["progress"]["state"] == "mastered"
    words = {w["word"]: w for w in client.get(f"/api/vocab/books/{bid}/words?size=100").json()["items"]}
    assert words["lemon"]["progress"]["state"] == "mastered"
    assert client.get(f"/api/vocab/books/{bid}/words?status=mastered").json()["total"] >= 1

    # 已掌握单词答错 → 错词重新打开
    r = client.post("/api/vocab/study/answer", json={"word_id": new_m["word_id"], "mode": "spell", "user_answer": "lemn"})
    again = r.json()
    assert again["is_correct"] is False and again["progress"]["state"] == "learning"
    ms2 = client.get(f"/api/vocab/mistakes?book_id={bid}&status=open").json()
    assert ms2["total"] == 3

    # 词书统计
    b = client.get(f"/api/vocab/books/{bid}").json()
    assert b["word_count"] == 7 and b["learned_count"] == 5 and b["mastered_count"] == 0
    assert 0 <= b["progress"] <= 1

    # 其他学习模式都能生成队列
    for mode in ("zh2en", "listen", "spell", "card", "random", "mistake"):
        r = client.post("/api/vocab/study/queue", json={"book_id": bid, "mode": mode, "count": 5, "scope": "all"})
        assert r.status_code == 200, mode
        body = r.json()
        assert body["count"] >= 1, mode
        for it in body["items"]:
            if it["mode"] in ("en2zh", "zh2en", "listen"):
                assert len(it["options"]) == 4
            if it["mode"] == "card" or it["mode"] == "spell":
                assert it["options"] == []


def test_vocab_stats_and_ai_notes(client):
    bid = _seed_book(client, "统计测试词书", n=4)
    q = client.post("/api/vocab/study/queue", json={"book_id": bid, "mode": "en2zh", "count": 2, "scope": "all"}).json()
    first = q["items"][0]
    correct = first["meaning"]
    client.post("/api/vocab/study/answer", json={"word_id": first["word_id"], "mode": "en2zh", "user_answer": correct})
    second = q["items"][1]
    client.post("/api/vocab/study/answer", json={"word_id": second["word_id"], "mode": "en2zh", "user_answer": "bad"})

    ov = client.get("/api/vocab/stats/overview").json()
    for key in ("total_words", "learned_words", "mastered_words", "due_words", "mistake_words",
                "accuracy", "streak_days", "today_new", "today_review", "state_dist", "books"):
        assert key in ov, key
    assert ov["total_words"] >= 4 and ov["streak_days"] >= 1 and ov["today_new"] >= 2
    assert ov["total_reviews"] >= 2 and ov["total_correct"] >= 1 and 0 < ov["accuracy"] <= 1

    daily = client.get("/api/vocab/stats/daily?days=7").json()
    assert daily["days"] == 7 and len(daily["items"]) == 7
    assert daily["items"][-1]["total"] >= 2 and daily["items"][-1]["new_count"] >= 2

    # AI 笔记（不依赖外部模型：手动保存 + 列表 + 修改 + 删除）
    r = client.post(
        f"/api/vocab/words/{first['word_id']}/ai-notes",
        json={"kind": "mnemonic", "content_md": "a-pple：苹果掉下来砸到阿（a）婆"},
    )
    assert r.status_code == 201
    note = r.json()
    assert note["is_edited"] is True and note["kind"] == "mnemonic"
    r = client.put(f"/api/vocab/ai-notes/{note['id']}", json={"content_md": "修改后的记忆法"})
    assert r.status_code == 200 and r.json()["content_md"] == "修改后的记忆法"
    notes = client.get(f"/api/vocab/words/{first['word_id']}/ai-notes").json()
    assert any(n["id"] == note["id"] for n in notes)
    assert client.post(
        f"/api/vocab/words/{first['word_id']}/ai/badkind", json={}
    ).status_code == 400
    assert client.delete(f"/api/vocab/ai-notes/{note['id']}").json()["deleted"] is True
