"""题库导入（CSV / XLSX）与数据库快照的验收。

导入这块的失败点几乎全在"现实中拿到的表长得不一样"：
中文列名、GBK 编码、选项挤一格、判断题写「对」、个别行缺答案。
这些都必须能进，且坏行不能连累好行。
"""

from __future__ import annotations

import os  # noqa: F401

from app.core.config import BACKUP_DIR
from app.utils import question_import

CSV_TEXT = (
    "题型,题干,选项A,选项B,选项C,选项D,答案,解析,分值,难度,来源,知识点\n"
    "单选,导入测试单选一：CPU 的中文全称是？,中央处理器,显示器,内存,硬盘,A,"
    "Central Processing Unit,3,2,自编,\n"
    "多选,导入测试多选一：下列属于输入设备的有？,键盘,鼠标,打印机,扫描仪,ABD,"
    "打印机是输出设备,4,3,自编,\n"
    "判断,导入测试判断一：1 字节等于 8 位。,,,,,对,1 byte = 8 bit,2,1,自编,\n"
    "填空,导入测试填空一：二进制 1010 转十进制等于 ______。,,,,,10,8+2,2,2,自编,\n"
)


def _upload(client, subject_id: int, filename: str, content: bytes):
    return client.post(
        f"/api/questions/import-file?subject_id={subject_id}",
        files={"file": (filename, content, "text/csv")},
    )


def test_csv_import_utf8(client, subjects):
    math = next(s for s in subjects if s["code"] == "math")
    r = _upload(client, math["id"], "q.csv", CSV_TEXT.encode("utf-8"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == 4
    assert body["failed"] == 0

    page = client.get(f"/api/questions?subject_id={math['id']}&keyword=导入测试&size=50").json()
    assert page["total"] >= 4
    single = next(q for q in page["items"] if "CPU 的中文全称" in q["stem"])
    assert single["type"] == "single"
    assert single["answer"] == "A"
    assert len(single["options"]) == 4
    judge = next(q for q in page["items"] if "1 字节等于 8 位" in q["stem"])
    assert judge["answer"] == "T", "判断题的「对」应规范成 T，否则判分会认不出来"


def test_csv_import_gbk(client, subjects):
    """Excel 在中文 Windows 上另存 CSV 默认就是 GBK，这条必须过。"""
    math = next(s for s in subjects if s["code"] == "math")
    text = (
        "题型,题干,选项A,选项B,答案,分值\n"
        "单选,GBK 编码测试：下列哪个是操作系统？,Windows,Word,A,2\n"
    )
    r = _upload(client, math["id"], "gbk.csv", text.encode("gbk"))
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1


def test_csv_partial_failure_does_not_roll_back_good_rows(client, subjects):
    """一行缺答案，其余三行仍然要进去。整批回滚是最招人烦的行为。"""
    math = next(s for s in subjects if s["code"] == "math")
    text = (
        "题型,题干,选项A,选项B,答案\n"
        "单选,部分失败测试 A,甲,乙,A\n"
        "单选,部分失败测试 B（故意缺答案）,甲,乙,\n"
        "单选,部分失败测试 C,甲,乙,B\n"
    )
    r = _upload(client, math["id"], "partial.csv", text.encode("utf-8"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == 2, body
    assert body["failed"] == 1
    assert any("答案为空" in m for m in body["messages"])

    page = client.get(f"/api/questions?subject_id={math['id']}&keyword=部分失败测试&size=20").json()
    assert page["total"] == 2


def test_duplicate_rows_skipped(client, subjects):
    math = next(s for s in subjects if s["code"] == "math")
    assert _upload(client, math["id"], "q.csv", CSV_TEXT.encode("utf-8")).json()["created"] == 0
    again = _upload(client, math["id"], "q.csv", CSV_TEXT.encode("utf-8")).json()
    assert again["skipped"] == 4


def test_packed_options_column():
    """有些题库把选项挤在一格："A.甲；B.乙；C.丙"。."""
    rows, errors = question_import.parse(
        "p.csv",
        (
            "题型,题干,选项,答案,分值\n"
            "单选,挤在一格的选项,A.甲；B.乙；C.丙；D.丁,B,2\n"
        ).encode("utf-8"),
    )
    assert not errors, errors
    assert len(rows) == 1
    assert [o["key"] for o in rows[0]["options"]] == ["A", "B", "C", "D"]
    assert rows[0]["options"][1]["text"] == "乙"
    assert rows[0]["answer"] == "B"


def test_quotes_inside_fields_keep_columns_aligned():
    """题干/选项里带双引号时，整行不能被拆错列。

    C 语言题几乎每条都带 printf("%d") 这种引号，Excel 导出时字段内的引号
    会写成两个 ""。csv.Sniffer 在这种文件上会给出 doublequote=False，
    "" 被当成结束引号，这一行就从中间裂开——题干串到解析列、来源列里冒出答案。
    """
    rows, errors = question_import.parse(
        "q.csv",
        (
            "题型,题干,选项A,选项B,选项C,选项D,答案,解析,分值,难度,来源,知识点\n"
            '单选,"以下语句的输出结果是 int u=010,v=0x10,w=10; '
            'printf(""%d,%d,%d\\n"",u,v,w);","8,16,10","10,10,10","8,8,10","8,10,10",A,'
            '"在C语言程序中凡是以0开头的数都认为是八进制数",2.0,3,含引号测试,引号知识点\n'
        ).encode("utf-8"),
    )
    assert not errors, errors
    assert len(rows) == 1
    row = rows[0]
    assert row["stem"].startswith("以下语句的输出结果是")
    assert 'printf("%d,%d,%d' in row["stem"]
    assert row["options"][0]["text"] == "8,16,10", "选项里的逗号不能把列切开"
    assert row["options"][3]["text"] == "8,10,10"
    assert row["answer"] == "A"
    assert row["analysis"].startswith("在C语言程序中凡是以0开头")
    assert row["source"] == "含引号测试", "来源列不能被前面的引号带偏"
    assert row["node_hint"] == "引号知识点"


def test_bad_file_type_rejected(client, subjects):
    math = next(s for s in subjects if s["code"] == "math")
    r = _upload(client, math["id"], "q.pdf", b"%PDF-1.4")
    assert r.status_code == 400
    assert "只支持" in r.json()["detail"]


def test_template_download(client):
    r = client.get("/api/questions/template.csv")
    assert r.status_code == 200
    assert r.text.lstrip("\ufeff").startswith("题型,题干")
    assert "单选" in r.text


def test_backup_and_list(client, monkeypatch, tmp_path):
    """把备份目录指到临时目录，避免往真实的 data/backups 里塞测试垃圾。"""
    from app.services import backup

    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)

    r = client.post("/api/system/backup")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True, body
    name = body["name"]
    assert (tmp_path / name).exists()

    listed = client.get("/api/system/backups").json()
    assert any(item["name"] == name for item in listed["items"])

    dl = client.get(f"/api/system/backups/{name}")
    assert dl.status_code == 200
    assert len(dl.content) == body["size"]


def test_backup_rejects_path_traversal(client, monkeypatch, tmp_path):
    from app.services import backup

    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)
    assert client.get("/api/system/backups/..%2Fapp.db").status_code == 404
    assert client.get("/api/system/backups/no-such-file.db").status_code == 404
