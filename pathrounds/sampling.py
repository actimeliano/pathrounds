"""Sampling designs for review rounds.

* `audit_sample`  - stratified simple random sampling by model score, WITHOUT replacement inside each
  stratum, so every candidate of stratum h has inclusion probability pi = n_h / N_h. These items feed the
  Horvitz-Thompson estimators in `pathrounds.estimators` (unbiased pool-level precision / recall).
* `active_sample` - active-learning picks around the decision boundary (ensemble spread), plus diverse,
  top-scoring, above- and below-threshold picks. Useful for training; NOT usable for estimation (no pi).
* `rank_sample`   - first round before any model exists: strata by the rank of a prior score
  (top 10 %, 10-50 %, bottom 50 %), random inside strata.
* `field_sample`  - exhaustive fields: strata of tiles by model-detection count, fixed allocation, pi kept.

All pickers can enforce a minimum spacing between picked points (avoid near-duplicate crops) and skip
excluded candidates (e.g. anything within a few micrometres of an item already published).
"""
from __future__ import annotations

from typing import Iterable, Sequence

import numpy as np

from .spatial import PointIndex

# (name, lower score, upper score, share of the audit sample); upper bound exclusive.
AUDIT_BINS: tuple = (("a90", 0.9, 1.01, 0.30), ("a50", 0.5, 0.9, 0.30), ("a20", 0.2, 0.5, 0.20), ("a00", -1.0, 0.2, 0.20))
# (pool, share of the active-learning sample)
AL_POLICY: tuple = (("band", 0.35), ("diverse", 0.20), ("top", 0.15), ("above", 0.15), ("below", 0.15))
# (rank stratum, share) for score-free first rounds
RANK_POLICY: tuple = (("top", 0.45), ("mid", 0.35), ("low", 0.20))


def _round(x: float) -> int:
    return int(round(x))


def audit_sample(scores, n: int, rng: np.random.Generator, bins: Sequence = AUDIT_BINS, exclude: Iterable[int] = ()) -> list[dict]:
    """Stratified random sample of about `n` candidates by model score.

    Returns dicts {j, stratum, N_h, n_h, pi}; `j` indexes `scores`. Excluded candidates are removed from
    the frame before stratum sizes are counted, so pi stays exact for the frame that was sampled.
    """
    P = np.asarray(scores, float).reshape(-1)
    ok = np.ones(len(P), bool)
    ex = np.fromiter((int(j) for j in exclude), int) if not isinstance(exclude, np.ndarray) else exclude.astype(int)
    if len(ex):
        ok[ex[(ex >= 0) & (ex < len(P))]] = False
    out = []
    for name, lo, hi, frac in bins:
        idx = np.where(ok & (P >= lo) & (P < hi))[0]
        k = min(len(idx), _round(n * frac))
        if k <= 0:
            continue
        for j in rng.choice(idx, size=k, replace=False):
            out.append(dict(j=int(j), stratum=name, N_h=int(len(idx)), n_h=int(k), pi=k / len(idx)))
    return out


def _spaced_pick(pool, k: int, xy: np.ndarray, index: PointIndex | None, min_dist: float, chosen: set) -> list[int]:
    out = []
    for j in pool:
        if k <= 0:
            break
        j = int(j)
        if j in chosen:
            continue
        if index is not None and min_dist > 0 and index.any_within(xy[j], min_dist):
            continue
        if index is not None:
            index.add(xy[j])
        chosen.add(j)
        out.append(j)
        k -= 1
    return out


def active_sample(xy, P, U, n: int, rng: np.random.Generator, min_dist: float = 0.0, exclude: Iterable[int] = (),
                  taken: Iterable[int] = (), thr: float = 0.5, policy: Sequence = AL_POLICY) -> list[dict]:
    """Active-learning picks for one slide from model mean `P` and ensemble spread `U`.

    Pools: band (high spread near `thr`), diverse (uniform), top (highest P), above / below `thr`.
    `min_dist` (pixels) is enforced between all picks and the `taken` items. Returns {j, stratum: 'al:<pool>'}.
    """
    xy = np.asarray(xy, float).reshape(-1, 2)
    P = np.asarray(P, float).reshape(-1)
    U = np.asarray(U, float).reshape(-1)
    excl = set(int(j) for j in exclude)
    taken = set(int(j) for j in taken)
    idx = np.array([j for j in range(len(P)) if j not in excl and j not in taken], int)
    if not len(idx) or n <= 0:
        return []
    p, u = P[idx], U[idx]
    cap = max(50, n * 4)
    pools = {
        "band": idx[np.argsort(-(u - 2.0 * np.abs(p - thr)), kind="stable")][:cap],
        "diverse": rng.permutation(idx),
        "top": idx[np.argsort(-p, kind="stable")][:cap],
        "above": rng.permutation(idx[p >= thr]),
        "below": rng.permutation(idx[p < thr]),
    }
    index = PointIndex(max(min_dist, 1.0), xy[list(taken)] if taken else None) if min_dist > 0 else None
    chosen: set = set()
    out = []
    for name, frac in policy:
        pool = pools[name] if name in ("diverse", "above", "below") else rng.permutation(pools[name])
        for j in _spaced_pick(pool, _round(n * frac), xy, index, min_dist, chosen):
            out.append(dict(j=j, stratum="al:" + name))
    return out


def rank_sample(prior, xy, n: int, rng: np.random.Generator, min_dist: float = 0.0, exclude: Iterable[int] = (),
                policy: Sequence = RANK_POLICY) -> list[dict]:
    """Score-free round: strata by the rank of `prior` (top 10 %, 10-50 %, low 50 %), random inside each,
    shares from `policy`. With a constant prior this is a simple random sample."""
    sc = np.asarray(prior, float).reshape(-1)
    xy = np.asarray(xy, float).reshape(-1, 2)
    excl = set(int(j) for j in exclude)
    order = np.array([j for j in np.argsort(-sc, kind="stable") if int(j) not in excl], int)
    N = len(order)
    if not N or n <= 0:
        return []
    strata = {"top": order[: max(1, int(0.10 * N))], "mid": order[int(0.10 * N): int(0.50 * N)], "low": order[int(0.50 * N):]}
    index = PointIndex(max(min_dist, 1.0)) if min_dist > 0 else None
    chosen: set = set()
    out = []
    for name, frac in policy:
        pool = strata[name].copy()
        rng.shuffle(pool)
        for j in _spaced_pick(pool, _round(n * frac), xy, index, min_dist, chosen):
            out.append(dict(j=j, stratum=name))
    return out


def stratify_counts(counts, hi_quantile: float = 0.8, hi_min: int = 3) -> tuple[dict, int]:
    """Strata of tiles by detection count: zero / some (< hi) / many (>= hi), hi = max(hi_min, q80 of the
    positive counts). Returns ({stratum: [tile indices]}, hi)."""
    cnt = np.asarray(counts, int).reshape(-1)
    pos = cnt[cnt > 0]
    hi = max(hi_min, int(np.quantile(pos, hi_quantile))) if len(pos) else hi_min
    strata = {"zero": [int(i) for i in np.where(cnt == 0)[0]],
              "some": [int(i) for i in np.where((cnt > 0) & (cnt < hi))[0]],
              "many": [int(i) for i in np.where(cnt >= hi)[0]]}
    return strata, hi


def field_sample(strata: dict, alloc: dict, rng: np.random.Generator) -> list[dict]:
    """Fixed allocation per stratum, simple random without replacement; pi = n_h / N_h."""
    out = []
    for h, idxs in strata.items():
        k = min(int(alloc.get(h, 0)), len(idxs))
        if k <= 0:
            continue
        for i in rng.choice(np.asarray(idxs, int), size=k, replace=False):
            out.append(dict(j=int(i), stratum=h, N_h=len(idxs), n_h=k, pi=k / len(idxs)))
    return out


def parse_alloc(text: str) -> dict:
    """'many:3,some:3,zero:2' -> {'many': 3, 'some': 3, 'zero': 2}"""
    out = {}
    for part in filter(None, (p.strip() for p in str(text).split(","))):
        k, v = part.split(":")
        out[k.strip()] = int(v)
    return out
