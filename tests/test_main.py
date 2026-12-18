"""The daily check: upstream trouble is reported, never allowed to block a publish."""
from pulse import __main__ as cli
from pulse import sources
from pulse.util import PulseError


def _check(tmp_path, monkeypatch, capsys) -> tuple[dict, str]:
    monkeypatch.setenv("PULSE_WORK", str(tmp_path / "work"))
    out = tmp_path / "github_output"
    cli._check(str(out))
    return dict(line.split("=", 1) for line in out.read_text().splitlines()), capsys.readouterr().out


def _raise(msg):
    def f(*_):
        raise PulseError(msg)
    return f


def test_catalogue_down_is_reported_not_raised(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sources, "resolve", _raise("CKAN request failed\n  after 4 tries"))
    monkeypatch.setattr(cli, "_deployed_built_at", lambda: None)
    got, _ = _check(tmp_path, monkeypatch, capsys)
    assert got["capture"] == "false" and got["publish"] in ("true", "false")
    assert got["upstream_problem"] == "CKAN request failed after 4 tries"


def test_stale_source_still_captures_the_others(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sources, "resolve", lambda: {})
    monkeypatch.setattr(sources, "changed", lambda live, captured: {"bn"})
    monkeypatch.setattr(sources, "assert_fresh", _raise("abr/part1 last updated 2099-01-01"))
    monkeypatch.setattr(cli, "_deployed_built_at", lambda: None)
    got, _ = _check(tmp_path, monkeypatch, capsys)
    assert got["capture"] == "true" and got["publish"] == "true"
    assert got["upstream_problem"] == "abr/part1 last updated 2099-01-01"


def test_site_behind_data_is_published_again(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sources, "resolve", lambda: {})
    monkeypatch.setattr(sources, "changed", lambda live, captured: set())
    monkeypatch.setattr(sources, "assert_fresh", lambda live: None)
    monkeypatch.setattr(cli, "_deployed_built_at", lambda: "an older build")
    got, log = _check(tmp_path, monkeypatch, capsys)
    assert got == {"capture": "false", "publish": "true", "upstream_problem": ""}
    assert "site behind data" in log
