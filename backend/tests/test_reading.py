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
