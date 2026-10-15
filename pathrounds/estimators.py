"""Design-based estimators for audit samples and exhaustive fields.

Notation: a stratified sample without replacement; stratum h has N_h units in the frame and n_h sampled,
so each sampled unit has inclusion probability pi = n_h / N_h and Horvitz-Thompson weight 1 / pi.

* `ht_total` - HT estimator of a population total, unbiased under the design.
* `stratified_ratio` - ratio of two estimated totals, e.g.
      precision = total(true positives among detections) / total(detections)
      recall    = total(true positives with score >= t)   / total(true positives)
  Units whose decision does not count (don't-care, undone, not yet answered) are treated as missing at
  random inside their stratum: each stratum's total is estimated as N_h x (mean over its decided units).
  With every unit decided this is exactly the ratio of HT totals.
* `stratified_bootstrap_ci` - percentile CI, resampling units with replacement inside each stratum
  (vectorised).

Active-learning picks have no inclusion probability and must never enter these estimators.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Callable, Iterable

import numpy as np

from .rules import positive
from .spatial import greedy_match, has_neighbour


def ht_total(y, pi) -> float:
    """Horvitz-Thompson estimate of sum(y) over the population."""
    y = np.asarray(y, float)
    pi = np.asarray(pi, float)
    if np.any(pi <= 0) or np.any(pi > 1):
        raise ValueError("inclusion probabilities must be in (0, 1]")
    return float(np.sum(y / pi))


def _strata_arrays(h, N_h):
    h = np.asarray(h)
    labels, inv = np.unique(h, return_inverse=True)
    N = np.zeros(len(labels))
    for k in range(len(labels)):
        vals = np.asarray(N_h, float)[inv == k]
        N[k] = vals[0]
        if np.any(vals != vals[0]):
            raise ValueError("units of one stratum disagree on N_h")
    return labels, inv, N


def _ratio_from(inv, N, num, den, dec):
    tot_num = tot_den = 0.0
    for k in range(len(N)):
        m = (inv == k) & dec
        c = int(m.sum())
        if c == 0:
            continue
        tot_num += N[k] * float(num[m].sum()) / c
        tot_den += N[k] * float(den[m].sum()) / c
    return tot_num / tot_den if tot_den > 0 else math.nan, tot_num, tot_den


def stratified_ratio(h, N_h, num, den, decided=None) -> tuple[float, float, float]:
    """(ratio, estimated numerator total, estimated denominator total). See module docstring."""
    num = np.asarray(num, float)
    den = np.asarray(den, float)
    dec = np.ones(len(num), bool) if decided is None else np.asarray(decided, bool)
    labels, inv, N = _strata_arrays(h, N_h)
    return _ratio_from(inv, N, np.where(dec, num, 0.0), np.where(dec, den, 0.0), dec)


def stratified_bootstrap_ci(h, N_h, num, den, decided=None, B: int = 2000, alpha: float = 0.05,
                            rng: np.random.Generator | None = None) -> tuple[float, float]:
    """Percentile bootstrap CI for `stratified_ratio`, resampling within strata."""
    rng = rng or np.random.default_rng(0)
    num = np.asarray(num, float)
    den = np.asarray(den, float)
    dec = np.ones(len(num), bool) if decided is None else np.asarray(decided, bool)
    labels, inv, N = _strata_arrays(h, N_h)
    tn = np.zeros(B)
    td = np.zeros(B)
    for k in range(len(N)):
        members = np.where(inv == k)[0]
        n = len(members)
        if n == 0:
            continue
        draw = members[rng.integers(0, n, size=(B, n))]
        d = dec[draw]
        c = d.sum(1)
        sn = np.where(d, num[draw], 0.0).sum(1)
        sd = np.where(d, den[draw], 0.0).sum(1)
        ok = c > 0
        tn[ok] += N[k] * sn[ok] / c[ok]
        td[ok] += N[k] * sd[ok] / c[ok]
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.where(td > 0, tn / td, np.nan)
    r = r[~np.isnan(r)]
    if not len(r):
        return math.nan, math.nan
    return float(np.quantile(r, alpha / 2)), float(np.quantile(r, 1 - alpha / 2))


@dataclass
class Estimate:
    name: str
    value: float
    ci_low: float
    ci_high: float
    n_sampled: int
    n_decided: int
    numerator_total: float
    denominator_total: float

    def as_dict(self) -> dict:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, float):
                d[k] = None if math.isnan(v) else round(v, 4)
        return d


def _estimate(name, h, N_h, num, den, dec, B, rng, alpha=0.05) -> Estimate:
    val, tn, td = stratified_ratio(h, N_h, num, den, dec)
    lo, hi = stratified_bootstrap_ci(h, N_h, num, den, dec, B=B, alpha=alpha, rng=rng) if B else (math.nan, math.nan)
    return Estimate(name, val, lo, hi, int(len(num)), int(np.asarray(dec, bool).sum()), tn, td)


def _h(r) -> str:
    """Design stratum of a unit: 'h' when present (e.g. '<slide>/<stratum>'), else 'stratum'."""
    return str(r.get("h") or r["stratum"])


def _N_h(r) -> float:
    if r.get("N_h") is not None:
        return float(r["N_h"])
    if r.get("pi") and r.get("n_h"):
        return float(r["n_h"]) / float(r["pi"])
    raise ValueError("audit row %s has neither N_h nor (n_h, pi)" % r.get("id"))


def audit_precision(rows: Iterable[dict], labels: dict, strata: Iterable[str], rule: str = "neutral",
                    B: int = 2000, rng: np.random.Generator | None = None, label_key: str = "l5") -> Estimate:
    """Precision of the detections that make up `strata` (e.g. ['a90'] = candidates with score >= 0.9).

    `rows`: private audit rows (part == 'audit', with stratum, design stratum h, N_h / pi). `labels`: id -> effective label row
    (`rules.effective_labels`), raw label read from `label_key` and mapped with `rule`.
    """
    want = set(strata)
    sel = [r for r in rows if r.get("part", "audit") == "audit" and r.get("stratum") in want]
    v = np.array([positive((labels.get(r["id"]) or {}).get(label_key), rule) for r in sel], float)
    dec = ~np.isnan(v)
    num = np.where(dec, v, 0.0)
    den = dec.astype(float)
    return _estimate("precision[%s]" % "+".join(sorted(want)), [_h(r) for r in sel], [_N_h(r) for r in sel],
                     num, den, dec, B, rng)


def audit_recall(rows: Iterable[dict], labels: dict, threshold: float, rule: str = "neutral", B: int = 2000,
                 rng: np.random.Generator | None = None, label_key: str = "l5", score_key: str = "p") -> Estimate:
    """Recall at `threshold` over the whole candidate pool covered by the audit strata:
    share of the true positives whose model score is >= threshold."""
    sel = [r for r in rows if r.get("part", "audit") == "audit"]
    v = np.array([positive((labels.get(r["id"]) or {}).get(label_key), rule) for r in sel], float)
    dec = ~np.isnan(v)
    above = np.array([float(r.get(score_key, math.nan)) >= threshold for r in sel], float)
    num = np.where(dec, v * above, 0.0)
    den = np.where(dec, v, 0.0)
    return _estimate("recall@%g" % threshold, [_h(r) for r in sel], [_N_h(r) for r in sel], num, den, dec, B, rng)


def field_counts(ref, det, mpp: float, match_um: float = 8.0, dont_care=None) -> dict:
    """Cell-level counts in one exhaustive field. Detections within `match_um` of a don't-care point are
    ignored (unless matched to a reference point); don't-care points are not part of the reference."""
    ref = np.asarray(ref, float).reshape(-1, 2)
    det = np.asarray(det, float).reshape(-1, 2)
    tol = match_um / mpp
    rm, dm = greedy_match(ref, det, tol)
    fp_mask = ~dm
    if dont_care is not None and len(np.asarray(dont_care).reshape(-1)):
        fp_mask &= ~has_neighbour(det, np.asarray(dont_care, float).reshape(-1, 2), tol)
    tp = int(rm.sum())
    return dict(tp=tp, fn=int(len(ref) - tp), fp=int(fp_mask.sum()))


def field_metrics(fields: Iterable[dict], B: int = 2000, rng: np.random.Generator | None = None) -> dict:
    """Sensitivity and precision from exhaustive fields with inclusion probabilities.

    Each field dict: {stratum, N_h (or n_h + pi), tp, fn, fp, decided (bool)}.
    """
    fl = list(fields)
    h = [_h(f) for f in fl]
    N = [_N_h(f) for f in fl]
    dec = np.array([bool(f.get("decided", True)) for f in fl], bool)
    tp = np.array([f.get("tp", 0) for f in fl], float)
    fn = np.array([f.get("fn", 0) for f in fl], float)
    fp = np.array([f.get("fp", 0) for f in fl], float)
    sens = _estimate("sensitivity", h, N, tp, tp + fn, dec, B, rng)
    prec = _estimate("precision", h, N, tp, tp + fp, dec, B, rng)
    return {"sensitivity": sens.as_dict(), "precision": prec.as_dict(), "fields": int(dec.sum()),
            "tp": int(tp[dec].sum()), "fn": int(fn[dec].sum()), "fp": int(fp[dec].sum())}


def custom_ratio(name: str, units: Iterable[dict], num: Callable[[dict], float], den: Callable[[dict], float],
                 decided: Callable[[dict], bool] = lambda u: True, B: int = 2000, rng=None) -> Estimate:
    """Any ratio of totals over stratified units, e.g. a prevalence."""
    us = list(units)
    return _estimate(name, [_h(u) for u in us], [_N_h(u) for u in us], np.array([num(u) for u in us], float),
                     np.array([den(u) for u in us], float), np.array([decided(u) for u in us], bool), B, rng)
