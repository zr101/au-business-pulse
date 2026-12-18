import zipfile

import duckdb
import pytest

from pulse import asic
from pulse.util import PulseError
from synth import bn_row, co_row, fake_abn, write_bn, write_co


def test_business_names_quirks(tmp_path):
    rows = [bn_row('"QUOTED TEST CAFE', "01/02/2099", abn=fake_abn(1)),
            bn_row("  Test   Spaced  ", "28/05/2012", abn=fake_abn(2)),
            bn_row("TEST LEGACY", "01/01/1753", state_num="B123", state="VIC"),
            bn_row("TEST DUP", "03/03/2099", status="Deregistered", cancel="04/03/2099"),
            bn_row("TEST DUP", "03/03/2099", abn=fake_abn(3))]
    con = duckdb.connect()
    s = asic.load_bn(con, write_bn(tmp_path / "bn.zip", rows), tmp_path)
    assert s["rows"] == 5 and s["duplicate_keys"] == 1 and s["no_reg"] == 1
    assert s["bad_reg"] == s["bad_abn"] == 0
    got = {(r[0], r[3]): r for r in con.execute(
        "SELECT name_key, bn_name, reg_dt::VARCHAR, dup_no, status, abn::VARCHAR, state_num FROM bn_file").fetchall()}
    assert got[('"QUOTED TEST CAFE', 1)][1:3] == ('"QUOTED TEST CAFE', "2099-02-01")
    assert got[("TEST SPACED", 1)][1] == "Test Spaced"
    assert got[("TEST LEGACY", 1)][2] is None and got[("TEST LEGACY", 1)][6] == "B123"
    # the row with an ABN ranks first among duplicates
    assert got[("TEST DUP", 1)][4:6] == ("Registered", fake_abn(3))
    assert got[("TEST DUP", 2)][4] == "Deregistered"
    assert not list(tmp_path.glob("*.csv"))


def test_changed_header_fails_without_quoting_content(tmp_path):
    p = tmp_path / "bn.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("BUSINESS_NAMES_209901.csv", "\ufeffTESTGIVEN TESTFAMILY\tx\r\n".encode())
    with pytest.raises(PulseError) as e:
        asic.load_bn(duckdb.connect(), p, tmp_path)
    assert "header changed" in str(e.value) and "TESTGIVEN" not in str(e.value)


def test_parse_error_reports_line_only(tmp_path):
    p = write_bn(tmp_path / "bn.zip", [bn_row("TEST OK", "01/01/2099"), ["TESTGIVEN TESTFAMILY", "short"]])
    with pytest.raises(PulseError) as e:
        asic.load_bn(duckdb.connect(), p, tmp_path)
    assert "line" in str(e.value) and "TESTGIVEN" not in str(e.value)


def test_too_many_bad_dates_fails(tmp_path):
    p = write_bn(tmp_path / "bn.zip", [bn_row("TEST A", "2099-01-01"), bn_row("TEST B", "01/01/2099")])
    with pytest.raises(PulseError, match="malformed"):
        asic.load_bn(duckdb.connect(), p, tmp_path)


def test_companies_current_name_rows_only(tmp_path):
    rows = [co_row("000000101", "TESTCO ONE PTY LTD", "03/01/2099", abn="0"),
            co_row("000000102", "TESTCO TWO PTY LTD", "03/01/2099", abn=fake_abn(4), status="DRGD", dereg="10/01/2099"),
            ["TESTCO OLD NAME PTY LTD", "000000101", "APTY", "LMSH", "PROP", "REGD", "03/01/2099", "", "", "", "", "", "0",
             "TESTCO ONE PTY LTD", "05/01/2099"]]
    con = duckdb.connect()
    s = asic.load_co(con, write_co(tmp_path / "co.zip", rows), tmp_path)
    assert s["rows"] == 2 and s["all_rows"] == 3
    got = dict((r[0], r[1:]) for r in con.execute(
        "SELECT acn, name, abn::VARCHAR, dereg_dt::VARCHAR FROM co_file").fetchall())
    assert got["000000101"] == ("TESTCO ONE PTY LTD", None, None)
    assert got["000000102"] == ("TESTCO TWO PTY LTD", fake_abn(4), "2099-01-10")
