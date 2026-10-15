"""Small spatial helpers (numpy only): a uniform-grid point index, greedy one-to-one matching within a
radius, and non-maximum suppression. Coordinates are level-0 slide pixels unless stated otherwise."""
from __future__ import annotations

import math
from typing import Iterable

import numpy as np


class PointIndex:
    """Uniform-grid index of 2-D points supporting incremental insertion and radius queries.

    `cell` should be about the query radius; queries scan the cells that overlap the query disc.
    """

    def __init__(self, cell: float, points: Iterable | None = None):
        if not cell or cell <= 0:
            raise ValueError("cell must be positive")
        self.cell = float(cell)
        self._grid: dict[tuple[int, int], list[int]] = {}
        self._pts: list[tuple[float, float]] = []
        if points is not None:
            for p in np.asarray(points, float).reshape(-1, 2):
                self.add(p)

    def __len__(self) -> int:
        return len(self._pts)

    def _key(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self.cell), math.floor(y / self.cell))

    def add(self, p) -> int:
        x, y = float(p[0]), float(p[1])
        i = len(self._pts)
        self._pts.append((x, y))
        self._grid.setdefault(self._key(x, y), []).append(i)
        return i

    def query_radius(self, p, r: float) -> list[int]:
        """Indices of points within distance `r` (inclusive) of `p`."""
        x, y, r = float(p[0]), float(p[1]), float(r)
        x0, y0 = self._key(x - r, y - r)
        x1, y1 = self._key(x + r, y + r)
        r2, out = r * r, []
        for gx in range(x0, x1 + 1):
            for gy in range(y0, y1 + 1):
                for i in self._grid.get((gx, gy), ()):
                    px, py = self._pts[i]
                    if (px - x) ** 2 + (py - y) ** 2 <= r2:
                        out.append(i)
        return out

    def any_within(self, p, r: float) -> bool:
        return bool(self.query_radius(p, r))

    def nearest(self, p, r: float) -> tuple[float, int]:
        """(distance, index) of the nearest point within `r`; (inf, -1) when there is none."""
        best, bi = math.inf, -1
        x, y = float(p[0]), float(p[1])
        for i in self.query_radius(p, r):
            d = math.hypot(self._pts[i][0] - x, self._pts[i][1] - y)
            if d < best:
                best, bi = d, i
        return best, bi


def has_neighbour(a, b, r: float) -> np.ndarray:
    """Boolean mask over points `a`: True where some point of `b` lies within `r`."""
    a = np.asarray(a, float).reshape(-1, 2)
    b = np.asarray(b, float).reshape(-1, 2)
    if not len(a) or not len(b) or r <= 0:
        return np.zeros(len(a), bool)
    idx = PointIndex(r, b)
    return np.array([idx.any_within(p, r) for p in a], bool)


def nearest_distance(a, b, r: float) -> np.ndarray:
    """Distance from each point of `a` to its nearest point of `b`, or inf when none lies within `r`."""
    a = np.asarray(a, float).reshape(-1, 2)
    b = np.asarray(b, float).reshape(-1, 2)
    out = np.full(len(a), np.inf)
    if not len(a) or not len(b):
        return out
    idx = PointIndex(r, b)
    for k, p in enumerate(a):
        out[k] = idx.nearest(p, r)[0]
    return out


def greedy_match(ref, det, tol: float) -> tuple[np.ndarray, np.ndarray]:
    """One-to-one matching of reference points to detections, closest pairs first, within `tol`.

    Returns (ref_matched, det_matched) boolean masks. This is the matching used for field-level
    sensitivity/precision and for the adjudication builder.
    """
    ref = np.asarray(ref, float).reshape(-1, 2)
    det = np.asarray(det, float).reshape(-1, 2)
    rm, dm = np.zeros(len(ref), bool), np.zeros(len(det), bool)
    if not len(ref) or not len(det):
        return rm, dm
    idx = PointIndex(tol, det)
    pairs = []
    for i, p in enumerate(ref):
        for j in idx.query_radius(p, tol):
            pairs.append((float(np.hypot(*(det[j] - p))), i, j))
    for _, i, j in sorted(pairs):
        if not rm[i] and not dm[j]:
            rm[i] = dm[j] = True
    return rm, dm


def nms(points, scores, r: float) -> np.ndarray:
    """Keep-mask after non-maximum suppression: a point is dropped when a kept point with a score at
    least as high lies within `r`."""
    pts = np.asarray(points, float).reshape(-1, 2)
    sc = np.asarray(scores, float).reshape(-1)
    keep = np.ones(len(pts), bool)
    if not len(pts):
        return keep
    idx = PointIndex(r, pts)
    for i in np.argsort(-sc, kind="stable"):
        if not keep[i]:
            continue
        for j in idx.query_radius(pts[i], r):
            if j != i and sc[j] <= sc[i]:
                keep[j] = False
    return keep
