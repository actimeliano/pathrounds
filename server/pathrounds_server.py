#!/usr/bin/env python3
"""PathRounds self-hosting server: serves the review page and the round files, and stores the readers'
decisions in SQLite through a small REST API (the page's `rest` storage backend).

Standard library only (http.server + sqlite3), one file, no build step:

    python server/pathrounds_server.py examples/demo            # http://127.0.0.1:8765/
    python server/pathrounds_server.py /srv/rounds --host 0.0.0.0 --port 8080 --db /var/lib/pathrounds/decisions.sqlite3

SECURITY. There is no user authentication: anyone who can reach the port can read every reader's decisions
and write new ones (an optional shared --token protects the API, not the images). It is meant for a hospital
or laboratory network: bind it to localhost, or put it behind the institution's reverse proxy / VPN with
TLS and single sign-on, so that the slide images and the decisions never leave that network. Only files
with image/JSON/web extensions are served from the data directory; dot-files and the database never are.
Keep private round files (inclusion probabilities, model scores) outside the data directory.

REST API (JSON; documents follow docs/schema.md):
    GET   /api/health                            {"service": "pathrounds", "version", "auth"}
    GET   /api/docs/<collection>[?by=&since=]    {"docs": [{"id", "data", "updated"}], "now"}
    GET   /api/docs/<collection>/<id>            {"id", "data", "updated"} | 404
    PUT   /api/docs/<collection>/<id>            replace (create) the document          -> {"ok", "updated"}
    PATCH /api/docs/<collection>/<id>            recursive merge of nested objects; 404 when missing
    GET   /api/changes?since=<ms>[&collection=&by=]  documents updated after `since`  {"docs": [...], "now"}
    GET   /api/export                            every document: {"format": "pathrounds-export", "docs": {...}}
`updated` / `now` are server-side, strictly increasing millisecond stamps: poll with since=<previous now>.
Every write is also appended to an audit table (`writes`) that is never rewritten.
"""
from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import re
import sqlite3
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

VERSION = "0.1.0"
COLL_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DOC_RE = re.compile(r"^[A-Za-z0-9_.~-]{1,200}$")
MAX_BODY = 4 * 1024 * 1024
STATIC_EXT = {".html", ".htm", ".json", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg", ".css", ".js", ".txt", ".ico"}
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; script-src 'self' 'unsafe-inline'; connect-src 'self'; "
       "object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'")


def deep_merge(dst: dict, src: dict) -> dict:
    """Merge `src` into `dst` like the Claude artifact db `update`: nested objects merge recursively,
    anything else (arrays included) replaces the field."""
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            deep_merge(dst[k], v)
        else:
            dst[k] = json.loads(json.dumps(v))
    return dst


class Store:
    """SQLite document store: one row per (collection, id), plus an append-only write log."""

    def __init__(self, path: str):
        self.path = path
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS docs (
              collection TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, by TEXT, updated INTEGER NOT NULL,
              PRIMARY KEY (collection, id));
            CREATE INDEX IF NOT EXISTS docs_updated ON docs (updated);
            CREATE INDEX IF NOT EXISTS docs_by ON docs (collection, by);
            CREATE TABLE IF NOT EXISTS writes (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, op TEXT NOT NULL,
              collection TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL, client TEXT);
            """
        )
        self.lock = threading.Lock()
        row = self.db.execute("SELECT MAX(updated) FROM docs").fetchone()
        self.last = int(row[0] or 0)

    def _stamp(self) -> int:
        self.last = max(int(time.time() * 1000), self.last + 1)
        return self.last

    def now(self) -> int:
        with self.lock:
            return max(self.last, 0)

    def get(self, coll: str, doc_id: str):
        with self.lock:
            r = self.db.execute("SELECT data, updated FROM docs WHERE collection=? AND id=?", (coll, doc_id)).fetchone()
        return None if r is None else {"id": doc_id, "data": json.loads(r[0]), "updated": r[1]}

    def put(self, coll: str, doc_id: str, data: dict, client: str = "") -> int:
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        with self.lock:
            ts = self._stamp()
            self.db.execute("BEGIN")
            self.db.execute("INSERT INTO docs (collection, id, data, by, updated) VALUES (?,?,?,?,?) "
                            "ON CONFLICT(collection, id) DO UPDATE SET data=excluded.data, by=excluded.by, updated=excluded.updated",
                            (coll, doc_id, body, _by(data), ts))
            self.db.execute("INSERT INTO writes (at, op, collection, id, body, client) VALUES (?,?,?,?,?,?)",
                            (ts, "set", coll, doc_id, body, client))
            self.db.execute("COMMIT")
        return ts

    def patch(self, coll: str, doc_id: str, patch: dict, client: str = ""):
        with self.lock:
            r = self.db.execute("SELECT data FROM docs WHERE collection=? AND id=?", (coll, doc_id)).fetchone()
            if r is None:
                return None
            data = deep_merge(json.loads(r[0]), patch)
            body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            ts = self._stamp()
            self.db.execute("BEGIN")
            self.db.execute("UPDATE docs SET data=?, by=?, updated=? WHERE collection=? AND id=?", (body, _by(data), ts, coll, doc_id))
            self.db.execute("INSERT INTO writes (at, op, collection, id, body, client) VALUES (?,?,?,?,?,?)",
                            (ts, "update", coll, doc_id, json.dumps(patch, ensure_ascii=False, separators=(",", ":")), client))
            self.db.execute("COMMIT")
        return ts

    def query(self, coll: str | None = None, by: str | None = None, since: int = 0):
        sql, args = "SELECT collection, id, data, updated FROM docs WHERE updated > ?", [int(since)]
        if coll is not None:
            sql += " AND collection = ?"; args.append(coll)
        if by is not None:
            sql += " AND by = ?"; args.append(by)
        sql += " ORDER BY updated"
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
            now = self.last
        return [{"collection": c, "id": i, "data": json.loads(d), "updated": u} for c, i, d, u in rows], now

    def export(self) -> dict:
        docs: dict = {}
        rows, _ = self.query()
        for r in rows:
            docs.setdefault(r["collection"], {})[r["id"]] = r["data"]
        return {"format": "pathrounds-export", "version": 1, "backend": "rest",
                "exported": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "docs": docs}

    def close(self):
        with self.lock:
            self.db.close()


def _by(data) -> str | None:
    v = data.get("by") if isinstance(data, dict) else None
    return v if isinstance(v, str) else None


class Handler(BaseHTTPRequestHandler):
    server_version = "PathRounds/" + VERSION
    protocol_version = "HTTP/1.1"

    # set by make_server
    store: Store
    data_dir: str
    web_dir: str
    token: str | None
    quiet: bool = False

    def log_message(self, fmt, *args):  # noqa: D401 - http.server API
        if not self.quiet:
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ------------------------------------------------------------------ helpers
    def _headers(self, status: int, ctype: str, length: int, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _json(self, status: int, obj, head_only: bool = False):
        body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(body), {"Cache-Control": "no-store"})
        if not head_only:
            self.wfile.write(body)

    def _error(self, status: int, code: str, message: str = ""):
        self._json(status, {"error": code, "message": message or code})

    def _authorised(self) -> bool:
        if not self.token:
            return True
        h = self.headers.get("Authorization", "")
        given = h[7:] if h.startswith("Bearer ") else self.headers.get("X-PathRounds-Token", "")
        return hmac.compare_digest(given.encode(), self.token.encode())

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self._error(413, "resource_exhausted", "body too large")
            return None
        raw = self.rfile.read(n) if n else b""
        try:
            obj = json.loads(raw.decode("utf-8") or "null")
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._error(400, "invalid_argument", "body is not JSON")
            return None
        if not isinstance(obj, dict):
            self._error(400, "invalid_argument", "a document must be a JSON object")
            return None
        return obj

    def _client(self) -> str:
        return self.headers.get("X-Forwarded-For", "") or self.client_address[0]

    # ------------------------------------------------------------------ routing
    def do_GET(self):
        self._route("GET")

    def do_HEAD(self):
        self._route("HEAD")

    def do_PUT(self):
        self._route("PUT")

    def do_PATCH(self):
        self._route("PATCH")

    def do_POST(self):
        self._error(405, "method_not_allowed")

    def do_DELETE(self):
        self._error(405, "method_not_allowed", "documents are never deleted through the API")

    def _route(self, method: str):
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path == "/api" or path.startswith("/api/"):
            return self._api(method, path[4:].strip("/"), parse_qs(url.query))
        if method not in ("GET", "HEAD"):
            return self._error(405, "method_not_allowed")
        return self._static(path, head_only=method == "HEAD")

    def _api(self, method: str, rest: str, q: dict):
        parts = [p for p in rest.split("/") if p]
        if parts == ["health"] and method in ("GET", "HEAD"):
            return self._json(200, {"service": "pathrounds", "version": VERSION, "auth": bool(self.token)}, method == "HEAD")
        if not self._authorised():
            return self._error(401, "permission_denied", "missing or wrong token")

        def qv(name, default=None):
            v = q.get(name)
            return v[0] if v else default

        try:
            since = int(qv("since", "0") or 0)
        except ValueError:
            return self._error(400, "invalid_argument", "since must be an integer")
        by = qv("by")
        if parts == ["changes"] and method == "GET":
            coll = qv("collection")
            if coll is not None and not COLL_RE.match(coll):
                return self._error(400, "invalid_argument", "bad collection")
            docs, now = self.store.query(coll, by, since)
            return self._json(200, {"docs": docs, "now": now})
        if parts == ["export"] and method == "GET":
            return self._json(200, self.store.export())
        if len(parts) in (2, 3) and parts[0] == "docs":
            coll = parts[1]
            if not COLL_RE.match(coll):
                return self._error(400, "invalid_argument", "bad collection")
            if len(parts) == 2:
                if method != "GET":
                    return self._error(405, "method_not_allowed")
                docs, now = self.store.query(coll, by, since)
                return self._json(200, {"docs": [{k: d[k] for k in ("id", "data", "updated")} for d in docs], "now": now})
            doc_id = parts[2]
            if not DOC_RE.match(doc_id):
                return self._error(400, "invalid_argument", "bad document id")
            if method in ("GET", "HEAD"):
                d = self.store.get(coll, doc_id)
                return self._error(404, "not_found") if d is None else self._json(200, d, method == "HEAD")
            if method == "PUT":
                body = self._body()
                if body is None:
                    return
                ts = self.store.put(coll, doc_id, body, self._client())
                return self._json(200, {"ok": True, "updated": ts})
            if method == "PATCH":
                body = self._body()
                if body is None:
                    return
                ts = self.store.patch(coll, doc_id, body, self._client())
                return self._error(404, "not_found", "update needs an existing document") if ts is None else self._json(200, {"ok": True, "updated": ts})
            return self._error(405, "method_not_allowed")
        return self._error(404, "not_found")

    def _resolve(self, root: str, rel: str):
        root = os.path.realpath(root)
        segs = [s for s in rel.split("/") if s]
        if any(s.startswith(".") or "\\" in s or "\x00" in s for s in segs):
            return None
        full = os.path.realpath(os.path.join(root, *segs))
        if full != root and not full.startswith(root + os.sep):
            return None
        if not os.path.isfile(full) or os.path.splitext(full)[1].lower() not in STATIC_EXT:
            return None
        return full

    def _static(self, path: str, head_only: bool):
        if path in ("/", "/index.html"):
            full = self._resolve(self.web_dir, "index.html")
        else:
            rel = path.lstrip("/")
            full = self._resolve(self.data_dir, rel) or self._resolve(self.web_dir, rel)
        if full is None:
            return self._error(404, "not_found")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/json", "application/javascript"):
            ctype += "; charset=utf-8"
        size = os.path.getsize(full)
        extra = {"Cache-Control": "no-cache" if full.endswith((".json", ".html")) else "max-age=3600"}
        if full.endswith((".html", ".htm")):
            extra["Content-Security-Policy"] = CSP
        self._headers(200, ctype, size, extra)
        if not head_only:
            with open(full, "rb") as f:
                while True:
                    b = f.read(1 << 16)
                    if not b:
                        break
                    self.wfile.write(b)


def make_server(data_dir: str, web_dir: str | None = None, db_path: str | None = None, host: str = "127.0.0.1",
                port: int = 8765, token: str | None = None, quiet: bool = False) -> ThreadingHTTPServer:
    """Build (but do not start) a server. `port=0` picks a free port (see server.server_address)."""
    data_dir = os.path.abspath(data_dir)
    if not os.path.isdir(data_dir):
        raise SystemExit("data directory not found: %s" % data_dir)
    web_dir = os.path.abspath(web_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web"))
    if not os.path.isfile(os.path.join(web_dir, "index.html")):
        raise SystemExit("web/index.html not found in %s (use --web)" % web_dir)
    db_path = db_path or os.path.join(data_dir, ".pathrounds", "decisions.sqlite3")
    store = Store(db_path)
    handler = type("PathRoundsHandler", (Handler,), {"store": store, "data_dir": data_dir, "web_dir": web_dir,
                                                       "token": token or None, "quiet": quiet})
    srv = ThreadingHTTPServer((host, port), handler)
    srv.daemon_threads = True
    srv.store = store  # type: ignore[attr-defined]
    return srv


def main(argv=None):
    ap = argparse.ArgumentParser(description="Serve a PathRounds data directory (manifest.json + rounds) with a decision store.")
    ap.add_argument("data_dir", help="folder with manifest.json and the round folders (e.g. examples/demo)")
    ap.add_argument("--web", default=None, help="folder holding index.html (default: ../web next to this script)")
    ap.add_argument("--db", default=None, help="SQLite file (default: <data_dir>/.pathrounds/decisions.sqlite3)")
    ap.add_argument("--host", default="127.0.0.1", help="interface to bind (default 127.0.0.1; 0.0.0.0 exposes it to the network)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", default=os.environ.get("PATHROUNDS_TOKEN") or None,
                    help="optional shared secret required by the API (or env PATHROUNDS_TOKEN); open the page once with ?token=...")
    ap.add_argument("--open", action="store_true", help="open the page in the default browser")
    ap.add_argument("--quiet", action="store_true", help="do not log requests")
    a = ap.parse_args(argv)
    srv = make_server(a.data_dir, a.web, a.db, a.host, a.port, a.token, a.quiet)
    host, port = srv.server_address[:2]
    url = "http://%s:%d/" % ("127.0.0.1" if host in ("0.0.0.0", "") else host, port)
    print("PathRounds %s serving %s" % (VERSION, os.path.abspath(a.data_dir)))
    print("  page:      %s" % url)
    print("  decisions: %s" % srv.store.path)
    if not a.token:
        print("  WARNING: no authentication. Keep this on localhost or behind your institution's reverse proxy/VPN.")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("  WARNING: listening on %s: anyone on this network can open the page and the API." % host)
    if a.open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        srv.store.close()


if __name__ == "__main__":
    main()
