import json
import os
import shutil
import sys
import threading
import urllib.error
import urllib.request

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import pathrounds_server as srvmod  # noqa: E402


@pytest.fixture
def server(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(os.path.join(ROOT, "examples", "demo"), data)
    (data / ".secret.json").write_text("{}")
    (data / "notes.py").write_text("print('x')")
    instances = []

    def start(token=None):
        s = srvmod.make_server(str(data), db_path=str(tmp_path / "db" / "d.sqlite3"), port=0, token=token, quiet=True)
        th = threading.Thread(target=s.serve_forever, daemon=True)
        th.start()
        instances.append(s)
        return "http://127.0.0.1:%d/" % s.server_address[1], s

    yield start
    for s in instances:
        s.shutdown()
        s.server_close()
        s.store.close()


def req(url, method="GET", body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(url, data=data, method=method, headers=dict({"Content-Type": "application/json"}, **(headers or {})))
    try:
        with urllib.request.urlopen(r, timeout=10) as res:
            raw = res.read()
            return res.status, res.headers, raw
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def j(raw):
    return json.loads(raw.decode())


def test_round_trip_and_merge_semantics(server):
    base, s = server()
    st, _, raw = req(base + "api/health")
    assert st == 200 and j(raw)["service"] == "pathrounds" and j(raw)["auth"] is False
    st, _, _ = req(base + "api/docs/labels/demo~ana")
    assert st == 404
    st, _, _ = req(base + "api/docs/labels/demo~ana", "PATCH", {"items": {}})
    assert st == 404  # update needs an existing document, like the Claude db
    doc = {"by": "ana", "round": "demo", "items": {"A": {"l": "eos", "t": 1, "ms": 900, "ctx": 0, "fix": [[1, 2]]}}, "updated": 1}
    st, _, raw = req(base + "api/docs/labels/demo~ana", "PUT", doc)
    assert st == 200 and j(raw)["ok"]
    t1 = j(raw)["updated"]
    st, _, raw = req(base + "api/docs/labels/demo~ana", "PATCH", {"items": {"B": {"l": "not", "t": 2}, "A": {"fix": [[9, 9]]}}, "updated": 2})
    assert st == 200 and j(raw)["updated"] > t1
    st, _, raw = req(base + "api/docs/labels/demo~ana")
    data = j(raw)["data"]
    assert data["items"]["B"]["l"] == "not"
    assert data["items"]["A"]["l"] == "eos" and data["items"]["A"]["fix"] == [[9, 9]]  # nested merge, arrays replace
    assert data["by"] == "ana" and data["updated"] == 2
    req(base + "api/docs/labels/demo~rui", "PUT", {"by": "rui", "round": "demo", "items": {}})
    req(base + "api/docs/fields/fdemo~ana", "PUT", {"by": "ana", "round": "fdemo", "items": {"F": {"st": "blind", "t": 5}}})
    st, _, raw = req(base + "api/docs/labels?by=ana")
    docs = j(raw)["docs"]
    assert [d["id"] for d in docs] == ["demo~ana"]
    now = j(raw)["now"]
    st, _, raw = req(base + "api/docs/labels?since=%d" % now)
    assert j(raw)["docs"] == []
    req(base + "api/docs/labels/demo~ana", "PATCH", {"items": {"C": {"l": "eos", "t": 3}}})
    st, _, raw = req(base + "api/docs/labels?by=ana&since=%d" % now)
    assert [d["id"] for d in j(raw)["docs"]] == ["demo~ana"]
    st, _, raw = req(base + "api/changes?since=0")
    assert {(d["collection"], d["id"]) for d in j(raw)["docs"]} == {("labels", "demo~ana"), ("labels", "demo~rui"), ("fields", "fdemo~ana")}
    st, _, raw = req(base + "api/export")
    exp = j(raw)
    assert exp["format"] == "pathrounds-export" and set(exp["docs"]) == {"labels", "fields"}
    # every write is logged
    n = s.store.db.execute("SELECT COUNT(*) FROM writes").fetchone()[0]
    assert n == 5  # 3 PUT + 2 PATCH; the PATCH on a missing document wrote nothing


def test_validation(server):
    base, _ = server()
    assert req(base + "api/docs/labels/demo~ana", "PUT", [1, 2])[0] == 400
    assert req(base + "api/docs/bad%20name/x", "PUT", {})[0] == 400
    assert req(base + "api/docs/labels/..%2Fx", "PUT", {})[0] in (400, 404)
    assert req(base + "api/docs/labels/a%20b", "PUT", {})[0] == 400
    assert req(base + "api/docs/labels/x", "DELETE")[0] == 405
    assert req(base + "api/docs/labels?since=abc")[0] == 400
    r = urllib.request.Request(base + "api/docs/labels/x", data=b"not json", method="PUT")
    try:
        urllib.request.urlopen(r)
        assert False
    except urllib.error.HTTPError as e:
        assert e.code == 400


def test_static_files_and_security(server, tmp_path):
    base, s = server()
    st, h, raw = req(base)
    assert st == 200 and b"PathRounds" in raw and "Content-Security-Policy" in h and h["X-Content-Type-Options"] == "nosniff"
    st, h, raw = req(base + "manifest.json")
    assert st == 200 and j(raw)["id"] == "pathrounds-demo"
    assert req(base + "demo/s00.jpg")[0] == 200
    assert req(base + ".secret.json")[0] == 404          # dot-files never served
    assert req(base + ".pathrounds/decisions.sqlite3")[0] == 404
    assert req(base + "notes.py")[0] == 404              # only web/image/json extensions
    assert req(base + "%2e%2e/%2e%2e/etc/passwd")[0] == 404
    assert req(base + "demo/../../../README.md")[0] == 404
    assert req(base, "POST", {})[0] == 405


def test_token(server):
    base, _ = server(token="s3cret")
    assert req(base + "api/health")[0] == 200
    assert req(base + "api/docs/labels")[0] == 401
    assert req(base + "api/docs/labels", headers={"Authorization": "Bearer wrong"})[0] == 401
    assert req(base + "api/docs/labels", headers={"Authorization": "Bearer s3cret"})[0] == 200
    assert req(base + "api/docs/labels/a~b", "PUT", {"by": "b"}, headers={"X-PathRounds-Token": "s3cret"})[0] == 200


def test_deep_merge():
    d = {"a": {"b": 1, "c": [1]}, "x": 1}
    srvmod.deep_merge(d, {"a": {"c": [2], "d": {"e": 1}}, "x": None})
    assert d == {"a": {"b": 1, "c": [2], "d": {"e": 1}}, "x": None}
