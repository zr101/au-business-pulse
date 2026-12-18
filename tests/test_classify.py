"""The keyword classifier: tokenising, precedence, rule validation and accuracy arithmetic."""
import pytest

from pulse import classify
from pulse.util import PulseError

RULES = """
divisions: {E: Construction, N: Administrative and Support Services, S: Other Services}
categories:
  - id: plumbing
    name: Plumbing
    division: E
    strong: PLUMBING, HOT WATER
    weak: PIPES
  - id: cleaning
    name: Cleaning
    division: N
    strong: CLEANING, PRESSURE WASHING, B&B
    weak: WASHING, SHINE
  - id: pets
    name: Pets
    division: S
    strong: DOG, DOG WASH, FISH AND
"""


@pytest.fixture
def rules(tmp_path):
    p = tmp_path / "rules.yaml"
    p.write_text(RULES)
    return classify.load(p)


def test_precedence(rules):
    got = classify.classify_names([
        "TESTCO PLUMBING",            # one strong word
        "ZZQ CLEANING & PLUMBING",    # two strong words: the category listed first wins
        "ZZQ DOG WASHING",            # strong word beats weak word
        "ZZQ DOG WASH",               # strong phrase beats strong word
        "ZZQ PIPES & SHINE",          # weak words only: the category listed first wins
        "ZZQ HOT-WATER",              # punctuation splits words, so the phrase still matches
        "ZZQ FISH & CHIPS",           # a lone & reads as AND
        "ZZQ B&B",                    # & inside a word is kept
        "ZZQ HOLDINGS",               # nothing listed
    ], rules)
    assert {n: c for n, (c, _) in got.items()} == {
        "TESTCO PLUMBING": "plumbing", "ZZQ CLEANING & PLUMBING": "plumbing", "ZZQ DOG WASHING": "pets",
        "ZZQ DOG WASH": "pets", "ZZQ PIPES & SHINE": "plumbing", "ZZQ HOT-WATER": "plumbing",
        "ZZQ FISH & CHIPS": "pets", "ZZQ B&B": "cleaning", "ZZQ HOLDINGS": None}
    assert got["ZZQ DOG WASH"][1] == "DOG WASH"


def test_weak_industry_words_can_be_switched_off(tmp_path):
    p = tmp_path / "rules.yaml"
    p.write_text("count_weak_industry_words: false\n" + RULES + """
  - id: trustee_holding
    name: Trustee
    division: structural
    strong: NOMINEES
    weak: HOLDINGS
""")
    r = classify.load(p)
    got = classify.classify_names(["ZZQ PIPES & SHINE", "ZZQ DOG WASHING", "ZZQ HOLDINGS", "ZZQ PLUMBING HOLDINGS"], r)
    assert {n: c for n, (c, _) in got.items()} == {
        "ZZQ PIPES & SHINE": None,                 # weak industry words no longer decide
        "ZZQ DOG WASHING": "pets",
        "ZZQ HOLDINGS": "trustee_holding",         # weak structural words still do
        "ZZQ PLUMBING HOLDINGS": "plumbing"}       # and still lose to a strong word
    assert r.weak_industry_words is False and not any(w for _, c, w, _ in r.keywords if c != "trustee_holding")
    p.write_text("count_weak_industry_words: no thanks\n" + RULES)
    with pytest.raises(PulseError, match="true or false"):
        classify.load(p)


@pytest.mark.parametrize("bad, message", [
    ("    strong: PLUMBING, CLEANING\n", "listed under both"),
    ("    strong: THREE WORD PHRASE\n", "one or two words"),
    ("    strong: lower case\n", "one or two words"),
    ("    strong: FISH & CHIPS\n", "one or two words"),
])
def test_rules_are_validated(tmp_path, bad, message):
    p = tmp_path / "rules.yaml"
    p.write_text(RULES + "  - id: extra\n    name: Extra\n    division: S\n" + bad)
    with pytest.raises(PulseError, match=message):
        classify.load(p)


def test_unknown_division(tmp_path):
    p = tmp_path / "rules.yaml"
    p.write_text(RULES.replace("division: S", "division: Z"))
    with pytest.raises(PulseError, match="unknown division"):
        classify.load(p)


def test_evaluate(rules):
    gold = [("TESTCO PLUMBING", "plumbing"),      # right
            ("ZZQ CLEANING", "plumbing"),         # wrong category, wrong division
            ("ZZQ DOG", "none"),                  # predicted, but the label says no industry
            ("ZZQ APEX", "cleaning"),             # missed
            ("ZZQ ORBIT", "none")]                # correctly left alone
    e = classify.evaluate(gold, rules)
    assert e["category"]["predicted"] == 3 and e["category"]["labelled"] == 3
    assert e["category"]["precision"] == round(1 / 3, 4)
    assert e["category"]["coverage"] == round(1 / 3, 4)
    assert e["category"]["groups"]["plumbing"] == {
        "predicted": 1, "labelled": 2, "correct": 1, "precision": 1.0, "precision_ci": classify.wilson(1, 1),
        "coverage": 0.5, "coverage_ci": classify.wilson(1, 2)}
    assert e["classified_share"] == 0.6
    with pytest.raises(PulseError, match="not in the rules"):
        classify.evaluate([("ZZQ", "no_such_category")], rules)


def test_wilson():
    lo, hi = classify.wilson(85, 100)
    assert (lo, hi) == (0.7672, 0.9069)
    assert classify.wilson(0, 0) is None
    assert classify.wilson(10, 10)[1] == 1.0


def test_project_rules_load():
    r = classify.load()
    assert len(r.divisions) == 19
    assert {c["division"] for c in r.categories} <= set(r.divisions) | {classify.STRUCTURAL}
    assert len(r.keywords) > 1000
