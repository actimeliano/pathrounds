import math

import pytest

from pathrounds.rules import effective_labels, map_label, positive, relabel_target


@pytest.mark.parametrize("label,neutral,lax,strict", [
    ("eos", "eos", "eos", "eos"),
    ("not", "not", "not", "not"),
    ("gran_cell", "unsure", "eos", "not"),
    ("gran_free", "not", "not", "not"),
    ("fewgran", "unsure", "unsure", "unsure"),
    ("unsure", "unsure", "unsure", "unsure"),
    ("yes", "yes", "yes", "yes"),
])
def test_rule_table(label, neutral, lax, strict):
    assert map_label(label, "neutral") == neutral
    assert map_label(label, "lax") == lax
    assert map_label(label, "strict") == strict


def test_positive_values():
    assert positive("eos") == 1.0 and positive("not") == 0.0 and positive("gran_free") == 0.0
    assert math.isnan(positive("gran_cell")) and positive("gran_cell", "lax") == 1.0
    assert positive("yes") == 1.0 and positive("no") == 0.0 and positive("fix") == 0.0
    assert math.isnan(positive("undone")) and math.isnan(positive(None))


def test_unknown_rule_rejected_and_alias():
    with pytest.raises(ValueError):
        map_label("eos", "lenient")
    assert map_label("gran_cell", "dc") == "unsure"


def test_effective_latest_wins_and_relabel_overrides():
    rows = [dict(id="A", l="unsure", t=1), dict(id="A", l="eos", t=5), dict(id="B", l="gran_cell", t=2),
            dict(id="u1-B", l="not", t=9), dict(id="C", l="eos", t=3), dict(id="C", l="undone", t=4)]
    lab = effective_labels(rows, "lax", relabel_rounds=["u1"])
    assert lab["A"]["l"] == "eos"
    assert lab["B"]["l"] == "not" and lab["B"]["l5"] == "not" and lab["B"]["src_id"] == "u1-B"
    assert lab["C"]["l"] == "undone"
    assert relabel_target("d1-X", ["u1"]) == "d1-X"
    lab2 = effective_labels(rows, "lax")
    assert lab2["B"]["l"] == "eos" and "u1-B" in lab2
