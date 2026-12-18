"""Stream the ABR bulk extract (two ZIPs of ten XML members, ~20.7M records) into table abr_cur.

Each <ABR> record sits on one line. Fields are pulled out with regexes that never capture a
name element, so individuals' legal names never leave the XML stream. Workers write TSV,
which DuckDB loads in one pass."""
from __future__ import annotations

import io
import os
import re
import shutil
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import duckdb

from . import db
from .util import PulseError

MEMBER = re.compile(r"\d{8}_Public\d{2}\.xml")
INFO = re.compile(rb'<Transfer error="([^"]*)".*?<RecordCount>(\d+)</RecordCount><ExtractTime>([0-9T:.\-]+)</ExtractTime>')
HEAD = re.compile(rb'<ABR recordLastUpdatedDate="(\d{8})" replaced="([YN])">'
                  rb'<ABN status="([A-Z]{3})" ABNStatusFromDate="(\d{8})">(\d{11})</ABN>'
                  rb'<EntityType><EntityTypeInd>([A-Z]{3})</EntityTypeInd>')
ADDR = re.compile(rb'<BusinessAddress><AddressDetails>(?:<State>([^<\t\r\n]*)</State>|<State ?/>)'
                  rb'(?:<Postcode>([^<\t\r\n]*)</Postcode>|<Postcode ?/>)</AddressDetails></BusinessAddress>')
ASIC = re.compile(rb'<ASICNumber ASICNumberType="([^"<\t\r\n]*)"(?:>([^<\t\r\n]*)</ASICNumber>| ?/>)')
GST = re.compile(rb'<GST status="([A-Z]{3})" GSTStatusFromDate="(\d{8})" ?/>')

COLUMNS = ["abn", "status", "status_from", "entity_type", "state", "postcode", "asic_type", "acn",
           "gst_status", "gst_from", "updated", "replaced"]


def _members(zips: list[Path]) -> list[tuple[Path, str]]:
    out = []
    for zp in zips:
        with zipfile.ZipFile(zp) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                if not MEMBER.fullmatch(info.filename):
                    raise PulseError(f"{zp.name}: unexpected member name")
                out.append((zp, info.filename))
    return sorted(out, key=lambda t: t[1])


def _row(rec: bytes) -> tuple[bytes | None, str | None]:
    """One TSV line from one <ABR> record, or (None, failing field)."""
    h = HEAD.match(rec)
    if not h:
        return None, "head"
    a = ADDR.search(rec, h.end())
    if not a:
        return None, "address"
    s = ASIC.search(rec, a.end())
    g = GST.search(rec, a.end())
    return b"\t".join((
        h[5], h[3], h[4], h[6], a[1] or b"", a[2] or b"",
        s[1] if s else b"", (s[2] or b"") if s else b"",
        g[1] if g else b"", g[2] if g else b"", h[1], h[2])) + b"\n", None


def parse_member(task: tuple[Path, str, Path]) -> dict:
    """Parse one XML member into a TSV file. Errors report field names and line numbers only."""
    zip_path, member, out_path = task
    errors: dict[str, list] = {}
    records, info, buf, line_no = 0, None, None, 0

    def fail(field: str, n: int) -> None:
        e = errors.setdefault(field, [0, []])
        e[0] += 1
        if len(e[1]) < 3:
            e[1].append(n)

    with zipfile.ZipFile(zip_path) as z, z.open(member) as raw, open(out_path, "wb") as out:
        for line_no, line in enumerate(io.BufferedReader(raw, 1 << 22), 1):
            if buf is not None:            # a record broken across lines (never seen, but cheap to handle)
                buf += line
                if b"</ABR>" not in line:
                    continue
                rec, buf = buf, None
            else:
                if info is None and b"<TransferInfo>" in line:
                    m = INFO.search(line)
                    info = (m[1].decode(), int(m[2]), m[3].decode()) if m else ("unreadable", -1, "")
                i = line.find(b"<ABR ")
                if i < 0:
                    s = line.strip()
                    if s and s != b"</Transfer>" and b"<TransferInfo>" not in s:
                        fail("unexpected_line", line_no)
                    continue
                rec = line[i:]
                if rec.count(b"<ABR ") > 1:
                    fail("several_records_on_line", line_no)
                if b"</ABR>" not in rec:
                    buf = rec
                    continue
            records += 1
            row, bad = _row(rec)
            if row is None:
                fail(bad, line_no)
            else:
                out.write(row)
    if buf is not None:
        fail("truncated_record", line_no)
    error, record_count, extract_time = info or ("missing", -1, "")
    if error != "none":
        fail("transfer_error_attribute", 1)
    return {"member": member, "records": records, "record_count": record_count,
            "extract_time": extract_time, "errors": errors}


def load(con: duckdb.DuckDBPyConnection, zips: list[Path], tsv_dir: Path) -> dict:
    """Parse every member in parallel, check the counts against the headers, create abr_cur."""
    if tsv_dir.exists():
        shutil.rmtree(tsv_dir)
    tsv_dir.mkdir(parents=True)
    tasks = [(zp, m, tsv_dir / (m[:-4] + ".tsv")) for zp, m in _members(zips)]
    if not tasks:
        raise PulseError("ABR: no XML members found")
    with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as ex:
        results = list(ex.map(parse_member, tasks))

    problems = []
    for r in results:
        if r["records"] != r["record_count"]:
            problems.append(f"{r['member']}: parsed {r['records']} records, header says {r['record_count']}")
        for field, (n, lines) in sorted(r["errors"].items()):
            problems.append(f"{r['member']}: {field} failed on {n} records (first at lines {lines})")
    if problems:
        raise PulseError("ABR parse failed:\n  " + "\n  ".join(problems))
    days = sorted({r["extract_time"][:10] for r in results})
    if (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days > 1:
        raise PulseError(f"ABR members come from different extracts: {days}")

    db.read_tsv(con, "abr_tsv", tsv_dir / "*.tsv", COLUMNS, header=False)
    con.execute("""
        CREATE OR REPLACE TABLE abr_cur AS
        SELECT abn::BIGINT AS abn, status, try_strptime(status_from, '%Y%m%d')::DATE AS status_from,
               entity_type, nullif(state, '') AS state, nullif(postcode, '') AS postcode,
               nullif(asic_type, '') AS asic_type, nullif(acn, '') AS acn, nullif(gst_status, '') AS gst_status,
               CASE WHEN gst_from IN ('', '19000101') THEN NULL
                    ELSE try_strptime(gst_from, '%Y%m%d')::DATE END AS gst_from,
               try_strptime(updated, '%Y%m%d')::DATE AS updated, replaced = 'Y' AS replaced
        FROM abr_tsv""")
    con.execute("DROP TABLE abr_tsv")
    shutil.rmtree(tsv_dir)

    n, distinct, bad_status, bad_from = con.execute("""
        SELECT count(*), count(DISTINCT abn), count(*) FILTER (WHERE status NOT IN ('ACT', 'CAN')),
               count(*) FILTER (WHERE status_from IS NULL) FROM abr_cur""").fetchone()
    expected = sum(r["record_count"] for r in results)
    if n != expected:
        raise PulseError(f"ABR: loaded {n} rows, headers say {expected}")
    if distinct != n:
        raise PulseError(f"ABR: {n - distinct} duplicate ABNs")
    if bad_status or bad_from:
        raise PulseError(f"ABR: {bad_status} unknown statuses, {bad_from} unreadable status dates")
    return {"members": len(results), "records": n, "extract_date": days[-1]}
