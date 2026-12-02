"""Unverified history, baselines, normalised text, parameter thresholds and imported issues (synthetic)."""
import datetime as dt

import pytest
import yaml

from datum.engine import compare
from datum.model import Actor, Requirement, Tolerance, set_clock
from datum.pack import render
from datum.store import DatumError

from conftest import AGENT, PERSON, record_all, write_yaml


def at(day: int, hour: int = 9):
    set_clock(dt.datetime(2026, 1, day, hour, tzinfo=dt.timezone.utc))


@pytest.fixture(autouse=True)
def _reset_clock():
    yield
    set_clock(None)


def _analyses(d):
    return yaml.safe_load((d.store.dir / "analyses.yaml").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- unverified history
def test_value_first_recorded_after_the_run_is_unverified_not_stale(chain):
    """C does not record b. b has no history before C ran, then is entered later: no evidence it changed."""
    at(1)
    record_all(chain)
    # re-record C without b, so b is unrecorded
    y = chain.state().params["y"].value
    chain.record({"analysis": "C", "inputs": {"y": y}, "outputs": {"z": y - 2.0}}, AGENT)
    at(2)
    chain.set_parameter("b", 2.0, PERSON, note="entered into the register")  # same value, first history entry
    s = chain.state()
    c = s.analysis_states["C"]
    chk = next(x for x in c.checks if x.name == "b")
    assert chk.status == "unverified" and "no evidence" in chk.detail
    assert c.status == "unverified" and not c.is_stale and not c.needs_run
    assert "C" not in s.stale and "C" not in chain.rerun_plan()
    assert s.results["R2"].status in ("pass", "marginal")  # verdict, not stale
    from typer.testing import CliRunner
    from datum.cli import app
    res = CliRunner().invoke(app, ["--root", str(chain.root), "stale"])  # the matrix shows it, without crashing
    assert res.exit_code == 0, res.output
    assert "new" in res.output and "unverified" in res.output


def test_value_that_really_changed_after_the_run_is_stale(chain):
    at(1)
    chain.set_parameter("b", 2.0, PERSON, note="first entry")  # history before the runs
    at(2)
    record_all(chain)
    y = chain.state().params["y"].value
    chain.record({"analysis": "C", "inputs": {"y": y}, "outputs": {"z": y - 2.0}}, AGENT)
    at(3)
    chain.set_parameter("b", 3.0, PERSON, note="new supplier")
    c = chain.state().analysis_states["C"]
    chk = next(x for x in c.checks if x.name == "b")
    assert chk.status == "stale" and "was 2" in chk.detail
    assert c.status == "stale"


# --------------------------------------------------------------------------- baseline
def test_baseline_analysis_is_shown_but_not_counted_or_propagated(chain):
    record_all(chain)
    an = _analyses(chain)
    an[0]["baseline"] = "pre-test baseline kept for comparison"
    write_yaml(chain.store.dir / "analyses.yaml", an)
    chain.set_parameter("a", 5.0, PERSON)
    s = chain.state()
    a = s.analysis_states["A"]
    assert a.status == "baseline" and any(c.status == "stale" for c in a.checks)
    assert s.analysis_states["B"].status == "ok"  # not propagated
    assert "A" not in s.stale
    pre = chain.issue_precheck()
    assert pre["baselines"] == {"A": "pre-test baseline kept for comparison"}
    i = chain.issue("A.1", PERSON)
    assert i.baselines == {"A": "pre-test baseline kept for comparison"} and not i.stale
    html = render(chain.state(), "A.1")
    assert "kept as a baseline on purpose" in html and "pre-test baseline" in html


# --------------------------------------------------------------------------- normalised text
@pytest.mark.parametrize("used,current,text,expected", [
    ("eme120", "EME 120", "normalized", "ok"),
    ("EME-120", "eme 120", "normalized", "ok"),
    ("EME 120", "EME 150", "normalized", "stale"),
    ("eme120", "EME 120", "exact", "stale"),
])
def test_normalized_text(used, current, text, expected):
    assert compare(used, current, Tolerance(text=text)) == expected


def test_normalized_text_tolerance_describes_itself():
    assert "ignoring case" in Tolerance(text="normalized").describe()


# --------------------------------------------------------------------------- threshold names a parameter
def test_threshold_param_validation():
    q = Requirement(id="R", title="t", expression="y", threshold="param:limit")
    assert q.threshold_ref == "limit" and q.describe() == "y <= limit"
    assert Requirement(id="R", title="t", expression="y", threshold="7").threshold == 7.0
    with pytest.raises(ValueError):
        Requirement(id="R", title="t", expression="y", threshold="limit")


def test_threshold_from_parameter(chain):
    params = yaml.safe_load((chain.store.dir / "parameters.yaml").read_text(encoding="utf-8"))
    params.append({"id": "y_limit", "value": 7.0, "unit": "kg"})
    write_yaml(chain.store.dir / "parameters.yaml", params)
    write_yaml(chain.store.dir / "requirements.yaml", [
        {"id": "R1", "title": "y below its limit", "expression": "y", "op": "<=", "threshold": "param:y_limit", "unit": "kg",
         "margin": {"abs": 0.5}}])
    record_all(chain)  # y = 2 * (1 + 2) = 6
    r = chain.state().results["R1"]
    assert r.status == "pass" and r.threshold == 7.0 and r.slack == pytest.approx(1.0)
    chain.set_parameter("y_limit", 5.0, PERSON)
    r = chain.state().results["R1"]
    assert r.status == "fail" and r.threshold == 5.0
    chain.issue("A.1", PERSON, waive="test")
    html = render(chain.state(), "A.1")
    assert "y &lt;= y_limit" in html and "(5 kg at freeze)" in html


def test_threshold_from_a_stale_analysis_makes_the_requirement_stale(chain):
    write_yaml(chain.store.dir / "requirements.yaml", [
        {"id": "R1", "title": "z below x", "expression": "z", "op": "<=", "threshold": "param:x"}])
    record_all(chain)
    assert chain.state().results["R1"].status in ("pass", "fail")
    chain.set_parameter("a", 4.0, PERSON)  # A (owner of x) goes stale
    assert chain.state().results["R1"].status == "stale"


def test_provisional_threshold_is_shown_in_the_pack(chain):
    reqs = yaml.safe_load((chain.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs[0]["provisional"] = "assumed, pending owner confirmation"
    write_yaml(chain.store.dir / "requirements.yaml", reqs)
    record_all(chain)
    chain.issue("A.1", PERSON)
    assert "assumed, pending owner confirmation" in render(chain.state(), "A.1")


# --------------------------------------------------------------------------- imported issue
def test_import_issue_from_a_record(chain):
    record_all(chain)
    chain.set_parameter("a", 4.0, PERSON)  # leave something stale: an import records it, no waiver
    (chain.root / "ISSUE.txt").write_text("Issue: rev A.7\n", encoding="utf-8")
    i = chain.import_issue("A.7", "ISSUE.txt", AGENT, note="mirrors the drawing office issue")
    assert i.imported.record == "ISSUE.txt" and len(i.imported.sha256) == 64 and i.imported.record_time
    assert i.stale and i.waiver is None and i.actor.kind == "agent"
    html = render(chain.state(), "A.7")
    assert "Imported issue." in html and "Imported by" in html and i.imported.sha256 in html
    assert "Recorded as found when the issue was imported" in html
    with pytest.raises(DatumError):
        chain.import_issue("A.7", "ISSUE.txt", AGENT)  # immutable


def test_import_issue_checks_the_hash(chain):
    (chain.root / "ISSUE.txt").write_text("x\n", encoding="utf-8")
    with pytest.raises(DatumError, match="sha256"):
        chain.import_issue("A.1", "ISSUE.txt", AGENT, sha256="0" * 64)
    with pytest.raises(DatumError, match="not a file"):
        chain.import_issue("A.1", "missing.txt", AGENT)
    i = chain.import_issue("A.1", "PLM release 42", AGENT, sha256="ab" * 32)
    assert i.imported.record == "PLM release 42" and i.imported.sha256 == "ab" * 32


def test_cli_issue_import(chain):
    from typer.testing import CliRunner
    from datum.cli import app
    record_all(chain)
    (chain.root / "ISSUE.txt").write_text("rev\n", encoding="utf-8")
    res = CliRunner().invoke(app, ["--root", str(chain.root), "--actor", "agent:bot", "issue", "import", "B.1",
                                   "--record", "ISSUE.txt"])
    assert res.exit_code == 0, res.output
    assert "imported issue B.1" in res.output
    res = CliRunner().invoke(app, ["--root", str(chain.root), "issue", "import", "B.2"])
    assert res.exit_code == 1 and "usage" in res.output
