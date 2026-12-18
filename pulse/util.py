"""Paths, errors and small helpers shared by every pulse command."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class PulseError(RuntimeError):
    """An expected failure. Messages are safe for public logs: counts, line numbers and
    field names only, never the content of a record."""


@dataclass(frozen=True)
class Ctx:
    """Where a run keeps its scratch files, its committed outputs and its encrypted state.

    remote=None means the GitHub release named `state`; a directory stands in for it in tests."""

    work: Path
    data: Path
    remote: Path | None = None


def default_ctx() -> Ctx:
    root = os.environ.get("PULSE_WORK") or str(Path.home() / ".cache" / "au-business-pulse")
    work = Path(root).expanduser().resolve()
    if work == REPO or REPO in work.parents:
        raise PulseError("PULSE_WORK must be outside the repository")
    work.mkdir(parents=True, exist_ok=True)
    return Ctx(work=work, data=REPO / "data")


def log(msg: str) -> None:
    print(msg, flush=True)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def sql_str(value: str | Path) -> str:
    """Quote a value we generated ourselves (a path, a date) as a SQL string literal."""
    return "'" + str(value).replace("'", "''") + "'"
