"""The accuracy gate: a change to the rules must not make the classifier less precise on the
held-out test labels in rules/gold/ (see rules/gold/README.md)."""
import json

from pulse import classify
from pulse.util import REPO

GOLD = REPO / "rules" / "gold"
FLOOR = 0.85
TOLERANCE = 0.01


def test_held_out_precision_holds():
    rules = classify.load()
    baseline = json.loads((GOLD / "baseline.json").read_text())
    e = classify.evaluate(classify.read_gold(GOLD / "company_test.csv"), rules)
    got, base = e["category"]["precision"], baseline["category"]["precision"]
    assert got >= FLOOR, f"category precision {got} is below the {FLOOR} floor"
    assert got >= base - TOLERANCE, (
        f"category precision fell from {base} (rules {baseline['rules_version']}) to {got} (rules {rules.version})")


def test_gold_sets_do_not_overlap():
    dev = {n for n, _ in classify.read_gold(GOLD / "company_dev.csv")}
    test = {n for n, _ in classify.read_gold(GOLD / "company_test.csv")}
    assert len(test) >= 300 and not dev & test
