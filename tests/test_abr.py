import zipfile

import duckdb
import pytest

from pulse import abr
from pulse.util import PulseError
from synth import abr_member, abr_record, fake_abn, write_abr


def test_fields_are_parsed(tmp_path):
    recs = [abr_record(fake_abn(1), entity="IND", state="VIC", postcode="3000", gst=("ACT", "20210101")),
            abr_record(fake_abn(2), entity="PRV", acn="000000101", status="CAN", status_from="20220202"),
            abr_record(fake_abn(3), entity="TRT", state="", postcode="")]
    zips = write_abr(tmp_path, recs, "20990105", members_per_zip=1)
    con = duckdb.connect()
    assert abr.load(con, zips, tmp_path / "tsv") == {"members": 2, "records": 3, "extract_date": "2099-01-05"}
    rows = {r[0]: r[1:] for r in con.execute(
        "SELECT abn::VARCHAR, status, status_from::VARCHAR, entity_type, state, postcode, acn, gst_status, "
        "gst_from::VARCHAR FROM abr_cur").fetchall()}
    assert rows[fake_abn(1)] == ("ACT", "2020-01-01", "IND", "VIC", "3000", None, "ACT", "2021-01-01")
    assert rows[fake_abn(2)] == ("CAN", "2022-02-02", "PRV", "NSW", "2000", "000000101", "NON", None)
    assert rows[fake_abn(3)][3:5] == (None, None)
    assert not (tmp_path / "tsv").exists()


def test_names_never_leave_the_xml(tmp_path):
    zips = write_abr(tmp_path, [abr_record(fake_abn(i), entity=e) for i, e in enumerate(["IND", "PRV", "IND", "TRT"])],
                     "20990105", members_per_zip=1)
    out = tmp_path / "m.tsv"
    r = abr.parse_member((zips[0], "20990105_Public01.xml", out))
    assert r["records"] == 2 and not r["errors"]
    assert b"TEST" not in out.read_bytes()


def test_record_count_mismatch_fails(tmp_path):
    p = tmp_path / "a.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("20990105_Public01.xml", abr_member([abr_record(fake_abn(1))], "2099-01-05T00:00:00", record_count=2))
    with pytest.raises(PulseError, match="header says 2"):
        abr.load(duckdb.connect(), [p], tmp_path / "t")


def test_bad_record_reports_line_number_not_content(tmp_path):
    bad = abr_record(fake_abn(1)).replace("<BusinessAddress>", "<BusinessAddr>")
    p = tmp_path / "a.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("20990105_Public01.xml", abr_member([bad], "2099-01-05T00:00:00"))
    with pytest.raises(PulseError) as e:
        abr.load(duckdb.connect(), [p], tmp_path / "t")
    assert "address failed on 1 records (first at lines [5])" in str(e.value)
    assert "TEST" not in str(e.value)


def test_unexpected_member_name_fails(tmp_path):
    p = tmp_path / "a.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("../evil.xml", b"")
    with pytest.raises(PulseError, match="unexpected member"):
        abr.load(duckdb.connect(), [p], tmp_path / "t")
