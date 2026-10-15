import numpy as np

from pathrounds.yesno import along, build_yesno, clip_line


def test_along_spacing():
    pts = along([[0, 0], [1000, 0]], 100)
    xs = [round(p[0]) for p in pts]
    assert xs == [50, 150, 250, 350, 450, 550, 650, 750, 850, 950]


def test_clip_line_keeps_the_run_near_the_centre():
    p = [[x, 0] for x in range(0, 5001, 100)] + [[5000, y] for y in range(100, 3001, 100)]
    out = clip_line(p, 1000, 0, half=300)  # 300 * 1.3 = 390 -> vertices 700..1300, plus one each side
    assert out[0] == [600, 0] and out[-1] == [1400, 0]
    assert clip_line(p, 9000, 9000, half=300) is None
    # a polyline that passes the crop twice: only the run nearest the centre survives
    u = [[0, 0], [100, 0], [200, 0], [200, 2000], [100, 50], [0, 50]]
    near = clip_line(u, 100, 10, half=100)
    assert [100, 0] in near and [100, 50] not in near


def test_build_yesno_rows():
    rng = np.random.default_rng(0)
    lines = [dict(s="S-01", k="surf", p=[[0, 1000], [6000, 1000]]), dict(s="S-01", k="bm", p=[[0, 1500], [6000, 1500]])]
    points = [dict(s="S-01", x=300, y=300, q="kerat"), dict(s="S-01", x=400, y=300, q="lp", sc=2)]
    rows = build_yesno(rng, "q1", lines, points, n_lines={"surf": 3, "bm": 2}, step_um=120, mpp={"S-01": 0.25})
    kinds = sorted((r["q"], r.get("lk", "")) for r in rows)
    assert kinds == [("kerat", ""), ("line", "bm"), ("line", "bm"), ("line", "surf"), ("line", "surf"), ("line", "surf"), ("lp", "")]
    for r in rows:
        assert r["id"].startswith("q1-%s-S01-" % r["q"])
        if r["q"] == "line":
            assert r["sc"] == 2 and len(r["line"]) >= 2
            ys = {q[1] for q in r["line"]}
            assert ys == {1000} if r["lk"] == "surf" else ys == {1500}
    assert next(r for r in rows if r["q"] == "lp")["sc"] == 2
