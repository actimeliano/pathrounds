"""Patient-level data split fixed by a salted hash BEFORE any image is opened.

A patient always lands in the same split for the same salt, whatever order slides arrive in; existing
assignments and explicit pins are never changed. Calibration and test slides must never be queued for
review or used for training (`make-audit` and friends only use the splits you ask for, default `dev`).
"""
from __future__ import annotations

import hashlib


def split_for(patient: str, salt: str, existing: dict | None = None, pins: dict | None = None,
              dev: int = 70, calibration: int = 15) -> str:
    """'dev' (hash bucket < dev), 'calibration' (< dev + calibration) or 'test'. Buckets are 0-99."""
    if existing and patient in existing:
        return existing[patient]
    if pins and patient in pins:
        return pins[patient]
    h = int(hashlib.sha256(("%s:%s" % (salt, patient)).encode("utf-8")).hexdigest(), 16) % 100
    return "dev" if h < dev else ("calibration" if h < dev + calibration else "test")


def assign_splits(slides: list[dict], salt: str, pins: dict | None = None, dev: int = 70, calibration: int = 15) -> list[dict]:
    """Fill `split` for slides that lack one; slides of one patient share a split."""
    existing = {s["patient"]: s["split"] for s in slides if s.get("split") and s.get("patient")}
    out = []
    for s in slides:
        s = dict(s)
        if not s.get("split"):
            s["split"] = split_for(s.get("patient") or s["id"], salt, existing, pins, dev, calibration)
            existing[s.get("patient") or s["id"]] = s["split"]
        out.append(s)
    return out
