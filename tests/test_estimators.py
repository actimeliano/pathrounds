import math

import numpy as np
import pytest

from pathrounds.estimators import (audit_precision, audit_recall, field_counts, field_metrics, ht_total,
                                   stratified_bootstrap_ci, stratified_ratio)
from pathrounds.sampling import audit_sample


def population(N=6000, seed=11):
    rng = np.random.default_rng(seed)
    p = rng.beta(0.6, 1.2, N)
    y = (rng.uniform(size=N) < p ** 1.3).astype(float)
    return p, y


def draw(P, y, n, rng, missing=0.0):
    picks = audit_sample(P, n, rng)
    rows, labels = [], {}
    for k, pk in enumerate(picks):
        iid = "c%d" % pk["j"]
        rows.append(dict(id=iid, stratum=pk["stratum"], N_h=pk["N_h"], n_h=pk["n_h"], pi=pk["pi"], part="audit", p=float(P[pk["j"]])))
        if rng.uniform() >= missing:
            labels[iid] = {"l5": "eos" if y[pk["j"]] else "not"}
        else:
            labels[iid] = {"l5": "unsure"}
    return rows, labels


def test_ht_total_is_unbiased():
    P, y = population()
    rng = np.random.default_rng(0)
    est = []
    for _ in range(1500):
        picks = audit_sample(P, 200, rng)
        est.append(ht_total([y[p["j"]] for p in picks], [p["pi"] for p in picks]))
    est = np.array(est)
    truth = y.sum()
    se = est.std(ddof=1) / math.sqrt(len(est))
    assert abs(est.mean() - truth) < 4 * se
    assert abs(est.mean() - truth) / truth < 0.01


def test_precision_estimate_unbiased_on_simulated_population():
    P, y = population()
    truth = y[P >= 0.9].mean()
    rng = np.random.default_rng(1)
    est = [audit_precision(*draw(P, y, 200, rng), ["a90"], B=0).value for _ in range(1500)]
    est = np.array(est)
    se = est.std(ddof=1) / math.sqrt(len(est))
    assert abs(est.mean() - truth) < 4 * se


def test_pooled_precision_and_recall_nearly_unbiased_with_missing_answers():
    P, y = population()
    truth_prec = y[P >= 0.5].mean()
    truth_rec = y[P >= 0.5].sum() / y.sum()
    rng = np.random.default_rng(2)
    prec, rec = [], []
    for _ in range(600):
        rows, labels = draw(P, y, 240, rng, missing=0.15)
        prec.append(audit_precision(rows, labels, ["a90", "a50"], B=0).value)
        rec.append(audit_recall(rows, labels, 0.5, B=0).value)
    assert abs(np.mean(prec) - truth_prec) < 0.01
    assert abs(np.mean(rec) - truth_rec) < 0.015


def test_bootstrap_ci_covers_truth_most_of_the_time():
    P, y = population()
    truth = y[P >= 0.5].mean()
    rng = np.random.default_rng(3)
    cover = 0
    reps = 150
    for _ in range(reps):
        e = audit_precision(*draw(P, y, 240, rng), ["a90", "a50"], B=400, rng=rng)
        cover += e.ci_low <= truth <= e.ci_high
    assert cover / reps >= 0.85


def test_ratio_matches_ht_when_everything_is_decided():
    h = ["a"] * 4 + ["b"] * 2
    N = [100] * 4 + [10] * 2
    num = [1, 0, 1, 1, 0, 1]
    den = [1] * 6
    r, tn, td = stratified_ratio(h, N, num, den)
    pi = [4 / 100] * 4 + [2 / 10] * 2
    assert tn == pytest.approx(ht_total(num, pi))
    assert td == pytest.approx(110)
    assert r == pytest.approx(tn / td)
    lo, hi = stratified_bootstrap_ci(h, N, num, den, B=500)
    assert lo <= r <= hi


def test_ht_rejects_bad_probabilities():
    with pytest.raises(ValueError):
        ht_total([1], [0])


def test_strata_are_per_slide_when_h_is_given():
    rows = [dict(id="a", stratum="a90", h="S1/a90", N_h=10, n_h=1, pi=0.1, part="audit"),
            dict(id="b", stratum="a90", h="S2/a90", N_h=30, n_h=1, pi=1 / 30, part="audit")]
    labels = {"a": {"l5": "eos"}, "b": {"l5": "not"}}
    e = audit_precision(rows, labels, ["a90"], B=0)
    assert e.value == pytest.approx(10 / 40)


def test_counting_rules_change_precision():
    rows = [dict(id=str(i), stratum="a90", N_h=4, n_h=4, pi=1.0, part="audit") for i in range(4)]
    labels = {"0": {"l5": "eos"}, "1": {"l5": "gran_cell"}, "2": {"l5": "not"}, "3": {"l5": "fewgran"}}
    assert audit_precision(rows, labels, ["a90"], "neutral", B=0).value == pytest.approx(1 / 2)
    assert audit_precision(rows, labels, ["a90"], "lax", B=0).value == pytest.approx(2 / 3)
    assert audit_precision(rows, labels, ["a90"], "strict", B=0).value == pytest.approx(1 / 3)


def test_field_counts_matching_radius_and_dont_care():
    mpp = 0.25
    ref = [[100, 100], [400, 400]]
    det = [[100 + 7 / mpp, 100], [900, 900], [1300, 1300]]  # 7 um away -> match; one FP; one near a don't-care point
    c = field_counts(ref, det, mpp, match_um=8, dont_care=[[1302, 1301]])
    assert c == dict(tp=1, fn=1, fp=1)
    c2 = field_counts(ref, [[100 + 9 / mpp, 100]], mpp, match_um=8)
    assert c2 == dict(tp=0, fn=2, fp=1)


def test_field_metrics_weights_strata():
    fields = [dict(stratum="many", N_h=2, n_h=2, pi=1, tp=8, fn=2, fp=0),
              dict(stratum="many", N_h=2, n_h=2, pi=1, tp=6, fn=0, fp=2),
              dict(stratum="zero", N_h=100, n_h=1, pi=0.01, tp=0, fn=1, fp=0)]
    m = field_metrics(fields, B=0)
    # sensitivity = (14) / (14 + 2 + 100 * 1)
    assert m["sensitivity"]["value"] == pytest.approx(14 / 116, abs=1e-4)
    assert m["precision"]["value"] == pytest.approx(14 / 16, abs=1e-4)
