import json
import sqlite3

from pathrounds.flatten import flatten, flatten_labels, iter_docs


def labels_doc(by, t0=0):
    return {"by": by, "round": "r1", "updated": 9, "items": {
        "A": {"l": "eos", "t": t0 + 3, "ms": 900, "ctx": 0},
        "B": {"l": "not", "t": t0 + 1, "ms": 1200, "ctx": 1, "sub": "other", "note": "mast cell"},
        "q1-line-S01-1-2": {"l": "fix", "t": t0 + 2, "ms": 3000, "ctx": 0, "q": "line", "lk": "bm", "fix": [[1, 2], [3, 4]]}}}


def test_directory_dump(tmp_path):
    d = tmp_path / "dump" / "labels"
    d.mkdir(parents=True)
    (d / "r1~ana.json").write_text(json.dumps({"id": "r1~ana", "data": labels_doc("ana")}))
    (d / "r1~rui.json").write_text(json.dumps(labels_doc("rui", 10)))
    docs = list(iter_docs(str(tmp_path / "dump"), "labels"))
    assert [i for i, _ in docs] == ["r1~ana", "r1~rui"]
    rows = flatten_labels(docs)
    assert [r["t"] for r in rows] == sorted(r["t"] for r in rows)
    b = next(r for r in rows if r["id"] == "B" and r["by"] == "ana")
    assert b["sub"] == "other" and b["note"] == "mast cell" and b["round"] == "r1" and b["ctx"] == 1
    a = next(r for r in rows if r["id"] == "A")
    assert "sub" not in a and "q" not in a
    f = next(r for r in rows if r["l"] == "fix")
    assert f["q"] == "line" and f["lk"] == "bm" and f["fix"] == [[1, 2], [3, 4]]


def test_export_and_sqlite_and_merge(tmp_path):
    exp = {"format": "pathrounds-export", "version": 1, "docs": {
        "labels": {"r1~ana": labels_doc("ana")},
        "fields": {"f1~ana": {"by": "ana", "round": "f1", "items": {"F1": {"st": "done", "pts0": [[1, 1]], "pts": [[1, 1], [5, 5]], "t": 4, "ms0": 6000, "ms1": 900}}}},
        "tissue": {"t1~ana": {"by": "ana", "round": "t1", "items": {"T1": {"st": "done", "lines": [], "dots": [], "pap": [], "g": {"disG": 2}, "t": 7}}}}}}
    p = tmp_path / "ana.json"
    p.write_text(json.dumps(exp))
    # a second export of the same reader with a newer decision for A
    exp2 = {"format": "pathrounds-export", "docs": {"labels": {"r1~ana": {"by": "ana", "round": "r1", "items": {"A": {"l": "undone", "t": 99}}}}}}
    p2 = tmp_path / "ana2.json"
    p2.write_text(json.dumps(exp2))
    s = flatten([str(p), str(p2)], str(tmp_path / "out"))
    assert s["labels"]["items"] == 3 and s["labels"]["labels"]["undone"] == 1
    assert s["fields"]["marks_final"] == 2 and s["tissue"]["done"] == 1
    fl = [json.loads(x) for x in (tmp_path / "out" / "fields.jsonl").read_text().splitlines()]
    assert fl[0]["pts0"] == [[1, 1]] and fl[0]["ms1"] == 900
    ts = [json.loads(x) for x in (tmp_path / "out" / "tissue.jsonl").read_text().splitlines()]
    assert ts[0]["g"]["disG"] == 2 and ts[0]["by"] == "ana"
    # server database
    db = tmp_path / "d.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE docs (collection TEXT, id TEXT, data TEXT, by TEXT, updated INTEGER)")
    con.execute("INSERT INTO docs VALUES (?,?,?,?,?)", ("labels", "r1~ana", json.dumps(labels_doc("ana")), "ana", 1))
    con.commit()
    con.close()
    assert len(flatten_labels(iter_docs(str(db), "labels"))) == 3


def test_rejects_unknown_json(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{}")
    try:
        list(iter_docs(str(p), "labels"))
    except ValueError:
        return
    raise AssertionError("expected ValueError")
