"""Load ASIC's Business Names and Companies files (tab-separated, UTF-8 BOM, CRLF, no quoting)."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import duckdb

from . import db
from .util import PulseError

BN_COLUMNS = ["REGISTER_NAME", "BN_NAME", "BN_STATUS", "BN_REG_DT", "BN_CANCEL_DT",
              "BN_STATE_NUM", "BN_STATE_OF_REG", "BN_ABN"]
CO_COLUMNS = ["Company Name", "ACN", "Type", "Class", "Sub Class", "Status", "Date of Registration",
              "Date of Deregistration", "Previous State of Registration", "State Registration number",
              "Modified since last report", "Current Name Indicator", "ABN", "Current Name",
              "Current Name Start Date"]

# Value-level problems (unparseable dates, malformed ABNs) are tolerated up to this share of rows,
# so one odd row never costs a week of archive; more than that means the format changed.
MAX_BAD_SHARE = 0.001

# DD/MM/YYYY; 1753 is a placeholder for "unknown" (it is SQL Server's minimum date).
DATE = "CASE WHEN {c} LIKE '%/1753' THEN NULL ELSE try_strptime({c}, '%d/%m/%Y')::DATE END"
BAD_DATE = "({c} IS NOT NULL AND {c} NOT LIKE '%/1753' AND try_strptime({c}, '%d/%m/%Y') IS NULL)"


def extract_csv(zip_path: Path, out_dir: Path) -> Path:
    """Extract the single CSV member (zipfile verifies its CRC as it reads)."""
    with zipfile.ZipFile(zip_path) as z:
        files = [i for i in z.infolist() if not i.is_dir()]
        if len(files) != 1 or not files[0].filename.lower().endswith(".csv"):
            raise PulseError(f"{zip_path.name}: expected exactly one CSV member, found {len(files)} files")
        out = out_dir / Path(files[0].filename).name  # never trust member paths
        with z.open(files[0]) as src, open(out, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
    return out


def check_header(path: Path, expected: list[str]) -> None:
    with open(path, "rb") as f:
        got = f.readline(1 << 16).decode("utf-8-sig", errors="replace").rstrip("\r\n").split("\t")
    if got != expected:
        missing = [c for c in expected if c not in got]
        raise PulseError(f"{path.name}: header changed ({len(got)} columns; missing {missing})")


def _tolerate(name: str, stats: dict, rows: int, keys: list[str]) -> None:
    bad = {k: stats[k] for k in keys if stats[k]}
    if any(v > rows * MAX_BAD_SHARE for v in bad.values()):
        raise PulseError(f"{name}: too many malformed values {bad} in {rows} rows")


def load_bn(con: duckdb.DuckDBPyConnection, zip_path: Path, work: Path) -> dict:
    """Create table bn_file: one row per registration, keyed by (name_key, reg_dt, state_num, dup_no)."""
    csv = extract_csv(zip_path, work)
    check_header(csv, BN_COLUMNS)
    db.read_tsv(con, "bn_raw", csv, BN_COLUMNS, header=True)
    csv.unlink()
    stats = normalise_bn(con, "bn_raw", "bn_file", "business names")
    stats["max_reg"] = str(con.execute("SELECT max(reg_dt) FROM bn_file").fetchone()[0])
    return stats


# ABNs written by pandas as floats ("12345678901.0") are repaired before the 11-digit check.
ABN = r"regexp_replace(BN_ABN, '\.0$', '')"


def normalise_bn(con: duckdb.DuckDBPyConnection, raw: str, out: str, label: str) -> dict:
    """Turn a raw business-names table (ASIC's column names, all text) into the registration shape.

    The registration key is (name_key, reg_dt, state_num, dup_no): ASIC publishes no id, and the
    same name can be registered twice on one day (0.02% of rows), which dup_no tells apart."""
    d = {c: DATE.format(c=c) for c in ("BN_REG_DT", "BN_CANCEL_DT")}
    con.execute(rf"""
        CREATE OR REPLACE TABLE {out} AS
        WITH p AS (
          SELECT regexp_replace(trim(BN_NAME), '\s+', ' ', 'g')            AS bn_name,
                 upper(regexp_replace(trim(BN_NAME), '\s+', ' ', 'g'))     AS name_key,
                 {d['BN_REG_DT']}                                         AS reg_dt,
                 coalesce(nullif(trim(BN_STATE_NUM), ''), '')             AS state_num,
                 BN_STATUS                                                 AS status,
                 {d['BN_CANCEL_DT']}                                      AS cancel_dt,
                 CASE WHEN regexp_full_match({ABN}, '\d{{11}}') THEN {ABN}::BIGINT END AS abn,
                 nullif(trim(BN_STATE_OF_REG), '')                        AS state_of_reg
          FROM {raw})
        SELECT *, row_number() OVER (PARTITION BY name_key, reg_dt, state_num
                                     ORDER BY abn NULLS LAST, status DESC, cancel_dt NULLS FIRST, bn_name) AS dup_no
        FROM p""")
    stats = dict(zip(
        ["rows", "bad_reg", "bad_cancel", "bad_abn", "bad_status", "no_name", "no_reg"],
        con.execute(rf"""SELECT count(*),
            count(*) FILTER (WHERE {BAD_DATE.format(c='BN_REG_DT')}),
            count(*) FILTER (WHERE {BAD_DATE.format(c='BN_CANCEL_DT')}),
            count(*) FILTER (WHERE BN_ABN IS NOT NULL AND NOT regexp_full_match({ABN}, '\d{{11}}')),
            count(*) FILTER (WHERE BN_STATUS IS NULL OR BN_STATUS NOT IN ('Registered', 'Deregistered')),
            count(*) FILTER (WHERE nullif(trim(BN_NAME), '') IS NULL),
            count(*) FILTER (WHERE BN_REG_DT IS NULL OR BN_REG_DT LIKE '%/1753')
            FROM {raw}""").fetchone()))
    con.execute(f"DROP TABLE {raw}")
    _tolerate(label, stats, stats["rows"], ["bad_reg", "bad_cancel", "bad_abn", "bad_status", "no_name"])
    stats["duplicate_keys"] = con.execute(f"SELECT count(*) FROM {out} WHERE dup_no > 1").fetchone()[0]
    return stats


def load_co(con: duckdb.DuckDBPyConnection, zip_path: Path, work: Path) -> dict:
    """Create table co_file: one row per company (its current-name row), keyed by ACN."""
    csv = extract_csv(zip_path, work)
    check_header(csv, CO_COLUMNS)
    db.read_tsv(con, "co_raw", csv, CO_COLUMNS, header=True)
    csv.unlink()
    reg, dereg = DATE.format(c='"Date of Registration"'), DATE.format(c='"Date of Deregistration"')
    con.execute(rf"""
        CREATE OR REPLACE TABLE co_file AS
        SELECT ACN AS acn,
               regexp_replace(trim("Company Name"), '\s+', ' ', 'g') AS name,
               "Type" AS type, "Class" AS class, "Sub Class" AS subclass, Status AS status,
               {reg} AS reg_dt, {dereg} AS dereg_dt,
               nullif(trim("Previous State of Registration"), '') AS prev_state,
               CASE WHEN regexp_full_match(ABN, '\d{{11}}') THEN ABN::BIGINT END AS abn
        FROM co_raw
        WHERE "Current Name Indicator" = 'Y'""")
    stats = dict(zip(
        ["rows", "bad_acn", "bad_reg", "bad_dereg", "bad_abn"],
        con.execute(rf"""SELECT count(*),
            count(*) FILTER (WHERE ACN IS NULL OR NOT regexp_full_match(ACN, '\d{{9}}')),
            count(*) FILTER (WHERE {BAD_DATE.format(c='"Date of Registration"')}),
            count(*) FILTER (WHERE {BAD_DATE.format(c='"Date of Deregistration"')}),
            count(*) FILTER (WHERE ABN IS NOT NULL AND ABN <> '0' AND NOT regexp_full_match(ABN, '\d{{11}}'))
            FROM co_raw WHERE "Current Name Indicator" = 'Y'""").fetchone()))
    stats["all_rows"] = con.execute("SELECT count(*) FROM co_raw").fetchone()[0]
    con.execute("DROP TABLE co_raw")
    _tolerate("companies", stats, stats["rows"], ["bad_acn", "bad_reg", "bad_dereg", "bad_abn"])
    n, distinct = con.execute("SELECT count(*), count(DISTINCT acn) FROM co_file").fetchone()
    if n != distinct:
        raise PulseError(f"companies: {n - distinct} ACNs have more than one current-name row")
    stats["max_reg"] = str(con.execute("SELECT max(reg_dt) FROM co_file").fetchone()[0])
    return stats
