"""Upstream files on data.gov.au: find the current resources through CKAN and download them.

Resources are found by name and format on every run, never by a stored id, because the
publishers replace resources in place."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .util import PulseError, log, read_json, utcnow, write_json

CKAN = "https://data.gov.au/data/api/3/action/package_show?id={}"
ALLOWED_PREFIX = "https://data.gov.au/"
USER_AGENT = "open-data-pipeline/1.0"
STALE_DAYS = 14

# key: (CKAN package, {part: (resource name, format)})
SOURCES = {
    "abr": ("abn-bulk-extract", {"part1": ("ABN Bulk Extract Part 1", "ZIP"),
                                 "part2": ("ABN Bulk Extract Part 2", "ZIP")}),
    "bn": ("asic-business-names", {"zip": ("Business Names Dataset - Current", "ZIP")}),
    "co": ("asic-companies", {"zip": ("Company Dataset - Current", "ZIP")}),
}


class UpstreamMoved(PulseError):
    """Upstream changed while we were downloading; the next scheduled run picks it up."""


def _get_json(url: str, timeout: int = 60, tries: int = 4) -> dict:
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:  # network or JSON failure: retry, then give up
            if attempt == tries - 1:
                raise PulseError(f"CKAN request failed after {tries} attempts ({type(e).__name__})") from None
            time.sleep(10 * 2 ** attempt)
    raise AssertionError("unreachable")


def resolve() -> dict:
    """Current URL, last_modified and size of every resource we use.

    PULSE_UPSTREAM points at a directory holding catalog.json, a stand-in used by tests."""
    fake = os.environ.get("PULSE_UPSTREAM")
    if fake:
        return json.loads((Path(fake) / "catalog.json").read_text())
    out: dict = {}
    for key, (package, parts) in SOURCES.items():
        doc = _get_json(CKAN.format(package))
        if not doc.get("success"):
            raise PulseError(f"{key}: CKAN returned success=false for {package}")
        resources = doc["result"]["resources"]
        out[key] = {}
        for part, (name, fmt) in parts.items():
            hits = [r for r in resources
                    if (r.get("name") or "").strip() == name and (r.get("format") or "").strip().upper() == fmt]
            if len(hits) != 1:
                raise PulseError(f"{key}: expected one {fmt} resource named {name!r}, found {len(hits)}")
            r = hits[0]
            url, modified = r.get("url") or "", r.get("last_modified") or ""
            if not url.startswith(ALLOWED_PREFIX) or not modified:
                raise PulseError(f"{key}: resource {name!r} has no data.gov.au URL or no last_modified")
            size = str(r.get("size") or "")
            out[key][part] = {"url": url, "last_modified": modified, "size": int(size) if size.isdigit() else None}
    return out


def _modified(info: dict) -> datetime:
    return datetime.fromisoformat(info["last_modified"]).replace(tzinfo=timezone.utc)


def assert_fresh(live: dict, now: datetime | None = None) -> None:
    """Fail (so GitHub emails the owner) when any source has not been refreshed for STALE_DAYS."""
    now = now or utcnow()
    stale = [f"{k}/{p} last updated {info['last_modified'][:10]}"
             for k, parts in live.items() for p, info in parts.items()
             if now - _modified(info) > timedelta(days=STALE_DAYS)]
    if stale:
        raise PulseError("stale upstream (> %d days): %s" % (STALE_DAYS, "; ".join(stale)))


def changed(live: dict, captured: dict) -> set[str]:
    """Sources whose upstream files differ from what we last captured.

    The ABR counts only when *both* parts are newer, so we never mix two extracts."""
    todo = set()
    for key, parts in live.items():
        before = (captured.get(key) or {}).get("last_modified") or {}
        if key == "abr":
            if all(before.get(p) is None or _modified(info) > _modified({"last_modified": before[p]})
                   for p, info in parts.items()):
                todo.add(key)
        elif any(before.get(p) != info["last_modified"] for p, info in parts.items()):
            todo.add(key)
    return todo


def fetch(live: dict, keys: set[str], dest: Path) -> dict[str, list[Path]]:
    """Download the given sources into dest (a directory of untrusted files)."""
    dest.mkdir(parents=True, exist_ok=True)
    out: dict[str, list[Path]] = {}
    for key in sorted(keys):
        out[key] = []
        for part, info in sorted(live[key].items()):
            path = dest / f"{key}-{part}.zip"
            _download(info, path)
            out[key].append(path)
    return out


def _download(info: dict, path: Path) -> None:
    sidecar = path.with_name(path.name + ".json")
    if path.exists() and read_json(sidecar) == info:
        log(f"  reuse {path.name}")
        return
    tmp = path.with_name(path.name + ".part")
    t0 = time.time()
    url = info["url"]
    if url.startswith("file://") and os.environ.get("PULSE_UPSTREAM"):
        shutil.copyfile(url[len("file://"):], tmp)
    else:
        if not url.startswith(ALLOWED_PREFIX):
            raise PulseError(f"refusing to download from outside {ALLOWED_PREFIX}")
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
                        "--max-redirs", "5", "--retry", "5", "--retry-all-errors", "--retry-delay", "15",
                        "--connect-timeout", "30", "--max-time", "2700", "--output", str(tmp), url], check=True)
    size = tmp.stat().st_size
    if info.get("size") is not None and size != info["size"]:
        raise PulseError(f"{path.name}: downloaded {size} bytes, catalogue says {info['size']}")
    tmp.replace(path)
    write_json(sidecar, info)
    log(f"  fetched {path.name}: {size / 1e6:.0f} MB in {time.time() - t0:.0f}s")


def moved_since(live: dict, keys: set[str]) -> None:
    """Raise UpstreamMoved if any downloaded source changed upstream during the run."""
    now = resolve()
    moved = [k for k in keys if any(now[k][p]["last_modified"] != live[k][p]["last_modified"] for p in live[k])]
    if moved:
        raise UpstreamMoved(f"upstream changed during download: {sorted(moved)}")
