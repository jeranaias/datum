"""Issue evidence pack: content, frozen values, waivers, decisions, self-containment, CLI and API."""
import re

import pytest
from typer.testing import CliRunner

from datum.cli import app
from datum.model import Actor
from datum.pack import num, render
from datum.store import NotFound

from conftest import record_all

PERSON = Actor.parse("person:Pat Reviewer")
AGENT = Actor.parse("agent:bot:m1")


@pytest.fixture
def issued(chain):
    record_all(chain)
    chain.issue("A.1", PERSON)
    return chain


def test_pack_covers_every_section(issued):
    html = render(issued.state(), "A.1")
    assert html.startswith("<!DOCTYPE html>")
    for text in ("Issue <span class=\"mono\">A.1</span>", "Pat Reviewer", "Contents", "1 · Summary",
                 "Staleness statement", "0 stale at freeze", "2 · Requirements", "Evidence chain",
                 "History across issues", "3 · Decisions and waivers", "Appendix A · Parameters",
                 "Appendix B · Runs, files and artefacts", "Clean issue"):
        assert text in html, text
    s = issued.state()
    issue = s.issues[0]
    assert issue.manifest_sha256 in html
    for rid in s.requirements:
        assert f'id="req-{rid}"' in html
    for run_id, h in issue.run_hashes.items():
        assert run_id in html and h in html
    for path, h in issue.files.items():
        assert path in html and h in html
    assert html.count('<svg class="gauge') == len(s.requirements)
    assert "y &lt;= 10" in html or "y <= 10" in html


def test_pack_is_self_contained_and_printable(issued):
    html = render(issued.state(), "A.1")
    assert "<script" not in html
    assert not re.search(r"""(src|href)=["']https?://""", html)
    assert "@import" not in html and "url(http" not in html
    assert "@page" in html and "break-before:page" in html


def test_pack_shows_frozen_values_not_current_ones(issued):
    before = render(issued.state(), "A.1")
    issued.set_parameter("a", 4.0, PERSON, note="later change")  # after the freeze
    after = render(issued.state(), "A.1")
    strip = lambda h: re.sub(r"Generated [^<]*?by Datum", "", h)  # noqa: E731
    assert strip(before) == strip(after)
    assert ">1</td>" in after  # a was 1.0 when frozen


def test_pack_waiver_staleness_and_decisions(issued):
    issued.set_parameter("b", 5.0, PERSON, note="new supplier")
    d = issued.propose("Raise a to 2", AGENT, change="a 1 -> 2", rationale="more margin", evidence=["R1"],
                       affects=["a"], set_values={"a": 2.0})
    done = issued.propose("Lower b", AGENT, change="b down", evidence=["R2"], affects=["b"])
    issued.reject(done.id, PERSON, note="not needed")
    issued.issue("A.2", PERSON, waive="ground test only")
    html = render(issued.state(), "A.2")
    assert "Accepted with a known gap" in html and "ground test only" in html
    assert "stale analyses" in html and "0 stale at freeze" not in html
    for name in issued.state().issues[1].stale:
        assert f'<b class="mono">{name.removeprefix("requirement ")}</b>' in html
    assert "Open at freeze (1)" in html and d.id in html and "Raise a to 2" in html
    assert "Decided since issue A.1 (1)" in html and done.id in html and "not needed" in html
    assert 'class="changed"' in html  # b changed since A.1 in the parameter appendix


def test_pack_unknown_issue(issued):
    with pytest.raises(NotFound):
        render(issued.state(), "Z.9")


def test_number_format():
    assert num(3598.0) == "3,598" and num(0.12345) == "0.1235" and num(45.678) == "45.68"
    assert num(None) == "–" and num(True) == "true" and num(12) == "12"


def test_cli_issue_pack(issued, tmp_path):
    runner = CliRunner()
    out = tmp_path / "packs"
    out.mkdir()
    res = runner.invoke(app, ["--root", str(issued.root), "issue", "pack", "A.1", "-o", str(out)])
    assert res.exit_code == 0, res.output
    f = out / "datum-pack-A.1.html"
    assert f.exists() and "evidence pack" in f.read_text(encoding="utf-8")
    res = runner.invoke(app, ["--root", str(issued.root), "issue", "pack"])
    assert res.exit_code == 1 and "usage" in res.output
    res = runner.invoke(app, ["--root", str(issued.root), "issue", "pack", "nope"])
    assert res.exit_code == 1 and "unknown issue" in res.output


def test_api_issue_pack(issued):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from datum.api.app import create_app
    c = TestClient(create_app(issued.root, web_dist=False))
    r = c.get("/api/issues/A.1/pack")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "Issue <span class=\"mono\">A.1</span>" in r.text
    r = c.get("/api/issues/A.1/pack?download=true")
    assert 'filename="datum-pack-A.1.html"' in r.headers["content-disposition"]
    assert c.get("/api/issues/Z.9/pack").status_code == 404
