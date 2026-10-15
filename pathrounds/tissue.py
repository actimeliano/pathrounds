"""Tissue regions (~1 mm) for drawing the epithelium lines, tapping tissue classes and grading.

One region per slide centred on the model's densest high-power field ('peak'), plus `extra` regions
centred on random detections far from the peak in the slides with most detections ('random').
"""
from __future__ import annotations

import numpy as np


def plan_regions(slides: list[dict], preds: dict, rng: np.random.Generator, round_id: str = "t1", size_um: float = 1000.0,
                 ds: int = 2, extra: int = 6, far_um: float = 1500.0) -> list[dict]:
    """slides: [{id, w, h, mpp}]; preds: {slide id: {"points": [[x, y, p]...], "peak": {x, y, count}}}.
    Returns region items (without img): {id, s, x0, y0, w, h, ds, why, model}."""
    regs = []
    for s in slides:
        pr = preds.get(s["id"]) or {}
        pk = pr.get("peak03") or pr.get("peak")
        if pk and pk.get("count"):
            regs.append((s, pk["x"], pk["y"], "peak"))
    by_n = sorted([s for s in slides if preds.get(s["id"])], key=lambda s: -len(preds[s["id"]].get("points", [])))
    for s in by_n[:extra]:
        pr = preds[s["id"]]
        pts = np.asarray(pr.get("points") or [], float)
        pk = pr.get("peak03") or pr.get("peak")
        if not len(pts) or not pk:
            continue
        pts = pts[:, :2]
        far = pts[np.hypot(pts[:, 0] - pk["x"], pts[:, 1] - pk["y"]) * s["mpp"] > far_um]
        if len(far):
            q = far[rng.integers(len(far))]
            regs.append((s, q[0], q[1], "random"))
    items = []
    for s, cx, cy, why in regs:
        w = int(round(size_um / s["mpp"]))
        w -= w % ds
        x0 = int(min(max(cx - w // 2, 0), max(0, s["w"] - w)))
        y0 = int(min(max(cy - w // 2, 0), max(0, s["h"] - w)))
        rid = "%s-%s-%d-%d" % (round_id, s["id"].replace("-", ""), x0, y0)
        pts = [[int(p[0]), int(p[1])] for p in (preds.get(s["id"]) or {}).get("points", []) if x0 <= p[0] < x0 + w and y0 <= p[1] < y0 + w]
        items.append(dict(id=rid, s=s["id"], x0=x0, y0=y0, w=w, h=w, ds=ds, why=why, model=pts))
    order = rng.permutation(len(items))
    return [items[i] for i in order]
