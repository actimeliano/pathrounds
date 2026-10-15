"""Database exports -> JSON lines, one decision per line, sorted by time.

Accepted sources (all hold documents shaped as in docs/schema.md: {by, round, items: {...}, updated}):
  * a directory dump  <dir>/<collection>/<doc id>.json, each file the document body or {"id", "data"}
    (what reading the Claude artifact database collection by collection gives you);
  * a JSON export     {"format": "pathrounds-export", "docs": {collection: {doc id: body}}}
    (the local backend's "Export decisions", or GET /api/export on the server); several exports of
    different readers can be merged by passing several sources;
  * the server's SQLite file (decisions.sqlite3).
"""
from __future__ import annotations

import glob
import json
import os
import sqlite3
from collections import Counter
from typing import Iterable, Iterator

COLLECTIONS = ("labels", "fields", "tissue")


def iter_docs(source: str, collection: str) -> Iterator[tuple[str, dict]]:
    """(doc id, body) pairs of one collection from any supported source."""
    if os.path.isdir(source):
        for p in sorted(glob.glob(os.path.join(source, collection, "*.json"))):
            with open(p, encoding="utf-8") as f:
                doc = json.load(f)
            body = doc.get("data", doc) if isinstance(doc, dict) else {}
            yield (doc.get("id") if isinstance(doc, dict) and "data" in doc and doc.get("id") else os.path.splitext(os.path.basename(p))[0]), body
        return
    if source.endswith((".sqlite", ".sqlite3", ".db")):
        con = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(source), uri=True)
        try:
            for i, d in con.execute("SELECT id, data FROM docs WHERE collection=? ORDER BY id", (collection,)):
                yield i, json.loads(d)
        finally:
            con.close()
        return
    with open(source, encoding="utf-8") as f:
        obj = json.load(f)
    if not (isinstance(obj, dict) and obj.get("format") == "pathrounds-export" and isinstance(obj.get("docs"), dict)):
        raise ValueError("%s is not a pathrounds export, a dump directory or a server database" % source)
    for i, body in sorted((obj["docs"].get(collection) or {}).items()):
        yield i, body


def _merge_sources(sources: Iterable[str], collection: str) -> list[tuple[str, dict]]:
    """Documents from several sources; the same (doc id, item id) seen twice keeps the newest record."""
    docs: dict = {}
    for src in sources:
        for i, body in iter_docs(src, collection):
            cur = docs.get(i)
            if cur is None:
                docs[i] = json.loads(json.dumps(body))
                continue
            items = cur.setdefault("items", {})
            for k, r in (body.get("items") or {}).items():
                if k not in items or (r or {}).get("t", 0) >= (items[k] or {}).get("t", 0):
                    items[k] = r
    return sorted(docs.items())


def flatten_labels(docs: Iterable[tuple[str, dict]]) -> list[dict]:
    rows = []
    for doc_id, data in docs:
        for iid, rec in (data.get("items") or {}).items():
            rec = rec or {}
            row = dict(id=iid, l=rec.get("l"), t=rec.get("t"), ms=rec.get("ms"), ctx=rec.get("ctx"),
                       by=data.get("by"), round=data.get("round"), doc=doc_id)
            for k in ("sub", "note", "q", "lk", "fix", "kind"):
                if rec.get(k):
                    row[k] = rec[k]
            rows.append(row)
    rows.sort(key=lambda r: (r["t"] or 0, r["id"]))
    return rows


def flatten_fields(docs: Iterable[tuple[str, dict]]) -> list[dict]:
    rows = []
    for doc_id, data in docs:
        for fid, rec in (data.get("items") or {}).items():
            rec = rec or {}
            rows.append(dict(id=fid, st=rec.get("st"), pts0=rec.get("pts0"), pts=rec.get("pts"), t=rec.get("t"),
                             ms0=rec.get("ms0"), ms1=rec.get("ms1"), by=data.get("by"), round=data.get("round"), doc=doc_id))
    rows.sort(key=lambda r: (r["t"] or 0, r["id"]))
    return rows


def flatten_tissue(docs: Iterable[tuple[str, dict]]) -> list[dict]:
    rows = []
    for doc_id, data in docs:
        for rid, rec in (data.get("items") or {}).items():
            rows.append(dict(rec or {}, id=rid, by=data.get("by"), round=data.get("round"), doc=doc_id))
    rows.sort(key=lambda r: (r.get("t") or 0, r["id"]))
    return rows


FLATTENERS = {"labels": flatten_labels, "fields": flatten_fields, "tissue": flatten_tissue}


def write_jsonl(rows: list[dict], path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def latest(rows: list[dict], key=lambda r: (r.get("by"), r["id"])) -> dict:
    out: dict = {}
    for r in rows:
        k = key(r)
        if (r.get("t") or 0) >= (out.get(k, {}).get("t") or -1):
            out[k] = r
    return out


def summarise(collection: str, rows: list[dict]) -> dict:
    if collection == "labels":
        last = latest(rows)
        return {"records": len(rows), "items": len(last), "readers": len({r.get("by") for r in rows}),
                "labels": dict(Counter(r.get("l") for r in last.values()))}
    if collection == "fields":
        last = latest(rows)
        done = [r for r in last.values() if r.get("st") == "done"]
        return {"records": len(rows), "fields": len(last), "states": dict(Counter(r.get("st") for r in last.values())),
                "marks_final": sum(len(r.get("pts") or []) for r in done)}
    last = latest(rows)
    return {"records": len(rows), "regions": len(last), "done": sum(r.get("st") == "done" for r in last.values())}


def flatten(sources: list[str], out_dir: str, collections: Iterable[str] = COLLECTIONS) -> dict:
    """Write <out_dir>/<collection>.jsonl for each collection; returns a summary per collection."""
    summary = {}
    for c in collections:
        rows = FLATTENERS.get(c, flatten_tissue)(_merge_sources(sources, c))
        write_jsonl(rows, os.path.join(out_dir, c + ".jsonl"))
        summary[c] = summarise(c, rows)
    return summary
