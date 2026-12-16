"""Regression tests for Datum Wave 2 hardening across api, adapters, engine, expr, helper, index, model, pack, and service."""
from __future__ import annotations

import datetime as _dt
import json

import pytest
import yaml

from datum import engine, helper, pack
from datum.api import work
from datum.model import (
    Evidence,
    HistoryEntry,
    ImportedRecord,
    Issue,
    IssuePolicy,
    Parameter,
    Project,
    Requirement,
    Tolerance,
    WaivedBlocker,
    Waiver,
)
from datum.service import Datum
from datum.store import DatumError, Store

from conftest import AGENT, PERSON, record_all, write_yaml


def test_engine_large_int_compare_no_overflow():
    tol = Tolerance(abs=1.0)
    assert engine.compare(10**400, 10**400, tol) == "ok"
    assert engine.compare(10**400, 10**400 + 5, tol) == "stale"


def test_engine_value_at_unsorted_history_and_initial():
    t0 = _dt.datetime(2026, 1, 1, 12, 0, tzinfo=_dt.timezone.utc)
    t1 = _dt.datetime(2026, 1, 2, 12, 0, tzinfo=_dt.timezone.utc)
    t2 = _dt.datetime(2026, 1, 3, 12, 0, tzinfo=_dt.timezone.utc)
    p = Parameter(
        id="mass",
        value=30.0,
        history=[
            HistoryEntry(time=t2.isoformat(), value=30.0, source="set"),
            HistoryEntry(time=t1.isoformat(), value=20.0, source="set"),
            HistoryEntry(time=t0.isoformat(), value=10.0, source="initial"),
        ],
    )
    assert engine.value_at(p, t1.timestamp()) == (True, 20.0)
    assert engine.value_at(p, (t0 - _dt.timedelta(hours=1)).timestamp()) == (True, 10.0)


def test_engine_missing_artefact_marks_stale_and_stale_outranks_missing(chain):
    an_path = chain.store.dir / "analyses.yaml"
    data = yaml.safe_load(an_path.read_text(encoding="utf-8"))
    data[0]["artefacts"] = ["never_created.bin"]
    an_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    record_all(chain)
    st = chain.state().analysis_states["A"]
    assert st.status == "stale"
    assert any(c.kind == "order" and c.name == "never_created.bin" and c.status == "stale" for c in st.checks)

    # Now make R1 expression depend on both stale A.x and missing param 'missing_p': stale must win over unverified
    reqs_path = chain.store.dir / "requirements.yaml"
    reqs = yaml.safe_load(reqs_path.read_text(encoding="utf-8"))
    reqs[0]["expression"] = "x + missing_p"
    reqs_path.write_text(yaml.safe_dump(reqs), encoding="utf-8")
    res = chain.state().results["R1"]
    assert res.status == "stale"


def test_engine_unhashed_or_uncached_evidence_file_never_passes(tmp_path):
    q = Requirement(id="REV1", title="Inspect", verification="review")
    proj = Project(name="T")
    ev = Evidence(id="E-1", requirement="REV1", result="pass", file="missing.txt", sha256=None, actor=PERSON)
    res_no_cache = engine.evaluate_requirement(q, {}, {}, proj, [ev], files=None)
    assert res_no_cache.status == "unverified"

    st = Store(tmp_path)
    st.init("T")
    res_missing = engine.evaluate_requirement(q, {}, {}, proj, [ev], files=engine.FileCache(st))
    assert res_missing.status == "stale"


def test_helper_preserves_snapshot_hashes_validates_analysis_and_atomic_write(chain, tmp_path, monkeypatch):
    monkeypatch.chdir(chain.root)
    with pytest.raises(ValueError, match="unknown analysis"):
        helper.inputs("no_such_analysis")

    # Missing DATUM_ROOT refuses loudly
    monkeypatch.setenv("DATUM_ROOT", str(tmp_path / "does_not_exist"))
    with pytest.raises(ValueError, match="DATUM_ROOT"):
        helper._root()
    monkeypatch.delenv("DATUM_ROOT", raising=False)

    # Snapshot hashes take precedence even if file changes later
    snap_file = tmp_path / "inputs.json"
    snap_file.write_text(
        json.dumps({
            "analysis": "A",
            "issue": "draft",
            "inputs": {"a": 1.0, "b": 2.0},
            "files": {"data/in.txt": "0" * 64},
            "root": str(chain.root),
            "variant": "baseline",
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("DATUM_INPUTS_FILE", str(snap_file))
    monkeypatch.setenv("DATUM_ANALYSIS", "A")
    helper.inputs()
    # Mutate file on disk; record must preserve snapshot hash rather than re-hashing
    (chain.root / "data/in.txt").write_text("changed after snapshot", encoding="utf-8")
    out = helper.record({"x": 3.0}, path=tmp_path / "datum.run.json")
    stanza = json.loads(out.read_text(encoding="utf-8"))
    assert stanza["files"] == {"data/in.txt": "0" * 64}
    assert stanza["inputs"]["files"] == {"data/in.txt": "0" * 64}

    # DATUM_RUN_FILE escaping root is rejected
    helper._ctx.clear()
    monkeypatch.delenv("DATUM_INPUTS_FILE", raising=False)
    monkeypatch.setenv("DATUM_ROOT", str(chain.root))
    monkeypatch.setenv("DATUM_RUN_FILE", str(tmp_path.parent / "outside.run.json"))
    with pytest.raises(ValueError, match="escapes project root"):
        helper.record({"x": 3.0}, analysis="A", inputs={"a": 1.0}, files={})


def test_model_validators_enforce_invariants():
    # Legacy stores must still load: a removed active variant warns and falls back instead of raising.
    with pytest.warns(UserWarning, match="active_variant"):
        assert Project(name="Bad", variants=["baseline"], active_variant="missing").active_variant == "baseline"
    with pytest.raises(ValueError):
        Tolerance(abs=-0.1)
    with pytest.raises(ValueError):
        Tolerance(rel=-0.05)
    with pytest.raises(ValueError):
        IssuePolicy(min_waiver_chars=0)
    # origin/main stored "project-relative or absolute" records; they load with a warning.
    # New imports are confined by Datum.import_issue, not by the model.
    with pytest.warns(UserWarning, match="absolute path"):
        ImportedRecord(record="/etc/passwd")
    with pytest.warns(UserWarning, match="outside the project"):
        ImportedRecord(record="../escape.txt")
    with pytest.raises(ValueError):
        WaivedBlocker(id="R1", kind="requirement", status="made_up_status")
    with pytest.raises(ValueError, match="ISO date"):
        Waiver(id="W-0001", issue="A.1", reason="valid reason", expires="next quarter", actor=PERSON)
    with pytest.raises(ValueError, match="manifest_sha256"):
        Issue(name="A.1", variant="baseline", actor=PERSON, manifest_sha256="")


def test_pack_gauge_history_cover_staleness_and_caching(chain):
    record_all(chain)
    # Add another requirement whose expression evaluates to None (unverified/failed eval)
    reqs = yaml.safe_load((chain.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs.append({
        "id": "REV_MISSING",
        "title": "Deleted later",
        "expression": "y",
        "op": "<=",
        "threshold": 10.0,
        "unit": "kg",
    })
    reqs.append({"id": "EVAL_NONE", "title": "Eval none", "expression": "missing_x", "op": "<=", "threshold": 5.0, "unit": "kg"})
    write_yaml(chain.store.dir / "requirements.yaml", reqs)
    chain.issue("A.1", PERSON, waive="ground test only")
    s = chain.state()

    # Check gauge when value is None but threshold & expression exist
    eval_req = s.requirements["EVAL_NONE"]
    svg_na = pack.gauge(None, eval_req, "unverified", 5.0)
    assert "N/A" in svg_na and "g-eval-err" in svg_na

    # Check history_chart renders threshold line even when all values are None
    svg_hist = pack.history_chart([("A.1", None, "unverified", True)], eval_req, 5.0)
    assert "No measured values yet" in svg_hist and "h-thr" in svg_hist

    # Render cover with imported issue missing sha256 / record_time and removed stale req
    imp_issue = Issue(
        name="IMP.1",
        variant="baseline",
        actor=AGENT,
        stale=["requirement REV_MISSING"],
        imported=ImportedRecord(record="PLM-100", sha256=None, record_time=None),
        manifest_sha256="f" * 64,
    )
    del s.requirements["REV_MISSING"]
    s.issues.append(imp_issue)
    html = pack.render(s, "IMP.1")
    assert "sha256 not recorded" in html
    assert "removed from current requirements" in html


def test_work_home_status_sentence_and_requirement_story_consistency(chain):
    record_all(chain)
    s = chain.state()
    h = work.home(s)
    assert h["sentence"]["ready"] is True
    story = work.requirement_story(s, "R1")
    assert story["met"] is True and story["next"] is None

    # Make stale -> story next matches rerun action without building full cards twice
    chain.set_parameter("a", 5.0, PERSON)
    s2 = chain.state()
    h2 = work.home(s2)
    assert h2["sentence"]["ready"] is False
    assert work.requirement_story(s2, "R1")["next"]["card"] == "run-A"


def test_service_import_utc_blockers_rollback_and_env_sanitization(chain, monkeypatch):
    record_all(chain)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret-do-not-leak")
    (chain.root / "chk.py").write_text(
        "import os, datum\n"
        "assert 'ANTHROPIC_API_KEY' not in os.environ\n"
        "datum.inputs()\n"
        "datum.record({'x': 3.0})\n",
        encoding="utf-8",
    )
    an = yaml.safe_load((chain.store.dir / "analyses.yaml").read_text(encoding="utf-8"))
    an[0]["command"] = "python chk.py"
    write_yaml(chain.store.dir / "analyses.yaml", an)
    res = chain.run("A", AGENT)
    assert res.run.outputs["x"] == 3.0

    # Check _blockers includes all 4 lists
    reqs = yaml.safe_load((chain.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs.append({"id": "HARD_UNV", "title": "Manual check", "verification": "test", "waivable": False})
    write_yaml(chain.store.dir / "requirements.yaml", reqs)
    stale, failing, unv, non_w = Datum._blockers(chain.state())
    assert unv == ["HARD_UNV"] and non_w == ["HARD_UNV"]

    # Check import_issue timestamps in UTC
    (chain.root / "ISSUE.txt").write_text("ext\n", encoding="utf-8")
    imp = chain.import_issue("IMP.1", "ISSUE.txt", AGENT)
    assert imp.imported is not None and imp.imported.record_time is not None
    assert imp.imported.record_time.endswith("+00:00")

    # Check migrate_v2 rolls back config changes if post-write check raises
    def broken_hashes(self):
        return {"runs/A/A-0001.json": "0" * 64} if hasattr(self, "_called") else (setattr(self, "_called", True) or self.__class__._orig_imm(self))

    monkeypatch.setattr(Datum, "_orig_imm", Datum._immutable_hashes, raising=False)
    monkeypatch.setattr(Datum, "_immutable_hashes", broken_hashes)
    before_proj = (chain.store.dir / "project.yaml").read_bytes()
    with pytest.raises(DatumError, match="migration safety check failed"):
        chain.migrate_v2(analysis_domains={"A": "model"})
    assert (chain.store.dir / "project.yaml").read_bytes() == before_proj
