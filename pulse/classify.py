"""Industry classifier: the keyword rules in rules/industry_rules.yaml, applied to names.

A name is upper-cased and split into words on anything that is not A-Z, 0-9 or "&" (a lone "&"
reads as AND). Every listed word, and every listed two-word phrase of neighbouring words, is a
candidate. The winner is: strong before weak, then phrase before word, then the category listed
first, then the keyword listed first. Unmatched names stay unclassified.

With `count_weak_industry_words: false` in the rules file, weak words of industry categories are
validated but never match, so only structural categories keep their weak words."""
from __future__ import annotations

import csv
import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import yaml

from .util import REPO, PulseError

RULES = REPO / "rules" / "industry_rules.yaml"
STRUCTURAL = "structural"
NONE = "none"
_KEYWORD = re.compile(r"[A-Z0-9&]+( [A-Z0-9&]+)?")

# SQL expression: the word list of a name column.
TOKENS = """list_transform(
    regexp_split_to_array(trim(regexp_replace(upper({col}), '[^A-Z0-9&]+', ' ', 'g')), ' '),
    lambda w: CASE WHEN w = '&' THEN 'AND' ELSE w END)"""


@dataclass(frozen=True)
class Rules:
    version: str                     # first 12 hex digits of the rules file's sha256
    divisions: dict[str, str]        # letter -> ABS division name
    categories: list[dict]           # id, name, division, order
    keywords: list[tuple]            # (keyword, category id, weak, priority); lower priority wins
    weak_industry_words: bool = True # whether weak words of industry categories are counted

    def division_of(self, category: str | None) -> str | None:
        return next((c["division"] for c in self.categories if c["id"] == category), None)


def _split(text: str) -> list[str]:
    return [" ".join(k.split()) for k in text.split(",") if k.strip()]


def load(path: Path = RULES) -> Rules:
    raw = path.read_bytes()
    doc = yaml.safe_load(raw)
    divisions = {str(k): str(v) for k, v in doc["divisions"].items()}
    weak_industry = doc.get("count_weak_industry_words", True)
    errors, categories, keywords, owner = [], [], [], {}
    if not isinstance(weak_industry, bool):
        errors.append("count_weak_industry_words must be true or false")
    for order, c in enumerate(doc["categories"]):
        cid = c.get("id")
        if not cid or any(x["id"] == cid for x in categories):
            errors.append(f"category id {cid!r} is missing or repeated")
        if c.get("division") not in divisions and c.get("division") != STRUCTURAL:
            errors.append(f"{cid}: unknown division {c.get('division')!r}")
        categories.append({"id": cid, "name": c["name"], "division": c["division"], "order": order})
        for weak, field in ((False, "strong"), (True, "weak")):
            for i, k in enumerate(_split(str(c.get(field) or ""))):
                if not _KEYWORD.fullmatch(k) or "&" in k.split():
                    errors.append(f"{cid}: {k!r} must be one or two words of A-Z, 0-9 and &")
                elif k in owner:
                    errors.append(f"{k!r} is listed under both {owner[k]} and {cid}")
                owner[k] = cid
                if weak and weak_industry is False and c.get("division") != STRUCTURAL:
                    continue
                tier = 2 * weak + (" " not in k)
                keywords.append((k, cid, weak, (tier * 1000 + order) * 1000 + i))
    if errors:
        raise PulseError("industry rules: " + "; ".join(errors))
    return Rules(hashlib.sha256(raw).hexdigest()[:12], divisions, categories, keywords, weak_industry)


def install(con: duckdb.DuckDBPyConnection, rules: Rules) -> None:
    """Create tables rule_cat and rule_kw."""
    con.execute("""CREATE OR REPLACE TABLE rule_cat (category VARCHAR, name VARCHAR, division VARCHAR,
                   division_name VARCHAR, cat_order INTEGER)""")
    con.executemany("INSERT INTO rule_cat VALUES (?, ?, ?, ?, ?)",
                    [(c["id"], c["name"], c["division"], rules.divisions.get(c["division"], "Structural"), c["order"])
                     for c in rules.categories])
    con.execute("CREATE OR REPLACE TABLE rule_kw (keyword VARCHAR, category VARCHAR, weak BOOLEAN, prio INTEGER)")
    con.executemany("INSERT INTO rule_kw VALUES (?, ?, ?, ?)", rules.keywords)


def classify(con: duckdb.DuckDBPyConnection, source: str, out: str) -> None:
    """Create table `out` (name_key, category, keyword): one row per distinct name_key in `source`
    (any query with a name_key column); category and keyword are NULL when nothing matched."""
    con.execute(f"""
        CREATE OR REPLACE TABLE {out} AS
        WITH n AS (SELECT DISTINCT name_key FROM ({source}) WHERE name_key IS NOT NULL),
        t AS (SELECT name_key, {TOKENS.format(col='name_key')} AS toks FROM n),
        g AS (SELECT name_key, unnest(list_concat(toks, list_transform(range(1, len(toks)),
                                                     lambda i: toks[i] || ' ' || toks[i + 1]))) AS gram
              FROM t),
        best AS (SELECT g.name_key, arg_min(k.category, k.prio) AS category, arg_min(k.keyword, k.prio) AS keyword
                 FROM g JOIN rule_kw k ON g.gram = k.keyword GROUP BY g.name_key)
        SELECT n.name_key, best.category, best.keyword FROM n LEFT JOIN best USING (name_key)""")


def classify_names(names: list[str], rules: Rules) -> dict[str, tuple[str | None, str | None]]:
    con = duckdb.connect()
    install(con, rules)
    con.execute("CREATE TABLE names (name_key VARCHAR)")
    con.executemany("INSERT INTO names VALUES (?)", [(n,) for n in names])
    classify(con, "SELECT name_key FROM names", "cls")
    return {n: (c, k) for n, c, k in con.execute("SELECT * FROM cls").fetchall()}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson score interval for k successes in n trials."""
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


def read_gold(path: Path) -> list[tuple[str, str]]:
    with open(path, newline="", encoding="utf-8") as f:
        return [(r["name"], r["label"]) for r in csv.DictReader(f)]


def evaluate(gold: list[tuple[str, str]], rules: Rules) -> dict:
    """Agreement of the rules with blind human-style labels.

    precision: of the names the rules classify, the share whose label matches;
    coverage:  of the names whose label is an industry, the share the rules get right.
    Computed for categories and for divisions, with 95% Wilson intervals."""
    known = {c["id"] for c in rules.categories} | {NONE}
    bad = sorted({label for _, label in gold if label not in known})
    if bad:
        raise PulseError(f"gold labels not in the rules: {bad}")
    pred = classify_names([n for n, _ in gold], rules)
    out = {"rules_version": rules.version, "n": len(gold)}
    for level, f in (("category", lambda c: c), ("division", rules.division_of)):
        pairs = [(f(pred[n][0]) if pred[n][0] else None, f(lab) if lab != NONE else None) for n, lab in gold]
        predicted = [(p, g) for p, g in pairs if p is not None]
        labelled = [(p, g) for p, g in pairs if g is not None]
        right = sum(p == g for p, g in predicted)
        groups = {}
        for key in sorted({p for p, _ in predicted} | {g for _, g in labelled}):
            tp = sum(p == g == key for p, g in pairs)
            n_pred = sum(p == key for p, _ in predicted)
            n_lab = sum(g == key for _, g in labelled)
            groups[key] = {"predicted": n_pred, "labelled": n_lab, "correct": tp,
                           "precision": round(tp / n_pred, 4) if n_pred else None,
                           "precision_ci": wilson(tp, n_pred),
                           "coverage": round(tp / n_lab, 4) if n_lab else None,
                           "coverage_ci": wilson(tp, n_lab)}
        out[level] = {"precision": round(right / len(predicted), 4) if predicted else None,
                      "precision_ci": wilson(right, len(predicted)), "predicted": len(predicted),
                      "coverage": round(sum(p == g for p, g in labelled) / len(labelled), 4) if labelled else None,
                      "coverage_ci": wilson(sum(p == g for p, g in labelled), len(labelled)),
                      "labelled": len(labelled), "groups": groups}
    out["classified_share"] = round(sum(1 for n, _ in gold if pred[n][0]) / len(gold), 4) if gold else None
    return out
