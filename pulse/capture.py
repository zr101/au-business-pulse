"""Capture: fold this week's upstream files into the encrypted state.

Capture runs only when upstream changed and never depends on the publish layer, so a site
bug can never cost a week of archive."""
from __future__ import annotations

import time
from datetime import date

import duckdb

from . import abr, asic, db, sources, state
from .util import Ctx, PulseError, log, read_json, utcnow, write_json

# Smallest believable file sizes (rows); anything below means a truncated or wrong file.
ROW_FLOORS = {"bn": 2_500_000, "co": 3_000_000, "abr": 18_000_000}
# A source whose row count moves more than this between captures fails the run for a human look.
MAX_ROW_SWING = 0.05
# Registered business names with an ABN that must find their holder in the ABR snapshot.
MIN_MATCH_SHARE = 0.98
# More than this share of the snapshot vanishing in one extract means a member went missing.
MAX_VANISHED_SHARE = 0.005
# New ABNs above this multiple of the trailing median of 7-day batches fail the run.
MAX_NEW_MULTIPLE = 3.0


def run(ctx: Ctx, bootstrap: bool = False, force: bool = False) -> dict | None:
    t0 = time.time()
    live = sources.resolve()
    ledger = read_json(ctx.data / "sources.json", {"schema_version": 1, "captured": {}})
    captured = ledger["captured"]
    todo = sources.changed(live, captured)
    if bootstrap:
        todo = set(sources.SOURCES)
    elif force:
        todo |= {"bn", "co"}
    if not todo:
        log("capture: upstream unchanged, nothing to do")
        return None
    log(f"capture: {sorted(todo)}")

    sdir = state.pull(ctx, bootstrap=bootstrap)
    files = sources.fetch(live, todo, ctx.work / "downloads")
    sources.moved_since(live, todo)

    con = db.connect(ctx.work / "capture.duckdb")
    meta = state.load(con, sdir)
    stats: dict = {}
    if "abr" in todo:
        stats["abr"] = _abr(con, files["abr"], ctx, meta)
    if "bn" in todo:
        stats["bn"] = asic.load_bn(con, files["bn"][0], ctx.work)
        _upsert_bn(con, _file_date(live["bn"]["zip"]))
    if "co" in todo:
        stats["co"] = asic.load_co(con, files["co"][0], ctx.work)
        _upsert_co(con, _file_date(live["co"]["zip"]))
    stats["matched"] = _match(con, meta.get("abr_extract"))
    _check(stats, captured)

    meta["rows"] = state.save(con, sdir, meta)
    con.close()
    state.push(ctx, sdir)

    now = utcnow().isoformat(timespec="seconds")
    for key in todo:
        s = stats.get(key, {})
        entry = {"last_modified": {p: info["last_modified"] for p, info in live[key].items()}, "captured_at": now}
        if key == "abr":
            entry |= {k: s[k] for k in ("extract_date", "records", "members", "events") if k in s}
            if s.get("skipped"):
                entry = captured.get("abr", entry) | {"last_modified": entry["last_modified"]}
        else:
            entry |= {"rows": s["rows"], "max_reg": s["max_reg"], "file_date": _file_date(live[key]["zip"])}
        captured[key] = entry
    write_json(ctx.data / "sources.json", ledger)
    log(f"capture: done in {time.time() - t0:.0f}s; state rows {meta['rows']}")
    return stats


def _file_date(info: dict) -> str:
    return info["last_modified"][:10]


def _abr(con: duckdb.DuckDBPyConnection, zips, ctx: Ctx, meta: dict) -> dict:
    s = abr.load(con, zips, ctx.work / "abr_tsv")
    prev, cur = meta.get("abr_extract"), s["extract_date"]
    if prev and cur <= prev:
        log(f"  ABR extract {cur} is not newer than the snapshot ({prev}); snapshot unchanged")
        con.execute("DROP TABLE abr_cur")
        return s | {"skipped": True}
    if prev:
        span = (date.fromisoformat(cur) - date.fromisoformat(prev)).days
        con.execute(EVENTS_SQL, {"prev": prev, "cur": cur, "span": span})
        s["events"] = dict(con.execute(
            "SELECT event, count(*) FROM abr_events WHERE curr_extract = $cur GROUP BY 1 ORDER BY 1",
            {"cur": cur}).fetchall())
        s["span_days"] = span
        s["snapshot_rows"] = con.execute("SELECT count(*) FROM abr_snapshot WHERE status <> 'GONE'").fetchone()[0]
        s["new_baseline"] = _new_baseline(con, cur)
    else:
        log("  ABR: first extract, no comparison yet")
    con.execute(SNAPSHOT_SQL, {"cur": cur})
    con.execute("DROP TABLE abr_snapshot; ALTER TABLE abr_snapshot_new RENAME TO abr_snapshot; DROP TABLE abr_cur")
    meta["abr_extract"] = cur
    return s


EVENTS_SQL = """
INSERT INTO abr_events
WITH j AS (
  SELECT p.abn AS p_abn, p.status AS p_status, p.gst_status AS p_gst, p.entity_type AS p_entity,
         p.state AS p_state, p.postcode AS p_postcode, p.status_from AS p_from,
         c.abn AS c_abn, c.status AS c_status, c.gst_status AS c_gst, c.entity_type AS c_entity,
         c.state AS c_state, c.postcode AS c_postcode, c.status_from AS c_from
  FROM abr_snapshot p FULL OUTER JOIN abr_cur c ON p.abn = c.abn),
e AS (
  SELECT *, unnest([
    CASE WHEN p_abn IS NULL AND c_status = 'ACT' THEN 'new'
         WHEN p_abn IS NULL AND c_status = 'CAN' THEN 'new_cancelled'
         WHEN p_status = 'GONE' AND c_abn IS NOT NULL THEN 'reappeared'
         WHEN c_abn IS NULL AND p_status <> 'GONE' THEN 'vanished'
         WHEN p_status = 'CAN' AND c_status = 'ACT' THEN 'reactivated'
         WHEN p_status = 'ACT' AND c_status = 'CAN' THEN 'cancelled' END,
    CASE WHEN p_abn IS NOT NULL AND c_abn IS NOT NULL AND p_status <> 'GONE'
              AND p_gst IS DISTINCT FROM 'ACT' AND c_gst = 'ACT' THEN 'gst_registered'
         WHEN p_abn IS NOT NULL AND c_abn IS NOT NULL AND p_status <> 'GONE'
              AND p_gst = 'ACT' AND c_gst IS DISTINCT FROM 'ACT' THEN 'gst_cancelled' END]) AS event
  FROM j)
SELECT $prev::DATE, $cur::DATE, $span, coalesce(c_abn, p_abn), event,
       coalesce(c_entity, p_entity), coalesce(c_state, p_state), coalesce(c_postcode, p_postcode),
       coalesce(c_gst, p_gst), coalesce(c_from, p_from)
FROM e WHERE event IS NOT NULL
"""

SNAPSHOT_SQL = """
CREATE OR REPLACE TABLE abr_snapshot_new AS
SELECT coalesce(c.abn, p.abn) AS abn,
       CASE WHEN c.abn IS NULL THEN 'GONE' ELSE c.status END AS status,
       CASE WHEN c.abn IS NULL THEN p.status_from ELSE c.status_from END AS status_from,
       CASE WHEN c.abn IS NULL THEN p.entity_type ELSE c.entity_type END AS entity_type,
       CASE WHEN c.abn IS NULL THEN p.state ELSE c.state END AS state,
       CASE WHEN c.abn IS NULL THEN p.postcode ELSE c.postcode END AS postcode,
       CASE WHEN c.abn IS NULL THEN p.asic_type ELSE c.asic_type END AS asic_type,
       CASE WHEN c.abn IS NULL THEN p.acn ELSE c.acn END AS acn,
       CASE WHEN c.abn IS NULL THEN p.gst_status ELSE c.gst_status END AS gst_status,
       CASE WHEN c.abn IS NULL THEN p.gst_from ELSE c.gst_from END AS gst_from,
       CASE WHEN c.abn IS NULL THEN p.updated ELSE c.updated END AS updated,
       CASE WHEN c.abn IS NULL THEN p.replaced ELSE c.replaced END AS replaced,
       coalesce(p.first_seen, $cur::DATE) AS first_seen,
       CASE WHEN c.abn IS NULL THEN p.last_seen ELSE $cur::DATE END AS last_seen
FROM abr_snapshot p FULL OUTER JOIN abr_cur c ON p.abn = c.abn
"""


def _new_baseline(con: duckdb.DuckDBPyConnection, cur: str) -> float | None:
    """Median count of 'new' ABNs over up to 8 earlier 7-day batches (None until 4 exist)."""
    rows = con.execute("""
        SELECT count(*) FROM abr_events
        WHERE event = 'new' AND span_days = 7 AND curr_extract < $cur::DATE
        GROUP BY curr_extract ORDER BY curr_extract DESC LIMIT 8""", {"cur": cur}).fetchall()
    if len(rows) < 4:
        return None
    vals = sorted(r[0] for r in rows)
    mid = len(vals) // 2
    return float(vals[mid]) if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def _upsert_bn(con: duckdb.DuckDBPyConnection, file_date: str) -> None:
    """Fold bn_file into bn_seen. Rows missing from the file (aged out) are kept as they were.
    Latest status and cancel date win; the first non-blank ABN is kept."""
    con.execute("""
        CREATE OR REPLACE TABLE bn_seen_new AS
        SELECT coalesce(f.name_key, s.name_key) AS name_key,
               CASE WHEN f.name_key IS NULL THEN s.reg_dt ELSE f.reg_dt END AS reg_dt,
               coalesce(f.state_num, s.state_num) AS state_num,
               coalesce(f.dup_no, s.dup_no) AS dup_no,
               CASE WHEN f.name_key IS NULL THEN s.bn_name ELSE f.bn_name END AS bn_name,
               CASE WHEN f.name_key IS NULL THEN s.status ELSE f.status END AS status,
               CASE WHEN f.name_key IS NULL THEN s.cancel_dt ELSE f.cancel_dt END AS cancel_dt,
               coalesce(s.abn, f.abn) AS abn,
               CASE WHEN f.name_key IS NULL THEN s.state_of_reg ELSE f.state_of_reg END AS state_of_reg,
               coalesce(s.first_seen, $d::DATE) AS first_seen,
               CASE WHEN f.name_key IS NULL THEN s.last_seen ELSE $d::DATE END AS last_seen,
               s.abr_matched, s.abr_entity, s.abr_state, s.abr_postcode, s.abr_gst, s.abr_gst_from,
               s.abr_status, s.abr_status_from
        FROM bn_seen s FULL OUTER JOIN bn_file f
          ON s.name_key = f.name_key AND s.reg_dt IS NOT DISTINCT FROM f.reg_dt
         AND s.state_num = f.state_num AND s.dup_no = f.dup_no""", {"d": file_date})
    con.execute("DROP TABLE bn_seen; ALTER TABLE bn_seen_new RENAME TO bn_seen; DROP TABLE bn_file")


def _upsert_co(con: duckdb.DuckDBPyConnection, file_date: str) -> None:
    """Fold co_file into co_seen, keyed by ACN; companies that age out are kept."""
    con.execute("""
        CREATE OR REPLACE TABLE co_seen_new AS
        SELECT coalesce(f.acn, s.acn) AS acn,
               CASE WHEN f.acn IS NULL THEN s.name ELSE f.name END AS name,
               CASE WHEN f.acn IS NULL THEN s.type ELSE f.type END AS type,
               CASE WHEN f.acn IS NULL THEN s.class ELSE f.class END AS class,
               CASE WHEN f.acn IS NULL THEN s.subclass ELSE f.subclass END AS subclass,
               CASE WHEN f.acn IS NULL THEN s.status ELSE f.status END AS status,
               CASE WHEN f.acn IS NULL THEN s.reg_dt ELSE f.reg_dt END AS reg_dt,
               CASE WHEN f.acn IS NULL THEN s.dereg_dt ELSE f.dereg_dt END AS dereg_dt,
               CASE WHEN f.acn IS NULL THEN s.prev_state ELSE f.prev_state END AS prev_state,
               coalesce(s.abn, f.abn) AS abn,
               coalesce(s.first_seen, $d::DATE) AS first_seen,
               CASE WHEN f.acn IS NULL THEN s.last_seen ELSE $d::DATE END AS last_seen,
               s.abr_matched, s.abr_abn, s.abr_entity, s.abr_state, s.abr_postcode, s.abr_gst,
               s.abr_status_from
        FROM co_seen s FULL OUTER JOIN co_file f ON s.acn = f.acn""", {"d": file_date})
    con.execute("DROP TABLE co_seen; ALTER TABLE co_seen_new RENAME TO co_seen; DROP TABLE co_file")


def _match(con: duckdb.DuckDBPyConnection, extract: str | None) -> dict:
    """Give still-unmatched names and companies their ABR attributes from the current snapshot.

    Matching retries every capture, because a holder's brand-new ABN can reach the ABR extract
    a week after the name or company appears. Once matched, attributes never change."""
    if extract is None:
        return {}
    before = con.execute("SELECT (SELECT count(*) FROM bn_seen), (SELECT count(*) FROM co_seen)").fetchone()
    p = {"x": extract}
    con.execute("""
        UPDATE bn_seen SET abr_matched = $x::DATE, abr_entity = a.entity_type, abr_state = a.state,
               abr_postcode = a.postcode, abr_gst = a.gst_status, abr_gst_from = a.gst_from,
               abr_status = a.status, abr_status_from = a.status_from
        FROM abr_snapshot a
        WHERE bn_seen.abr_matched IS NULL AND bn_seen.abn = a.abn AND a.status <> 'GONE'""", p)
    con.execute("""
        UPDATE co_seen SET abr_matched = $x::DATE, abr_abn = a.abn, abr_entity = a.entity_type,
               abr_state = a.state, abr_postcode = a.postcode, abr_gst = a.gst_status,
               abr_status_from = a.status_from
        FROM abr_snapshot a
        WHERE co_seen.abr_matched IS NULL AND co_seen.abn = a.abn AND a.status <> 'GONE'""", p)
    # Companies without an ABN on the ASIC file: the ABR carries the ACN for company entity types.
    con.execute("""
        UPDATE co_seen SET abr_matched = $x::DATE, abr_abn = a.abn, abr_entity = a.entity_type,
               abr_state = a.state, abr_postcode = a.postcode, abr_gst = a.gst_status,
               abr_status_from = a.status_from
        FROM (SELECT * FROM abr_snapshot
              WHERE acn IS NOT NULL AND entity_type IN ('PRV', 'PUB') AND status <> 'GONE'
              QUALIFY row_number() OVER (PARTITION BY acn ORDER BY status = 'ACT' DESC,
                                                                 status_from DESC, abn) = 1) a
        WHERE co_seen.abr_matched IS NULL AND co_seen.acn = a.acn""", p)
    after = con.execute("SELECT (SELECT count(*) FROM bn_seen), (SELECT count(*) FROM co_seen)").fetchone()
    if before != after:
        raise PulseError(f"ABR matching changed row counts {before} -> {after}")
    bn, bn_ok, co, co_ok = con.execute("""
        SELECT (SELECT count(*) FROM bn_seen WHERE status = 'Registered' AND abn IS NOT NULL),
               (SELECT count(*) FROM bn_seen WHERE status = 'Registered' AND abn IS NOT NULL AND abr_matched IS NOT NULL),
               (SELECT count(*) FROM co_seen WHERE status = 'REGD'),
               (SELECT count(*) FROM co_seen WHERE status = 'REGD' AND abr_matched IS NOT NULL)""").fetchone()
    return {"bn_registered_with_abn": bn, "bn_matched": bn_ok, "co_registered": co, "co_matched": co_ok}


def _check(stats: dict, captured: dict) -> None:
    """Capture checks: fail loudly on anything that looks like a broken or partial file."""
    problems = []
    for key in ("bn", "co"):
        if key not in stats:
            continue
        n, prev = stats[key]["rows"], (captured.get(key) or {}).get("rows")
        if n < ROW_FLOORS[key]:
            problems.append(f"{key}: only {n} rows (expected at least {ROW_FLOORS[key]})")
        if prev and abs(n - prev) / prev > MAX_ROW_SWING:
            problems.append(f"{key}: {n} rows vs {prev} last capture")
    a = stats.get("abr")
    if a and not a.get("skipped"):
        prev = (captured.get("abr") or {})
        if a["records"] < ROW_FLOORS["abr"]:
            problems.append(f"abr: only {a['records']} records")
        if prev.get("members") and a["members"] != prev["members"]:
            problems.append(f"abr: {a['members']} members vs {prev['members']} last capture")
        ev = a.get("events", {})
        if "snapshot_rows" in a and ev.get("vanished", 0) > a["snapshot_rows"] * MAX_VANISHED_SHARE:
            problems.append(f"abr: {ev['vanished']} ABNs vanished in one extract")
        base = a.get("new_baseline")
        if base and ev.get("new", 0) > base * MAX_NEW_MULTIPLE:
            problems.append(f"abr: {ev['new']} new ABNs vs trailing median {base:.0f}")
    m = stats.get("matched") or {}
    if m.get("bn_registered_with_abn") and m["bn_matched"] < MIN_MATCH_SHARE * m["bn_registered_with_abn"]:
        problems.append(f"matching: only {m['bn_matched']} of {m['bn_registered_with_abn']} registered names matched the ABR")
    for key in ("bn", "co", "abr"):
        if key in stats:
            log(f"  {key}: {stats[key]}")
    log(f"  matched: {m}")
    if problems:
        raise PulseError("capture checks failed:\n  " + "\n  ".join(problems))
