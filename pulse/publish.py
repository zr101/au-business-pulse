"""Publish: turn the encrypted archive into the public files under data/.

Every public file holds counts and shares only. Before anything is written for good, a privacy
check fails the run if any multi-word text in the outputs equals a registered business or
company name, or if any number in them passes the ABN checksum."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

import duckdb

from . import classify, db, metrics, state
from . import dates as cal
from .util import REPO, Ctx, PulseError, log, read_json, sql_str, utcnow, write_json

SCHEMA_VERSION = 1
API = "api/v1"
SITE_URL = "https://zr101.github.io/au-business-pulse/"
REPO_URL = "https://github.com/zr101/au-business-pulse"
LICENCE = "CC BY 4.0 for our contributions; upstream data CC BY 3.0 AU (ASIC, ABR) and CC BY 4.0 (ABS)"
ATTRIBUTION = (
    "Contains data from the ASIC Business Names Dataset and ASIC Company Dataset (Australian Securities and "
    "Investments Commission) and the ABN Bulk Extract (Australian Business Register), published on data.gov.au under "
    "CC BY 3.0 AU (https://creativecommons.org/licenses/by/3.0/au/). Business-name cancellations from 2010 to 2025 "
    "also come from files of ASIC data published at https://github.com/nickjevershed/asic_business_names_register "
    "(no licence stated; used only for aggregate counts). Population: Australian Bureau of Statistics, CC BY 4.0. "
    "Changes: records combined, compared week to week, classified into industries by our keyword rules and "
    "aggregated to counts. ASIC, the ABR and the ABS do not endorse this project.")
CSV_SOURCE = {"bn": "ASIC Business Names (CC BY 3.0 AU) via AU Business Pulse",
              "co": "ASIC Companies (CC BY 3.0 AU) via AU Business Pulse",
              "abr": "ABN Bulk Extract (CC BY 3.0 AU) via AU Business Pulse",
              "bn_co": "ASIC Business Names and ASIC Companies (CC BY 3.0 AU) via AU Business Pulse",
              "places": "ASIC and ABR (CC BY 3.0 AU), ABS population (CC BY 4.0), via AU Business Pulse"}
CODE_DIRS = ("pulse", "rules", "site", "data/reference")
FEED_ENTRIES = 26
# Public files that are rebuilt every run and not kept in git (see .gitignore).
UNTRACKED = ("api/v1/words/", "api/v1/cloud/", "csv/")


@dataclass(frozen=True)
class Dates:
    bn_through: date            # last full day of the business names file
    co_through: date            # last full day of the companies file
    abr_extract: date | None    # date of the latest ABR extract
    abr_first: date | None      # date of the first ABR extract in the archive
    week: date                  # Monday of the reporting week
    bn_from: date               # first week of the business-name series
    co_reg_from: date           # first week of complete company registrations
    co_dereg_from: date         # first week of complete company deregistrations
    notes: list[str] = field(default_factory=list)

    @property
    def week_end(self) -> date:
        return self.week + 6 * cal.DAY

    @property
    def provisional_from(self) -> date:
        return self.week - timedelta(weeks=1)


def code_version() -> str:
    """Hash of everything that shapes the outputs; a change triggers a rebuild."""
    h = hashlib.sha256()
    for d in CODE_DIRS:
        for p in sorted((REPO / d).rglob("*")):
            rel = p.relative_to(REPO)
            if not p.is_file() or p.suffix == ".pyc" or rel.parts[:3] == ("site", "public", "data") or any(
                    x in {"__pycache__", "node_modules", "dist"} or x.startswith(".") for x in rel.parts):
                continue
            h.update(str(rel).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:12]


# ---------------------------------------------------------------- dates and base tables

def build_dates(con: duckdb.DuckDBPyConnection, ledger: dict) -> Dates:
    cap = ledger["captured"]
    notes: list[str] = []
    through = {}
    for key, table in (("bn", "bn_seen"), ("co", "co_seen")):
        upload = date.fromisoformat(cap[key]["last_modified"]["zip"][:10])
        daily = dict(con.execute(f"SELECT reg_dt, count(*) FROM {table} WHERE reg_dt BETWEEN $a AND $b GROUP BY 1",
                                 {"a": upload - timedelta(days=90), "b": upload + cal.DAY}).fetchall())
        through[key], n = cal.last_full_day(daily, upload)
        notes += [f"{key}: {x}" for x in n]
    bn_first, has_backfill = con.execute(
        "SELECT (SELECT min(first_seen) FROM bn_seen), (SELECT count(*) > 0 FROM bn_backfill)").fetchone()
    co_first = con.execute("SELECT min(first_seen) FROM co_seen").fetchone()[0]
    abr_first, abr_last = con.execute("SELECT min(first_seen), max(last_seen) FROM abr_snapshot").fetchone()
    # ASIC keeps cancelled names and deregistered companies for about 12 months, so without the
    # backfill a series is complete only from a year before our first capture.
    bn_from = cal.NATIONAL_REGISTER_START if has_backfill else cal.next_monday(bn_first - cal.YEAR)
    co_dereg_from = cal.next_monday(co_first - cal.YEAR)
    # Registrations lose only companies deregistered before that edge; checked against ASIC's
    # monthly figures, that is under 1% for the year before it.
    co_reg_from = cal.next_monday(co_first - 2 * cal.YEAR)
    return Dates(bn_through=through["bn"], co_through=through["co"], abr_extract=abr_last, abr_first=abr_first,
                 week=cal.reporting_week([through["bn"], through["co"]]), bn_from=bn_from,
                 co_reg_from=co_reg_from, co_dereg_from=co_dereg_from, notes=notes)


def build_base(con: duckdb.DuckDBPyConnection, D: Dates, rules: classify.Rules) -> None:
    """Tables bn, co, bn_words and co_words (see metrics.py)."""
    con.execute("""
        CREATE OR REPLACE TABLE bn_all AS
        SELECT name_key, reg_dt, status, cancel_dt, abn, abr_entity, abr_state, abr_postcode, abr_gst, abr_status,
               abr_status_from
        FROM bn_seen
        UNION ALL
        SELECT b.name_key, b.reg_dt, b.status, b.cancel_dt, NULL::BIGINT, NULL, NULL, NULL, NULL, NULL, NULL::DATE
        FROM bn_backfill b ANTI JOIN bn_seen s
          ON b.name_key = s.name_key AND b.reg_dt IS NOT DISTINCT FROM s.reg_dt
         AND b.state_num = s.state_num AND b.dup_no = s.dup_no""")
    con.execute("""
        CREATE OR REPLACE TABLE co_all AS
        SELECT acn, upper(name) AS name_key, reg_dt, dereg_dt, status, subclass, abr_entity, abr_state, abr_postcode,
               abr_gst, abr_status_from,
               CASE WHEN subclass = 'PSTC' THEN 'super_trustee' WHEN subclass = 'HUNT' THEN 'home_unit'
                    WHEN regexp_matches(name, '^\\s*(A\\.?C\\.?N\\.?\\s*)?\\d{3}\\s?\\d{3}\\s?\\d{3}\\b') THEN 'acn_name'
               END AS structure
        FROM co_seen""")
    classify.install(con, rules)
    classify.classify(con, "SELECT name_key FROM bn_all UNION SELECT name_key FROM co_all", "cls")
    con.execute("""CREATE OR REPLACE TABLE bn AS SELECT row_number() OVER () AS rid, b.*, c.category, c.keyword
                   FROM bn_all b LEFT JOIN cls c USING (name_key)""")
    con.execute("""CREATE OR REPLACE TABLE co AS SELECT o.*, c.category, c.keyword
                   FROM co_all o LEFT JOIN cls c USING (name_key)""")
    con.execute(f"""
        CREATE OR REPLACE TABLE bn_words AS
        SELECT rid, reg_dt, {metrics.HOLDER_SQL} AS holder,
               unnest(list_distinct({classify.TOKENS.format(col='name_key')})) AS word
        FROM bn WHERE reg_dt BETWEEN $a AND $b""",
                {"a": min(D.bn_from, cal.year_ago(cal.window(D.week, 13))[0]), "b": D.week_end})
    con.execute(f"""
        CREATE OR REPLACE TABLE co_words AS
        SELECT reg_dt, abr_postcode AS postcode, unnest(list_distinct({classify.TOKENS.format(col='name_key')})) AS word
        FROM co WHERE reg_dt BETWEEN $a AND $b""", {"a": D.co_reg_from, "b": D.week_end})
    con.execute("DROP TABLE bn_all; DROP TABLE co_all")


def _load_backfill(con: duckdb.DuckDBPyConnection, sdir: Path) -> None:
    path = sdir / "bn_backfill.parquet"
    if path.exists():
        con.execute(f"CREATE OR REPLACE TABLE bn_backfill AS SELECT * FROM read_parquet({sql_str(path)})")
    else:
        con.execute("""CREATE OR REPLACE TABLE bn_backfill (name_key VARCHAR, reg_dt DATE, state_num VARCHAR,
                       dup_no BIGINT, bn_name VARCHAR, status VARCHAR, cancel_dt DATE, source VARCHAR)""")


def _population(ctx: Ctx) -> dict:
    path = ctx.data / "reference" / "state_population.csv"
    if not path.exists():
        return {}
    rows = list(csv.DictReader(path.open()))
    return {r["state"]: int(r["population"]) for r in rows} | {"_period": rows[0]["period"] if rows else None}


# ---------------------------------------------------------------- run

def run(ctx: Ctx) -> dict:
    t0 = time.time()
    ledger = read_json(ctx.data / "sources.json")
    if not ledger or not {"bn", "co"} <= set(ledger.get("captured", {})):
        raise PulseError("nothing captured yet; run capture first")
    sdir = state.pull(ctx, bootstrap=False, reuse=True)
    con = db.connect(ctx.work / "publish.duckdb")
    state.load(con, sdir)
    _load_backfill(con, sdir)
    D = build_dates(con, ledger)
    rules = classify.load()
    build_base(con, D, rules)
    log(f"publish: reporting week {D.week}; through bn {D.bn_through}, co {D.co_through}; "
        f"base built in {time.time() - t0:.0f}s")

    bn = metrics.bn_weekly(con, D)
    co = metrics.co_weekly(con, D)
    abn = metrics.abn_flows(con, D)
    rise = metrics.rising(con, D)
    listed = {r["word"] for r in rise["rising"] + rise["falling"]} | _frozen_words(ctx)
    index, shards = metrics.words(con, D, also=sorted(listed))
    cloud = metrics.cloud(con, D, index["words"])
    ind = metrics.industries(con, D, rules)
    gold = _gold(rules, sdir)
    out = {
        "week.json": metrics.week(D, bn, co, abn),
        "series/bn_weekly.json": bn,
        "series/co_weekly.json": co,
        "series/abn_flows.json": abn,
        "series/monthly.json": metrics.monthly(con, D),
        "industries.json": ind,
        "themes.json": metrics.themes(con, D, index),
        "words_rising.json": rise,
        "places.json": metrics.places(con, D, _population(ctx)),
        "starting.json": metrics.starting(con, D),
        "classifier.json": _classifier(rules, gold, ind),
        "words/index.json": index,
        **{f"words/{k}.json": v for k, v in shards.items()},
        **{f"cloud/{k}.json": v for k, v in cloud.items()},
    }
    out["health.json"] = _health(ctx, D, con, out)
    vocab = _vocabulary(rules)
    stage = ctx.work / "publish_out"
    _write_all(stage, ctx, D, rules, out)
    _privacy_check(con, stage, vocab)
    con.close()
    _commit_stage(stage, ctx.data)
    _freeze_week(ctx, D, out)
    _feed(ctx)
    meta = _meta(ctx, D, rules, ledger)
    write_json(ctx.data / API / "meta.json", meta)
    log(f"publish: wrote {sum(1 for _ in (ctx.data / API).rglob('*.json'))} JSON files in {time.time() - t0:.0f}s")
    return meta


def _common(D: Dates, rules: classify.Rules, dataset: str) -> dict:
    return {"schema_version": SCHEMA_VERSION, "dataset": dataset, "reporting_week": D.week.isoformat(),
            "rules_version": rules.version, "attribution": ATTRIBUTION, "licence": LICENCE, "source": SITE_URL}


def _meta(ctx: Ctx, D: Dates, rules: classify.Rules, ledger: dict) -> dict:
    cap = ledger["captured"]
    return {"schema_version": SCHEMA_VERSION, "built_at": utcnow().isoformat(timespec="seconds"),
            "code_version": code_version(), "rules_version": rules.version,
            "reporting_week": {"start": D.week.isoformat(), "end": D.week_end.isoformat(),
                               "provisional_from": D.provisional_from.isoformat()},
            "sources": {
                "bn": {"label": "ASIC Business Names", "url": "https://data.gov.au/data/dataset/asic-business-names",
                       "file_date": cap["bn"].get("file_date"), "data_through": D.bn_through.isoformat(),
                       "rows": cap["bn"].get("rows")},
                "co": {"label": "ASIC Companies", "url": "https://data.gov.au/data/dataset/asic-companies",
                       "file_date": cap["co"].get("file_date"), "data_through": D.co_through.isoformat(),
                       "rows": cap["co"].get("rows")},
                "abr": {"label": "ABN Bulk Extract", "url": "https://data.gov.au/data/dataset/abn-bulk-extract",
                        "extract_date": (cap.get("abr") or {}).get("extract_date"),
                        "records": (cap.get("abr") or {}).get("records")}},
            "series_start": {"bn": D.bn_from.isoformat(), "co_registrations": D.co_reg_from.isoformat(),
                             "co_deregistrations": D.co_dereg_from.isoformat()},
            "captured": cap, "attribution": ATTRIBUTION, "licence": LICENCE, "site": SITE_URL, "repo": REPO_URL}


def _gold(rules: classify.Rules, sdir: Path) -> dict:
    """Accuracy on the held-out test labels: company-held names (committed) and names held by
    sole traders (kept only in the encrypted state, as they may contain a person's name)."""
    out = {}
    for key, path in (("company", REPO / "rules" / "gold" / "company_test.csv"), ("sole_trader", sdir / "gold_ind.csv")):
        if path.exists():
            out[key] = classify.evaluate(classify.read_gold(path), rules)
    return out


def _classifier(rules: classify.Rules, gold: dict, ind: dict) -> dict:
    cov = {}
    for reg, r in ind["registers"].items():
        named = r["total"]["w52"] - sum(s["w52"] for s in r["structural"].values())
        cov[reg] = {"names": named, "classified": r["classified"]["w52"],
                    "share": round(r["classified"]["w52"] / named, 4) if named else None}
    return {"rules_version": rules.version, "categories": len([c for c in rules.categories if c["division"] != "structural"]),
            "keywords": len(rules.keywords), "weak_industry_words": rules.weak_industry_words,
            "coverage_last_52_weeks": cov, "gold": gold,
            "rules_url": f"{REPO_URL}/blob/main/rules/industry_rules.yaml"}


def _health(ctx: Ctx, D: Dates, con: duckdb.DuckDBPyConnection, out: dict) -> dict:
    w = cal.window(D.week, 52)
    bn_match = con.execute("""SELECT count(*), count(abr_state) FROM bn WHERE reg_dt BETWEEN $a AND $b""",
                           {"a": w[0], "b": w[1]}).fetchone()
    backfill = read_json(ctx.data / "backfill.json") or {}
    recon = _reconcile(ctx, out["series/monthly.json"], con)
    return {"data_through": {"bn": D.bn_through.isoformat(), "co": D.co_through.isoformat(),
                             "abr": D.abr_extract.isoformat() if D.abr_extract else None},
            "notes": D.notes,
            "bn_last_52_weeks_with_location": {"names": bn_match[0], "with_state": bn_match[1]},
            "backfill": {"rows": backfill.get("rows"), "sources": len(backfill.get("sources", [])),
                         "min_overlap": min((min(o["older_found_in_newer"], o["newer_found_in_older"])
                                             for o in backfill.get("overlaps", [])), default=None)},
            "reconciliation": recon}


def _reconcile(ctx: Ctx, monthly: dict, con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Our counts against figures ASIC publishes (data/reference/asic_published.csv)."""
    path = ctx.data / "reference" / "asic_published.csv"
    if not path.exists():
        return []
    ours_month = {m: v for m, v in zip(monthly["months"], monthly["co_registrations"]) if v is not None}
    out = []
    for r in csv.DictReader(path.open()):
        ours = None
        if r["measure"] == "company_registrations" and len(r["period"]) == 7:
            ours = ours_month.get(r["period"])
        elif r["measure"] == "business_name_registrations" and r["period"].startswith("FY"):
            y = int(r["period"][2:6])
            ours = con.execute("SELECT count(*) FROM bn WHERE reg_dt BETWEEN $a AND $b",
                               {"a": date(y, 7, 1), "b": date(y + 1, 6, 30)}).fetchone()[0]
        if ours is not None:
            asic = int(r["value"])
            out.append({"measure": r["measure"], "period": r["period"], "asic": asic, "ours": ours,
                        "difference": round(ours / asic - 1, 4)})
    return out


# ---------------------------------------------------------------- writing

def _dump(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def _write_all(stage: Path, ctx: Ctx, D: Dates, rules: classify.Rules, out: dict) -> None:
    if stage.exists():
        for p in sorted(stage.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
    for rel, obj in out.items():
        p = stage / API / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_dump({"meta": _common(D, rules, rel.removesuffix(".json"))} | obj))
    for name, header, rows, source in _csv_tables(out):
        p = stage / "csv" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow([*header, "source"])
        w.writerows([*r, CSV_SOURCE[source]] for r in rows)
        p.write_text(buf.getvalue())


def _csv_tables(out: dict):
    bn, co, mo = out["series/bn_weekly.json"], out["series/co_weekly.json"], out["series/monthly.json"]
    prov = bn["provisional_from"]
    yield ("bn_weekly.csv", ["week", "registrations", "cancellations", "provisional"],
           [[w, r, c, w >= prov] for w, r, c in zip(bn["weeks"], bn["registrations"], bn["cancellations"])], "bn")
    yield ("co_weekly.csv", ["week", "registrations", "super_trustee", "deregistrations", "provisional"],
           [[w, r, s, d, w >= prov] for w, r, s, d in zip(co["weeks"], co["registrations"], co["super_trustee"],
                                                        co["deregistrations"])], "co")
    keys = ["bn_registrations", "bn_cancellations", "co_registrations", "co_super_trustee", "co_deregistrations"]
    yield ("monthly.csv", ["month", *keys], [[m, *(mo[k][i] for k in keys)] for i, m in enumerate(mo["months"])], "bn_co")
    ind = out["industries.json"]
    for reg, r in ind["registers"].items():
        win = list(ind["windows"])
        yield (f"industries_{reg}.csv", ["category", "name", "division", *win],
               [[c["id"], c["name"], c["division"], *(c[k] for k in win)] for c in r["categories"]]
               + [["_structural_" + s, v["name"], "structural", *(v[k] for k in win)] for s, v in r["structural"].items()]
               + [["_unclassified", "Unclassified", "", *(r["unclassified"][k] for k in win)]], reg)
        if "yearly" in r:
            y = r["yearly"]
            yield (f"industries_{reg}_yearly.csv", ["year", "category", "registrations"],
                   [[yr, c, vals[i]] for c, vals in [*y["categories"].items(), ("_unclassified", y["unclassified"]),
                                                     ("_total", y["total"])] for i, yr in enumerate(y["years"])], reg)
    idx = out["words/index.json"]
    rows = [[w, *d["y"]] for k, v in out.items() if k.startswith("words/") and k != "words/index.json"
            for w, d in v.items()]
    yield ("words_yearly.csv", ["word", *idx["years"]], sorted(rows), "bn")
    pl = out["places.json"]
    yield ("places_states.csv", ["state", "population", "bn", "bn_per_10k", "co", "co_per_10k"],
           [[s["state"], s["population"], s["bn"], s["bn_per_10k"], s["co"], s["co_per_10k"]] for s in pl["states"]],
           "places")
    yield ("places_postcodes.csv", ["postcode", "state", "bn_registrations"],
           [[p["postcode"], p["state"], p["bn"]] for p in pl["postcodes"]], "places")
    ab = out["series/abn_flows.json"]["batches"]
    ev = ["new", "reactivated", "cancelled", "new_cancelled", "vanished", "reappeared", "gst_registered", "gst_cancelled"]
    yield ("abn_flows.csv", ["prev_extract", "extract", "span_days", *ev],
           [[b["prev_extract"], b["extract"], b["span_days"], *(b[e] for e in ev)] for b in ab], "abr")


def _commit_stage(stage: Path, data: Path) -> None:
    """Replace data/api/v1 and data/csv with the checked stage."""
    for sub in (API, "csv"):
        dst = data / sub
        if dst.exists():
            for p in sorted(dst.rglob("*"), reverse=True):
                if p.name == "meta.json" and p.parent == dst:
                    continue  # written last, so a failed run never looks published
                p.unlink() if p.is_file() else p.rmdir()
        for p in sorted((stage / sub).rglob("*")):
            t = dst / p.relative_to(stage / sub)
            if p.is_dir():
                t.mkdir(parents=True, exist_ok=True)
            else:
                t.parent.mkdir(parents=True, exist_ok=True)
                p.replace(t)


# ---------------------------------------------------------------- privacy

ABN_WEIGHTS = [10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19]
ABN_TEXT = re.compile(r"(?<![\d.])(\d{2} ?\d{3} ?\d{3} ?\d{3})(?![\d.])")


def abn_valid(s: str) -> bool:
    d = [int(c) for c in s]
    d[0] -= 1
    return d[0] >= 0 and sum(w * x for w, x in zip(ABN_WEIGHTS, d)) % 89 == 0


def _vocabulary(rules: classify.Rules) -> set[str]:
    """Multi-word text we wrote ourselves, which may coincide with somebody's registered name."""
    v = {c["name"].upper() for c in rules.categories} | {n.upper() for n in rules.divisions.values()}
    v |= {k for k, *_ in rules.keywords} | {s.upper() for s in metrics.STRUCTURES.values()}
    v |= {label.upper() for _, label, _ in metrics.THEMES}
    return v


def _strings(obj, out: set[str]) -> None:
    if isinstance(obj, str):
        out.add(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            _strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _strings(v, out)


def _privacy_check(con: duckdb.DuckDBPyConnection, stage: Path, vocab: set[str]) -> None:
    texts: set[str] = set()
    abns = 0
    for p in sorted(stage.rglob("*")):
        if not p.is_file():
            continue
        raw = p.read_text()
        abns += sum(abn_valid(m.group(1).replace(" ", "")) for m in ABN_TEXT.finditer(raw))
        if p.suffix == ".json":
            _strings(json.loads(raw), texts)
        else:
            for row in csv.reader(io.StringIO(raw)):
                texts.update(row)
    multi = sorted({t.strip().upper() for t in texts if " " in t.strip()} - vocab)
    con.execute("CREATE OR REPLACE TEMP TABLE out_text (t VARCHAR)")
    con.executemany("INSERT INTO out_text VALUES (?)", [(t,) for t in multi])
    hits = con.execute("""SELECT count(*) FROM out_text WHERE t IN (SELECT name_key FROM bn)
                          OR t IN (SELECT name_key FROM co)""").fetchone()[0]
    if abns or hits:
        raise PulseError(f"privacy check failed: {hits} output strings equal a registered name, "
                         f"{abns} numbers pass the ABN checksum; nothing was published")
    log(f"publish: privacy check passed ({len(multi)} multi-word strings, no names, no ABNs)")


# ---------------------------------------------------------------- frozen weeks and feed

def _frozen_words(ctx: Ctx) -> set[str]:
    """The rising words of every frozen week: their pages link to the word lookup for good."""
    return {w for p in (ctx.data / "weeks").glob("*.json") if p.name != "index.json"
            for w in json.loads(p.read_text()).get("rising_words", [])}


def _freeze_week(ctx: Ctx, D: Dates, out: dict) -> None:
    """Write data/weeks/<monday>.json the first time a week is the reporting week; never rewrite it."""
    path = ctx.data / "weeks" / f"{D.week.isoformat()}.json"
    if path.exists():
        return
    wk, ind = out["week.json"], out["industries.json"]["registers"]["bn"]
    movers = sorted((c for c in ind["categories"] if c["w13_prev"] >= 50),
                    key=lambda c: -abs(c["w13"] / c["w13_prev"] - 1))[:6]
    write_json(path, {"schema_version": SCHEMA_VERSION, "week": wk["week"], "compare": wk["compare"],
                      "published_at": utcnow().isoformat(timespec="seconds"), "code_version": code_version(),
                      "rules_version": out["classifier.json"]["rules_version"], "tiles": wk["tiles"],
                      "rising_words": [r["word"] for r in out["words_rising.json"]["rising"][:10]],
                      "industry_movers": [{"id": c["id"], "w13": c["w13"], "w13_prev": c["w13_prev"]} for c in movers],
                      "attribution": ATTRIBUTION})
    log(f"publish: froze week {D.week}")


def _feed(ctx: Ctx) -> None:
    every = sorted((p for p in (ctx.data / "weeks").glob("*.json") if p.name != "index.json"), reverse=True)
    index = []
    for p in every:
        w = json.loads(p.read_text())
        index.append({"start": w["week"]["start"], "end": w["week"]["end"], "published_at": w["published_at"]})
    write_json(ctx.data / "weeks" / "index.json", {"schema_version": SCHEMA_VERSION, "weeks": index,
                                                   "attribution": ATTRIBUTION})
    weeks = every[:FEED_ENTRIES]
    entries = []
    for p in weeks:
        w = json.loads(p.read_text())
        t = {x["id"]: x for x in w["tiles"]}
        start = date.fromisoformat(w["week"]["start"])
        fmt = lambda v: f"{v:,}" if isinstance(v, int) else "n/a"
        summary = (f"{fmt(t['bn_registrations']['week'])} new business names and "
                   f"{fmt(t['co_registrations']['week'])} new companies in the week of {start:%-d %B %Y}.")
        if w.get("rising_words"):
            summary += " Rising name words: " + ", ".join(w["rising_words"][:5]) + "."
        link = f"{SITE_URL}week.html?w={start.isoformat()}"
        entries.append(f"""  <entry>
    <title>Week of {start:%-d %B %Y}</title>
    <id>{link}</id>
    <link href="{escape(link)}"/>
    <updated>{w['published_at']}</updated>
    <summary>{escape(summary)}</summary>
  </entry>""")
    updated = json.loads(weeks[0].read_text())["published_at"] if weeks else utcnow().isoformat(timespec="seconds")
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>AU Business Pulse: new Australian businesses, week by week</title>
  <id>{SITE_URL}</id>
  <link href="{SITE_URL}"/>
  <link rel="self" href="{SITE_URL}data/feed.xml"/>
  <updated>{updated}</updated>
  <rights>{escape(ATTRIBUTION)}</rights>
  <author><name>AU Business Pulse</name></author>
{chr(10).join(entries)}
</feed>
"""
    (ctx.data / "feed.xml").write_text(xml)
