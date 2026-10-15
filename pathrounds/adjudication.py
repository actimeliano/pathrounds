"""Adjudication of discordances between a reader's exhaustive field marks and the model.

For every field the model's detections (score >= thr, after non-maximum suppression) are matched one to
one with the reader's marks within `match_um`:

    fp  model-only detection        (candidate false positive of the model)
    fn  reader-only mark            (candidate false negative of the model, or a reader error)
    tp  concordant positive         (control, sampled)
    tn  concordant negative         (control: a low-score candidate far from any mark, sampled)

All four kinds are shuffled together and shown as ordinary crops, so the reader does not know which is
which. The answers turn the field reference into an adjudicated reference (`adjudicated_reference`) and
the controls measure intra-reader consistency.
"""
from __future__ import annotations

from collections import Counter

import numpy as np

from .rules import map_label
from .spatial import PointIndex, greedy_match, has_neighbour, nms


def item_id(round_id: str, slide: str, x: int, y: int) -> str:
    return "%s-%s-%d-%d" % (round_id, slide.replace("-", ""), int(x), int(y))


def build_adjudication(fields: list[dict], rng: np.random.Generator, round_id: str = "d1", thr: float = 0.5,
                       controls: int = 30, match_um: float = 8.0, nms_um: float = 6.0, neg_p: float = 0.2,
                       neg_far_um: float = 15.0, exclude: dict | None = None, exclude_um: float = 6.0) -> list[dict]:
    """Rows for an adjudication round (shuffled, ids unique).

    fields: [{id, s, mpp, ref: [[x, y]...], cands: [[x, y, p] or [x, y, p, src]...], dc?: [[x, y]...]}]
        `ref` are the reader's final marks, `cands` every candidate in the field with its model score
        (detections are those with p >= thr; low-score ones feed the negative controls).
    exclude: {field id: [[x, y]...]} points already shown in earlier adjudication rounds; discordances
        within `exclude_um` of them (and of the field's don't-care points) are not shown again.
    """
    rows, tp_pool, tn_pool = [], [], []
    for f in fields:
        mpp = float(f["mpp"])
        c = np.asarray(f.get("cands") or [], float)
        if c.size == 0:
            c = np.zeros((0, 3))
        if c.ndim != 2 or c.shape[1] < 3:
            raise ValueError("field %s: cands must be rows of [x, y, p] or [x, y, p, src]" % f.get("id"))
        r = np.asarray(f.get("ref") or [], float).reshape(-1, 2)
        old = list((exclude or {}).get(f["id"], [])) + [tuple(q[:2]) for q in f.get("dc") or []]
        old_idx = PointIndex(exclude_um / mpp, old) if old else None

        def shown(q):
            return old_idx is not None and old_idx.any_within(q, exclude_um / mpp)

        d = c[c[:, 2] >= thr]
        if len(d):
            d = d[nms(d[:, :2], d[:, 2], nms_um / mpp)]
        rm, dm = greedy_match(r, d[:, :2], match_um / mpp)
        for i in range(len(r)):
            row = dict(s=f["s"], x=int(r[i, 0]), y=int(r[i, 1]), field=f["id"])
            if rm[i]:
                tp_pool.append(dict(row, kind="tp"))
            elif not shown(r[i]):
                rows.append(dict(row, kind="fn"))
        for j in np.where(~dm)[0]:
            if shown(d[j, :2]):
                continue
            row = dict(s=f["s"], x=int(d[j, 0]), y=int(d[j, 1]), field=f["id"], kind="fp", p=round(float(d[j, 2]), 3))
            if d.shape[1] > 3:
                row["src"] = int(d[j, 3])
            rows.append(row)
        lo = c[c[:, 2] < neg_p]
        if len(lo):
            far = ~has_neighbour(lo[:, :2], r, neg_far_um / mpp) if len(r) else np.ones(len(lo), bool)
            for q in lo[far]:
                tn_pool.append(dict(s=f["s"], x=int(q[0]), y=int(q[1]), field=f["id"], kind="tn", p=round(float(q[2]), 3)))
    for pool in (tp_pool, tn_pool):
        if pool:
            for k in rng.choice(len(pool), size=min(controls, len(pool)), replace=False):
                rows.append(pool[int(k)])
    seen, uniq = set(), []
    for r in rows:
        r["id"] = item_id(round_id, r["s"], r["x"], r["y"])
        if r["id"] not in seen:
            seen.add(r["id"])
            uniq.append(r)
    return [uniq[i] for i in rng.permutation(len(uniq))]


def summary(rows: list[dict]) -> dict:
    return dict(Counter(r["kind"] for r in rows))


def adjudicated_reference(field_ref: dict, adj_rows: list[dict], labels: dict, rule: str = "neutral",
                          label_key: str = "l5", mpp: dict | None = None, match_um: float = 8.0) -> dict:
    """Apply adjudication answers to the field reference.

    field_ref: {field id: {"ref": [[x, y]...], "dc": [[x, y]...]}} (the reader's final marks)
    adj_rows:  private rows of one or more adjudication rounds (kind, field, x, y, id)
    labels:    id -> effective label row
    Rules: a reader-only mark answered 'not' is removed; a model-only detection answered 'eos' is added;
    a concordant positive answered 'not' is removed; a concordant negative answered 'eos' is added; any
    item answered with a don't-care becomes a don't-care point. Unanswered items change nothing.
    Returns a new dict with the same shape.
    """
    out = {k: {"ref": [list(map(int, p[:2])) for p in v.get("ref", [])], "dc": [list(map(int, p[:2])) for p in v.get("dc", [])]}
           for k, v in field_ref.items()}
    for r in adj_rows:
        fid = r.get("field")
        if fid not in out or r["id"] not in labels:
            continue
        m = map_label((labels[r["id"]] or {}).get(label_key), rule)
        if m not in ("eos", "not", "unsure"):
            continue
        ent = out[fid]
        p = [int(r["x"]), int(r["y"])]
        # an adjudicated item sits on the mark / detection it came from; `match_um` absorbs rounding
        tol = match_um / float(mpp[fid]) if mpp and fid in mpp else 2.0

        def drop(lst):
            return [q for q in lst if np.hypot(q[0] - p[0], q[1] - p[1]) > tol]

        if m == "unsure":
            ent["ref"] = drop(ent["ref"])
            ent["dc"].append(p)
        elif r["kind"] in ("fn", "tp") and m == "not":
            ent["ref"] = drop(ent["ref"])
        elif r["kind"] in ("fp", "tn") and m == "eos":
            if not any(np.hypot(q[0] - p[0], q[1] - p[1]) <= tol for q in ent["ref"]):
                ent["ref"].append(p)
    return out
