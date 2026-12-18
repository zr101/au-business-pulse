"""Three synthetic weeks through capture, with encrypted state kept in a local stand-in remote."""
import duckdb
import pytest

from pulse import capture, state
from pulse.util import Ctx, PulseError, read_json
from synth import abr_record, bn_row, co_row, fake_abn, write_abr, write_bn, write_catalog, write_co

A = [fake_abn(i) for i in range(10)]


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("STATE_KEY", "test-only-key")
    monkeypatch.setenv("PULSE_UPSTREAM", str(tmp_path / "up"))
    monkeypatch.setattr(capture, "ROW_FLOORS", {"bn": 1, "co": 1, "abr": 1})
    monkeypatch.setattr(capture, "MAX_ROW_SWING", 1.0)
    monkeypatch.setattr(capture, "MIN_MATCH_SHARE", 0.0)
    monkeypatch.setattr(capture, "MAX_VANISHED_SHARE", 1.0)
    (tmp_path / "up").mkdir()
    (tmp_path / "work").mkdir()
    return Ctx(work=tmp_path / "work", data=tmp_path / "data", remote=tmp_path / "remote")


def publish(ctx, week, abr_recs, bn_rows, co_rows, day):
    d = ctx.work.parent / "up" / f"w{week}"
    d.mkdir()
    a1, a2 = write_abr(d, abr_recs, day)
    files = {"abr": {"part1": a1, "part2": a2},
             "bn": {"zip": write_bn(d / "bn.zip", bn_rows)},
             "co": {"zip": write_co(d / "co.zip", co_rows)}}
    stamp = f"{day[:4]}-{day[4:6]}-{day[6:]}T23:00:00"
    write_catalog(ctx.work.parent / "up", files, {"abr": stamp, "bn": stamp, "co": stamp})


def tables(ctx):
    """Decrypt the current state and open its tables."""
    sdir = state.pull(ctx, bootstrap=False)
    con = duckdb.connect()
    state.load(con, sdir)
    return con


WEEK1_ABR = [abr_record(A[0], status_from="20990101", state="VIC", postcode="3000"),
             abr_record(A[1], entity="PRV", acn="000000101", gst=("ACT", "20990101")),
             abr_record(A[2], status="CAN"),
             abr_record(A[3], entity="TRT"),
             abr_record(A[4])]
WEEK1_BN = [bn_row("TEST ALPHA", "02/01/2099", abn=A[0]),
            bn_row("TEST OLD CANCELLED", "01/01/2098", status="Deregistered", cancel="01/12/2098"),
            bn_row("TEST FUTURE HOLDER", "04/01/2099", abn=A[5])]
WEEK1_CO = [co_row("000000101", "TESTCO ONE PTY LTD", "03/01/2099"),
            co_row("000000102", "TESTCO TWO PTY LTD", "03/01/2099", abn=A[3])]


def test_three_weeks(ctx):
    with pytest.raises(PulseError, match="only a bootstrap run"):
        publish(ctx, 1, WEEK1_ABR, WEEK1_BN, WEEK1_CO, "20990105")
        capture.run(ctx)

    # Week 1: bootstrap. No comparison yet; names and companies matched where their ABN exists.
    s = capture.run(ctx, bootstrap=True)
    assert s["abr"]["extract_date"] == "2099-01-05" and "events" not in s["abr"]
    con = tables(ctx)
    assert con.execute("SELECT count(*) FROM abr_events").fetchone()[0] == 0
    assert con.execute("SELECT abr_state, abr_matched::VARCHAR FROM bn_seen WHERE name_key = 'TEST ALPHA'").fetchone() == ("VIC", "2099-01-05")
    assert con.execute("SELECT abr_matched FROM bn_seen WHERE name_key = 'TEST FUTURE HOLDER'").fetchone()[0] is None
    assert con.execute("SELECT abr_abn::VARCHAR FROM co_seen WHERE acn = '000000101'").fetchone()[0] == A[1]
    ledger = read_json(ctx.data / "sources.json")["captured"]
    assert ledger["bn"]["rows"] == 3 and ledger["abr"]["records"] == 5

    with pytest.raises(PulseError, match="already points"):
        capture.run(ctx, bootstrap=True)
    assert capture.run(ctx) is None  # upstream unchanged

    # Week 2: every kind of ABN change; a cancelled name ages out of the BN file.
    publish(ctx, 2, [abr_record(A[0], status="CAN", status_from="20990110"),
                     abr_record(A[1], entity="PRV", acn="000000101", gst=("ACT", "20990101")),
                     abr_record(A[2], status="ACT", status_from="20990111"),
                     abr_record(A[3], entity="TRT", gst=("ACT", "20990111")),
                     abr_record(A[5], status_from="20990109", state="QLD", postcode="4000"),
                     abr_record(A[6], status="CAN")],
            [bn_row("TEST ALPHA", "02/01/2099", status="Deregistered", cancel="10/01/2099"),
             bn_row("TEST FUTURE HOLDER", "04/01/2099", abn=A[5]),
             bn_row("TEST BETA", "11/01/2099", abn=A[6])],
            [co_row("000000101", "TESTCO ONE PTY LTD", "03/01/2099", status="DRGD", dereg="10/01/2099"),
             co_row("000000102", "TESTCO TWO PTY LTD", "03/01/2099", abn=A[3])], "20990112")
    s = capture.run(ctx)
    assert s["abr"]["span_days"] == 7
    assert s["abr"]["events"] == {"cancelled": 1, "gst_registered": 1, "new": 1, "new_cancelled": 1,
                                  "reactivated": 1, "vanished": 1}
    con = tables(ctx)
    ev = dict(con.execute("SELECT abn::VARCHAR, event FROM abr_events WHERE event <> 'gst_registered'").fetchall())
    assert ev == {A[0]: "cancelled", A[2]: "reactivated", A[4]: "vanished", A[5]: "new", A[6]: "new_cancelled"}
    assert con.execute("SELECT status FROM abr_snapshot WHERE abn = $a::BIGINT", {"a": A[4]}).fetchone()[0] == "GONE"
    names = {r[0]: r[1:] for r in con.execute(
        "SELECT name_key, status, abn::VARCHAR, abr_state, last_seen::VARCHAR, abr_matched::VARCHAR FROM bn_seen").fetchall()}
    assert len(names) == 4
    # ASIC blanks the ABN on cancellation; we keep the first one seen and the attributes frozen at first match
    assert names["TEST ALPHA"] == ("Deregistered", A[0], "VIC", "2099-01-12", "2099-01-05")
    assert names["TEST OLD CANCELLED"][3] == "2099-01-05"   # aged out of the file, kept in the archive
    assert names["TEST FUTURE HOLDER"][4] == "2099-01-12"   # matched once its ABN reached the extract
    assert con.execute("SELECT status, dereg_dt::VARCHAR FROM co_seen WHERE acn = '000000101'").fetchone() == ("DRGD", "2099-01-10")

    # Week 3: a vanished ABN comes back.
    publish(ctx, 3, [abr_record(A[i]) for i in (1, 2, 3, 4, 5, 6)],
            [bn_row("TEST FUTURE HOLDER", "04/01/2099", abn=A[5]), bn_row("TEST BETA", "11/01/2099", abn=A[6])],
            WEEK1_CO, "20990119")
    s = capture.run(ctx)
    assert s["abr"]["events"]["reappeared"] == 1 and s["abr"]["events"]["vanished"] == 1  # A0 gone now
    con = tables(ctx)
    assert con.execute("SELECT count(*) FROM bn_seen").fetchone()[0] == 4
    batches = con.execute("SELECT DISTINCT prev_extract::VARCHAR, curr_extract::VARCHAR FROM abr_events ORDER BY 1").fetchall()
    assert batches == [("2099-01-05", "2099-01-12"), ("2099-01-12", "2099-01-19")]

    # Pruning keeps the newest three and never the pointer's asset
    state.prune(ctx, keep=3)
    assert len(list(ctx.remote.glob("state-*.tar.enc"))) == 3


def test_tampered_state_is_refused(ctx):
    publish(ctx, 1, WEEK1_ABR, WEEK1_BN, WEEK1_CO, "20990105")
    capture.run(ctx, bootstrap=True)
    asset = next(ctx.remote.glob("state-*.tar.enc"))
    asset.write_bytes(asset.read_bytes()[:-1] + b"x")
    with pytest.raises(PulseError, match="sha256"):
        state.pull(ctx, bootstrap=False)
