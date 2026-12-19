"""The floors that stop a single word from pointing at one business."""
from datetime import date, timedelta
from types import SimpleNamespace

import duckdb

from pulse import metrics


def test_word_index_needs_many_holders():
    start = date(2098, 3, 2)
    rows = []                                                    # (reg_dt, abn, word): one word per name
    for i in range(metrics.WORD_MIN_YEAR):
        rows.append((start + timedelta(days=i), 1000 + i, "SHARED"))   # 20 names from 20 holders
        rows.append((start + timedelta(days=i), 7, "BULK"))            # 20 names, one ABN
        rows.append((start, None, "BATCH"))                            # 20 names, ABN unknown, one day
    rows.append((start, 8, "LISTED"))                                  # one name, but on the rising list
    con = duckdb.connect()
    con.execute("CREATE TABLE bn (reg_dt DATE, abn BIGINT, word VARCHAR)")
    con.executemany("INSERT INTO bn VALUES (?, ?, ?)", rows)
    con.execute(f"CREATE TABLE bn_words AS SELECT reg_dt, {metrics.HOLDER_SQL} AS holder, word FROM bn")
    D = SimpleNamespace(bn_from=date(2098, 1, 5), week_end=date(2099, 2, 1))

    index, shards = metrics.words(con, D, also=["LISTED"])

    assert set(index["words"]) == {"SHARED", "LISTED"}
    assert shards["S"]["SHARED"]["y"] == [metrics.WORD_MIN_YEAR, 0]
    assert index["months"][0] == "2098-02"                        # no month before the series starts


def test_cloud_words_and_weeks():
    bn_from = date(2096, 1, 2)                                   # a Monday; 110 weeks to the end
    co_from = bn_from + timedelta(weeks=60)
    end = bn_from + timedelta(weeks=110, days=-1)
    con = duckdb.connect()
    con.execute("CREATE TABLE bn_words (reg_dt DATE, word VARCHAR)")
    con.execute("CREATE TABLE co_words (reg_dt DATE, postcode VARCHAR, word VARCHAR)")
    bn = [(bn_from, "SHARED"), (bn_from + timedelta(days=6), "SHARED"), (end, "SHARED"), (end, "THE"), (end, "OTHER")]
    co = []
    for i in range(metrics.WORD_MIN_YEAR):
        day = co_from + timedelta(days=i)
        co.append((day, str(2000 + i % metrics.CO_WORD_MIN_POSTCODES), "SPREAD"))   # 20 names from 10 postcodes
        co.append((day, "3000", "CLUSTER"))                                      # 20 names, one postcode
        co.append((day, str(4000 + i), "PTY"))                                   # widely used, but a stopword
        if i:
            co.append((day, str(5000 + i), "SPARSE"))                            # 19 names
    con.executemany("INSERT INTO bn_words VALUES (?, ?)", bn)
    con.executemany("INSERT INTO co_words VALUES (?, ?, ?)", co)
    con.execute("CREATE TABLE bn AS SELECT DISTINCT reg_dt FROM bn_words")   # one name a day
    con.execute("CREATE TABLE co AS SELECT DISTINCT reg_dt FROM co_words")
    D = SimpleNamespace(bn_from=bn_from, co_reg_from=co_from, week_end=end, provisional_from=end - timedelta(days=13))

    files = metrics.cloud(con, D, ["SHARED", "THE"])

    regs = files["index"]["registers"]
    assert regs["bn"]["words"] == ["SHARED"]                    # the index's words, less stopwords
    assert regs["co"]["words"] == ["SPREAD"]                    # only words used across enough postcodes
    assert regs["bn"]["years"] == [2096, 2097, 2098] and regs["co"]["years"] == [2097, 2098]
    first = files["bn-2096"]
    assert first["weeks"][0] == "2096-01-02" and first["counts"][0] == [2] and first["total"][0] == 2
    allweeks = [w for y in regs["bn"]["years"] for w in files[f"bn-{y}"]["weeks"]]
    assert len(allweeks) == 110 and allweeks == sorted(allweeks)
    recent = files["bn-recent"]
    assert len(recent["weeks"]) == metrics.CLOUD_RECENT_WEEKS and recent["weeks"][-1] == allweeks[-1]
    assert recent["weeks"][0] == regs["bn"]["recent_from"] and recent["counts"][-1] == [1]
    assert sum(sum(c) for y in regs["co"]["years"] for c in files[f"co-{y}"]["counts"]) == metrics.WORD_MIN_YEAR
    assert first["words"] == ["SHARED"] and files["co-2097"]["words"] == ["SPREAD"]   # each file names its columns
    assert files["co-2098"]["words"] == [] and files["co-2098"]["counts"][0] == []    # no company that year
    assert regs["bn"]["dispersion"] >= 1 and regs["co"]["dispersion"] >= 1


def test_dispersion():
    totals = [1000] * 8
    steady = [[100, 50]] * 8                       # the same shares every week: no excess variation
    assert metrics.dispersion(steady, totals) == 1.0
    batches = [[100, 50 + (60 if k % 2 else 0)] for k in range(8)]     # one word arrives in batches
    assert metrics.dispersion(batches, totals, top=1) == 1.0            # only the most used word counts
    assert metrics.dispersion(batches, totals, top=2) > 1               # the midpoint of the steady 0 and the batch word's
    assert metrics.dispersion([[5]], [100]) == 1.0                       # a single week can't tell
