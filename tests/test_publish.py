"""Publish end to end on synthetic weeks: the files, the frozen week, and the privacy check."""
import json
import shutil
from datetime import date, timedelta

import pytest

from pulse import capture, metrics, publish
from pulse.util import REPO, PulseError
from synth import abr_record, abn_valid, bn_row, co_row, fake_abn
from synth import publish as put_upstream

UPLOAD = date(2099, 2, 5)          # a Thursday
SENTINEL = "TESTSENTINEL ZZQ NAME"


def _fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _fixtures():
    abns = [fake_abn(i) for i in range(40)]
    abr = [abr_record(a, entity="IND" if i % 2 else "PRV", state="NSW" if i % 3 else "VIC",
                      postcode="2000" if i % 3 else "3000", status_from="20990101") for i, a in enumerate(abns)]
    bn, co = [], []
    words = ["PLUMBING", "CLEANING", "AI SOLUTIONS", "COFFEE", "TESTWORD"]
    for k in range(36):                                        # one name a day, more on weekdays
        d = UPLOAD + timedelta(days=1) - timedelta(days=k)
        for j in range(1 if d.weekday() >= 5 else 3):
            bn.append(bn_row(f"TEST{k}{j} {words[(k + j) % len(words)]}", _fmt(d), abn=abns[(k + j) % 40]))
            co.append(co_row(f"{100000000 + 10 * k + j}", f"TESTCO{k}{j} {words[(k + j) % 5]} PTY LTD", _fmt(d)))
    bn.append(bn_row(SENTINEL, _fmt(UPLOAD - timedelta(days=5)), abn=abns[0]))
    bn.append(bn_row("TEST CANCELLED", _fmt(UPLOAD - timedelta(days=20)), status="Deregistered",
                     cancel=_fmt(UPLOAD - timedelta(days=6))))
    co.append(co_row("199999999", "TESTCO SUPER PTY LTD", _fmt(UPLOAD - timedelta(days=6)), subclass="PSTC"))
    late, gone = fake_abn(40), fake_abn(41)                    # ABNs restarted or cancelled since the name
    abr.append(abr_record(late, entity="PRV", status_from="20990203"))
    abr.append(abr_record(gone, entity="PRV", status="CAN", status_from="20990110"))
    bn.append(bn_row("TEST LATE STATUS", _fmt(UPLOAD - timedelta(days=30)), abn=late))
    bn.append(bn_row("TEST GONE STATUS", _fmt(UPLOAD - timedelta(days=30)), abn=gone))
    return abr, bn, co


@pytest.fixture
def published(ctx):
    abr, bn, co = _fixtures()
    put_upstream(ctx, 1, abr, bn, co, UPLOAD.strftime("%Y%m%d"))
    capture.run(ctx, bootstrap=True)
    (ctx.data / "reference").mkdir(parents=True)
    shutil.copy(REPO / "data" / "reference" / "state_population.csv", ctx.data / "reference")
    publish.run(ctx)
    return ctx


def _load(ctx, rel):
    return json.loads((ctx.data / "api" / "v1" / rel).read_text())


def test_publish_files(published):
    ctx = published
    meta = _load(ctx, "meta.json")
    # business names run to Thursday 5 Feb, so the shared reporting week is Mon 26 Jan - Sun 1 Feb
    assert meta["reporting_week"]["start"] == "2099-01-26"
    assert meta["sources"]["bn"]["data_through"] == "2099-02-05"
    week = _load(ctx, "week.json")
    tiles = {t["id"]: t for t in week["tiles"]}
    assert tiles["bn_registrations"]["week"] == 3 * 5 + 2 + 1      # weekdays, weekend days, the sentinel
    assert tiles["co_registrations"]["super_trustee"] == 1
    assert tiles["bn_cancellations"]["week"] == 1
    assert tiles["abn_new"]["status"] == "pending"
    assert week["meta"]["attribution"] == publish.ATTRIBUTION
    ind = _load(ctx, "industries.json")["registers"]
    cats = {c["id"]: c for c in ind["bn"]["categories"]}
    assert cats["plumbing"]["w52"] > 0 and cats["ai"]["w52"] > 0
    assert ind["co"]["structural"]["super_trustee"]["w52"] == 1
    # each fixture keyword has fewer than 20 names, so none may be shown with its count
    assert not [kw for r in ind.values() for c in r["categories"] for kw in c["top_keywords"] if kw[1] < metrics.WORD_MIN_YEAR]
    assert _load(ctx, "starting.json")["bn_holders"]["abn_age_days"]["status_changed"] == 2
    assert _load(ctx, "words/index.json")["words"] == []       # no fixture word reaches the floors
    cloud = _load(ctx, "cloud/index.json")["registers"]
    assert cloud["bn"]["words"] == cloud["co"]["words"] == []   # nor the company floor
    recent = _load(ctx, "cloud/bn-recent.json")
    assert recent["weeks"][-1] == "2099-01-26" and recent["total"][-1] == tiles["bn_registrations"]["week"]
    for rel in ("series/bn_weekly.json", "series/co_weekly.json", "series/monthly.json", "themes.json",
                "words_rising.json", "places.json", "starting.json", "classifier.json", "health.json", "words/index.json",
                "cloud/index.json", "cloud/co-recent.json", "cloud/bn-2099.json"):
        assert _load(ctx, rel)["meta"]["schema_version"] == 1
    csvs = sorted(p.name for p in (ctx.data / "csv").iterdir())
    assert "bn_weekly.csv" in csvs and all(
        (ctx.data / "csv" / n).read_text().splitlines()[0].endswith(",source") for n in csvs)
    frozen = ctx.data / "weeks" / "2099-01-26.json"
    assert frozen.exists() and "2099-01-26" in (ctx.data / "feed.xml").read_text()
    assert json.loads((ctx.data / "weeks" / "index.json").read_text())["weeks"][0]["start"] == "2099-01-26"
    assert 'rel="self" href="https://zr101.github.io/au-business-pulse/data/feed.xml"' in (ctx.data / "feed.xml").read_text()


def test_no_names_in_public_files(published):
    text = "\n".join(p.read_text() for p in published.data.rglob("*") if p.is_file() and p.suffix in (".json", ".csv", ".xml"))
    assert "TESTSENTINEL" not in text and "TESTCO" not in text and "TEST0" not in text


def test_frozen_week_words_stay_searchable(published):
    weeks = published.data / "weeks"
    old = json.loads((weeks / "2099-01-26.json").read_text())
    old |= {"week": {**old["week"], "start": "2099-01-19", "end": "2099-01-25"}, "rising_words": ["PLUMBING"]}
    (weeks / "2099-01-19.json").write_text(json.dumps(old))
    publish.run(published)
    assert "PLUMBING" in _load(published, "words/index.json")["words"]     # below the floors, but linked for good
    assert "PLUMBING" in _load(published, "cloud/index.json")["registers"]["bn"]["words"]


def test_frozen_week_is_never_rewritten(published):
    frozen = published.data / "weeks" / "2099-01-26.json"
    before = frozen.read_text()
    publish.run(published)
    assert frozen.read_text() == before


@pytest.mark.parametrize("leak", [SENTINEL, "abn"])
def test_privacy_check_blocks_leaks(published, monkeypatch, leak):
    ctx = published
    meta_before = (ctx.data / "api" / "v1" / "meta.json").read_text()
    n = 90_000_000_000
    while not abn_valid(str(n)):
        n += 1
    planted = leak if leak != "abn" else n
    real = metrics.themes
    monkeypatch.setattr(metrics, "themes", lambda *a: real(*a) | {"note": planted})
    with pytest.raises(PulseError, match="privacy check failed"):
        publish.run(ctx)
    assert (ctx.data / "api" / "v1" / "meta.json").read_text() == meta_before
    assert "TESTSENTINEL" not in (ctx.data / "api" / "v1" / "themes.json").read_text()
