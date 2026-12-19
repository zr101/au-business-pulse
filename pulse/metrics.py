"""The public datasets, each computed from the archive tables built by publish.build_base().

Every function returns plain counts and shares (no names). Tables used:
  bn     every business-name registration known (our archive, then the 2010-2025 backfill),
         with its industry category; one row per registration (rid)
  co     every company seen (its current name), with its industry category or structure
  bn_words  the distinct words of each business name (rid, reg_dt, word, holder)
  co_words  the distinct words of each company name since the company series starts (reg_dt, postcode, word)
  abr_snapshot, abr_events  from the archive
Dates come from publish.Dates."""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

import duckdb

from . import dates as cal

# ABR entity type codes grouped for display. Anything not listed is "other".
ENTITY_GROUPS = {
    "individual": ["IND"],
    "company": ["PRV", "PUB", "COP"],
    "trust": ["DTT", "DIT", "FUT", "DST", "HYT", "FXT", "TRT", "PQT", "PTT", "CUT", "PUT", "CMT", "UIT"],
    "partnership": ["PTR", "FPT", "LPT"],
    "super_fund": ["SMF", "POF", "CSF", "NRF", "SAF"],
    "government": ["SGE", "LGE", "CGE", "TGE", "SGA", "LGA", "CGA", "TGA"],
}
ENTITY_SQL = "CASE " + " ".join(
    f"WHEN {{col}} IN ({', '.join(repr(c) for c in codes)}) THEN '{g}'" for g, codes in ENTITY_GROUPS.items()
) + " WHEN {col} IS NULL THEN 'unmatched' ELSE 'other' END"
ENTITY_ORDER = [*ENTITY_GROUPS, "other", "unmatched"]

STATES = ["NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT"]
# Company structures reported apart from industries.
STRUCTURES = {"super_trustee": "Super fund trustee companies (ASIC subclass PSTC)",
              "home_unit": "Home unit companies (ASIC subclass HUNT)",
              "acn_name": "Companies named only by their ACN"}
# Featured name themes: a registration counts once if its name holds any of the words.
THEMES = [
    ("ai", "AI", ["AI"]),
    ("padel", "Padel", ["PADEL"]),
    ("matcha", "Matcha", ["MATCHA"]),
    ("peptides", "Peptides", ["PEPTIDE", "PEPTIDES"]),
    ("agentic", "Agentic", ["AGENTIC"]),
    ("ndis", "NDIS", ["NDIS"]),
    ("vape_tobacco", "Vape & tobacco", ["VAPE", "VAPES", "VAPING", "TOBACCO", "TOBACCONIST"]),
    ("crypto", "Crypto", ["CRYPTO", "CRYPTOCURRENCY", "BITCOIN", "BLOCKCHAIN"]),
]
# Words too common or too empty to be a trend.
STOPWORDS = {"AND", "THE", "OF", "A", "AN", "BY", "FOR", "IN", "ON", "AT", "TO", "WITH", "CO", "MY", "OUR",
             "PTY", "LTD", "LIMITED", "TRUST", "TRUSTEE", "FOR", "AS", "IS", "IT"}
WORD_MIN_YEAR = 20        # a word enters the word index once some year has this many names using it
WORD_MIN_HOLDERS = 10     # ...from at least this many different holders in that same year
CO_WORD_MIN_POSTCODES = 10  # a company-name word enters the word cloud once some year has WORD_MIN_YEAR names
                            # using it from this many different postcodes
CLOUD_RECENT_WEEKS = 104  # the word cloud's recent file: the last year and the year before it
RISE_MIN = 30             # names needed in one of the two windows to be listed as rising or falling
RISE_MIN_HOLDERS = 15     # distinct holders needed, so one filer's batch of names cannot make a trend
POSTCODE_MIN = 20         # smallest postcode cell published
TOP_KEYWORDS = 5
# Who holds a business name, for the holder floors. ASIC drops the ABN from cancelled names, so where it
# is unknown, the names registered on one day count as one holder: bulk filers register in batches.
HOLDER_SQL = "coalesce(abn::VARCHAR, 'day ' || reg_dt::VARCHAR)"


def iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _weeks(start: date, end: date) -> list[date]:
    out, d = [], cal.monday(start)
    while d <= end:
        out.append(d)
        d += timedelta(weeks=1)
    return out


def _x(con, sql: str, params: dict):
    """Execute with just the parameters the statement names (DuckDB refuses extras)."""
    names = set(re.findall(r"\$(\w+)", sql))
    return con.execute(sql, {k: v for k, v in params.items() if k in names})


def _series(con, sql: str, params: dict, keys: list[date]) -> list[int]:
    got = dict(_x(con, sql, params).fetchall())
    return [int(got.get(k, 0)) for k in keys]


# ---------------------------------------------------------------- weekly and monthly series

def bn_weekly(con, D) -> dict:
    weeks = _weeks(D.bn_from, D.week_end)
    p = {"a": D.bn_from, "b": D.week_end}
    regs = _series(con, """SELECT date_trunc('week', reg_dt)::DATE, count(*) FROM bn
                           WHERE reg_dt BETWEEN $a AND $b GROUP BY 1""", p, weeks)
    cans = _series(con, """SELECT date_trunc('week', cancel_dt)::DATE, count(*) FROM bn
                           WHERE status = 'Deregistered' AND cancel_dt BETWEEN $a AND $b GROUP BY 1""", p, weeks)
    return {"weeks": [iso(w) for w in weeks], "registrations": regs, "cancellations": cans,
            "provisional_from": iso(D.provisional_from)}


def co_weekly(con, D) -> dict:
    weeks = _weeks(D.co_reg_from, D.week_end)
    p = {"a": D.co_reg_from, "b": D.week_end, "d": D.co_dereg_from}
    regs = _series(con, "SELECT date_trunc('week', reg_dt)::DATE, count(*) FROM co WHERE reg_dt BETWEEN $a AND $b GROUP BY 1",
                   p, weeks)
    pstc = _series(con, """SELECT date_trunc('week', reg_dt)::DATE, count(*) FROM co
                           WHERE reg_dt BETWEEN $a AND $b AND structure = 'super_trustee' GROUP BY 1""", p, weeks)
    dereg = _series(con, """SELECT date_trunc('week', dereg_dt)::DATE, count(*) FROM co
                            WHERE dereg_dt BETWEEN $d AND $b GROUP BY 1""", p, weeks)
    dereg = [n if w >= D.co_dereg_from else None for w, n in zip(weeks, dereg)]
    return {"weeks": [iso(w) for w in weeks], "registrations": regs, "super_trustee": pstc,
            "deregistrations": dereg, "deregistrations_from": iso(D.co_dereg_from),
            "provisional_from": iso(D.provisional_from)}


def abn_flows(con, D) -> dict:
    """One row per comparison of consecutive ABR extracts."""
    events = ["new", "reactivated", "cancelled", "new_cancelled", "vanished", "reappeared",
              "gst_registered", "gst_cancelled"]
    rows = con.execute(f"""
        SELECT prev_extract, curr_extract, any_value(span_days), event, {ENTITY_SQL.format(col='entity_type')} g, count(*)
        FROM abr_events GROUP BY prev_extract, curr_extract, event, g ORDER BY curr_extract""").fetchall()
    batches: dict = {}
    for prev, curr, span, event, group, n in rows:
        b = batches.setdefault(curr, {"prev_extract": iso(prev), "extract": iso(curr), "span_days": span,
                                      **{e: 0 for e in events}, "new_by_entity": {}})
        b[event] = b.get(event, 0) + n
        if event in ("new", "reactivated"):
            b["new_by_entity"][group] = b["new_by_entity"].get(group, 0) + n
    out = list(batches.values())
    return {"batches": out, "first_extract": iso(D.abr_first), "latest_extract": iso(D.abr_extract),
            "next_flow_expected": iso(D.abr_extract + timedelta(days=7)) if D.abr_extract and not out else None}


def monthly(con, D) -> dict:
    """Calendar months: business names from the first whole month of their series, companies from theirs."""
    months = cal.months_from(D.bn_from, D.week_end)
    p = {"a": months[0], "b": cal.month_end(months[-1])}
    q = lambda sql: _series(con, sql, p, months)
    co_first = cal.months_from(D.co_reg_from, D.week_end)[:1]
    dereg_first = cal.months_from(D.co_dereg_from, D.week_end)[:1]
    after = lambda vals, first: [n if first and m >= first[0] else None for m, n in zip(months, vals)]
    return {
        "months": [m.strftime("%Y-%m") for m in months],
        "bn_registrations": q("SELECT date_trunc('month', reg_dt)::DATE, count(*) FROM bn WHERE reg_dt BETWEEN $a AND $b GROUP BY 1"),
        "bn_cancellations": q("""SELECT date_trunc('month', cancel_dt)::DATE, count(*) FROM bn
                                 WHERE status = 'Deregistered' AND cancel_dt BETWEEN $a AND $b GROUP BY 1"""),
        "co_registrations": after(q("""SELECT date_trunc('month', reg_dt)::DATE, count(*) FROM co
                                       WHERE reg_dt BETWEEN $a AND $b GROUP BY 1"""), co_first),
        "co_super_trustee": after(q("""SELECT date_trunc('month', reg_dt)::DATE, count(*) FROM co
                                       WHERE reg_dt BETWEEN $a AND $b AND structure = 'super_trustee' GROUP BY 1"""), co_first),
        "co_deregistrations": after(q("""SELECT date_trunc('month', dereg_dt)::DATE, count(*) FROM co
                                         WHERE dereg_dt BETWEEN $a AND $b GROUP BY 1"""), dereg_first),
    }


# ---------------------------------------------------------------- this week

def week(D, bn: dict, co: dict, abn: dict) -> dict:
    """Tiles for the reporting week, each with the last 4 weeks against the same 4 weeks a year earlier."""
    cur = cal.window(D.week, 4)
    prev = cal.year_ago(cur)

    def tile(tid, series, weeks, note, extra=None):
        idx = {w: i for i, w in enumerate(weeks)}
        cur_keys = [iso(cal.monday(cur[0]) + timedelta(weeks=k)) for k in range(4)]
        prev_keys = [iso(cal.monday(prev[0]) + timedelta(weeks=k)) for k in range(4)]
        vals = [series[idx[k]] if k in idx else None for k in cur_keys]
        old = [series[idx[k]] if k in idx else None for k in prev_keys]
        four = sum(vals) if None not in vals else None
        four_prev = sum(old) if None not in old else None
        t = {"id": tid, "week": vals[-1], "four_weeks": four, "four_weeks_year_ago": four_prev,
             "change": round(four / four_prev - 1, 4) if four is not None and four_prev else None, "note": note}
        if four_prev is None:
            t["comparison_from"] = iso(_comparable_from(weeks, series))
        return t | (extra or {})

    pstc_idx = {w: i for i, w in enumerate(co["weeks"])}
    tiles = [
        tile("bn_registrations", bn["registrations"], bn["weeks"], None),
        tile("co_registrations", co["registrations"], co["weeks"], None,
             {"super_trustee": co["super_trustee"][pstc_idx[iso(D.week)]] if iso(D.week) in pstc_idx else None}),
        _abn_tile(abn),
        tile("bn_cancellations", bn["cancellations"], bn["weeks"], "lapsed or cancelled names: mostly not renewed, not closures"),
        tile("co_deregistrations", co["deregistrations"], co["weeks"], None),
    ]
    return {"week": {"start": iso(D.week), "end": iso(D.week_end), "holiday": cal.overlaps_holidays((D.week, D.week_end))},
            "compare": {"current": [iso(cur[0]), iso(cur[1])], "year_ago": [iso(prev[0]), iso(prev[1])],
                        "holiday": cal.overlaps_holidays(cur) or cal.overlaps_holidays(prev)},
            "provisional_from": iso(D.provisional_from), "tiles": tiles}


def _comparable_from(weeks: list[str], series: list) -> date | None:
    """First reporting week whose year-ago 4 weeks will all have data."""
    first = next((date.fromisoformat(w) for w, v in zip(weeks, series) if v is not None), None)
    return first + cal.YEAR + timedelta(weeks=3) if first else None


def _abn_tile(abn: dict) -> dict:
    b = abn["batches"]
    if not b:
        return {"id": "abn_new", "status": "pending", "week": None, "note": "includes contractors and gig workers",
                "first_flow_expected": abn["next_flow_expected"]}
    last = b[-1]
    weekly = [x for x in b if x["span_days"] == 7]
    t = {"id": "abn_new", "status": "ok", "extract": last["extract"], "span_days": last["span_days"],
         "week": last["new"] + last["reactivated"], "new": last["new"], "reactivated": last["reactivated"],
         "note": "includes contractors and gig workers", "change": None}
    # 4 weeks now and the same 4 weeks a year earlier, all 7-day spans
    by = {x["extract"]: x["new"] + x["reactivated"] for x in weekly}
    cur = [by.get(iso(date.fromisoformat(last["extract"]) - timedelta(weeks=k))) for k in range(4)]
    old = [by.get(iso(date.fromisoformat(last["extract"]) - cal.YEAR - timedelta(weeks=k))) for k in range(4)]
    if None not in cur and None not in old:
        t |= {"four_weeks": sum(cur), "four_weeks_year_ago": sum(old), "change": round(sum(cur) / sum(old) - 1, 4)}
    return t


# ---------------------------------------------------------------- industries

def industries(con, D, rules) -> dict:
    w13 = cal.window(D.week, 13)
    w52 = cal.window(D.week, 52)
    windows = {"w13": w13, "w13_prev": cal.year_ago(w13), "w52": w52, "w52_prev": cal.year_ago(w52)}
    out = {"windows": {k: [iso(a), iso(b)] for k, (a, b) in windows.items()}, "registers": {},
           "min_keyword_names": WORD_MIN_YEAR, "min_keyword_holders": WORD_MIN_HOLDERS}
    for reg, table, label in (("bn", "bn", "Business names"), ("co", "co", "Companies")):
        filt = ", ".join(f"count(*) FILTER (WHERE reg_dt BETWEEN ${k}_a AND ${k}_b) AS {k}" for k in windows)
        p = {f"{k}_{e}": d for k, w in windows.items() for e, d in zip("ab", w)}
        key = "coalesce(structure, category, '_none')" if reg == "co" else "coalesce(category, '_none')"
        counts = {r[0]: dict(zip(windows, r[1:])) for r in con.execute(
            f"SELECT {key} k, {filt} FROM {table} GROUP BY 1", p).fetchall()}
        kw = {}
        for cat, keyword, n in con.execute(f"""
                SELECT category, keyword, count(*) n FROM {table}
                WHERE category IS NOT NULL AND {'structure IS NULL AND' if reg == 'co' else ''} reg_dt BETWEEN $a AND $b
                GROUP BY category, keyword HAVING count(*) >= {WORD_MIN_YEAR}
                {f'AND count(DISTINCT {HOLDER_SQL}) >= {WORD_MIN_HOLDERS}' if reg == 'bn' else ''} QUALIFY row_number() OVER (PARTITION BY category ORDER BY n DESC, keyword) <= {TOP_KEYWORDS}
                ORDER BY category, n DESC, keyword""", {"a": w52[0], "b": w52[1]}).fetchall():
            kw.setdefault(cat, []).append([keyword, n])
        zero = {k: 0 for k in windows}
        cats, divs, structural = [], {}, {}
        for c in rules.categories:
            n = counts.get(c["id"], zero)
            row = {"id": c["id"], "name": c["name"], "division": c["division"], **n, "top_keywords": kw.get(c["id"], [])}
            if c["division"] == "structural":
                structural[c["id"]] = {"name": c["name"], **n}
                continue
            cats.append(row)
            d = divs.setdefault(c["division"], {"id": c["division"], "name": rules.divisions[c["division"]], **zero})
            for k in windows:
                d[k] += n[k]
        if reg == "co":
            for s, name in STRUCTURES.items():
                structural[s] = {"name": name, **counts.get(s, zero)}
        total = {k: sum(v[k] for v in counts.values()) for k in windows}
        r = {"label": label, "total": total, "unclassified": counts.get("_none", zero),
             "structural": structural, "classified": {k: sum(c[k] for c in cats) for k in windows},
             "categories": cats, "divisions": [divs[d] for d in sorted(divs)]}
        if reg == "bn":
            r["yearly"] = _yearly(con, D, rules)
        r["monthly"] = _monthly_categories(con, D, table, reg)
        out["registers"][reg] = r
    return out


def _yearly(con, D, rules) -> dict:
    rows = con.execute("""SELECT year(reg_dt) y, coalesce(category, '_none'), count(*) FROM bn
                          WHERE reg_dt BETWEEN $a AND $b GROUP BY ALL""", {"a": D.bn_from, "b": D.week_end}).fetchall()
    years = list(range(D.bn_from.year, D.week_end.year + 1))
    by: dict = {}
    for y, c, n in rows:
        by.setdefault(c, {})[y] = n
    tot = {y: sum(v.get(y, 0) for v in by.values()) for y in years}
    return {"years": years, "partial": {str(years[0]): f"from {iso(D.bn_from)}", str(years[-1]): f"to {iso(D.week_end)}"},
            "total": [tot[y] for y in years], "unclassified": [by.get("_none", {}).get(y, 0) for y in years],
            "categories": {c["id"]: [by.get(c["id"], {}).get(y, 0) for y in years] for c in rules.categories}}


def _monthly_categories(con, D, table: str, reg: str) -> dict:
    months = cal.complete_months(D.week_end, 36)
    start = D.co_reg_from if reg == "co" else D.bn_from
    months = [m for m in months if m >= start]
    if not months:
        return {"months": [], "total": [], "categories": {}}
    end = cal.month_end(months[-1])
    key = "coalesce(structure, category, '_none')" if reg == "co" else "coalesce(category, '_none')"
    rows = con.execute(f"""SELECT date_trunc('month', reg_dt)::DATE m, {key}, count(*) FROM {table}
                           WHERE reg_dt BETWEEN $a AND $b GROUP BY ALL""", {"a": months[0], "b": end}).fetchall()
    by: dict = {}
    for m, c, n in rows:
        by.setdefault(c, {})[m] = n
    return {"months": [m.strftime("%Y-%m") for m in months],
            "total": [sum(v.get(m, 0) for v in by.values()) for m in months],
            "categories": {c: [v.get(m, 0) for m in months] for c, v in sorted(by.items())}}


# ---------------------------------------------------------------- words and themes

def words(con, D, also: list[str] = ()) -> tuple[dict, dict[str, dict]]:
    """The word index: names per year (since the series start) and per month (up to 36 months), for every
    word that some year used in at least WORD_MIN_YEAR names from WORD_MIN_HOLDERS holders, plus the words
    in `also` (every word a published list links to) that were used since the series start.
    Returns (index, shards by first character)."""
    years = list(range(D.bn_from.year, D.week_end.year + 1))
    months = [m for m in cal.complete_months(D.week_end, 36) if m >= D.bn_from]
    m_end = cal.month_end(months[-1])
    con.execute(f"""CREATE OR REPLACE TEMP TABLE wy AS
        SELECT word, year(reg_dt) y, count(*) n, count(DISTINCT holder) h FROM bn_words WHERE reg_dt BETWEEN $a AND $b
        AND regexp_matches(word, '[A-Z]') AND length(word) >= 2 GROUP BY 1, 2""", {"a": D.bn_from, "b": D.week_end})
    con.execute(f"""CREATE OR REPLACE TEMP TABLE keep AS
        SELECT word FROM wy WHERE n >= {WORD_MIN_YEAR} AND h >= {WORD_MIN_HOLDERS}
        UNION SELECT unnest($also::VARCHAR[])""", {"also": list(also)})
    yearly: dict = {}
    for w, y, n in con.execute("SELECT word, y, n FROM wy SEMI JOIN keep USING (word)").fetchall():
        yearly.setdefault(w, {})[y] = n
    monthly: dict = {}
    for w, m, n in con.execute("""SELECT word, date_trunc('month', reg_dt)::DATE, count(*) FROM bn_words
                                  SEMI JOIN keep USING (word) WHERE reg_dt BETWEEN $a AND $b GROUP BY ALL""",
                               {"a": months[0], "b": m_end}).fetchall():
        monthly.setdefault(w, {})[m] = n
    year_tot = _series(con, "SELECT year(reg_dt), count(*) FROM bn WHERE reg_dt BETWEEN $a AND $b GROUP BY 1",
                       {"a": D.bn_from, "b": D.week_end}, years)
    month_tot = _series(con, "SELECT date_trunc('month', reg_dt)::DATE, count(*) FROM bn WHERE reg_dt BETWEEN $a AND $b GROUP BY 1",
                        {"a": months[0], "b": m_end}, months)
    shards: dict[str, dict] = {}
    for w in sorted(yearly, key=lambda w: (-sum(yearly[w].values()), w)):
        key = w[0] if w[0].isalpha() else "0"
        shards.setdefault(key, {})[w] = {"y": [yearly[w].get(y, 0) for y in years],
                                         "m": [monthly.get(w, {}).get(m, 0) for m in months]}
    index = {"years": years, "year_totals": year_tot, "partial": {str(years[0]): f"from {iso(D.bn_from)}",
                                                                  str(years[-1]): f"to {iso(D.week_end)}"},
             "months": [m.strftime("%Y-%m") for m in months], "month_totals": month_tot,
             "min_names_in_a_year": WORD_MIN_YEAR, "min_holders_in_a_year": WORD_MIN_HOLDERS,
             "words": sorted(yearly, key=lambda w: (-sum(yearly[w].values()), w)),
             "shards": sorted(shards)}
    return index, shards


def themes(con, D, index: dict) -> dict:
    years, months = index["years"], [date.fromisoformat(m + "-01") for m in index["months"]]
    m_end = cal.month_end(months[-1])
    out = []
    for tid, label, wl in THEMES:
        p = {"w": wl, "a": D.bn_from, "b": D.week_end}
        y = _series(con, """SELECT year(reg_dt), count(DISTINCT rid) FROM bn_words
                            WHERE word IN (SELECT unnest($w::VARCHAR[])) AND reg_dt BETWEEN $a AND $b GROUP BY 1""", p, years)
        m = _series(con, """SELECT date_trunc('month', reg_dt)::DATE, count(DISTINCT rid) FROM bn_words
                            WHERE word IN (SELECT unnest($w::VARCHAR[])) AND reg_dt BETWEEN $a AND $b GROUP BY 1""",
                    p | {"a": months[0], "b": m_end}, months)
        out.append({"id": tid, "label": label, "words": wl, "yearly": y, "monthly": m})
    return {"years": years, "year_totals": index["year_totals"], "partial": index["partial"],
            "months": index["months"], "month_totals": index["month_totals"], "themes": out}


def rising(con, D) -> dict:
    """Words used more (or less) often in the last 13 weeks than in the same 13 weeks a year earlier,
    per 10,000 new names, ranked by how much they moved at the least (the 95% interval's near end).
    Bulk filers are held back by a minimum number of distinct holders."""
    cur = cal.window(D.week, 13)
    prev = cal.year_ago(cur)
    p = {"ca": cur[0], "cb": cur[1], "pa": prev[0], "pb": prev[1]}
    n_cur, n_prev = con.execute("""SELECT count(*) FILTER (WHERE reg_dt BETWEEN $ca AND $cb),
                                          count(*) FILTER (WHERE reg_dt BETWEEN $pa AND $pb) FROM bn""", p).fetchone()
    rows = con.execute(f"""
        SELECT word,
               count(*) FILTER (WHERE reg_dt BETWEEN $ca AND $cb) n,
               count(*) FILTER (WHERE reg_dt BETWEEN $pa AND $pb) n_prev,
               count(DISTINCT holder) FILTER (WHERE reg_dt BETWEEN $ca AND $cb) h,
               count(DISTINCT holder) FILTER (WHERE reg_dt BETWEEN $pa AND $pb) h_prev
        FROM bn_words WHERE (reg_dt BETWEEN $ca AND $cb OR reg_dt BETWEEN $pa AND $pb)
          AND regexp_matches(word, '[A-Z]') AND length(word) >= 2
        GROUP BY word HAVING n >= {RISE_MIN} OR n_prev >= {RISE_MIN}""", p).fetchall()
    items = []
    for w, n, np_, h, hp in rows:
        if w in STOPWORDS or w.isdigit() or not (n_cur and n_prev):
            continue
        # log rate ratio with a 95% interval; a word is listed only if the whole interval moved
        lr = math.log(((n + 0.5) / n_cur) / ((np_ + 0.5) / n_prev))
        se = math.sqrt(1 / (n + 0.5) + 1 / (np_ + 0.5))
        items.append({"word": w, "names": n, "names_year_ago": np_, "holders": h, "holders_year_ago": hp,
                      "per_10k": round(1e4 * n / n_cur, 2), "per_10k_year_ago": round(1e4 * np_ / n_prev, 2),
                      "ratio_low": round(math.exp(lr - 1.96 * se), 3), "ratio_high": round(math.exp(lr + 1.96 * se), 3)})
    up = sorted((i for i in items if i["holders"] >= RISE_MIN_HOLDERS and i["ratio_low"] > 1),
                key=lambda i: (-i["ratio_low"], i["word"]))[:40]
    down = sorted((i for i in items if i["holders_year_ago"] >= RISE_MIN_HOLDERS and i["ratio_high"] < 1),
                  key=lambda i: (i["ratio_high"], i["word"]))[:40]
    return {"window": [iso(cur[0]), iso(cur[1])], "year_ago": [iso(prev[0]), iso(prev[1])],
            "names": n_cur, "names_year_ago": n_prev, "min_names": RISE_MIN, "min_holders": RISE_MIN_HOLDERS,
            "rising": up, "falling": down}


def dispersion(counts: list[list[int]], totals: list[int], top: int = 100) -> float:
    """How much more the weekly share of a common word varies than chance alone would make it vary.

    For consecutive weeks with a and b names using the word out of A and B new names, and the word's share s
    over all the weeks, (a/A - b/B)^2 / (s (1/A + 1/B)) averages 1 when names arrive independently. Batches
    of names from one filer push it up. Returns the median over the `top` most used words, never below 1,
    for widening the ranges of changes in share."""
    if len(counts) < 2:
        return 1.0
    sums: dict[int, int] = {}
    for row in counts:
        for i, n in enumerate(row):
            if n:
                sums[i] = sums.get(i, 0) + n
    all_names = sum(totals)
    per_word = []
    for i in sorted(sums, key=lambda i: (-sums[i], i))[:top]:
        s = sums[i] / all_names
        col = [row[i] if i < len(row) else 0 for row in counts]
        z = [(col[k] / totals[k] - col[k + 1] / totals[k + 1]) ** 2 / (s * (1 / totals[k] + 1 / totals[k + 1]))
             for k in range(len(col) - 1) if totals[k] and totals[k + 1]]
        if z:
            per_word.append(sum(z) / len(z))
    if not per_word:
        return 1.0
    per_word.sort()
    mid = len(per_word) // 2
    med = per_word[mid] if len(per_word) % 2 else (per_word[mid - 1] + per_word[mid]) / 2
    return round(max(1.0, med), 2)


def cloud(con, D, bn_vocab: list[str]) -> dict[str, dict]:
    """Weekly word counts for the word cloud, so a reader can total any run of weeks.
    Business names use the words of the word index. Company names use the words that some year used in at
    least WORD_MIN_YEAR company names from CO_WORD_MIN_POSTCODES different postcodes (the ABR's main
    business location), a floor that one family's or one formation agent's companies cannot pass.
    STOPWORDS are left out of both. Returns files by name: "index", then per register "{reg}-recent"
    (the last CLOUD_RECENT_WEEKS weeks) and "{reg}-{year}" (the weeks whose Monday falls in that year).
    Each count file names its own columns, because the word order changes with every publish and a reader's
    tab may hold an older index."""
    co_vocab = [w for (w,) in con.execute(f"""
        SELECT DISTINCT word FROM (
            SELECT word FROM co_words WHERE reg_dt BETWEEN $a AND $b AND regexp_matches(word, '[A-Z]') AND length(word) >= 2
            GROUP BY word, year(reg_dt)
            HAVING count(*) >= {WORD_MIN_YEAR} AND count(DISTINCT postcode) >= {CO_WORD_MIN_POSTCODES})""",
        {"a": D.co_reg_from, "b": D.week_end}).fetchall()]
    files: dict[str, dict] = {}
    registers = {}
    for reg, words_table, table, start, vocab in (("bn", "bn_words", "bn", D.bn_from, bn_vocab),
                                                  ("co", "co_words", "co", D.co_reg_from, co_vocab)):
        weeks = _weeks(start, D.week_end)
        p = {"a": start, "b": D.week_end, "w": sorted(set(vocab) - STOPWORDS)}
        _x(con, f"""CREATE OR REPLACE TEMP TABLE cv AS
            SELECT word, row_number() OVER (ORDER BY count(*) DESC, word) - 1 AS i FROM {words_table}
            WHERE reg_dt BETWEEN $a AND $b AND word IN (SELECT unnest($w::VARCHAR[])) GROUP BY word""", p)
        order = [w for (w,) in con.execute("SELECT word FROM cv ORDER BY i").fetchall()]
        sparse = {wk: (ix, ns) for wk, ix, ns in _x(con, f"""
            SELECT wk, list(i ORDER BY i), list(n ORDER BY i) FROM (
                SELECT date_trunc('week', reg_dt)::DATE wk, i, count(*) n FROM {words_table} JOIN cv USING (word)
                WHERE reg_dt BETWEEN $a AND $b GROUP BY ALL) GROUP BY wk""", p).fetchall()}
        totals = _series(con, f"SELECT date_trunc('week', reg_dt)::DATE, count(*) FROM {table} WHERE reg_dt BETWEEN $a AND $b GROUP BY 1",
                         p, weeks)
        counts = []
        for wk in weeks:                     # dense per week, in word order (most used first), trailing zeros cut
            ix, ns = sparse.get(wk, ([], []))
            row = [0] * (ix[-1] + 1 if ix else 0)
            for i, n in zip(ix, ns):
                row[i] = n
            counts.append(row)

        def part(sel: list[int]) -> dict:
            width = max((len(counts[k]) for k in sel), default=0)
            return {"weeks": [iso(weeks[k]) for k in sel], "words": order[:width], "total": [totals[k] for k in sel],
                    "counts": [counts[k] for k in sel]}

        years = sorted({w.year for w in weeks})
        for y in years:
            files[f"{reg}-{y}"] = part([k for k, w in enumerate(weeks) if w.year == y])
        recent = list(range(max(0, len(weeks) - CLOUD_RECENT_WEEKS), len(weeks)))
        files[f"{reg}-recent"] = part(recent)
        settled = [k for k in recent if weeks[k] < D.provisional_from]
        registers[reg] = {"from": iso(weeks[0]), "to": iso(D.week_end), "years": years,
                          "recent_from": iso(weeks[recent[0]]), "words": order,
                          "dispersion": dispersion([counts[k] for k in settled], [totals[k] for k in settled])}
    files["index"] = {"recent_weeks": CLOUD_RECENT_WEEKS, "provisional_from": iso(D.provisional_from),
                      "min_names_in_a_year": WORD_MIN_YEAR, "min_holders_in_a_year": WORD_MIN_HOLDERS,
                      "min_postcodes_in_a_year": CO_WORD_MIN_POSTCODES, "registers": registers}
    return files


# ---------------------------------------------------------------- places and who is starting

def places(con, D, population: dict[str, int]) -> dict:
    w = cal.window(D.week, 52)
    p = {"a": w[0], "b": w[1]}
    out = {"window": [iso(w[0]), iso(w[1])], "population_period": population.get("_period"), "states": [],
           "coverage": {}, "postcodes": [], "min_postcode_names": POSTCODE_MIN}
    by = {}
    for reg in ("bn", "co"):
        rows = dict(con.execute(f"""SELECT coalesce(abr_state, '_unmatched'), count(*) FROM {reg}
                                    WHERE reg_dt BETWEEN $a AND $b {"AND structure IS DISTINCT FROM 'super_trustee'" if reg == 'co' else ''}
                                    GROUP BY 1""", p).fetchall())
        by[reg] = rows
        total = sum(rows.values())
        out["coverage"][reg] = {"total": total, "with_state": sum(v for k, v in rows.items() if k in STATES)}
    for s in STATES:
        pop = population.get(s)
        row = {"state": s, "population": pop}
        for reg in ("bn", "co"):
            n = by[reg].get(s, 0)
            row[reg] = n
            row[f"{reg}_per_10k"] = round(1e4 * n / pop, 2) if pop else None
        out["states"].append(row)
    out["postcodes"] = [{"postcode": pc, "state": st, "bn": n} for pc, st, n in con.execute(f"""
        SELECT abr_postcode, abr_state, count(*) n FROM bn
        WHERE reg_dt BETWEEN $a AND $b AND abr_postcode IS NOT NULL AND abr_state IS NOT NULL
        GROUP BY 1, 2 HAVING n >= {POSTCODE_MIN} ORDER BY n DESC, 1""", p).fetchall()]
    return out


def starting(con, D) -> dict:
    """Who is behind new names and companies, from their ABR record when first matched."""
    w = cal.window(D.week, 52)
    p = {"a": w[0], "b": w[1]}
    ent = ENTITY_SQL.format(col="abr_entity")
    entity = dict(con.execute(f"SELECT {ent}, count(*) FROM bn WHERE reg_dt BETWEEN $a AND $b GROUP BY 1", p).fetchall())
    age = dict(con.execute("""
        SELECT CASE WHEN abr_status_from IS NULL THEN 'unknown'
                    WHEN abr_status <> 'ACT' OR abr_status_from > reg_dt + 7 THEN 'status_changed'
                    WHEN reg_dt - abr_status_from <= 30 THEN '0-30'
                    WHEN reg_dt - abr_status_from <= 365 THEN '31-365' ELSE 'over_365' END, count(*)
        FROM bn WHERE reg_dt BETWEEN $a AND $b GROUP BY 1""", p).fetchall())
    gst = dict(con.execute(f"""SELECT coalesce(abr_gst, 'unmatched'), count(*) FROM bn
                               WHERE reg_dt BETWEEN $a AND $b GROUP BY 1""", p).fetchall())
    months = [m for m in cal.complete_months(D.week_end, 13) if m >= D.bn_from]
    m_end = cal.month_end(months[-1])
    em: dict = {}
    for m, g, n in con.execute(f"""SELECT date_trunc('month', reg_dt)::DATE, {ent}, count(*) FROM bn
                                   WHERE reg_dt BETWEEN $a AND $b GROUP BY ALL""", {"a": months[0], "b": m_end}).fetchall():
        em.setdefault(g, {})[m] = n
    # Still-active ABNs by the date their current status began: survivors only, so older months
    # undercount ABNs since cancelled. Never joined to the extract-comparison flows.
    am = cal.complete_months(min(D.abr_extract or D.week_end, D.week_end), 36)
    a_end = cal.month_end(am[-1])
    sm: dict = {}
    gst30: dict = {}
    for m, g, n, n_gst in con.execute(f"""
            SELECT date_trunc('month', status_from)::DATE, {ENTITY_SQL.format(col='entity_type')}, count(*),
                   count(*) FILTER (WHERE gst_status = 'ACT' AND gst_from <= status_from + 30)
            FROM abr_snapshot WHERE status = 'ACT' AND status_from BETWEEN $a AND $b GROUP BY ALL""",
                                      {"a": am[0], "b": a_end}).fetchall():
        sm.setdefault(g, {})[m] = n
        gst30.setdefault(g, {})[m] = n_gst
    return {
        "window": [iso(w[0]), iso(w[1])],
        "bn_holders": {"entity": {g: entity.get(g, 0) for g in ENTITY_ORDER},
                       "abn_age_days": {k: age.get(k, 0) for k in ("0-30", "31-365", "over_365", "status_changed", "unknown")},
                       "gst_when_matched": {"registered": gst.get("ACT", 0), "not_registered": gst.get("NON", 0),
                                            "cancelled": gst.get("CAN", 0), "unmatched": gst.get("unmatched", 0)}},
        "bn_holders_monthly": {"months": [m.strftime("%Y-%m") for m in months],
                               "entity": {g: [em.get(g, {}).get(m, 0) for m in months] for g in ENTITY_ORDER}},
        "active_abns_by_status_month": {
            "label": "Still-active ABNs by the month their current status began",
            "months": [m.strftime("%Y-%m") for m in am],
            "entity": {g: [sm.get(g, {}).get(m, 0) for m in am] for g in ENTITY_ORDER if g != "unmatched"},
            "gst_within_30_days": {g: [gst30.get(g, {}).get(m, 0) for m in am] for g in ENTITY_ORDER if g != "unmatched"},
            "extract": iso(D.abr_extract)},
    }
