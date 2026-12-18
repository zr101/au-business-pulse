"""DuckDB connections and error hygiene."""
from __future__ import annotations

import os
import re
from pathlib import Path

import duckdb

from .util import PulseError, sql_str


def connect(path: Path) -> duckdb.DuckDBPyConnection:
    """A fresh file-backed database (so large joins can spill to disk) in the work directory."""
    for p in (path, path.with_name(path.name + ".wal")):
        if p.exists():
            p.unlink()
    con = duckdb.connect(str(path))
    tmp = path.parent / "duck_tmp"
    tmp.mkdir(exist_ok=True)
    ram_gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    con.execute(f"SET temp_directory = {sql_str(tmp)}")
    con.execute(f"SET memory_limit = '{max(1, min(12, int(ram_gb * 0.6)))}GB'")
    con.execute("SET preserve_insertion_order = false")
    con.execute("SET enable_progress_bar = false")
    return con


def read_tsv(con: duckdb.DuckDBPyConnection, table: str, path: Path, columns: list[str], header: bool,
             csv: bool = False) -> None:
    """Load a tab-separated file with no quoting (or, with csv=True, a standard quoted CSV),
    every column as text.

    DuckDB's own error messages quote the offending line; we re-raise with the line number only,
    because Actions logs on a public repo are public."""
    spec = "{" + ", ".join(f"{sql_str(c)}: 'VARCHAR'" for c in columns) + "}"
    dialect = "delim=',', quote='\"', escape='\"'" if csv else "delim='\t', quote='', escape=''"
    try:
        con.execute(f"""CREATE OR REPLACE TABLE {table} AS SELECT * FROM read_csv({sql_str(path)},
            {dialect}, header={str(header).lower()}, auto_detect=false,
            strict_mode=true, columns={spec})""")
    except duckdb.Error as e:
        m = re.search(r"on Line: (\d+)", str(e))
        raise PulseError(f"{path.name}: could not parse line {m.group(1) if m else '?'} "
                         f"({type(e).__name__})") from None
