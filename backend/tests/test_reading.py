"""英语阅读训练阶段 1 测试：查词接口、词形匹配、导入预览/确认、高亮、审核、阅读状态。"""

from __future__ import annotations

import pytest

from app.core import tenancy
from app.models import ReadingArticle, ReadingUserProgress, ReadingWordOccurrence, VocabBook, VocabWord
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
                ("happy", "快乐"), ("ability", "能力"),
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
