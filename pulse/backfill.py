"""Backfill: business-name cancellations from 2010, from before our own archive began.

ASIC's current file keeps cancelled names for only ~12 months. Two older sources reach back further:
  * a file of every name cancelled 2010-01-01 to 2024-10-21, supplied by ASIC to a journalist and
    published in github.com/nickjevershed/asic_business_names_register (no licence stated), and
  * that repository's monthly copies of ASIC's cancelled names from 2025-02.
Neither is ever republished: per the project's decision they feed aggregate statistics only and
are kept in the encrypted state, so history can be re-classified when the rules improve.

Sources are pinned to one commit and checked against known sha256 digests."""
from __future__ import annotations

import csv
import io
import subprocess
from pathlib import Path

import duckdb

from . import asic, db, state
from .util import Ctx, PulseError, log, sha256_file, sql_str, utcnow, write_json

REPO = "nickjevershed/asic_business_names_register"
COMMIT = "786b8c26f3fce4aa9f5b9e4aede4024663ea1ca7"
RAW = f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/"
HISTORICAL = ("historical", "historical_data/6375%20-%20Historical%20CNCL%20Business%20Names%20Dataset.zip",
              "5844aef297f0bef3efc8d0af1f4ee0176ebdb1f3485bb168ce3b9478bf54b73d")
SNAPSHOTS = {
    "202502": "f4cfd1aa2f666146e11ec85935f7ca4ab48d9f5a6190e74e0dbe4d4b8e267887",
    "202503": "0fc152972155db988ee441806b9d30031ca20982796e205f0619fa050297a07b",
    "202504": "5240d3e7eba1c75f474018769629c181f68d10bf6e6f1408be009216963f2700",
    "202505": "431612964831b1ff6a56233ec248fb3289d4a15771f778776c222fd57bcbbea7",
    "202506": "7ec79ce6b05ba4d5cd6f2d6c2501161d48bf3963c4eef59276a649b7713f6bd4",
    "202507": "31fb63d153201054a756e5ff042a05d8c0f0be8f66726364a4c35942e8db9c5d",
    "202508": "839368c592857898f3472b344a1bcf7c86230180206c69c2e3f478271d39f8eb",
    "202509": "8d60107d3e598a14e391947331237a5f25a4fd75be53d762829a97b9bf00945e",
    "202510": "35c2280898b85f1ff7b7531eac2bdb512541e15ce0396c1b2cee74c99bdf5ab5",
    "202511": "858d7d42db8c5c422835265722199ce37b04933dfdaefb7c6247dfca5e71bc24",
    "202512": "bcf2ce0eb9d4b371593174b80a25c19ab3aa9623bdb2d55b82ee0503cf4efcc7",
    "202601": "230c94922ad095223a94fbbf4ba7c0cba1eb44f2e2f40b53991687020b81b4f8",
    "202602": "eb5451a4898dec9133390fb12bd94c91175be7a702db4707f09d59590a0d2b73",
    "202603": "b9cf57f1483c4056ec0b6d020146dba3dd32f73b5f097a6e11ff1501a9942fe7",
    "202604": "41e4ad8398bb46416b62e97f652d5779967e4b398df2f3d7d423bcfe81da8a95",
    "202605": "2feef291fd1f76cd86e294d415367d1b26da6356a9ab4a2d3523dd8f19cf9ed9",
    "202606": "04a2c41358f7049aa67bd751af0083f38b138b4a72581dba7b699a907d1a9624",
    "202607": "436f97dab7c8658ab17b9f39713bb1305c57c8fcc06c811fc9b0913f9a903e1d",
    "202608": "9d255ae79a86894059212cec636296f96b52f70ada1a49e133a701d8b7aa476f",
    "202609": "cda2afb1034bc85061bbbfe41e872ca79aeadea69672c9d7af2d2497413f20af",
    "202610": "700035abf5fb5c11d25fd82a51209f9570c5616511e6a726cdfe550a439cf819",
    "202611": "a066ed5ed2a68f3b02b82b25895429aa9f7e837358b3952b1733fde4ab1102e7",
}
HISTORICAL_COLUMNS = ["REGISTER_NAME", "BN_NAME", "BN_STATUS", "BN_REG_DT", "BN_CANCEL_DT", "BN_RENEW_DT",
                      "BN_STATE_NUM", "BN_STATE_OF_REG", "BN_ABN"]
# Neighbouring sources must agree on at least this share of the cancellations both cover.
MIN_OVERLAP = 0.98


def _download(path: str, dest: Path, digest: str) -> Path:
    if not (dest.exists() and sha256_file(dest) == digest):
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
                        "--retry", "5", "--retry-all-errors", "--connect-timeout", "30", "--max-time", "1200",
                        "--output", str(dest), RAW + path], check=True)
    if sha256_file(dest) != digest:
        raise PulseError(f"backfill source {dest.name} does not match its pinned sha256")
    return dest


def _load_historical(con: duckdb.DuckDBPyConnection, zpath: Path, work: Path) -> dict:
    csv_path = asic.extract_csv(zpath, work)
    asic.check_header(csv_path, HISTORICAL_COLUMNS)
    db.read_tsv(con, "raw", csv_path, HISTORICAL_COLUMNS, header=True)
    csv_path.unlink()
    return asic.normalise_bn(con, "raw", "src_historical", "historical cancellations")


def _load_snapshot(con: duckdb.DuckDBPyConnection, path: Path, label: str) -> dict:
    """Monthly copies were written by pandas: comma-separated, quoted, columns varying by month."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        header = next(csv.reader(io.StringIO(f.readline())))
    missing = [c for c in asic.BN_COLUMNS if c not in header]
    if missing:
        raise PulseError(f"snapshot {label}: missing columns {missing}")
    db.read_tsv(con, "raw", path, header, header=True, csv=True)
    return asic.normalise_bn(con, "raw", f"src_{label}", f"snapshot {label}")


def run(ctx: Ctx, force: bool = False) -> dict:
    sdir = state.pull(ctx, bootstrap=False)
    out = sdir / "bn_backfill.parquet"
    if out.exists() and not force:
        log("backfill: already built; nothing to do")
        return {}
    if not (sdir / "bn_seen.parquet").exists():
        raise PulseError("backfill needs a captured business-names file first")
    (sdir / state.ASSET_MARKER).unlink(missing_ok=True)  # about to change the state directory
    dl = ctx.work / "backfill"
    dl.mkdir(parents=True, exist_ok=True)
    con = db.connect(ctx.work / "backfill.duckdb")

    sources = []  # oldest first
    _, path, digest = HISTORICAL
    s = _load_historical(con, _download(path, dl / "historical.zip", digest), ctx.work)
    sources.append(("historical", s))
    for month, digest in sorted(SNAPSHOTS.items()):
        s = _load_snapshot(con, _download(f"deregistered/deregistered_business_names_{month}.csv",
                                          dl / f"snapshot_{month}.csv", digest), month)
        sources.append((month, s))
    con.execute(f"CREATE VIEW src_current AS SELECT * FROM read_parquet({sql_str(sdir / 'bn_seen.parquet')})")

    overlaps = _overlaps(con, [lbl for lbl, _ in sources] + ["current"])

    # Newest source wins for each registration; our own archive (bn_seen) overrides all of these later.
    union = " UNION ALL ".join(
        f"SELECT name_key, reg_dt, state_num, dup_no, bn_name, status, cancel_dt, '{lbl}' AS source, {i} AS prio "
        f"FROM src_{lbl}" for i, (lbl, _) in enumerate(reversed(sources)))
    con.execute(f"""CREATE TABLE bn_backfill AS SELECT * EXCLUDE (prio) FROM ({union})
                    QUALIFY row_number() OVER (PARTITION BY name_key, reg_dt, state_num, dup_no ORDER BY prio) = 1""")
    tmp = out.with_name(out.name + ".tmp")
    con.execute(f"COPY (SELECT * FROM bn_backfill ORDER BY name_key, reg_dt, state_num, dup_no) TO {sql_str(tmp)} "
                "(FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 500000)")
    tmp.replace(out)
    rows = con.execute("SELECT count(*) FROM bn_backfill").fetchone()[0]
    by_year = con.execute("""SELECT year(cancel_dt) y, count(*) FROM bn_backfill WHERE status = 'Deregistered'
                             GROUP BY 1 ORDER BY 1""").fetchall()
    con.close()

    report = {"built_at": utcnow().isoformat(timespec="seconds"), "source_repo": f"https://github.com/{REPO}",
              "source_commit": COMMIT, "rows": rows, "overlaps": overlaps,
              "sources": [{"source": lbl, **{k: v for k, v in s.items() if k in ("rows", "duplicate_keys", "no_reg")}}
                          for lbl, s in sources],
              "cancellations_by_year": {str(y): n for y, n in by_year if y is not None}}
    bad = [o for o in overlaps if min(o["older_found_in_newer"], o["newer_found_in_older"]) < MIN_OVERLAP]
    for o in overlaps:
        log(f"  overlap {o['older']} -> {o['newer']} on {o['window']}: "
            f"{o['older_found_in_newer']:.4f} / {o['newer_found_in_older']:.4f} of {o['older_keys']}/{o['newer_keys']}")
    if bad:
        raise PulseError(f"backfill: {len(bad)} source handovers agree on less than {MIN_OVERLAP:.0%}")
    state.push(ctx, sdir)
    write_json(ctx.data / "backfill.json", report)
    log(f"backfill: {rows} registrations from {len(sources)} sources")
    return report


def _overlaps(con: duckdb.DuckDBPyConnection, chain: list[str]) -> list[dict]:
    """For each neighbouring pair of sources, the share of cancellations inside the window both
    cover that the other source also holds (any status: a restored name is still the same
    registration)."""
    cover = {}
    for lbl in chain:
        lo, hi = con.execute(f"""SELECT quantile_disc(cancel_dt, 0.002), quantile_disc(cancel_dt, 0.998)
                                 FROM src_{lbl} WHERE status = 'Deregistered'""").fetchone()
        cover[lbl] = (lo, hi)
    out = []
    for older, newer in zip(chain, chain[1:]):
        lo = max(cover[older][0], cover[newer][0])
        hi = min(cover[older][1], cover[newer][1])
        if lo >= hi:
            raise PulseError(f"backfill: no overlap between {older} and {newer}")
        p = {"lo": lo, "hi": hi}
        a, a_in_b, b, b_in_a = con.execute(f"""
            WITH a AS (SELECT DISTINCT name_key, reg_dt, state_num FROM src_{older}
                       WHERE status = 'Deregistered' AND cancel_dt > $lo AND cancel_dt < $hi),
                 b AS (SELECT DISTINCT name_key, reg_dt, state_num FROM src_{newer}
                       WHERE status = 'Deregistered' AND cancel_dt > $lo AND cancel_dt < $hi),
                 ka AS (SELECT DISTINCT name_key, reg_dt, state_num FROM src_{older}),
                 kb AS (SELECT DISTINCT name_key, reg_dt, state_num FROM src_{newer})
            SELECT (SELECT count(*) FROM a),
                   (SELECT count(*) FROM a SEMI JOIN kb ON a.name_key = kb.name_key
                        AND a.reg_dt IS NOT DISTINCT FROM kb.reg_dt AND a.state_num = kb.state_num),
                   (SELECT count(*) FROM b),
                   (SELECT count(*) FROM b SEMI JOIN ka ON b.name_key = ka.name_key
                        AND b.reg_dt IS NOT DISTINCT FROM ka.reg_dt AND b.state_num = ka.state_num)""", p).fetchone()
        out.append({"older": older, "newer": newer, "window": f"{lo} to {hi}", "older_keys": a, "newer_keys": b,
                    "older_found_in_newer": round(a_in_b / a, 6) if a else 0.0,
                    "newer_found_in_older": round(b_in_a / b, 6) if b else 0.0})
    return out
