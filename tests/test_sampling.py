import numpy as np
import pytest

from pathrounds.sampling import (AUDIT_BINS, active_sample, audit_sample, field_sample, parse_alloc, rank_sample,
                                 stratify_counts)


def test_audit_inclusion_probabilities_are_exact():
    rng = np.random.default_rng(1)
    P = rng.uniform(size=2000)
    picks = audit_sample(P, 100, rng)
    for name, lo, hi, frac in AUDIT_BINS:
        N_h = int(((P >= lo) & (P < hi)).sum())
        rows = [p for p in picks if p["stratum"] == name]
        assert len(rows) == int(round(100 * frac))
        assert all(r["N_h"] == N_h and r["n_h"] == len(rows) for r in rows)
        assert all(abs(r["pi"] - len(rows) / N_h) < 1e-12 for r in rows)
        assert all(lo <= P[r["j"]] < hi for r in rows)
    assert len({p["j"] for p in picks}) == len(picks)  # without replacement


def test_audit_empirical_inclusion_frequency_matches_pi():
    P = np.linspace(0, 1, 400, endpoint=False)
    reps, hits, pis = 3000, np.zeros(400), np.zeros(400)
    rng = np.random.default_rng(7)
    for _ in range(reps):
        for p in audit_sample(P, 40, rng):
            hits[p["j"]] += 1
            pis[p["j"]] = p["pi"]
    freq = hits / reps
    # every unit's frequency is within 5 binomial standard errors of its design probability
    se = np.sqrt(pis * (1 - pis) / reps)
    assert np.all(np.abs(freq - pis) <= 5 * se + 1e-9)
    # and units within a stratum are treated alike
    a90 = (P >= 0.9)
    assert np.allclose(pis[a90], pis[a90][0])


def test_audit_exclusion_removes_units_from_the_frame():
    rng = np.random.default_rng(2)
    P = np.full(100, 0.95)
    excl = set(range(50))
    picks = audit_sample(P, 10, rng, exclude=excl)
    assert all(p["j"] >= 50 for p in picks)
    assert all(p["N_h"] == 50 for p in picks)


def test_active_sample_spacing_and_uniqueness():
    rng = np.random.default_rng(3)
    xy = rng.uniform(0, 2000, size=(800, 2))
    P, U = rng.uniform(size=800), rng.uniform(0, 0.3, size=800)
    taken = {0, 1, 2}
    picks = active_sample(xy, P, U, 60, rng, min_dist=40, exclude={3, 4}, taken=taken)
    js = [p["j"] for p in picks]
    assert len(js) == len(set(js)) and not (set(js) & {0, 1, 2, 3, 4})
    pts = xy[js + sorted(taken)]
    d = np.hypot(pts[:, None, 0] - pts[None, :, 0], pts[:, None, 1] - pts[None, :, 1])
    np.fill_diagonal(d, np.inf)
    assert d.min() >= 40
    assert all(p["stratum"].startswith("al:") for p in picks)
    assert 50 <= len(picks) <= 60


def test_rank_sample_strata_shares():
    rng = np.random.default_rng(4)
    prior = np.arange(1000, dtype=float)
    picks = rank_sample(prior, np.zeros((1000, 2)), 100, rng)
    top = [p for p in picks if p["stratum"] == "top"]
    assert len(top) == 45 and all(p["j"] >= 900 for p in top)
    assert all(p["j"] < 500 for p in picks if p["stratum"] == "low")


def test_field_strata_and_allocation():
    counts = [0] * 20 + [1, 2] * 10 + [9] * 5
    strata, hi = stratify_counts(counts)
    assert hi == 3 and len(strata["zero"]) == 20 and len(strata["some"]) == 20 and len(strata["many"]) == 5
    rng = np.random.default_rng(0)
    picks = field_sample(strata, parse_alloc("many:3,some:3,zero:2"), rng)
    by = {h: [p for p in picks if p["stratum"] == h] for h in strata}
    assert [len(by[h]) for h in ("zero", "some", "many")] == [2, 3, 3]
    assert by["many"][0]["pi"] == pytest.approx(3 / 5)


def test_parse_alloc():
    assert parse_alloc("many:3, some:1") == {"many": 3, "some": 1}
