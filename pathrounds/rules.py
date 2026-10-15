"""From the page's labels to counted / not counted.

The crop review has five buttons plus "other doubt":

    eos        eosinophil                          always counts
    not        not an eosinophil                   never counts
    gran_cell  granular cell without a nucleus     depends on the counting rule
    gran_free  dispersed granules (degranulation)  never counts
    fewgran    nucleus but too few granules        don't-care (excluded)
    unsure     other doubt / cannot decide         don't-care (excluded)

Counting rules for `gran_cell` (the only label on which guidelines disagree):

    neutral  don't-care: excluded from both numerator and denominator (default)
    lax      counts as an eosinophil
    strict   does not count

Yes/no items (q rounds) map yes -> counted (1), no -> 0; "fix" / "kind" corrections are no (the proposed
line was wrong). "undone" means the reader withdrew the decision.
"""
from __future__ import annotations

import json
import math
from typing import Iterable

RULES = ("neutral", "lax", "strict")
_ALIASES = {"dc": "neutral", "dont-care": "neutral"}


def canonical_rule(rule: str | None) -> str:
    r = _ALIASES.get((rule or "neutral").lower(), (rule or "neutral").lower())
    if r not in RULES:
        raise ValueError("unknown counting rule %r (use one of %s)" % (rule, ", ".join(RULES)))
    return r


def map_label(label: str | None, rule: str = "neutral") -> str | None:
    """Five-button label -> 'eos' | 'not' | 'unsure' (other labels pass through unchanged)."""
    rule = canonical_rule(rule)
    if label == "gran_cell":
        return {"lax": "eos", "strict": "not"}.get(rule, "unsure")
    return {"gran_free": "not", "fewgran": "unsure"}.get(label, label)  # type: ignore[arg-type]


def positive(label: str | None, rule: str = "neutral") -> float:
    """1.0 counted, 0.0 not counted, nan when the decision does not count either way (don't-care,
    undone, missing)."""
    m = map_label(label, rule)
    if m in ("eos", "yes"):
        return 1.0
    if m in ("not", "no", "fix", "kind"):
        return 0.0
    return math.nan


def relabel_target(item_id: str, relabel_rounds: Iterable[str] = ()) -> str:
    """Relabel rounds re-show earlier items under ids '<round>-<original id>'; the decision then overrides
    the original item's (the original record is kept in the database)."""
    for r in relabel_rounds:
        p = "%s-" % r
        if item_id.startswith(p):
            return item_id[len(p):]
    return item_id


def effective_labels(rows: Iterable[dict], rule: str = "neutral", relabel_rounds: Iterable[str] = ()) -> dict:
    """Latest decision per item (by `t`), relabel rounds folded onto the original id, label mapped by `rule`.

    `rows` are flattened label records (see `pathrounds.flatten`). Each output row keeps the raw label in
    'l5' and the mapped one in 'l'.
    """
    relabel_rounds = tuple(relabel_rounds)
    lab: dict = {}
    for r in rows:
        k = relabel_target(r["id"], relabel_rounds)
        if (r.get("t") or 0) >= (lab.get(k, {}).get("t") or -1):
            lab[k] = dict(r, id=k, src_id=r["id"])
    for r in lab.values():
        r["l5"] = r.get("l")
        r["l"] = map_label(r.get("l"), rule)
    return lab


def read_jsonl(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
