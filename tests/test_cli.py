import json
import os

import numpy as np
import pytest

from pathrounds.cli import main


def run(*args):
    assert main([str(a) for a in args]) == 0


def test_full_pipeline(project, capsys):
    P = project
    common = ["--site", P["site"], "--private", P["private"], "--catalog", P["catalog"], "--seed", 3]
    # first round: no model -> rank strata
    run("make-audit", *common, "--round", "r1", "--candidates", P["cands"], "--n", 40)
    m = json.load(open(os.path.join(P["site"], "manifest.json")))
    assert [r["id"] for r in m["rounds"]] == ["r1"] and m["rounds"][0]["n"] == 40 and m["grid"] == 8
    assert {s["id"] for s in m["slides"]} == {"S-01", "S-02"} and all(s["thumb"] for s in m["slides"])
    items = json.load(open(os.path.join(P["site"], "r1", "items.json")))
    assert set(items[0]) == {"id", "s", "x", "y", "k", "i"}  # no scores or strata leak to the page
    assert os.path.exists(os.path.join(P["site"], "r1", "s00.jpg"))
    # second round: audit + active learning, published first
    run("make-audit", *common, "--round", "r2", "--candidates", P["cands"], "--scores", P["scores"], "--n", 80, "--audit", 0.5)
    m = json.load(open(os.path.join(P["site"], "manifest.json")))
    assert [r["id"] for r in m["rounds"]] == ["r2", "r1"]
    full = json.load(open(os.path.join(P["private"], "r2-full.json")))
    aud = [r for r in full["rows"] if r["part"] == "audit"]
    assert aud and all(0 < r["pi"] <= 1 and r["h"].endswith(r["stratum"]) for r in aud)
    ids1 = {i["id"] for i in items}
    ids2 = {i["id"] for i in json.load(open(os.path.join(P["site"], "r2", "items.json")))}
    assert not ids1 & ids2
    with pytest.raises(SystemExit):
        main([str(a) for a in ("make-audit", *common, "--round", "r2", "--candidates", P["cands"])])
    # the private folder may not live inside the site
    with pytest.raises(SystemExit):
        main([str(a) for a in ("make-audit", "--site", P["site"], "--private", os.path.join(P["site"], "x"), "--catalog", P["catalog"],
                               "--round", "r9", "--candidates", P["cands"])])

    # simulate a reader answering the audit truthfully, export, flatten, estimate
    truth = {}
    for sid, t in P["truth"].items():
        for (x, y), lab in zip(t["xy"], t["y"]):
            truth["%s-%d-%d" % (sid.replace("-", ""), x, y)] = "eos" if lab else "not"
    items2 = json.load(open(os.path.join(P["site"], "r2", "items.json")))
    exp = {"format": "pathrounds-export", "docs": {"labels": {"r2~ana": {"by": "ana", "round": "r2", "items": {
        it["id"]: {"l": truth[it["id"]], "t": 1000 + k, "ms": 800, "ctx": 0} for k, it in enumerate(items2)}}}}}
    ep = P["tmp"] / "export.json"
    ep.write_text(json.dumps(exp))
    run("flatten", ep, "--out", P["tmp"] / "flat")
    capsys.readouterr()
    run("estimate", "audit", "--private-rows", os.path.join(P["private"], "r2-full.json"), "--labels", P["tmp"] / "flat" / "labels.jsonl",
        "--strata", "a90+a50", "--threshold", 0.5, "--boot", 200)
    est = json.loads(capsys.readouterr().out)
    prec = est["precision"][0]
    assert prec["n_decided"] > 0 and 0 <= prec["value"] <= 1 and prec["ci_low"] <= prec["value"] <= prec["ci_high"]
    assert 0 <= est["recall"][0]["value"] <= 1

    # exhaustive fields, a blind reader, adjudication, cell-level estimate
    run("make-fields", *common, "--round", "f1", "--preds", P["preds"], "--um", 64, "--alloc", "many:2,some:2,zero:1")
    fields = json.load(open(os.path.join(P["site"], "f1", "fields.json")))
    assert fields and all(os.path.exists(os.path.join(P["site"], f["img"])) for f in fields)
    assert all(f["w"] == 256 for f in fields)
    m = json.load(open(os.path.join(P["site"], "manifest.json")))
    assert m["fieldRounds"][0]["id"] == "f1"
    recs = {}
    for k, f in enumerate(fields):
        t = P["truth"][f["s"]]
        inside = [(int(x), int(y)) for (x, y), lab in zip(t["xy"], t["y"])
                  if lab and f["x0"] <= x < f["x0"] + f["w"] and f["y0"] <= y < f["y0"] + f["h"]]
        marks = [[x + 3, y - 2] for x, y in inside][1:]  # the reader misses one cell per field
        recs[f["id"]] = {"st": "done", "pts0": marks, "pts": marks, "t": 2000 + k, "ms0": 5000, "ms1": 800}
    fexp = {"format": "pathrounds-export", "docs": {"fields": {"f1~ana": {"by": "ana", "round": "f1", "items": recs}}}}
    fp = P["tmp"] / "fexport.json"
    fp.write_text(json.dumps(fexp))
    run("flatten", fp, "--out", P["tmp"] / "flat2")
    run("make-adjudication", *common, "--round", "d1", "--fields", os.path.join(P["site"], "f1", "fields.json"),
        "--decisions", P["tmp"] / "flat2" / "fields.jsonl", "--candidates", P["cands"], "--scores", P["scores"], "--controls", 5)
    adj = json.load(open(os.path.join(P["private"], "d1-full.json")))["rows"]
    kinds = {r["kind"] for r in adj}
    assert "tp" in kinds and "tn" in kinds
    capsys.readouterr()
    run("estimate", "fields", "--private-rows", os.path.join(P["private"], "f1-full.json"), "--fields", os.path.join(P["site"], "f1", "fields.json"),
        "--decisions", P["tmp"] / "flat2" / "fields.jsonl", "--site", P["site"], "--threshold", 0.5, "--boot", 100)
    fe = json.loads(capsys.readouterr().out)["fields"][0]
    assert fe["fields"] == len(fields) and 0 <= fe["sensitivity"]["value"] <= 1

    # yes/no round with an editable line
    lines = [{"s": "S-01", "k": "surf", "p": [[150, 210], [2850, 210]]}]
    points = [{"s": "S-02", "x": 1000, "y": 1000, "q": "kerat"}]
    (P["tmp"] / "lines.json").write_text(json.dumps(lines))
    (P["tmp"] / "points.json").write_text(json.dumps(points))
    run("make-yesno", *common, "--round", "q1", "--lines", P["tmp"] / "lines.json", "--points", P["tmp"] / "points.json", "--n-surf", 3)
    q = json.load(open(os.path.join(P["site"], "q1", "items.json")))
    assert sorted(i["q"] for i in q) == ["kerat", "line", "line", "line"]
    assert all("line" in i and i["sc"] == 2 for i in q if i["q"] == "line")

    # tissue regions
    run("make-tissue", *common, "--round", "t1", "--preds", P["preds"], "--size-um", 300, "--extra", 1)
    t = json.load(open(os.path.join(P["site"], "t1", "items.json")))
    assert t and all(os.path.exists(os.path.join(P["site"], i["img"])) for i in t)


def test_config_file(project, tmp_path):
    cfg = tmp_path / "pathrounds.yaml"
    cfg.write_text("site: %s\nprivate: %s\ncatalog: %s\ncandidates: %s\nn: 10\nseed: 4\n" % (project["site"], project["private"], project["catalog"], project["cands"]))
    run("make-audit", "--config", cfg, "--round", "r1")
    assert len(json.load(open(os.path.join(project["site"], "r1", "items.json")))) == 10


def test_simple_yaml_parser():
    from pathrounds.config import parse_simple_yaml
    y = parse_simple_yaml("a: 1\nb: hello # comment\nnested:\n  c: [1, 2]\n  d: 'x y'\n# full comment\ne: true\n")
    assert y == {"a": 1, "b": "hello", "nested": {"c": [1, 2], "d": "x y"}, "e": True}


def test_split(tmp_path):
    from pathrounds.split import assign_splits, split_for
    slides = [{"id": "S%d" % i, "patient": "P%d" % (i // 2)} for i in range(200)]
    out = assign_splits(slides, "salt-1", pins={"P0": "test"})
    by_patient = {}
    for s in out:
        by_patient.setdefault(s["patient"], set()).add(s["split"])
    assert all(len(v) == 1 for v in by_patient.values())
    assert by_patient["P0"] == {"test"}
    assert split_for("P7", "salt-1") == split_for("P7", "salt-1")
    shares = [s["split"] for s in out]
    assert 0.5 < shares.count("dev") / len(shares) < 0.9
