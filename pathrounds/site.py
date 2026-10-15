"""The published site (what the page reads) and the private side (what must never be published).

Site folder (served next to web/index.html, or published with the artifact):
    manifest.json                 rounds, fieldRounds, tissueRounds, slides, crop, grid, mpp, ...
    <round>/items.json + sNN.jpg + cNN.jpg      crop / yes-no rounds
    <round>/fields.json + <id>.jpg              exhaustive fields
    <round>/items.json + <id>.jpg (+ epi/, kerat/)  tissue regions
    thumbs/<slide>.jpg, preds/<slide>.json      slide overview (optional)
Private folder: <round>-full.json with every row (strata, inclusion probabilities, model scores, kinds).
Model scores and item kinds stay private so the reader is never primed.
"""
from __future__ import annotations

import csv
import json
import os
import time

import numpy as np

PUBLIC_ITEM_KEYS = ("id", "s", "x", "y", "k", "i")
OPTIONAL_ITEM_KEYS = ("q", "lk", "line", "sc")


def _dump(obj, path, compact=False):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, separators=(",", ":"), ensure_ascii=False)
        else:
            json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_manifest(site: str) -> dict:
    p = os.path.join(site, "manifest.json")
    if os.path.exists(p):
        return load_json(p)
    return {"schemaVersion": 1, "rounds": [], "slides": []}


def save_manifest(site: str, m: dict) -> None:
    _dump(m, os.path.join(site, "manifest.json"))


def check_private(site: str, private: str) -> None:
    """Refuse a private folder that would be served with the site."""
    s, p = os.path.realpath(site), os.path.realpath(private)
    if p == s or p.startswith(s + os.sep):
        raise SystemExit("the private folder (%s) must not be inside the site folder (%s): it holds scores and "
                         "inclusion probabilities that must never reach the page" % (private, site))


def write_private(private: str, round_id: str, payload: dict) -> str:
    p = os.path.join(private, round_id + "-full.json")
    _dump(dict(payload, round=round_id, created=time.strftime("%Y-%m-%dT%H:%M:%S")), p)
    return p


def public_items(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        d = {k: r[k] for k in PUBLIC_ITEM_KEYS}
        for k in OPTIONAL_ITEM_KEYS:
            if k in r and r[k] is not None and not (k == "sc" and r[k] == 1):
                d[k] = r[k]
        out.append(d)
    return out


def round_ids(m: dict) -> set:
    return {r["id"] for key in ("rounds", "fieldRounds", "tissueRounds") for r in m.get(key, [])}


def add_round(m: dict, entry: dict, kind: str = "rounds", position: str = "first", replace: bool = False) -> dict:
    """Register a round in the manifest. The page reviews crop rounds in manifest order, so `first`
    (default) makes the new round the next one a reader sees."""
    if entry["id"] in round_ids(m) and not replace:
        raise SystemExit("round %s already published (use --replace to overwrite it)" % entry["id"])
    lst = [r for r in m.get(kind, []) if r["id"] != entry["id"]]
    if position == "last":
        lst.append(entry)
    else:
        lst.insert(0, entry)
    m[kind] = lst
    return m


def seen_items(site: str, m: dict) -> tuple[set, dict]:
    """Ids and per-slide positions of every crop item already published."""
    ids, xy = set(), {}
    for r in m.get("rounds", []):
        p = os.path.join(site, r["file"])
        if not os.path.exists(p):
            continue
        for it in load_json(p):
            ids.add(it["id"])
            xy.setdefault(it["s"], []).append((it["x"], it["y"]))
    return ids, xy


def upsert_slide(m: dict, entry: dict) -> None:
    old = next((e for e in m.get("slides", []) if e["id"] == entry["id"]), {})
    new = dict(old)
    new.update({k: v for k, v in entry.items() if v is not None})
    m["slides"] = [e for e in m.get("slides", []) if e["id"] != entry["id"]] + [new]


def finish_manifest(m: dict, crop: int, grid: int) -> None:
    mpps = [e["mpp"] for e in m.get("slides", []) if e.get("mpp")]
    m.update(crop=crop, grid=grid)
    if mpps:
        mpp = float(np.median(mpps))
        m.update(mpp=mpp, cropUm=round(crop * mpp, 1))


# ------------------------------------------------------------------ candidates and scores
def load_candidates(cdir: str, sid: str) -> dict:
    """Per-slide candidates: <sid>.npz (arrays x, y [, prior, p, u, ...]), <sid>.csv (header row) or
    <sid>.json ({"x": [...], "y": [...]} or [[x, y, (p)], ...]). Returns a dict of 1-D numpy arrays."""
    base = os.path.join(cdir, sid)
    if os.path.exists(base + ".npz"):
        z = np.load(base + ".npz")
        return {k: np.asarray(z[k]) for k in z.files}
    if os.path.exists(base + ".csv"):
        with open(base + ".csv", newline="", encoding="utf-8") as f:
            rd = csv.DictReader(f)
            cols: dict = {k: [] for k in rd.fieldnames or []}
            for row in rd:
                for k in cols:
                    cols[k].append(float(row[k]) if row[k] not in ("", None) else np.nan)
        return {k: np.asarray(v, float) for k, v in cols.items()}
    if os.path.exists(base + ".json"):
        j = load_json(base + ".json")
        if isinstance(j, dict):
            return {k: np.asarray(v) for k, v in j.items() if isinstance(v, list)}
        a = np.asarray(j, float).reshape(len(j), -1)
        out = {"x": a[:, 0], "y": a[:, 1]}
        if a.shape[1] > 2:
            out["p"] = a[:, 2]
        if a.shape[1] > 3:
            out["u"] = a[:, 3]
        return out
    raise FileNotFoundError("no candidates for %s in %s (.npz, .csv or .json)" % (sid, cdir))


def has_candidates(cdir: str, sid: str) -> bool:
    return any(os.path.exists(os.path.join(cdir, sid + ext)) for ext in (".npz", ".csv", ".json"))


def load_scores(sdir: str, sid: str):
    """<sid>.npy: shape (2, N) = (mean, spread) or (N,) = mean only. Returns (P, U or None) or None."""
    p = os.path.join(sdir, sid + ".npy")
    if not os.path.exists(p):
        return None
    a = np.load(p)
    if a.ndim == 1:
        return a.astype(float), None
    return a[0].astype(float), (a[1].astype(float) if len(a) > 1 else None)


def load_preds(pdir: str, sid: str):
    p = os.path.join(pdir, sid + ".json")
    return load_json(p) if os.path.exists(p) else None
