"""Backfill merges older sources by registration key, newest first, and checks their handovers."""
import csv
import zipfile

import duckdb

from pulse import backfill, capture, state
from pulse.util import read_json
from synth import _tsv, abr_record, bn_row, co_row, fake_abn, publish

COLS9 = backfill.HISTORICAL_COLUMNS
COLS8 = [c for c in COLS9 if c != "BN_RENEW_DT"]


def _row(name, reg, cancel, cols, abn=""):
    vals = {"REGISTER_NAME": "BUSINESS NAMES", "BN_NAME": name, "BN_STATUS": "Deregistered", "BN_REG_DT": reg,
            "BN_CANCEL_DT": cancel, "BN_RENEW_DT": "01/01/2099", "BN_STATE_NUM": "", "BN_STATE_OF_REG": "",
            "BN_ABN": abn}
    return [vals[c] for c in cols]


def _snapshot(path, cols, rows):
    """Written the way pandas.to_csv(index=False) writes: commas, minimal quoting."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    return path


def test_backfill(ctx, tmp_path, monkeypatch):
    publish(ctx, 1, [abr_record(fake_abn(0))],
            [bn_row("TEST CUR0", "01/06/2098", status="Deregistered", cancel="20/11/2098"),
             bn_row("TEST SHARED3", "01/01/2095", status="Deregistered", cancel="25/11/2098"),
             bn_row("TEST CUR1", "01/06/2098", status="Deregistered", cancel="02/01/2099"),
             bn_row("TEST LIVE", "02/01/2099", abn=fake_abn(0))],
            [co_row("000000101", "TESTCO ONE PTY LTD", "03/01/2099")], "20990105")
    capture.run(ctx, bootstrap=True)

    hist = tmp_path / "hist.zip"
    with zipfile.ZipFile(hist, "w") as zf:
        zf.writestr("Output.csv", _tsv(COLS9, [_row("TEST H1", "01/01/2090", "01/01/2098", COLS9),
                                               _row("TEST H2", "01/01/2090", "01/03/2098", COLS9),
                                               _row("TEST SHARED1", "01/01/2091", "01/05/2098", COLS9),
                                               _row("TEST H3", "01/01/2090", "01/06/2098", COLS9)]))
    a = _snapshot(tmp_path / "a.csv", COLS9, [_row("TEST A1", "01/01/2092", "01/04/2098", COLS9),
                                              _row(" TEST SHARED1", "01/01/2091", "01/05/2098", COLS9),
                                              _row("TEST MOVED", "01/01/2093", "01/08/2098", COLS9, abn=fake_abn(7) + ".0"),
                                              _row('TEST "SHARED2"', "01/01/2094", "15/09/2098", COLS9),
                                              _row("TEST A2", "01/01/2092", "01/10/2098", COLS9)])
    b = _snapshot(tmp_path / "b.csv", COLS8, [_row("TEST MOVED", "01/01/2093", "01/09/2098", COLS8),
                                              _row('TEST "SHARED2"', "01/01/2094", "15/09/2098", COLS8),
                                              _row("TEST B1", "01/01/2094", "01/11/2098", COLS8),
                                              _row("TEST SHARED3", "01/01/2095", "25/11/2098", COLS8),
                                              _row("TEST B2", "01/01/2094", "01/12/2098", COLS8)])
    files = {"historical.zip": hist, "snapshot_209801.csv": a, "snapshot_209802.csv": b}
    monkeypatch.setattr(backfill, "SNAPSHOTS", {"209801": "-", "209802": "-"})
    monkeypatch.setattr(backfill, "_download", lambda path, dest, digest: files[dest.name])

    report = backfill.run(ctx)
    assert report["rows"] == 11
    assert [(o["older"], o["newer"], o["older_keys"], o["older_found_in_newer"], o["newer_found_in_older"])
            for o in report["overlaps"]] == [("historical", "209801", 1, 1.0, 1.0), ("209801", "209802", 1, 1.0, 1.0),
                                             ("209802", "current", 1, 1.0, 1.0)]
    assert read_json(ctx.data / "backfill.json")["rows"] == 11

    sdir = state.pull(ctx, bootstrap=False)
    con = duckdb.connect()
    got = {r[0]: r[1:] for r in con.execute(
        f"SELECT name_key, cancel_dt::VARCHAR, source FROM '{sdir / 'bn_backfill.parquet'}'").fetchall()}
    assert got["TEST MOVED"] == ("2098-09-01", "209802")     # the newest source wins
    assert got["TEST SHARED1"] == ("2098-05-01", "209801")
    assert got["TEST H1"][1] == "historical"
    assert (sdir / "bn_seen.parquet").exists()               # capture's tables travel with it
    assert backfill.run(ctx) == {}                           # built once; immutable afterwards
