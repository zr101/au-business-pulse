"""Synthetic upstream files shaped like the real ones. Every value is invented: names are
TEST* words and ABNs fail the ABN checksum, so they cannot belong to anyone."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from pulse.asic import BN_COLUMNS, CO_COLUMNS

WEIGHTS = [10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19]


def abn_valid(s: str) -> bool:
    d = [int(c) for c in s]
    d[0] -= 1
    return sum(w * x for w, x in zip(WEIGHTS, d)) % 89 == 0


def fake_abn(i: int) -> str:
    n = 90_000_000_000 + i * 10
    while abn_valid(str(n)):
        n += 1
    return str(n)


def abr_record(abn: str, *, status="ACT", status_from="20200101", entity="IND", state="NSW",
               postcode="2000", acn: str | None = None, gst=("NON", "19000101"), updated="20200101") -> str:
    addr = (f"<BusinessAddress><AddressDetails><State>{state}</State><Postcode>{postcode}</Postcode>"
            "</AddressDetails></BusinessAddress>")
    if entity == "IND":
        ent = ('<LegalEntity><IndividualName type="LGL"><GivenName>TESTGIVEN</GivenName>'
               f"<FamilyName>TESTFAMILY</FamilyName></IndividualName>{addr}</LegalEntity>")
    else:
        ent = ('<MainEntity><NonIndividualName type="MN"><NonIndividualNameText>TESTCO HOLDINGS PTY LTD'
               f"</NonIndividualNameText></NonIndividualName>{addr}</MainEntity>")
    asic = f'<ASICNumber ASICNumberType="undetermined">{acn}</ASICNumber>' if acn else ""
    other = ('<OtherEntity><NonIndividualName type="TRD"><NonIndividualNameText>TESTTRADING NAME'
             "</NonIndividualNameText></NonIndividualName></OtherEntity>")
    return (f'<ABR recordLastUpdatedDate="{updated}" replaced="N"><ABN status="{status}" '
            f'ABNStatusFromDate="{status_from}">{abn}</ABN><EntityType><EntityTypeInd>{entity}</EntityTypeInd>'
            f"<EntityTypeText>Test</EntityTypeText></EntityType>{ent}{asic}"
            f'<GST status="{gst[0]}" GSTStatusFromDate="{gst[1]}" />{other}</ABR>')


def abr_member(records: list[str], extract_time: str, record_count: int | None = None) -> bytes:
    n = len(records) if record_count is None else record_count
    head = ('<?xml version="1.0"?><Transfer error="none" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:noNamespaceSchemaLocation="BulkExtract.xsd"><TransferInfo><FileSequenceNumber>1</FileSequenceNumber>'
            f"<RecordCount>{n}</RecordCount><ExtractTime>{extract_time}</ExtractTime></TransferInfo>             \r\n")
    pad = " " * 50 + "\r\n"
    return (head + pad * 3 + "".join(r + "\r\n" for r in records) + "</Transfer>\r\n").encode()


def write_abr(dirpath: Path, records: list[str], day: str, members_per_zip: int = 2) -> list[Path]:
    """Two ZIPs, like upstream, with records spread over their members."""
    k = 2 * members_per_zip
    chunks = [records[i::k] for i in range(k)]
    paths = []
    for z in range(2):
        p = dirpath / f"abr-part{z + 1}.zip"
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zf:
            for m in range(members_per_zip):
                i = z * members_per_zip + m
                zf.writestr(f"{day}_Public{i + 1:02d}.xml", abr_member(chunks[i], f"{day[:4]}-{day[4:6]}-{day[6:]}T12:00:00"))
        paths.append(p)
    return paths


def _tsv(columns: list[str], rows: list[list[str]]) -> bytes:
    lines = ["\t".join(columns)] + ["\t".join(r) for r in rows]
    return ("\ufeff" + "\r\n".join(lines) + "\r\n").encode("utf-8")


def bn_row(name: str, reg: str, *, status="Registered", cancel="", state_num="", state="", abn="") -> list[str]:
    return ["BUSINESS NAMES", name, status, reg, cancel, state_num, state, abn]


def co_row(acn: str, name: str, reg: str, *, status="REGD", dereg="", subclass="PROP", abn="0") -> list[str]:
    return [name, acn, "APTY", "LMSH", subclass, status, reg, dereg, "", "", "", "Y", abn, "", ""]


def write_bn(path: Path, rows: list[list[str]], member="BUSINESS_NAMES_209901.csv") -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member, _tsv(BN_COLUMNS, rows))
    return path


def write_co(path: Path, rows: list[list[str]], member="COMPANY_209901.csv") -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member, _tsv(CO_COLUMNS, rows))
    return path


def write_catalog(upstream: Path, files: dict[str, dict[str, Path]], modified: dict[str, str]) -> None:
    """catalog.json in the shape sources.resolve() returns, pointing at local files."""
    cat = {key: {part: {"url": f"file://{p}", "last_modified": modified[key], "size": p.stat().st_size}
                 for part, p in parts.items()} for key, parts in files.items()}
    (upstream / "catalog.json").write_text(json.dumps(cat))


def publish(ctx, week, abr_recs, bn_rows, co_rows, day: str) -> None:
    """Put one week's synthetic files in the stand-in upstream (tests' `ctx` fixture)."""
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
    import duckdb

    from pulse import state
    sdir = state.pull(ctx, bootstrap=False)
    con = duckdb.connect()
    state.load(con, sdir)
    return con
