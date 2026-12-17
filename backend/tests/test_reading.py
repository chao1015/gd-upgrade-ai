"""英语阅读训练阶段 1 测试：查词接口、词形匹配、导入预览/确认、高亮、审核、阅读状态。"""

from __future__ import annotations

import pytest

from app.core import tenancy
from app.models import (
    ReadingArticle,
    ReadingArticleTarget,
    ReadingUserProgress,
    ReadingWordOccurrence,
    VocabBook,
    VocabWord,
)
from app.db.session import SessionLocal
from app.services import reading_match as rm


@pytest.fixture
def reading_book(client):
    """建一本专用词书 + 若干词（含变形覆盖），测试结束清理，不污染其他用例。"""
    with tenancy.as_admin():
        with SessionLocal() as db:
            book = VocabBook(name="阅读匹配测试词书")
            db.add(book)
            db.flush()
            words = {}
            for text, meaning in (
                ("study", "学习"), ("go", "去"), ("student", "学生"),
                ("answer", "答案"), ("question", "问题"), ("read", "阅读"),
                ("happy", "快乐"), ("ability", "能力"), ("find", "找到"), ("found", "发现（分条）"),
            ):
                w = VocabWord(book_id=book.id, word=text, word_norm=text, meaning=meaning)
                db.add(w)
                db.flush()
                words[text] = w.id
            db.commit()
            bid = book.id
    yield bid, words
    from sqlalchemy import delete as _delete, select as _select
    with tenancy.as_admin():
        with SessionLocal() as db:
            # 全部用 Core DELETE，按外键安全顺序清理，绕过 ORM 作用域
            aids = list(db.scalars(
                _select(ReadingArticle.id).where(ReadingArticle.book_id == bid)
            ).all())
            if aids:
                db.execute(_delete(ReadingArticleTarget).where(ReadingArticleTarget.article_id.in_(aids)))
                db.execute(_delete(ReadingWordOccurrence).where(ReadingWordOccurrence.article_id.in_(aids)))
                db.execute(_delete(ReadingUserProgress).where(ReadingUserProgress.article_id.in_(aids)))
                db.execute(_delete(ReadingArticle).where(ReadingArticle.id.in_(aids)))
            wids = list(db.scalars(_select(VocabWord.id).where(VocabWord.book_id == bid)).all())
            if wids:
                db.execute(_delete(VocabWord).where(VocabWord.id.in_(wids)))
            db.execute(_delete(VocabBook).where(VocabBook.id == bid))
            db.commit()


# ---------------------------------------------------------------- 词形匹配单测


def test_normalize_and_rule_candidates():
    assert rm.normalize_surface("Student's") == "student"
    assert rm.normalize_surface("DON'T") == "do"
    # 弯引号 ’ 与直引号等价（训练册正文混用）
    assert rm.normalize_surface("Don’t") == "do"
    assert rm.normalize_surface("Grandpa’s") == "grandpa"
    cands, low = rm._rule_candidates("studies")
    assert "study" in cands and not low
    cands, low = rm._rule_candidates("went")
    assert "go" in cands
    cands, low = rm._rule_candidates("news")
    assert "new" not in cands  # 非复数 -s，不强绑
    cands, low = rm._rule_candidates("happier")
    assert "happy" in cands and low  # 比较级=低把握


def test_match_layers_and_no_derivative_binding():
    index = {"study": 1, "go": 2, "student": 3, "ability": 4}
    occs, report = rm.match_occurrences(
        article_id=1,
        paragraphs=["Students study. He went home. An able man has ability."],
        index=index,
    )
    by_surface = {o.surface_form: o for o in occs}
    assert by_surface["Students"].word_id == 3 and by_surface["Students"].review_status == "auto"
    assert by_surface["study"].word_id == 1 and by_surface["study"].review_status == "auto"
    assert by_surface["went"].word_id == 2 and by_surface["went"].match_method == "rule"
    # able 不强绑到 ability；ability 精确匹配仍关联
    assert by_surface["able"].word_id is None
    assert by_surface["ability"].word_id == 4
    assert report["confirmed_occurrence_count"] == 4


def test_offsets_are_precise():
    index = {"student": 1}
    occs, _ = rm.match_occurrences(article_id=1, paragraphs=["The student reads."], index=index)
    o = [x for x in occs if x.surface_form == "student"][0]
    assert "The student reads."[o.start_offset:o.end_offset] == "student"


def test_real_corpus_rule_fixes():
    """真实训练册试跑发现的规则缺口回归：-ves/-ies/-es 误歧义、单音节 CVC、不规则动词。"""
    index = {
        "note": 1, "not": 2, "glove": 3, "leave": 4, "leaf": 5, "calorie": 6,
        "stare": 7, "star": 8, "hate": 9, "hat": 10, "hold": 11, "use": 12,
        "us": 13, "teach": 14, "hope": 16, "hop": 17,
    }
    text = (
        "Notes and gloves and calories. He stared and hated, then held hope. "
        "She leaves now. Using it. A teacher."
    )
    occs, _ = rm.match_occurrences(article_id=1, paragraphs=[text], index=index)
    by = {o.surface_form: o for o in occs}

    # 假歧义消除：notes 只归 note（不再被 not 干扰）；gloves/calories 正确还原
    assert by["Notes"].word_id == 1 and by["Notes"].review_status == "auto"
    assert by["gloves"].word_id == 3 and by["gloves"].review_status == "auto"
    assert by["calories"].word_id == 6 and by["calories"].review_status == "auto"
    # 单音节 CVC：stared->stare（不是 star）、hated->hate（不是 hat）；hoping 若出现归 hope
    assert by["stared"].word_id == 7 and by["stared"].review_status == "auto"
    assert by["hated"].word_id == 9 and by["hated"].review_status == "auto"
    # 不规则动词
    assert by["held"].word_id == 11 and by["held"].review_status == "auto"
    # 合法歧义（leaf/leave）仍待审不高亮
    assert by["leaves"].review_status == "pending" and by["leaves"].word_id is None
    assert set(by["leaves"].candidates) == {4, 5}
    # 派生/多候选保持待审
    assert by["Using"].review_status == "pending" and set(by["Using"].candidates) == {12, 13}
    assert by["teacher"].review_status == "pending" and by["teacher"].candidates == [14]


def test_phrase_entries_highlight_whole():
    """连字符/点号/多词词条整词命中，且不重复产出内部单令牌。"""
    index = {
        "co-worker": 1, "a.m.": 2, "information technology": 3,
        "worker": 4, "information": 5, "technology": 6, "wi-fi": 7,
    }
    text = "My co-worker arrived at 9 a.m. to study information technology and wi-fi."
    occs, _ = rm.match_occurrences(article_id=1, paragraphs=[text], index=index)
    by = {o.surface_form: o for o in occs}
    assert by["co-worker"].word_id == 1 and by["co-worker"].review_status == "auto"
    assert text[by["co-worker"].start_offset:by["co-worker"].end_offset] == "co-worker"
    assert "worker" not in by  # 被短语覆盖，不重复高亮
    assert by["a.m."].word_id == 2
    assert text[by["a.m."].start_offset:by["a.m."].end_offset] == "a.m."
    assert by["information technology"].word_id == 3
    assert "information" not in by and "technology" not in by
    assert by["wi-fi"].word_id == 7


# ---------------------------------------------------------------- 接口集成


def test_get_word_readonly(client, reading_book):
    bid, words = reading_book
    wid = words["study"]
    r = client.get(f"/api/vocab/words/{wid}")
    assert r.status_code == 200 and r.json()["word"] == "study"
    assert r.json()["meaning"] == "学习"
    assert "progress" in r.json()
    assert client.get("/api/vocab/words/99999999").status_code == 404


def test_full_flow_preview_import_highlight_review(client, reading_book):
    bid, words = reading_book
    raw = [{
        "title": "Study and Answer",
        "topic": "教育",
        "difficulty": "易",
        "paragraphs": ["A good student will study. Please answer the question."],
        "translation": ["一个好学生会学习。请回答这个问题。"],
        "questions": [], "answer": [], "analysis": [],
    }]

    # 预览不写库
    pv = client.post("/api/reading/admin/preview", json={"book_id": bid, "articles": raw})
    assert pv.status_code == 200, pv.text
    pvj = pv.json()
    assert pvj["book_id"] == bid
    assert pvj["items"][0]["match_report"]["confirmed_word_count"] >= 3
    with tenancy.as_admin():
        with SessionLocal() as db:
            assert db.query(ReadingArticle).count() == 0  # 预览不落库

    # 确认导入
    imp = client.post("/api/reading/admin/import", json={
        "book_id": bid, "articles": raw, "publish": False
    })
    assert imp.status_code == 200, imp.text
    impj = imp.json()
    assert impj["created_count"] == 1 and impj["occurrence_count"] >= 6

    # 重复导入被跳过（指纹查重）
    imp2 = client.post("/api/reading/admin/import", json={"book_id": bid, "articles": raw})
    assert imp2.json()["created_count"] == 0 and imp2.json()["skipped"]

    # 未发布用户看不到
    aid = impj["created"][0]
    assert client.get("/api/reading/articles").json() == []
    assert client.get(f"/api/reading/articles/{aid}").status_code == 404

    # 发布后可见，且高亮只含已确认关联
    assert client.post(f"/api/reading/admin/articles/{aid}/publish").status_code == 200
    listing = client.get("/api/reading/articles").json()
    assert len(listing) == 1 and listing[0]["title"] == "Study and Answer"
    detail = client.get(f"/api/reading/articles/{aid}").json()
    assert detail["paragraphs"] == raw[0]["paragraphs"]
    assert detail["translation"] == raw[0]["translation"]
    assert all(h["word_id"] for h in detail["highlights"])
    assert all(h["review_status"] in ("auto", "confirmed") for h in detail["highlights"])
    by_surf = {h["surface_form"]: h["word_id"] for h in detail["highlights"]}
    assert by_surf.get("student") == words["student"]
    assert by_surf.get("study") == words["study"]

    # 阅读状态
    assert client.post(f"/api/reading/articles/{aid}/read-status", json={"status": "reading"}).status_code == 200
    assert client.get(f"/api/reading/articles/{aid}").json()["read_status"] == "reading"
    assert client.get("/api/reading/articles").json()[0]["read_status"] == "reading"

    # 下架后不可见
    assert client.post(f"/api/reading/admin/articles/{aid}/unpublish").status_code == 200
    assert client.get("/api/reading/articles").json() == []


def test_review_link_and_reject(client, reading_book):
    bid, words = reading_book
    raw = [{"title": "T", "paragraphs": ["We attempt the able task."]}]
    imp = client.post("/api/reading/admin/import", json={"book_id": bid, "articles": raw, "publish": True})
    aid = imp.json()["created"][0]

    with tenancy.as_admin():
        with SessionLocal() as db:
            occ = db.query(ReadingWordOccurrence).filter(
                ReadingWordOccurrence.surface_form == "able"
            ).first()
            assert occ and occ.word_id is None  # 未匹配，不高亮
            occ_id = occ.id

    # link：把未匹配词关联到 ability，之后进入高亮
    r = client.post(f"/api/reading/admin/occurrences/{occ_id}/review", json={
        "action": "link", "word_id": words["ability"]
    })
    assert r.status_code == 200 and r.json()["review_status"] == "confirmed"
    detail = client.get(f"/api/reading/articles/{aid}").json()
    assert any(h["surface_form"] == "able" and h["word_id"] == words["ability"] for h in detail["highlights"])

    # reject：取消关联，回到不高亮
    r = client.post(f"/api/reading/admin/occurrences/{occ_id}/review", json={"action": "reject"})
    assert r.status_code == 200 and r.json()["word_id"] is None
    detail = client.get(f"/api/reading/articles/{aid}").json()
    assert not any(h["surface_form"] == "able" for h in detail["highlights"])


# ---------------------------------------------------------------- 阶段 2 B+：目标词高亮分层


def test_is_inflection_and_target_override():
    """目标词屈折变形覆盖：found→find / left→leave / lay→lie / toughest→tough。"""
    index = {
        "find": 1, "found": 2, "leave": 3, "left": 4, "lie": 5, "lay": 6,
        "tough": 7, "leaf": 8, "answer": 9, "student": 10,
    }
    assert rm.is_inflection_of("found", "find")
    assert rm.is_inflection_of("left", "leave")
    assert rm.is_inflection_of("lay", "lie")
    assert rm.is_inflection_of("toughest", "tough")
    assert not rm.is_inflection_of("ability", "able")  # 派生词不算屈折变形

    targets = [{"word": w} for w in ("find", "leave", "lie", "tough", "student")]
    text = "She found the answer. He left and lay down. It was toughest. A student."
    occs, report = rm.match_occurrences(
        article_id=1, paragraphs=[text], index=index, targets=targets
    )
    by = {o.surface_form: o for o in occs}
    for form, word_id in (("found", 1), ("left", 3), ("lay", 5), ("toughest", 7)):
        o = by[form]
        assert o.word_id == word_id
        assert o.match_method == "target_inflection"
        assert o.review_status == "auto" and o.candidates == []
    # 普通目标词走精确匹配，不留 target_inflection
    assert by["student"].word_id == 10 and by["student"].match_method == "exact"
    assert report["target_count"] == 5 and report["target_hit_count"] == 5
    assert report["target_missed_words"] == [] and report["target_inflection_count"] == 4
    # 普通非目标词的匹配不受影响（answer 仍精确关联）
    assert by["answer"].word_id == 9 and by["answer"].match_method == "exact"


def test_target_inflection_ambiguous_or_missing_not_bound():
    """歧义（同时是多个目标词的变形）或未收录词库的目标词不覆盖。"""
    index = {"leaf": 1, "leave": 2}
    occs, report = rm.match_occurrences(
        article_id=1,
        paragraphs=["The leaves fall."],
        index=index,
        targets=[{"word": "leaf"}, {"word": "leave"}],
    )
    o = next(x for x in occs if x.surface_form == "leaves")
    assert o.word_id is None and o.review_status == "pending"
    assert report["target_hit_count"] == 0
    assert set(report["target_missed_words"]) == {"leaf", "leave"}

    # 目标词不在词库：不产生关联，也不新建词
    occs2, rep2 = rm.match_occurrences(
        article_id=1,
        paragraphs=["She found a treasure."],
        index={"answer": 1},
        targets=[{"word": "find"}],
    )
    assert all(o.word_id is None for o in occs2)
    assert rep2["target_count"] == 1 and rep2["target_hit_count"] == 0
    assert rep2["target_missed_words"] == ["find"]


def test_target_highlight_layering_and_admin_confirm(client, reading_book):
    bid, words = reading_book
    raw = [{
        "title": "Find the Answer",
        "paragraphs": ["A student will find the answer. She found the question."],
        "targets": [{"word": "find", "pos": "v.", "meaning": "找到"}],
    }]
    with tenancy.as_admin():
        with SessionLocal() as db:
            vocab_before = db.query(VocabWord).filter(VocabWord.book_id == bid).count()

    imp = client.post("/api/reading/admin/import", json={
        "book_id": bid, "articles": raw, "publish": True,
    })
    assert imp.status_code == 200, imp.text
    impj = imp.json()
    assert impj["created_count"] == 1 and impj["target_inflection_count"] == 1
    aid = impj["created"][0]

    # 目标词表写入新表；不新建/不修改词库
    with tenancy.as_admin():
        with SessionLocal() as db:
            assert db.query(ReadingArticleTarget).filter(ReadingArticleTarget.article_id == aid).count() == 1
            assert db.query(VocabWord).filter(VocabWord.book_id == bid).count() == vocab_before

    detail = client.get(f"/api/reading/articles/{aid}").json()
    assert detail["target_count"] == 1 and detail["target_hit_count"] == 1
    assert len(detail["targets"]) == 1
    t = detail["targets"][0]
    assert t["word"] == "find" and t["pos"] == "v." and t["meaning"] == "找到"
    assert t["word_id"] == words["find"] and t["hit"] is True

    hl = {h["surface_form"]: h for h in detail["highlights"]}
    # 目标词：原形精确命中 + 屈折变形覆盖，都标 is_target
    assert hl["find"]["is_target"] is True and hl["find"]["match_method"] == "exact"
    assert hl["found"]["is_target"] is True
    assert hl["found"]["match_method"] == "target_inflection"
    assert hl["found"]["word_id"] == words["find"]
    # 其他考纲词：可点击但不属于目标词高亮
    assert hl["student"]["is_target"] is False
    assert hl["answer"]["is_target"] is False
    assert hl["question"]["is_target"] is False

    # 审核面板：目标词变形待确认列表
    rev = client.get("/api/reading/admin/reviews?status=auto&match_method=target_inflection").json()
    assert rev["total"] == 1
    item = rev["items"][0]
    assert item["surface_form"] == "found" and item["word"] == "find"
    assert item["article_id"] == aid

    # 一键确认：保留 target_inflection 留痕并转为 confirmed，高亮不变
    ok = client.post(f"/api/reading/admin/occurrences/{item['id']}/review", json={"action": "confirm"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["review_status"] == "confirmed"
    assert ok.json()["match_method"] == "target_inflection"
    assert client.get(
        "/api/reading/admin/reviews?status=auto&match_method=target_inflection"
    ).json()["total"] == 0
    detail2 = client.get(f"/api/reading/articles/{aid}").json()
    hl2 = {h["surface_form"]: h for h in detail2["highlights"]}
    assert hl2["found"]["is_target"] is True and hl2["found"]["review_status"] == "confirmed"

    # 忽略该出现记录后不再高亮，但目标词仍可通过原形 find 命中
    rej = client.post(f"/api/reading/admin/occurrences/{item['id']}/review", json={"action": "reject"})
    assert rej.status_code == 200
    detail3 = client.get(f"/api/reading/articles/{aid}").json()
    hl3 = {h["surface_form"]: h for h in detail3["highlights"]}
    assert "found" not in hl3 and hl3["find"]["is_target"] is True


def test_no_targets_falls_back_to_all_highlights(client, reading_book):
    """通用 JSON 文章没有目标词表时，退化为全部确认词高亮（保持原有体验）。"""
    bid, _ = reading_book
    raw = [{"title": "No Targets", "paragraphs": ["A student will study."]}]
    imp = client.post("/api/reading/admin/import", json={
        "book_id": bid, "articles": raw, "publish": True,
    })
    aid = imp.json()["created"][0]
    detail = client.get(f"/api/reading/articles/{aid}").json()
    assert detail["target_count"] == 0 and detail["targets"] == []
    assert detail["highlights"] and all(h["is_target"] is True for h in detail["highlights"])


def test_reading_admin_endpoints_forbidden_for_normal_user(monkeypatch):
    """越权：普通账号不能访问管理端导入/审核/目标词变形确认；未登录访问管理端 401。"""
    import uuid

    from fastapi.testclient import TestClient
    from sqlalchemy import delete as _delete

    from app.core.config import settings
    from app.main import app
    from app.models import User, UserConfig
    from app.services import accounts

    monkeypatch.setattr(settings, "auth_disabled", False)
    suffix = uuid.uuid4().hex[:8]
    admin_name, alice_name = f"radmin_{suffix}", f"ralice_{suffix}"
    uid_list: list[int] = []
    try:
        with tenancy.as_admin():
            with SessionLocal() as db:
                admin_u = accounts.create_user(db, admin_name, "Passw0rd!2027", role="admin")
                alice_u = accounts.create_user(db, alice_name, "Passw0rd!2027", role="user")
                uid_list = [admin_u.id, alice_u.id]

        with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as anon:
            assert admin.post("/api/auth/login", json={"username": admin_name, "password": "Passw0rd!2027"}).status_code == 200
            assert alice.post("/api/auth/login", json={"username": alice_name, "password": "Passw0rd!2027"}).status_code == 200

            # 普通账号：管理端全部 403
            assert alice.post("/api/reading/admin/preview", json={"articles": []}).status_code == 403
            assert alice.post("/api/reading/admin/import", json={"articles": []}).status_code == 403
            assert alice.get("/api/reading/admin/articles").status_code == 403
            assert alice.get("/api/reading/admin/reviews").status_code == 403
            assert alice.get("/api/reading/admin/reviews?status=auto&match_method=target_inflection").status_code == 403
            assert alice.post("/api/reading/admin/occurrences/1/review", json={"action": "confirm"}).status_code == 403
            assert alice.post("/api/reading/admin/articles/1/publish").status_code == 403
            # 普通账号可读用户端列表
            assert alice.get("/api/reading/articles").status_code == 200

            # 未登录访问管理端 401
            assert anon.get("/api/reading/admin/reviews").status_code == 401
            assert anon.post("/api/reading/admin/preview", json={"articles": []}).status_code == 401

            # 管理员可访问管理端审核列表（含目标词变形过滤）
            r = admin.get("/api/reading/admin/reviews?status=auto&match_method=target_inflection")
            assert r.status_code == 200 and "items" in r.json()
    finally:
        with tenancy.as_admin():
            with SessionLocal() as db:
                if uid_list:
                    db.execute(_delete(UserConfig).where(UserConfig.user_id.in_(uid_list)))
                    db.execute(_delete(User).where(User.id.in_(uid_list)))
                    db.commit()
