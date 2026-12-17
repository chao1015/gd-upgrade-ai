"""英语阅读训练 · DOCX 训练册解析适配测试。"""

from __future__ import annotations

import pytest

from app.services import reading_docx as rd


def _build_sample_docx(path):
    from docx import Document

    doc = Document()
    doc.add_paragraph("PREFACE")
    doc.add_paragraph("PASSAGE  01")
    doc.add_paragraph("A Test Passage")
    doc.add_paragraph("正文 6 词   ｜   目标词 3 个   ｜   覆盖 3/3")
    doc.add_paragraph("01  英文原文  READING PASSAGE")
    doc.add_paragraph("Students study English every day.")
    doc.add_paragraph("02  中文翻译  TRANSLATION")
    doc.add_paragraph("学生每天学习英语。")
    doc.add_paragraph("03  本篇目标词汇  TARGET VOCABULARY")
    table = doc.add_table(rows=3, cols=4)
    table.rows[0].cells[0].text = "单词 / 词性"
    table.rows[0].cells[1].text = "中文释义"
    table.rows[0].cells[2].text = "单词 / 词性"
    table.rows[0].cells[3].text = "中文释义"
    row1 = ["study  v.", "学习", "student  n.", "学生"]
    row2 = ["adorable", "可爱的", "", ""]
    for i, val in enumerate(row1):
        table.rows[1].cells[i].text = val
    for i, val in enumerate(row2):
        table.rows[2].cells[i].text = val
    doc.add_paragraph("04  重点词汇语境讲解  WORDS IN CONTEXT")
    for i in range(1, 9):
        doc.add_paragraph(f"0{i}  study   v. 学习")
        doc.add_paragraph("“Students study English.”")
        doc.add_paragraph(f"讲解：第 {i} 条讲解。")
    doc.add_paragraph("05  阅读理解  READING COMPREHENSION")
    for i in range(1, 6):
        doc.add_paragraph(f"{i}.  Question {i}?")
        for j, letter in enumerate("ABCD"):
            doc.add_paragraph(f"{letter}.  Option {letter} of {i}.")
    doc.add_paragraph("06  标准答案与详细解析  ANSWERS & EXPLANATIONS")
    for i, letter in enumerate("ABCDA", start=1):
        doc.add_paragraph(f"{i}.  答案：{letter}\u3000\u3000解析内容 {i}。")
    # 书末附录不应进入答案/解析
    doc.add_paragraph("APPENDIX")
    doc.add_paragraph("附录：词汇覆盖核验说明")
    doc.add_paragraph("这段说明不属于任何题目。")
    doc.save(str(path))


def test_parse_book_docx_format(tmp_path):
    path = tmp_path / "训练册.docx"
    _build_sample_docx(path)

    parsed = rd.parse_book(path)
    assert len(parsed) == 1
    p = parsed[0]
    assert p.no == "01" and p.title == "A Test Passage"
    assert p.meta["word_count"] == 6 and p.meta["target_count"] == 3
    assert p.paragraphs == ["Students study English every day."]
    assert p.translation == ["学生每天学习英语。"]
    # 双空格分隔的词条/词性；无词性的词条也能解析
    assert p.target_words == [
        {"word": "study", "pos": "v.", "meaning": "学习"},
        {"word": "student", "pos": "n.", "meaning": "学生"},
        {"word": "adorable", "pos": "", "meaning": "可爱的"},
    ]
    assert len(p.context_notes) == 8
    assert p.context_notes[0]["headword"] == "study"
    assert p.context_notes[0]["detail"] == "v. 学习"
    assert p.context_notes[0]["explanation"] == "第 1 条讲解。"
    assert len(p.questions) == 5
    assert p.questions[0] == {
        "no": 1,
        "stem": "Question 1?",
        "options": {"A": "Option A of 1.", "B": "Option B of 1.", "C": "Option C of 1.", "D": "Option D of 1."},
    }
    assert p.answers == [
        {"no": 1, "answer": "A"}, {"no": 2, "answer": "B"}, {"no": 3, "answer": "C"},
        {"no": 4, "answer": "D"}, {"no": 5, "answer": "A"},
    ]
    assert [a["text"] for a in p.analysis] == [f"解析内容 {i}。" for i in range(1, 6)]
    assert p.warnings == []

    raw = rd.to_article(p)
    assert raw["no"] == "01" and raw["title"] == "A Test Passage"
    assert raw["paragraphs"] == p.paragraphs and raw["answer"] == p.answers
    assert raw["analysis"] == p.analysis and raw["questions"] == p.questions
    # 阶段 2：目标词表随文章输出（供 reading_article_targets 入库）
    assert raw["targets"] == [
        {"word": "study", "pos": "v.", "meaning": "学习"},
        {"word": "student", "pos": "n.", "meaning": "学生"},
        {"word": "adorable", "pos": "", "meaning": "可爱的"},
    ]


def test_parse_book_rejects_non_book_docx(tmp_path):
    from docx import Document

    path = tmp_path / "plain.docx"
    doc = Document()
    doc.add_paragraph("只是一篇普通文档")
    doc.save(str(path))
    with pytest.raises(rd.DocxParseError):
        rd.parse_book(path)
