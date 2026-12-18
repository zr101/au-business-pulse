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
