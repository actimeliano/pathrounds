import numpy as np
import pytest

from pathrounds.adjudication import adjudicated_reference, build_adjudication, summary

MPP = 0.25  # um / px -> 8 um = 32 px


def field(**kw):
    f = dict(id="f1-S01-0-0", s="S-01", mpp=MPP, ref=[], cands=[])
    f.update(kw)
    return f


def test_kinds_and_matching_radius():
    ref = [[100, 100], [500, 500], [900, 900]]
    cands = [[100 + 28, 100, 0.9],        # 7 um from a mark -> concordant
             [500 + 36, 500, 0.8],        # 9 um -> not matched: mark is reader-only, detection model-only
             [1500, 1500, 0.7],           # model-only
             [3000, 3000, 0.05],          # low score, far from marks -> negative control
             [905, 905, 0.1]]             # low score near a mark -> not a negative control
    rows = build_adjudication([field(ref=ref, cands=cands)], np.random.default_rng(0), "d1", thr=0.5, controls=10)
    kinds = summary(rows)
    assert kinds == {"tp": 1, "fn": 2, "fp": 2, "tn": 1}
    fp = {(r["x"], r["y"]) for r in rows if r["kind"] == "fp"}
    assert fp == {(536, 500), (1500, 1500)}
    fn = {(r["x"], r["y"]) for r in rows if r["kind"] == "fn"}
    assert fn == {(500, 500), (900, 900)}
    assert len({r["id"] for r in rows}) == len(rows)
    assert all(r["id"].startswith("d1-S01-") for r in rows)


def test_nms_merges_close_detections():
    cands = [[1000, 1000, 0.9], [1010, 1000, 0.8], [2000, 2000, 0.95]]  # 10 px = 2.5 um apart
    rows = build_adjudication([field(cands=cands)], np.random.default_rng(0), "d1", controls=0)
    assert sorted((r["x"], r["y"]) for r in rows) == [(1000, 1000), (2000, 2000)]


def test_controls_are_sampled_and_capped():
    ref = [[i * 100, 0] for i in range(50)]
    cands = [[i * 100, 0, 0.9] for i in range(50)] + [[i * 100, 5000, 0.01] for i in range(50)]
    rows = build_adjudication([field(ref=ref, cands=cands)], np.random.default_rng(1), "d2", controls=7)
    assert summary(rows) == {"tp": 7, "tn": 7}


def test_exclusion_of_points_already_shown():
    ref = [[100, 100]]
    cands = [[2000, 2000, 0.9]]
    ex = {"f1-S01-0-0": [(101, 101), (2001, 2002)]}
    rows = build_adjudication([field(ref=ref, cands=cands)], np.random.default_rng(0), "d3", exclude=ex)
    assert rows == []


def test_shuffled_and_reproducible():
    ref = [[i * 50, 0] for i in range(20)]
    a = build_adjudication([field(ref=ref)], np.random.default_rng(5), "d1")
    b = build_adjudication([field(ref=ref)], np.random.default_rng(5), "d1")
    assert [r["id"] for r in a] == [r["id"] for r in b]
    assert [r["x"] for r in a] != sorted(r["x"] for r in a)


def test_adjudicated_reference():
    fref = {"F": {"ref": [[100, 100], [500, 500]], "dc": []}}
    adj = [dict(id="a", kind="fn", field="F", x=100, y=100),   # reader-only, answered not -> removed
           dict(id="b", kind="fp", field="F", x=900, y=900),   # model-only, answered eos -> added
           dict(id="c", kind="tp", field="F", x=500, y=500),   # concordant, answered unsure -> don't-care
           dict(id="d", kind="fp", field="F", x=1200, y=40)]   # unanswered -> nothing
    labels = {"a": {"l5": "not"}, "b": {"l5": "eos"}, "c": {"l5": "fewgran"}}
    out = adjudicated_reference(fref, adj, labels, mpp={"F": MPP})
    assert out["F"]["ref"] == [[900, 900]]
    assert out["F"]["dc"] == [[500, 500]]
    assert fref["F"]["ref"] == [[100, 100], [500, 500]]  # input untouched
