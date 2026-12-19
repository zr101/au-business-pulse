"""The daily check: what to run, with upstream trouble reported and never allowed to block a publish."""
import http.client
import io
import json
import urllib.error
import urllib.request

import pytest

from pulse import __main__ as cli
from pulse import publish, sources
from pulse.util import Ctx, PulseError

CAPTURED = {"bn": {"last_modified": "2099-01-01T00:00:00"}}


@pytest.fixture
def current(tmp_path, monkeypatch):
    """A data/ directory whose last publish is up to date with the code and the captures, and a quiet upstream."""
    data = tmp_path / "data"
    (data / "api" / "v1").mkdir(parents=True)
    (data / "sources.json").write_text(json.dumps({"captured": CAPTURED}))
    (data / "api" / "v1" / "meta.json").write_text(json.dumps(
        {"code_version": publish.code_version(), "captured": CAPTURED, "built_at": "B1"}))
    monkeypatch.setattr(cli, "default_ctx", lambda: Ctx(work=tmp_path / "work", data=data))
    monkeypatch.setattr(sources, "resolve", lambda: {})
    monkeypatch.setattr(sources, "changed", lambda live, captured: set())
    monkeypatch.setattr(sources, "assert_fresh", lambda live: None)
    monkeypatch.setattr(cli, "_deployed_built_at", lambda: "B1")
    return tmp_path


def _check(tmp_path, capsys) -> tuple[dict, str]:
    out = tmp_path / "github_output"
    cli._check(str(out))
    return dict(line.split("=", 1) for line in out.read_text().splitlines()), capsys.readouterr().out


def _raise(err):
    def f(*_, **__):
        raise err
    return f


def test_nothing_to_do(current, capsys):
    got, _ = _check(current, capsys)
    assert got == {"capture": "false", "publish": "false", "upstream_problem": ""}


@pytest.mark.parametrize("deployed", ["B0", ""])          # an older build, or no site yet (404)
def test_site_behind_data_is_published_again(current, monkeypatch, capsys, deployed):
    monkeypatch.setattr(cli, "_deployed_built_at", lambda: deployed)
    got, log = _check(current, capsys)
    assert got["publish"] == "true" and "site behind data" in log


def test_unreadable_site_changes_nothing(current, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_deployed_built_at", lambda: None)
    assert _check(current, capsys)[0]["publish"] == "false"


def test_catalogue_down_is_reported_not_raised(current, monkeypatch, capsys):
    monkeypatch.setattr(sources, "resolve", _raise(PulseError("CKAN request failed\n  after 4 tries")))
    got, _ = _check(current, capsys)
    assert got == {"capture": "false", "publish": "false", "upstream_problem": "CKAN request failed after 4 tries"}


def test_stale_source_still_captures_the_others(current, monkeypatch, capsys):
    monkeypatch.setattr(sources, "changed", lambda live, captured: {"bn"})
    monkeypatch.setattr(sources, "assert_fresh", _raise(PulseError("abr/part1 last updated 2099-01-01")))
    got, _ = _check(current, capsys)
    assert got == {"capture": "true", "publish": "true", "upstream_problem": "abr/part1 last updated 2099-01-01"}


@pytest.mark.parametrize("reply, want", [
    (lambda: io.BytesIO(b'{"built_at": "B1"}'), "B1"),
    (lambda: io.BytesIO(b"[1]"), None),                                   # JSON, but not an object
    (lambda: io.BytesIO(b'{"built'), None),                               # cut short
    (_raise(http.client.IncompleteRead(b"")), None),
    (_raise(urllib.error.HTTPError("u", 404, "Not Found", None, None)), ""),
    (_raise(urllib.error.HTTPError("u", 503, "Unavailable", None, None)), None),
    (_raise(TimeoutError()), None),
])
def test_deployed_built_at_never_raises(monkeypatch, reply, want):
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: reply())
    assert cli._deployed_built_at() == want


def test_a_fork_reads_its_own_site(monkeypatch):
    asked = []
    monkeypatch.setenv("GITHUB_REPOSITORY", "Alice/au-business-pulse")
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: asked.append(req.full_url) or io.BytesIO(b"{}"))
    cli._deployed_built_at()
    assert asked == ["https://alice.github.io/au-business-pulse/data/api/v1/meta.json"]
