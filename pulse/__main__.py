"""python -m pulse check | capture | backfill | publish | prune"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import traceback
import urllib.error
import urllib.request

from . import backfill, capture, publish, sources, state
from .util import PulseError, default_ctx, log, read_json


def _site_url() -> str:
    """The Pages site of the repository this runs in: a fork serves its own."""
    owner, _, name = os.environ.get("GITHUB_REPOSITORY", "").partition("/")
    return f"https://{owner.lower()}.github.io/{name}/" if name else publish.SITE_URL


def _deployed_built_at() -> str | None:
    """built_at of the meta.json the live site serves: "" if it serves none, None if the site can't be read."""
    req = urllib.request.Request(_site_url() + "data/api/v1/meta.json", headers={"User-Agent": sources.USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            meta = json.load(r)
    except urllib.error.HTTPError as e:
        return "" if e.code == 404 else None
    except Exception:  # unreachable, cut short or not JSON: no evidence either way, so never block the run
        return None
    return (meta.get("built_at") or "") if isinstance(meta, dict) else None


def _check(github_output: str | None) -> None:
    """Decide what this run does. Upstream trouble (CKAN down, a source gone stale) is reported in the
    upstream_problem output rather than raised, so it never stops a publish of code or of earlier captures."""
    ctx = default_ctx()
    captured = (read_json(ctx.data / "sources.json") or {}).get("captured", {})
    problem, todo = "", set()
    try:
        live = sources.resolve()
        todo = sources.changed(live, captured)
        sources.assert_fresh(live)
    except PulseError as e:
        problem = " ".join(str(e).split())
        log(f"check: upstream problem: {problem}")
    published = read_json(ctx.data / publish.API / "meta.json") or {}
    deployed = _deployed_built_at()
    stale = [why for why, yes in (("upstream changed", bool(todo)),
                                  ("code changed", published.get("code_version") != publish.code_version()),
                                  ("new capture", published.get("captured") != captured),
                                  ("site behind data", deployed is not None and deployed != published.get("built_at"))) if yes]
    log(f"check: upstream changed since last capture: {sorted(todo) or 'none'}; "
        f"publish needed: {', '.join(stale) or 'no'}")
    if github_output:
        with open(github_output, "a") as f:
            f.write(f"capture={'true' if todo else 'false'}\npublish={'true' if stale else 'false'}\n"
                    f"upstream_problem={problem}\n")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pulse")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="compare upstream with the last capture")
    c.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"))
    c = sub.add_parser("capture", help="fold changed upstream files into the encrypted state")
    c.add_argument("--bootstrap", action="store_true", help="first run only: start from empty state")
    c.add_argument("--force", action="store_true", help="re-capture the ASIC files even if unchanged")
    c = sub.add_parser("backfill", help="add 2010-2025 business-name cancellations to the state (once)")
    c.add_argument("--force", action="store_true", help="rebuild even if already built")
    sub.add_parser("publish", help="rebuild the public aggregate files under data/")
    sub.add_parser("prune", help="delete old state assets")
    args = p.parse_args(argv)
    try:
        if args.cmd == "check":
            _check(args.github_output)
        elif args.cmd == "capture":
            try:
                capture.run(default_ctx(), bootstrap=args.bootstrap, force=args.force)
            except sources.UpstreamMoved as e:
                log(f"capture: {e}; the next scheduled run will pick it up")
        elif args.cmd == "backfill":
            backfill.run(default_ctx(), force=args.force)
        elif args.cmd == "publish":
            publish.run(default_ctx())
        elif args.cmd == "prune":
            state.prune(default_ctx())
        return 0
    except PulseError as e:
        log(f"error: {e}")
        return 1
    except subprocess.CalledProcessError as e:
        log(f"error: {e.cmd[0]} {e.cmd[1]} exited with status {e.returncode}")
        return 1
    except Exception as e:
        # Unexpected errors can carry record content in their message (a DuckDB conversion error
        # quotes the value), and Actions logs are public: print the type and where, not the message.
        log(f"unexpected {type(e).__name__} (message withheld; set PULSE_DEBUG=1 locally to see it)")
        for fr in traceback.extract_tb(e.__traceback__):
            log(f"  at {os.path.relpath(fr.filename)}:{fr.lineno} in {fr.name}")
        if os.environ.get("PULSE_DEBUG") == "1" and not os.environ.get("GITHUB_ACTIONS"):
            raise
        return 1


if __name__ == "__main__":
    sys.exit(main())
