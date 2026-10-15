import json
import os
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


@pytest.fixture
def root():
    return ROOT


def synthetic_slide(path, w=3000, h=2000, seed=0, n_cells=150):
    """A pink 'tissue' band on white glass with dark-red dots ('cells'); returns the dot centres."""
    rng = np.random.default_rng(seed)
    a = np.empty((h, w, 3), np.int16)
    a[:] = (246, 243, 248)                       # glass: bright, faintly tinted
    a[200:h - 200, 100:w - 100] = (222, 150, 190)  # a band of pink tissue
    a += rng.integers(-3, 4, size=a.shape, dtype=np.int16)
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    pts = np.stack([rng.uniform(150, w - 150, n_cells), rng.uniform(250, h - 250, n_cells)], 1).astype(int)
    for x, y in pts:
        d.ellipse([x - 6, y - 6, x + 6, y + 6], fill=(150, 30, 60))
    im.save(path)
    return pts


@pytest.fixture
def project(tmp_path):
    """A tiny project: two image 'slides', a catalogue, candidates and scores."""
    slides_dir = tmp_path / "slides"
    slides_dir.mkdir()
    cands, scores, preds = tmp_path / "cands", tmp_path / "scores", tmp_path / "preds"
    for p in (cands, scores, preds):
        p.mkdir()
    rng = np.random.default_rng(5)
    cat = {"slides": []}
    truth = {}
    for k, sid in enumerate(["S-01", "S-02"]):
        pts = synthetic_slide(str(slides_dir / (sid + ".png")), seed=k)
        noise = np.stack([rng.uniform(150, 2850, 250), rng.uniform(250, 1750, 250)], 1).astype(int)
        xy = np.concatenate([pts, noise])
        y = np.r_[np.ones(len(pts)), np.zeros(len(noise))]
        p = np.clip(0.75 * y + rng.normal(0.15, 0.2, len(y)), 0, 1)
        u = rng.uniform(0, 0.2, len(y))
        np.savez(cands / (sid + ".npz"), x=xy[:, 0], y=xy[:, 1], prior=rng.uniform(size=len(y)))
        np.save(scores / (sid + ".npy"), np.stack([p, u]).astype(np.float32))
        det = [[int(a), int(b), round(float(q), 3)] for (a, b), q in zip(xy, p) if q >= 0.5]
        (preds / (sid + ".json")).write_text(json.dumps({"points": det, "peak": {"x": 1500, "y": 1000, "count": 9}}))
        cat["slides"].append({"id": sid, "patient": "P-%02d" % (k + 1), "split": "dev", "path": sid + ".png", "mpp": 0.25})
        truth[sid] = dict(xy=xy, y=y, p=p)
    (slides_dir / "catalog.json").write_text(json.dumps(cat))
    return dict(tmp=tmp_path, catalog=str(slides_dir / "catalog.json"), cands=str(cands), scores=str(scores),
                preds=str(preds), site=str(tmp_path / "site"), private=str(tmp_path / "private"), truth=truth)
