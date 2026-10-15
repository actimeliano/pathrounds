"""`pathrounds` command line. Every path comes from the options or from --config (see pathrounds.config).

    pathrounds make-audit        crop round: stratified audit (with inclusion probabilities) + active learning
    pathrounds make-fields       exhaustive-field series stratified by model detections
    pathrounds make-adjudication crops on field discordances (model-only, reader-only) + concordant controls
    pathrounds make-yesno        yes/no round (point questions, editable line items)
    pathrounds make-tissue       ~1 mm tissue regions for drawing and grading
    pathrounds flatten           database export(s) -> labels.jsonl, fields.jsonl, tissue.jsonl
    pathrounds estimate audit    precision / recall from an audit round (Horvitz-Thompson, bootstrap CI)
    pathrounds estimate fields   cell-level sensitivity / precision from exhaustive fields
    pathrounds split             patient-level split by salted hash
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import Counter

import numpy as np

from . import __version__
from .adjudication import adjudicated_reference, build_adjudication
from .adjudication import summary as adj_summary
from .config import load_config
from .estimators import audit_precision, audit_recall, field_counts, field_metrics
from .fields import plan_fields, tissue_mask
from .flatten import COLLECTIONS, flatten, latest
from .rules import effective_labels, read_jsonl
from .sampling import AUDIT_BINS, active_sample, audit_sample, parse_alloc, rank_sample
from .site import (add_round, check_private, finish_manifest, has_candidates, load_candidates, load_json, load_manifest,
                   load_preds, load_scores, public_items, save_manifest, seen_items, upsert_slide, write_private, _dump)
from .slides import SlideSet
from .spatial import has_neighbour
from .split import assign_splits
from .sprites import CONTEXT, CROP, GRID, write_sprite_sheets
from .tissue import plan_regions
from .yesno import build_yesno

DEFAULTS = {"slide_pattern": "{id}.ndpi", "seed": 13, "position": "first", "crop": CROP, "grid": GRID, "context": CONTEXT,
            "splits": "dev"}


class Opts:
    """argparse namespace with config-file fallback: value = CLI > config > DEFAULTS."""

    def __init__(self, ns: argparse.Namespace):
        self._ns = ns
        self._cfg = load_config(getattr(ns, "config", None))

    def get(self, name: str, default=None):
        v = getattr(self._ns, name, None)
        if v is None:
            v = self._cfg.get(name)
        if v is None:
            v = DEFAULTS.get(name, default)
        return v

    def need(self, name: str):
        v = self.get(name)
        if v in (None, ""):
            raise SystemExit("missing --%s (or '%s' in the config file)" % (name.replace("_", "-"), name))
        return v


def _common(p: argparse.ArgumentParser, slides: bool = True, rounds: bool = True):
    p.add_argument("--config", help="JSON/YAML file with defaults for any option (keys = option names)")
    p.add_argument("--site", help="published site folder (manifest.json + rounds)")
    p.add_argument("--private", help="private folder for full rows (inclusion probabilities, scores); never inside --site")
    p.add_argument("--seed", type=int)
    if slides:
        p.add_argument("--catalog", help="slides catalogue JSON: {slides: [{id, patient, split, path, mpp}]}")
        p.add_argument("--slides-dir", help="folder the catalogue paths are relative to")
        p.add_argument("--slide-pattern", help="file name when a slide has no path (default {id}.ndpi)")
        p.add_argument("--splits", help="comma list of splits to use (default dev)")
    if rounds:
        p.add_argument("--round", required=True, help="round id, e.g. r1 (also the folder name)")
        p.add_argument("--label", help="short label shown next to the round id on the page")
        p.add_argument("--note", help="free note stored in the manifest entry")
        p.add_argument("--position", choices=("first", "last"), help="where the round goes in the manifest (first = reviewed next)")
        p.add_argument("--replace", action="store_true", help="overwrite a round with the same id")
        p.add_argument("--crop", type=int, help="crop size in px (default 288)")
        p.add_argument("--grid", type=int, help="tiles per sheet side (default 8)")
        p.add_argument("--context", type=int, help="context view factor (default 2)")


def _round_entry(o: Opts, n: int, generator: str, **extra) -> dict:
    e = dict(id=o.need("round"), n=n, created=time.strftime("%Y-%m-%d"), generator=generator, **extra)
    if o.get("label"):
        e["label"] = o.get("label")
    if o.get("note"):
        e["note"] = o.get("note")
    return e


def _slideset(o: Opts) -> SlideSet:
    return SlideSet.from_catalog(o.need("catalog"), o.get("slides_dir"), o.get("slide_pattern"))


def _slide_entry(slides: SlideSet, sid: str, site: str, thumbs: bool) -> dict:
    rd = slides.reader(sid)
    w, h = rd.dimensions()
    mpp = slides.mpp(sid)
    e = dict(id=sid, patient=slides.info(sid).get("patient"), w=int(w), h=int(h), mpp=mpp)
    if thumbs:
        t = rd.thumbnail(1000)
        os.makedirs(os.path.join(site, "thumbs"), exist_ok=True)
        t.save(os.path.join(site, "thumbs", sid + ".jpg"), quality=80)
        mask = tissue_mask(t)
        e.update(thumb="thumbs/%s.jpg" % sid, tw=t.size[0], th=t.size[1], tissueMm2=round(float(mask.mean()) * w * h * mpp * mpp / 1e6, 3))
    return e


def _publish_crops(o: Opts, rows: list, slides: SlideSet, generator: str, private_extra: dict, m: dict | None = None):
    site, private, rid = o.need("site"), o.need("private"), o.need("round")
    check_private(site, private)
    rdir = os.path.join(site, rid)
    n_sheets = write_sprite_sheets(rows, rdir, slides=slides, crop=int(o.get("crop")), grid=int(o.get("grid")),
                                   context=int(o.get("context")))
    pub = public_items(rows)
    _dump(pub, os.path.join(rdir, "items.json"), compact=True)
    write_private(private, rid, dict(private_extra, generator=generator, rows=rows))
    m = m or load_manifest(site)
    add_round(m, _round_entry(o, len(pub), generator, file="%s/items.json" % rid, sheets=n_sheets), "rounds", o.get("position"), o.get("replace"))
    for sid in sorted({r["s"] for r in rows}):
        if not any(e["id"] == sid for e in m.get("slides", [])):
            upsert_slide(m, _slide_entry(slides, sid, site, True))
    finish_manifest(m, int(o.get("crop")), int(o.get("grid")))
    save_manifest(site, m)
    return pub, n_sheets


# ------------------------------------------------------------------ make-audit
def cmd_make_audit(ns) -> int:
    o = Opts(ns)
    site, private, rid = o.need("site"), o.need("private"), o.need("round")
    check_private(site, private)
    rng = np.random.default_rng(int(o.get("seed")))
    slides = _slideset(o)
    cdir, sdir = o.need("candidates"), o.get("scores")
    splits = str(o.get("splits")).split(",")
    ids = [s for s in slides.ids(splits) if has_candidates(cdir, s)]
    if sdir:
        ids = [s for s in ids if os.path.exists(os.path.join(sdir, s + ".npy"))]
    if not ids:
        raise SystemExit("no slide of split(s) %s has candidates%s" % (",".join(splits), " and scores" if sdir else ""))
    m = load_manifest(site)
    if any(r["id"] == rid for r in m.get("rounds", [])) and not o.get("replace"):
        raise SystemExit("round %s already published" % rid)
    seen, seen_xy = seen_items(site, m)
    n = int(o.get("n", 640))
    audit_frac = float(o.get("audit", 0.0) or 0.0)
    bins = json.loads(o.get("bins")) if o.get("bins") else AUDIT_BINS
    per = int(math.ceil(n / len(ids)))
    n_aud = int(round(per * audit_frac)) if sdir else 0
    audit_rows, al_rows, cand_counts = [], [], {}
    for sid in ids:
        c = load_candidates(cdir, sid)
        mpp = slides.mpp(sid)
        xy = np.stack([c["x"], c["y"]], 1).astype(float)
        cand_counts[sid] = len(xy)
        iids = ["%s-%d-%d" % (sid.replace("-", ""), x, y) for x, y in xy.astype(int)]
        excl = set(np.where(has_neighbour(xy, seen_xy.get(sid, []), float(o.get("exclude_um", 6.0)) / mpp))[0].tolist())
        excl |= {j for j, i in enumerate(iids) if i in seen}
        min_dist = float(o.get("min_spacing_um", 15.0)) / mpp
        if sdir:
            P, U = load_scores(sdir, sid)
            if len(P) != len(xy):
                raise SystemExit("scores for %s have %d rows, candidates %d" % (sid, len(P), len(xy)))
            U = U if U is not None else np.zeros(len(P))
            aud = audit_sample(P, n_aud, rng, bins, excl)
            act = active_sample(xy, P, U, per - len(aud), rng, min_dist, excl, {a["j"] for a in aud}, float(o.get("thr", 0.5)))
            picks = [dict(a, part="audit") for a in aud] + [dict(a, part="al") for a in act]
        else:
            P = U = None
            prior = c.get("prior", np.zeros(len(xy)))
            picks = [dict(a, part="al") for a in rank_sample(prior, xy, per, rng, min_dist, excl)]
        for pk in picks:
            j = pk["j"]
            row = dict(id=iids[j], s=sid, x=int(xy[j, 0]), y=int(xy[j, 1]), stratum=pk["stratum"], part=pk["part"])
            if pk["part"] == "audit":
                row.update(h="%s/%s" % (sid, pk["stratum"]), N_h=pk["N_h"], n_h=pk["n_h"], pi=pk["pi"])
            if P is not None:
                row.update(p=round(float(P[j]), 4), u=round(float(U[j]), 4))
            for k, v in c.items():
                if k not in ("x", "y") and np.ndim(v) == 1 and len(v) == len(xy):
                    row.setdefault(k, float(v[j]) if np.issubdtype(np.asarray(v).dtype, np.number) else str(v[j]))
            (audit_rows if pk["part"] == "audit" else al_rows).append(row)
    rng.shuffle(al_rows)
    rows = audit_rows + al_rows[: max(0, n - len(audit_rows))]
    rows = [rows[i] for i in rng.permutation(len(rows))]
    if not rows:
        raise SystemExit("nothing to publish: every candidate is excluded")
    pub, n_sheets = _publish_crops(o, rows, slides, o.get("generator") or ("audit+al" if sdir else "rank-strata"),
                                   dict(params=dict(n=n, audit=audit_frac, bins=bins, scores=sdir, candidates=cdir, seed=o.get("seed"))), m)
    m = load_manifest(site)
    for sid in ids:
        e = next((x for x in m["slides"] if x["id"] == sid), None)
        if e is not None and e.get("candidates") is None:
            e["candidates"] = cand_counts[sid]
    save_manifest(site, m)
    print(json.dumps(dict(round=rid, items=len(pub), audit=len(audit_rows), sheets=n_sheets)))
    return 0


# ------------------------------------------------------------------ make-fields
def cmd_make_fields(ns) -> int:
    o = Opts(ns)
    site, private, rid = o.need("site"), o.need("private"), o.need("round")
    check_private(site, private)
    rng = np.random.default_rng(int(o.get("seed")))
    slides = _slideset(o)
    pdir = o.need("preds")
    ids = [s for s in slides.ids(str(o.get("splits")).split(",")) if load_preds(pdir, s) is not None]
    if o.get("slides"):
        want = set(str(o.get("slides")).split(","))
        ids = [s for s in ids if s in want]
    alloc = parse_alloc(o.get("alloc") or "many:3,some:3,zero:2")
    um = float(o.get("um") or 128.0)
    m = load_manifest(site)
    if any(r["id"] == rid for r in m.get("fieldRounds", [])) and not o.get("replace"):
        raise SystemExit("field round %s already published" % rid)
    rdir = os.path.join(site, rid)
    os.makedirs(rdir, exist_ok=True)
    pub, full, info = [], [], {}
    for sid in ids:
        rd = slides.reader(sid)
        w, h = rd.dimensions()
        mpp = slides.mpp(sid)
        pr = load_preds(pdir, sid)
        thumb = rd.thumbnail(1000)
        p, f, inf = plan_fields(sid, tissue_mask(thumb), w, h, mpp, pr.get("points"), rng, alloc, rid, um, float(o.get("min_tissue") or 0.75))
        for it, row in zip(p, f):
            img = rd.read(it["x0"], it["y0"], it["w"], it["h"])
            it["img"] = "%s/%s.jpg" % (rid, it["id"])
            img.save(os.path.join(site, it["img"]), quality=90, optimize=True)
            row["h"] = "%s/%s" % (sid, row["stratum"])
        pub += p
        full += f
        info[sid] = inf
        if not any(e["id"] == sid for e in m.get("slides", [])):
            upsert_slide(m, _slide_entry(slides, sid, site, True))
    pub = [pub[i] for i in rng.permutation(len(pub))]
    _dump(pub, os.path.join(rdir, "fields.json"), compact=True)
    write_private(private, rid, dict(um=um, alloc=alloc, preds=pdir, info=info, rows=full))
    entry = _round_entry(o, len(pub), "fields", file="%s/fields.json" % rid, um=um)
    add_round(m, entry, "fieldRounds", o.get("position"), o.get("replace"))
    finish_manifest(m, int(o.get("crop")), int(o.get("grid")))
    save_manifest(site, m)
    print(json.dumps(dict(round=rid, fields=len(pub), slides=len(info))))
    return 0


# ------------------------------------------------------------------ make-adjudication
def _reader_rows(rows: list, reader: str | None, what: str) -> list:
    readers = sorted({r.get("by") for r in rows if r.get("by")})
    if reader:
        return [r for r in rows if r.get("by") == reader]
    if len(readers) > 1:
        raise SystemExit("%s from several readers (%s): choose one with --reader" % (what, ", ".join(readers)))
    return rows


def _mpp_lookup(m: dict, slides: SlideSet | None):
    mm = {e["id"]: e.get("mpp") for e in m.get("slides", [])}

    def f(sid):
        v = mm.get(sid)
        if not v and slides is not None:
            v = slides.mpp(sid)
        if not v:
            v = m.get("mpp")
        if not v:
            raise SystemExit("no mpp for slide %s" % sid)
        return float(v)

    return f


def cmd_make_adjudication(ns) -> int:
    o = Opts(ns)
    site, private, rid = o.need("site"), o.need("private"), o.need("round")
    check_private(site, private)
    rng = np.random.default_rng(int(o.get("seed")))
    slides = _slideset(o)
    m = load_manifest(site)
    mpp = _mpp_lookup(m, slides)
    items = []
    for p in ns.fields or ([o.get("fields")] if o.get("fields") else []):
        items += load_json(p)
    if not items:
        raise SystemExit("give the published field list(s) with --fields <site>/<round>/fields.json")
    decisions = _reader_rows(read_jsonl(o.need("decisions")), o.get("reader"), "field decisions")
    last = {r["id"]: r for r in latest(decisions, key=lambda r: r["id"]).values()}
    cdir, sdir = o.get("candidates"), o.get("scores")
    cache: dict = {}
    fields = []
    for it in items:
        rec = last.get(it["id"])
        if not rec or rec.get("st") != "done":
            continue
        if cdir:
            if it["s"] not in cache:
                c = load_candidates(cdir, it["s"])
                P = c.get("p")
                if sdir:
                    sc = load_scores(sdir, it["s"])
                    P = sc[0] if sc else P
                if P is None:
                    raise SystemExit("candidates of %s carry no score: add --scores or a 'p' column" % it["s"])
                cache[it["s"]] = np.stack([c["x"], c["y"], P], 1).astype(float)
            a = cache[it["s"]]
            inside = (a[:, 0] >= it["x0"]) & (a[:, 0] < it["x0"] + it["w"]) & (a[:, 1] >= it["y0"]) & (a[:, 1] < it["y0"] + it["h"])
            cands = a[inside].tolist()
        else:
            cands = [q[:3] for q in it.get("model", [])]
        fields.append(dict(id=it["id"], s=it["s"], mpp=mpp(it["s"]), ref=rec.get("pts") or [], cands=cands))
    exclude: dict = {}
    for p in ns.exclude or []:
        for r0 in load_json(p)["rows"]:
            exclude.setdefault(r0["field"], []).append((r0["x"], r0["y"]))
    rows = build_adjudication(fields, rng, rid, thr=float(o.get("thr", 0.5)), controls=int(o.get("controls", 30)),
                              match_um=float(o.get("match_um", 8.0)), nms_um=float(o.get("nms_um", 6.0)),
                              neg_p=float(o.get("neg_p", 0.2)), neg_far_um=float(o.get("neg_far_um", 15.0)), exclude=exclude)
    if not rows:
        raise SystemExit("no discordances and no controls: nothing to adjudicate")
    if not cdir:
        print("note: without --candidates there are no low-score candidates, so no negative (tn) controls", file=sys.stderr)
    pub, n_sheets = _publish_crops(o, rows, slides, "adjudication", dict(params=dict(thr=o.get("thr", 0.5), fields=ns.fields)), m)
    print(json.dumps(dict(round=rid, items=len(pub), kinds=adj_summary(rows), sheets=n_sheets)))
    return 0


# ------------------------------------------------------------------ make-yesno
def cmd_make_yesno(ns) -> int:
    o = Opts(ns)
    site, rid = o.need("site"), o.need("round")
    rng = np.random.default_rng(int(o.get("seed")))
    slides = _slideset(o)
    lines = load_json(o.get("lines")) if o.get("lines") else []
    points = load_json(o.get("points")) if o.get("points") else []
    if not lines and not points:
        raise SystemExit("give --lines and/or --points")
    sids = sorted({x["s"] for x in lines} | {x["s"] for x in points})
    mpp = {s: slides.mpp(s) for s in sids}
    rows = build_yesno(rng, rid, lines, points, n_lines=dict(surf=int(o.get("n_surf", 25)), bm=int(o.get("n_bm", 25)), bz=int(o.get("n_bz", 10))),
                       step_um=float(o.get("step_um", 120.0)), mpp=mpp, crop=int(o.get("crop")), line_scale=int(o.get("line_scale", 2)),
                       context=int(o.get("context")))
    if not rows:
        raise SystemExit("no yes/no item could be built")
    pub, n_sheets = _publish_crops(o, rows, slides, "yes-no", dict(params=dict(lines=o.get("lines"), points=o.get("points"))))
    print(json.dumps(dict(round=rid, items=len(pub), questions=dict(Counter(r["q"] + (":" + r["lk"] if r.get("lk") else "") for r in rows)), sheets=n_sheets)))
    return 0


# ------------------------------------------------------------------ make-tissue
def cmd_make_tissue(ns) -> int:
    o = Opts(ns)
    site, rid = o.need("site"), o.need("round")
    rng = np.random.default_rng(int(o.get("seed")))
    slides = _slideset(o)
    pdir = o.need("preds")
    ds = int(o.get("ds", 2))
    sl, preds = [], {}
    for sid in slides.ids(str(o.get("splits")).split(",")):
        pr = load_preds(pdir, sid)
        if pr is None:
            continue
        w, h = slides.reader(sid).dimensions()
        sl.append(dict(id=sid, w=w, h=h, mpp=slides.mpp(sid)))
        preds[sid] = pr
    items = plan_regions(sl, preds, rng, rid, float(o.get("size_um", 1000.0)), ds, int(o.get("extra", 6)), float(o.get("far_um", 1500.0)))
    rdir = os.path.join(site, rid)
    os.makedirs(rdir, exist_ok=True)
    m = load_manifest(site)
    for it in items:
        im = slides.reader(it["s"]).read_scaled(it["x0"], it["y0"], it["w"], it["h"], it["w"] // ds, it["h"] // ds)
        it["img"] = "%s/%s.jpg" % (rid, it["id"])
        im.save(os.path.join(site, it["img"]), quality=86, optimize=True)
        if not any(e["id"] == it["s"] for e in m.get("slides", [])):
            upsert_slide(m, _slide_entry(slides, it["s"], site, True))
    _dump(items, os.path.join(rdir, "items.json"), compact=True)
    add_round(m, _round_entry(o, len(items), "tissue-regions", file="%s/items.json" % rid, sizeUm=float(o.get("size_um", 1000.0))),
              "tissueRounds", o.get("position"), o.get("replace"))
    finish_manifest(m, int(o.get("crop")), int(o.get("grid")))
    save_manifest(site, m)
    print(json.dumps(dict(round=rid, regions=len(items))))
    return 0


# ------------------------------------------------------------------ flatten
def cmd_flatten(ns) -> int:
    o = Opts(ns)
    out = o.need("out")
    cols = [c for c in (ns.collections or ",".join(COLLECTIONS)).split(",") if c]
    print(json.dumps(flatten(ns.sources, out, cols), ensure_ascii=False, indent=1))
    return 0


# ------------------------------------------------------------------ estimate
def _load_private_rows(paths: list) -> list:
    rows = []
    for p in paths:
        rows += load_json(p)["rows"]
    return rows


def cmd_estimate(ns) -> int:
    o = Opts(ns)
    rng = np.random.default_rng(int(o.get("seed")))
    B = int(ns.boot)
    rule = ns.rule
    out: dict = {"rule": rule, "bootstrap": B}
    if ns.what == "audit":
        rows = [r for r in _load_private_rows(ns.private_rows) if r.get("part") == "audit"]
        if not rows:
            raise SystemExit("no audit rows (part == 'audit') in %s" % ", ".join(ns.private_rows))
        lab_rows = _reader_rows(read_jsonl(ns.labels), ns.reader, "labels")
        labels = effective_labels(lab_rows, rule, (ns.relabel_rounds or "").split(",") if ns.relabel_rounds else ())
        groups = ns.strata or sorted({r["stratum"] for r in rows}) + ["a90+a50"]
        out["precision"] = [audit_precision(rows, labels, g.split("+"), rule, B, rng).as_dict() for g in groups]
        if all("p" in r for r in rows):
            out["recall"] = [audit_recall(rows, labels, t, rule, B, rng).as_dict() for t in (ns.threshold or [0.5])]
        out["audit_items"] = len(rows)
    else:
        prv = {r["id"]: r for r in _load_private_rows(ns.private_rows)}
        items = []
        for p in ns.fields:
            items += load_json(p)
        decisions = _reader_rows(read_jsonl(ns.decisions), ns.reader, "field decisions")
        last = {r["id"]: r for r in latest(decisions, key=lambda r: r["id"]).values()}
        ref = {}
        for it in items:
            rec = last.get(it["id"]) or {}
            ref[it["id"]] = {"ref": rec.get("pts0" if ns.ref == "blind" else "pts") or [], "dc": []}
        mpp_of = {}
        if ns.site:
            mm = _mpp_lookup(load_manifest(ns.site), None)
            mpp_of = {it["id"]: mm(it["s"]) for it in items}
        elif ns.mpp:
            mpp_of = {it["id"]: float(ns.mpp) for it in items}
        else:
            raise SystemExit("give --site (manifest with slide mpp) or --mpp")
        if ns.adjudication:
            adj_rows = _load_private_rows(ns.adjudication)
            if not ns.labels:
                raise SystemExit("--adjudication needs --labels (labels.jsonl with the adjudication decisions)")
            labels = effective_labels(_reader_rows(read_jsonl(ns.labels), ns.reader, "labels"), rule)
            ref = adjudicated_reference(ref, adj_rows, labels, rule, mpp=mpp_of, match_um=float(ns.match_um))
            out["adjudicated"] = True
        units = []
        for thr in ns.threshold or [0.5]:
            units = []
            for it in items:
                pr = prv.get(it["id"])
                if pr is None:
                    continue
                rec = last.get(it["id"]) or {}
                det = [q[:2] for q in it.get("model", []) if len(q) < 3 or q[2] >= thr]
                cnt = field_counts(ref[it["id"]]["ref"], det, mpp_of[it["id"]], float(ns.match_um), ref[it["id"]]["dc"])
                units.append(dict(cnt, stratum=pr.get("h") or "%s/%s" % (pr["s"], pr["stratum"]), N_h=pr.get("N_h"), n_h=pr.get("n_h"),
                                  pi=pr.get("pi"), decided=rec.get("st") == "done"))
            out.setdefault("fields", []).append(dict(threshold=thr, **field_metrics(units, B, rng)))
        out["reference"] = ns.ref
    print(json.dumps(out, indent=1))
    return 0


# ------------------------------------------------------------------ split
def cmd_split(ns) -> int:
    o = Opts(ns)
    path = o.need("catalog")
    cat = load_json(path)
    pins = dict(p.split("=", 1) for p in ns.pin or [])
    cat["slides"] = assign_splits(cat["slides"], ns.salt, pins, ns.dev, ns.calibration)
    print(json.dumps(dict(Counter(s["split"] for s in cat["slides"]))))
    if ns.write:
        _dump(cat, path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pathrounds", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version="pathrounds " + __version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("make-audit", help="crop round: stratified audit + active learning (or rank strata without scores)")
    _common(p)
    p.add_argument("--candidates", help="folder with <slide>.npz|.csv|.json candidates (x, y [, prior])")
    p.add_argument("--scores", help="folder with <slide>.npy model scores aligned to the candidates: (2, N) mean/spread or (N,)")
    p.add_argument("--n", type=int, help="items in the round (default 640)")
    p.add_argument("--audit", type=float, help="share of each slide's items drawn as the stratified audit (needs --scores)")
    p.add_argument("--bins", help='audit strata as JSON [["a90", 0.9, 1.01, 0.3], ...]')
    p.add_argument("--thr", type=float, help="decision threshold for the active-learning pools (default 0.5)")
    p.add_argument("--exclude-um", type=float, help="skip candidates within this distance of published items (default 6)")
    p.add_argument("--min-spacing-um", type=float, help="minimum distance between picked items (default 15)")
    p.add_argument("--generator", help="free text recorded in the manifest")
    p.set_defaults(func=cmd_make_audit)

    p = sub.add_parser("make-fields", help="exhaustive-field series stratified by model detections")
    _common(p)
    p.add_argument("--preds", help="folder with <slide>.json {points: [[x, y, p], ...]}")
    p.add_argument("--um", type=float, help="field side in micrometres (default 128)")
    p.add_argument("--alloc", help="fields per stratum and slide (default many:3,some:3,zero:2)")
    p.add_argument("--min-tissue", type=float, help="minimum tissue share of a field (default 0.75)")
    p.add_argument("--slides", help="comma list restricting the slides")
    p.set_defaults(func=cmd_make_fields)

    p = sub.add_parser("make-adjudication", help="crops on field discordances + concordant controls")
    _common(p)
    p.add_argument("--fields", action="append", help="published fields.json of the field round(s) (repeatable)")
    p.add_argument("--decisions", help="fields.jsonl from `pathrounds flatten`")
    p.add_argument("--reader", help="reader id whose marks are the reference (needed when several readers answered)")
    p.add_argument("--candidates", help="optional: per-slide candidates with scores, for negative controls")
    p.add_argument("--scores", help="optional: per-slide scores aligned to --candidates")
    p.add_argument("--thr", type=float, help="detection threshold (default 0.5)")
    p.add_argument("--controls", type=int, help="concordant controls of each kind (default 30)")
    p.add_argument("--match-um", type=float, help="matching radius (default 8)")
    p.add_argument("--nms-um", type=float, help="merge detections closer than this (default 6)")
    p.add_argument("--neg-p", type=float, help="score below which a candidate can be a negative control (default 0.2)")
    p.add_argument("--neg-far-um", type=float, help="negative controls lie at least this far from any mark (default 15)")
    p.add_argument("--exclude", action="append", help="private rows of earlier adjudication rounds: do not show those points again")
    p.set_defaults(func=cmd_make_adjudication)

    p = sub.add_parser("make-yesno", help="yes/no round with point questions and editable line items")
    _common(p)
    p.add_argument("--lines", help='JSON [{"s": slide, "k": "surf|bm|bz", "p": [[x, y], ...]}]')
    p.add_argument("--points", help='JSON [{"s": slide, "x": .., "y": .., "q": "kerat|rbc|lp|<any>", "sc": 1|2}]')
    p.add_argument("--n-surf", type=int)
    p.add_argument("--n-bm", type=int)
    p.add_argument("--n-bz", type=int)
    p.add_argument("--step-um", type=float, help="spacing of candidate points along a line (default 120)")
    p.add_argument("--line-scale", type=int, help="zoom-out factor of line items (default 2)")
    p.set_defaults(func=cmd_make_yesno)

    p = sub.add_parser("make-tissue", help="~1 mm tissue regions for drawing and grading")
    _common(p)
    p.add_argument("--preds", help="folder with <slide>.json {points, peak}")
    p.add_argument("--size-um", type=float)
    p.add_argument("--ds", type=int, help="downsampling of the region image (default 2)")
    p.add_argument("--extra", type=int, help="extra random regions (default 6)")
    p.add_argument("--far-um", type=float)
    p.set_defaults(func=cmd_make_tissue)

    p = sub.add_parser("flatten", help="database export(s) -> JSON lines")
    p.add_argument("sources", nargs="+", help="dump folder(s), pathrounds export JSON file(s) or the server's .sqlite3")
    p.add_argument("--out", help="output folder")
    p.add_argument("--collections", help="comma list (default labels,fields,tissue)")
    p.add_argument("--config")
    p.set_defaults(func=cmd_flatten)

    p = sub.add_parser("estimate", help="design-based estimates with bootstrap CIs")
    p.add_argument("what", choices=("audit", "fields"))
    p.add_argument("--private-rows", action="append", required=True, help="<round>-full.json from the private folder (repeatable)")
    p.add_argument("--labels", help="labels.jsonl (audit decisions; adjudication decisions for fields)")
    p.add_argument("--fields", action="append", default=[], help="published fields.json (fields mode)")
    p.add_argument("--decisions", help="fields.jsonl (fields mode)")
    p.add_argument("--adjudication", action="append", help="private rows of adjudication rounds to apply (fields mode)")
    p.add_argument("--site", help="site folder, for slide mpp (fields mode)")
    p.add_argument("--mpp", type=float, help="micrometres per pixel when there is no site manifest")
    p.add_argument("--ref", choices=("final", "blind"), default="final", help="field reference: marks after the second look or blind marks")
    p.add_argument("--reader")
    p.add_argument("--rule", default="neutral", choices=("neutral", "lax", "strict"))
    p.add_argument("--relabel-rounds", help="comma list of relabel rounds whose answers override the original items")
    p.add_argument("--strata", action="append", help="audit strata to pool for precision, e.g. a90 or a90+a50 (repeatable)")
    p.add_argument("--threshold", type=float, action="append", help="score threshold(s) for recall / field detections")
    p.add_argument("--match-um", type=float, default=8.0)
    p.add_argument("--boot", type=int, default=2000)
    p.add_argument("--seed", type=int)
    p.add_argument("--config")
    p.set_defaults(func=cmd_estimate)

    p = sub.add_parser("split", help="assign dev / calibration / test by salted patient hash")
    p.add_argument("--catalog")
    p.add_argument("--config")
    p.add_argument("--salt", required=True, help="project-specific string; keep it fixed for the life of the project")
    p.add_argument("--pin", action="append", help="PATIENT=split, e.g. P-04=calibration (repeatable)")
    p.add_argument("--dev", type=int, default=70)
    p.add_argument("--calibration", type=int, default=15)
    p.add_argument("--write", action="store_true", help="write the splits back into the catalogue")
    p.set_defaults(func=cmd_split)
    return ap


def main(argv=None) -> int:
    ns = build_parser().parse_args(argv)
    return int(ns.func(ns) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
