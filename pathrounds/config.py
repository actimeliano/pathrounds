"""Configuration: a small JSON or YAML file whose keys are the CLI option names (dashes or underscores).

    # pathrounds.yaml
    site: /srv/pathrounds/site          # published folder (manifest.json + rounds)
    private: /srv/pathrounds/private    # never inside `site`
    catalog: /data/slides.json
    slides_dir: /data/wsi
    candidates: /data/candidates
    scores: /data/models/m3
    preds: /data/preds

Command-line options win over the file. YAML needs PyYAML, or stays within the subset parsed here
(`key: value` lines, `#` comments, nested mappings by indentation, inline JSON values).
"""
from __future__ import annotations

import json
import os


def _scalar(v: str):
    v = v.strip()
    if not v:
        return None
    if v[0] in "[{\"" or v in ("true", "false", "null") or v.lstrip("-").replace(".", "", 1).isdigit():
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            pass
    if v in ("True", "False"):
        return v == "True"
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1]
    return v


def parse_simple_yaml(text: str) -> dict:
    """Mappings of scalars nested by indentation; enough for a paths file."""
    root: dict = {}
    stack = [(-1, root)]
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].rstrip() if not raw.lstrip().startswith("#") else ""
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        key, sep, val = line.strip().partition(":")
        if not sep:
            raise ValueError("cannot parse config line: %r" % raw)
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if val.strip() == "":
            child: dict = {}
            parent[key.strip()] = child
            stack.append((indent, child))
        else:
            parent[key.strip()] = _scalar(val)
    return root


def load_config(path: str | None) -> dict:
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if path.endswith(".json"):
        cfg = json.loads(text)
    else:
        try:
            import yaml  # type: ignore

            cfg = yaml.safe_load(text) or {}
        except ImportError:
            cfg = parse_simple_yaml(text)
    if not isinstance(cfg, dict):
        raise ValueError("config must be a mapping")
    base = os.path.dirname(os.path.abspath(path))
    out = {}
    for k, v in cfg.items():
        k = k.replace("-", "_")
        if isinstance(v, str) and k in PATH_KEYS and not os.path.isabs(os.path.expanduser(v)):
            v = os.path.normpath(os.path.join(base, v))
        elif isinstance(v, str) and k in PATH_KEYS:
            v = os.path.expanduser(v)
        out[k] = v
    return out


PATH_KEYS = {"site", "private", "catalog", "slides_dir", "candidates", "scores", "preds", "fields", "decisions",
             "labels", "lines", "points", "out", "adjudication", "private_rows", "dump"}
