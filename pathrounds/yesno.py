"""Yes/no rounds: one question per crop ("is this a keratinocyte?", "does this line follow the surface?").

Point items come from any proposal source (nuclei, erythrocytes, tissue-class tokens). Line items are
points sampled along proposed lines; the line itself travels with the item as a vector (`line`, clipped to
the neighbourhood of the crop) so the page can draw it over the image and the reader can redraw it in
place. Line items are shown at 2x (`sc`), like the tissue-class questions.
"""
from __future__ import annotations

import numpy as np

LINE_KINDS = ("surf", "bm", "bz")


def along(p, step: float) -> list:
    """Points every `step` pixels along polyline `p` (first one at step / 2)."""
    p = np.asarray(p, float).reshape(-1, 2)
    if len(p) < 2:
        return []
    seg = np.hypot(*np.diff(p, axis=0).T)
    cum = np.r_[0, np.cumsum(seg)]
    out = []
    for d in np.arange(step / 2, cum[-1], step):
        i = int(np.searchsorted(cum, d) - 1)
        i = min(max(i, 0), len(seg) - 1)
        t = (d - cum[i]) / max(seg[i], 1e-9)
        out.append(p[i] + (p[i + 1] - p[i]) * t)
    return out


def densify(p, step: float) -> np.ndarray:
    """Insert vertices so that no segment is longer than `step` (long straight runs would otherwise have
    no vertex inside a crop)."""
    p = np.asarray(p, float).reshape(-1, 2)
    if len(p) < 2 or step <= 0:
        return p
    out = [p[0]]
    for a, b in zip(p[:-1], p[1:]):
        n = int(np.ceil(np.hypot(*(b - a)) / step))
        for k in range(1, n):
            out.append(a + (b - a) * k / n)
        out.append(b)
    return np.asarray(out)


def clip_line(p, cx: float, cy: float, half: float, margin: float = 1.3):
    """The run of polyline `p` that passes nearest to (cx, cy) among the vertices within `half * margin`
    of the centre (box distance), extended by one vertex at each end so it leaves the view cleanly.
    Returns integer [[x, y], ...] or None when fewer than two vertices are near."""
    p = np.asarray(p, float).reshape(-1, 2)
    if len(p) < 2:
        return None
    p = densify(p, half / 3)
    lim = half * margin
    keep = (np.abs(p[:, 0] - cx) <= lim) & (np.abs(p[:, 1] - cy) <= lim)
    if keep.sum() < 2:
        return None
    idx = np.where(keep)[0]
    runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
    best = min(runs, key=lambda r: float(np.min(np.hypot(p[r, 0] - cx, p[r, 1] - cy))))
    lo, hi = max(0, best[0] - 1), min(len(p), best[-1] + 2)
    if hi - lo < 2:
        return None
    return [[int(round(x)), int(round(y))] for x, y in p[lo:hi]]


def item_id(round_id: str, q: str, slide: str, x, y) -> str:
    return "%s-%s-%s-%d-%d" % (round_id, q, slide.replace("-", ""), int(x), int(y))


def build_yesno(rng: np.random.Generator, round_id: str, lines: list | None = None, points: list | None = None,
                n_lines: dict | None = None, step_um: float = 120.0, mpp: dict | None = None, crop: int = 288,
                line_scale: int = 2, context: int = 2) -> list[dict]:
    """Rows for a yes/no round (shuffled, ids unique).

    lines:  [{s, k in surf|bm|bz, p: [[x, y]...], region?}] proposed lines
    points: [{s, x, y, q, src?, sc?}] point questions (q is any key; the page knows kerat, rbc, lp and
            takes other questions' text from manifest.questions)
    n_lines: {kind: how many line items}; candidates are taken every `step_um` along each line
    mpp:    {slide: micrometres per pixel}
    """
    mpp = mpp or {}
    n_lines = n_lines or {}
    rows: list[dict] = []
    cand: dict = {k: [] for k in LINE_KINDS}
    for li, l in enumerate(lines or []):
        k = l.get("k")
        if k not in cand or len(l.get("p") or []) < 2:
            continue
        m = float(mpp.get(l["s"], 0.25))
        for q in along(l["p"], step_um / m):
            cand[k].append(dict(s=l["s"], x=int(q[0]), y=int(q[1]), q="line", lk=k, li=li,
                                region=l.get("region"), src=l.get("src", "line-proposal"), sc=line_scale))
    for k in LINE_KINDS:
        c = cand[k]
        rows += [c[i] for i in rng.permutation(len(c))[: int(n_lines.get(k, 0))]]
    for pt in points or []:
        r = dict(s=pt["s"], x=int(pt["x"]), y=int(pt["y"]), q=str(pt["q"]), src=pt.get("src", "proposal"))
        if pt.get("sc", 1) != 1:
            r["sc"] = int(pt["sc"])
        if pt.get("region") is not None:
            r["region"] = pt["region"]
        rows.append(r)
    out = []
    for r in rows:
        r["id"] = item_id(round_id, r["q"], r["s"], r["x"], r["y"])
        if r["q"] == "line":
            half = crop * context * r.get("sc", 1) / 2
            r["line"] = clip_line((lines or [])[r["li"]]["p"], r["x"], r["y"], half)
            if not r["line"]:
                continue
        out.append(r)
    seen, uniq = set(), []
    for r in out:
        if r["id"] not in seen:
            seen.add(r["id"])
            uniq.append(r)
    return [uniq[i] for i in rng.permutation(len(uniq))]
