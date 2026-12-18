"""The pipeline's memory: Parquet tables in one tar, encrypted, kept as release assets.

data/state.json (committed) names the current asset and its sha256. A new state is always
uploaded under a new name before the pointer moves, so a run that dies half-way never
damages the last good state."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import duckdb

from .util import Ctx, PulseError, log, read_json, sha256_file, sql_str, utcnow, write_json

RELEASE = "state"
ASSET_MARKER = ".asset"  # names the pushed asset a decrypted state directory matches
CIPHER = ["-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-md", "sha256"]

# Tables carried from run to run. Columns may be added later; old Parquet files load BY NAME.
TABLES = {
    # Latest known record for every ABN ever seen; ABNs missing from an extract become GONE.
    "abr_snapshot": ("abn", """abn BIGINT, status VARCHAR, status_from DATE, entity_type VARCHAR,
        state VARCHAR, postcode VARCHAR, asic_type VARCHAR, acn VARCHAR, gst_status VARCHAR,
        gst_from DATE, updated DATE, replaced BOOLEAN, first_seen DATE, last_seen DATE"""),
    # What changed between consecutive extracts (one batch per prev_extract -> curr_extract pair).
    "abr_events": ("curr_extract, event, abn", """prev_extract DATE, curr_extract DATE,
        span_days INTEGER, abn BIGINT, event VARCHAR, entity_type VARCHAR, state VARCHAR,
        postcode VARCHAR, gst_status VARCHAR, status_from DATE"""),
    # Every business-name registration seen since launch. ABR attributes are frozen at first match.
    "bn_seen": ("name_key, reg_dt, state_num, dup_no", """name_key VARCHAR, reg_dt DATE,
        state_num VARCHAR, dup_no BIGINT, bn_name VARCHAR, status VARCHAR, cancel_dt DATE,
        abn BIGINT, state_of_reg VARCHAR, first_seen DATE, last_seen DATE, abr_matched DATE,
        abr_entity VARCHAR, abr_state VARCHAR, abr_postcode VARCHAR, abr_gst VARCHAR,
        abr_gst_from DATE, abr_status VARCHAR, abr_status_from DATE"""),
    # Every company seen since launch (its current-name row). ABR attributes frozen at first match.
    "co_seen": ("acn", """acn VARCHAR, name VARCHAR, type VARCHAR, class VARCHAR,
        subclass VARCHAR, status VARCHAR, reg_dt DATE, dereg_dt DATE, prev_state VARCHAR,
        abn BIGINT, first_seen DATE, last_seen DATE, abr_matched DATE, abr_abn BIGINT,
        abr_entity VARCHAR, abr_state VARCHAR, abr_postcode VARCHAR, abr_gst VARCHAR,
        abr_status_from DATE"""),
}


def _repo_args() -> list[str]:
    repo = os.environ.get("GITHUB_REPOSITORY")
    return ["--repo", repo] if repo else []


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args, *_repo_args()], check=True, stdout=subprocess.PIPE, text=True).stdout


def _openssl(*args: str) -> None:
    if not os.environ.get("STATE_KEY"):
        raise PulseError("STATE_KEY is not set")
    subprocess.run(["openssl", "enc", *args, *CIPHER, "-pass", "env:STATE_KEY"], check=True)


def pull(ctx: Ctx, bootstrap: bool, reuse: bool = False) -> Path:
    """Fetch, verify and decrypt the current state into ctx.work/state.

    With reuse=True, a state directory that still holds exactly the asset the pointer names (as
    left by the capture step in the same job) is used as it is."""
    sdir = ctx.work / "state"
    ptr = read_json(ctx.data / "state.json")
    marker = sdir / ASSET_MARKER
    if reuse and ptr and marker.exists() and marker.read_text() == ptr["asset"]:
        log(f"state: reusing {ptr['asset']}")
        return sdir
    if sdir.exists():
        shutil.rmtree(sdir)
    sdir.mkdir(parents=True)
    if ptr is None:
        if not bootstrap:
            raise PulseError("data/state.json is missing; only a bootstrap run may start from empty state")
        log("bootstrap: starting from empty state")
        return sdir
    if bootstrap:
        raise PulseError("bootstrap requested, but data/state.json already points at a state")
    enc = ctx.work / ptr["asset"]
    enc.unlink(missing_ok=True)
    if ctx.remote:
        shutil.copyfile(ctx.remote / ptr["asset"], enc)
    else:
        _gh("release", "download", RELEASE, "--pattern", ptr["asset"], "--dir", str(ctx.work))
    if sha256_file(enc) != ptr["sha256"]:
        raise PulseError(f"state asset {ptr['asset']} does not match the sha256 in data/state.json")
    tar = ctx.work / "state.tar"
    _openssl("-d", "-in", str(enc), "-out", str(tar))
    with tarfile.open(tar) as t:
        t.extractall(sdir, filter="data")
    enc.unlink()
    tar.unlink()
    marker.write_text(ptr["asset"])
    log(f"state: pulled {ptr['asset']} ({ptr['bytes'] / 1e6:.0f} MB)")
    return sdir


def push(ctx: Ctx, sdir: Path) -> dict:
    """Encrypt sdir under a new asset name, verify it decrypts, upload it, then move the pointer."""
    tar, out, check = ctx.work / "state-out.tar", ctx.work / "state-out.tar.enc", ctx.work / "state-check.tar"
    with tarfile.open(tar, "w") as t:
        for f in sorted(sdir.iterdir()):
            if not f.name.startswith("."):
                t.add(f, arcname=f.name)
    _openssl("-e", "-salt", "-in", str(tar), "-out", str(out))
    _openssl("-d", "-in", str(out), "-out", str(check))
    if sha256_file(check) != sha256_file(tar):
        raise PulseError("state encryption round-trip failed")
    digest = sha256_file(out)
    name = f"state-{utcnow().strftime('%Y%m%dT%H%M%SZ')}-{digest[:8]}.tar.enc"
    enc = out.rename(ctx.work / name)
    ptr = {"asset": name, "sha256": digest, "bytes": enc.stat().st_size,
           "created": utcnow().isoformat(timespec="seconds")}
    if ctx.remote:
        ctx.remote.mkdir(parents=True, exist_ok=True)
        if (ctx.remote / name).exists():
            raise PulseError(f"state asset {name} already exists")
        shutil.copyfile(enc, ctx.remote / name)
    else:
        _gh("release", "upload", RELEASE, str(enc))  # fails rather than overwrite an existing asset
    write_json(ctx.data / "state.json", ptr)
    (sdir / ASSET_MARKER).write_text(name)
    for p in (tar, enc, check):
        p.unlink()
    log(f"state: pushed {name} ({ptr['bytes'] / 1e6:.0f} MB)")
    return ptr


def prune(ctx: Ctx, keep: int = 3) -> None:
    """Delete old state assets, keeping the newest `keep` and whatever the pointer names."""
    ptr = read_json(ctx.data / "state.json") or {}
    if ctx.remote:
        names = sorted(p.name for p in ctx.remote.glob("state-*.tar.enc"))
    else:
        names = sorted(a["name"] for a in json.loads(_gh("release", "view", RELEASE, "--json", "assets"))["assets"]
                       if a["name"].startswith("state-") and a["name"].endswith(".tar.enc"))
    for name in names[:-keep]:
        if name == ptr.get("asset"):
            continue
        if ctx.remote:
            (ctx.remote / name).unlink()
        else:
            _gh("release", "delete-asset", RELEASE, name, "--yes")
        log(f"state: pruned {name}")


def load(con: duckdb.DuckDBPyConnection, sdir: Path) -> dict:
    """Create every state table (empty if absent) and return state meta."""
    for name, (_, cols) in TABLES.items():
        con.execute(f"CREATE OR REPLACE TABLE {name} ({cols})")
        path = sdir / f"{name}.parquet"
        if path.exists():
            con.execute(f"INSERT INTO {name} BY NAME SELECT * FROM read_parquet({sql_str(path)})")
    return read_json(sdir / "meta.json", {"schema_version": 1})


def save(con: duckdb.DuckDBPyConnection, sdir: Path, meta: dict) -> dict:
    """Write every state table back as sorted zstd Parquet; return row counts."""
    (sdir / ASSET_MARKER).unlink(missing_ok=True)  # the directory no longer matches any pushed asset
    rows = {}
    for name, (order, _) in TABLES.items():
        tmp = sdir / f"{name}.parquet.tmp"
        con.execute(f"COPY (SELECT * FROM {name} ORDER BY {order}) TO {sql_str(tmp)} "
                    "(FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 500000)")
        tmp.replace(sdir / f"{name}.parquet")
        rows[name] = con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
    write_json(sdir / "meta.json", meta)
    return rows
