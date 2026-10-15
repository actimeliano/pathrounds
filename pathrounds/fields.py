"""Exhaustive-field series: square fields (default 128 um) in which the reader marks EVERY positive cell,
blind to the model, then takes a second look with the model's detections shown.

The tissue of each slide is tiled into non-overlapping fields; fields are stratified by how many current
model detections they hold (zero / some / many) and a fixed number per stratum is drawn at random, so each
field's inclusion probability is known and cell-level sensitivity / precision can be estimated without
bias (`estimators.field_metrics`).
"""
from __future__ import annotations

import numpy as np
from PIL import Image

from .sampling import field_sample, stratify_counts


def tissue_mask(thumb: Image.Image) -> np.ndarray:
    """Boolean tissue mask of a thumbnail: Otsu threshold on HSV-like saturation, background (>= 245) off."""
    a = np.asarray(thumb.convert("RGB")).astype(np.float32)
    mx, mn = a.max(2), a.min(2)
    sat = (mx - mn) / np.maximum(mx, 1)
    v = sat[sat > 0.02]
    if v.size < 100:
        return sat > 0.1
    hist, edges = np.histogram(v, bins=64)
    w = np.cumsum(hist)
    m = np.cumsum(hist * edges[:-1])
    best, thr = -1.0, 0.1
    for i in range(1, 63):
        w0, w1 = w[i], w[-1] - w[i]
        if w0 == 0 or w1 == 0:
            continue
        mu0, mu1 = m[i] / w0, (m[-1] - m[i]) / w1
        b = w0 * w1 * (mu0 - mu1) ** 2
        if b > best:
            best, thr = b, edges[i]
    return (sat > max(thr, 0.06)) & (mx < 245)


def tile_fields(mask: np.ndarray, slide_w: int, slide_h: int, W: int, min_tissue: float = 0.75) -> list[tuple[int, int]]:
    """Top-left corners (level 0) of W x W tiles whose thumbnail footprint is >= min_tissue tissue."""
    th, tw = mask.shape
    sx, sy = tw / slide_w, th / slide_h
    out = []
    for y0 in range(0, slide_h - W, W):
        for x0 in range(0, slide_w - W, W):
            ya, xa = int(y0 * sy), int(x0 * sx)
            m = mask[ya: max(ya + 1, int((y0 + W) * sy)), xa: max(xa + 1, int((x0 + W) * sx))]
            if m.size and m.mean() >= min_tissue:
                out.append((x0, y0))
    return out


def points_in(pts: np.ndarray, x0: int, y0: int, W: int) -> np.ndarray:
    pts = np.asarray(pts, float)
    if pts.size == 0:
        return np.zeros(0, bool)
    pts = pts.reshape(len(pts), -1)
    return (pts[:, 0] >= x0) & (pts[:, 0] < x0 + W) & (pts[:, 1] >= y0) & (pts[:, 1] < y0 + W)


def plan_fields(slide_id: str, mask: np.ndarray, slide_w: int, slide_h: int, mpp: float, detections, rng: np.random.Generator,
                alloc: dict, round_id: str = "f1", um: float = 128.0, min_tissue: float = 0.75) -> tuple[list, list, dict]:
    """Choose fields on one slide. detections: [[x, y, p], ...] (the model's points shipped to the page).

    Returns (public items without img, private rows with stratum/N_h/n_h/pi, info)."""
    W = int(round(um / mpp))
    det = np.asarray(detections or [], float)
    if det.size == 0:
        det = np.zeros((0, 3))
    tiles = tile_fields(mask, slide_w, slide_h, W, min_tissue)
    if not tiles:
        return [], [], {"tiles": 0}
    counts = [int(points_in(det, x0, y0, W).sum()) for x0, y0 in tiles]
    strata, hi = stratify_counts(counts)
    pub, full = [], []
    for pick in field_sample(strata, alloc, rng):
        x0, y0 = tiles[pick["j"]]
        inside = points_in(det, x0, y0, W)
        fid = "%s-%s-%d-%d" % (round_id, slide_id.replace("-", ""), x0, y0)
        model = [[int(p[0]), int(p[1]), round(float(p[2]), 3)] for p in det[inside]]
        pub.append(dict(id=fid, s=slide_id, x0=int(x0), y0=int(y0), w=W, h=W, model=model))
        full.append(dict(id=fid, s=slide_id, x0=int(x0), y0=int(y0), w=W, stratum=pick["stratum"], N_h=pick["N_h"],
                         n_h=pick["n_h"], pi=pick["pi"], model_count=counts[pick["j"]], hi_thr=hi))
    return pub, full, {"tiles": len(tiles), "strata": {h: len(v) for h, v in strata.items()}, "hi": hi}
