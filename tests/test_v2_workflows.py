"""Tests for generic real-use workflow improvements: rerun --stale collectors/--domain & decisions show/approve."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from datum.cli import app
from datum.service import Datum
from datum.store import DatumError

from conftest import AGENT, PERSON, record_all, write_yaml

runner = CliRunner()


def _cli(root: Path, *args: str, actor: str = "person:Chief Reviewer", code: int = 0) -> str:
    res = runner.invoke(app, ["--root", str(root), "--actor", actor, *args])
    assert res.exit_code == code, f"datum {' '.join(args)} -> {res.exit_code}\n{res.output}"
    return res.output


def test_rerun_collects_reader_only_analyses_and_filters_domain(tmp_path: Path):
    d = Datum.init(tmp_path, "Collector Rerun")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "metrics.json").write_text(json.dumps({"score": 42.0}), encoding="utf-8")
    (tmp_path / "calc.py").write_text(
        "import datum\nx = datum.inputs()\ndatum.record({'mass_total': x['mass_in'] + 1.0})\n",
        encoding="utf-8",
    )
    write_yaml(d.store.dir / "parameters.yaml", [
        {"id": "mass_in", "value": 10.0, "unit": "kg"},
        {"id": "mass_total", "owner": "mass_calc", "unit": "kg"},
        {"id": "check_score", "owner": "model_reader"},
        {"id": "manual_val", "owner": "manual_step"},
    ])
    write_yaml(d.store.dir / "analyses.yaml", [
        {"name": "mass_calc", "domain": "aircraft", "command": "python calc.py",
         "consumes": ["mass_in"], "produces": ["mass_total"]},
        # Reader-only analysis (no command) depending on mass_total
        {"name": "model_reader", "domain": "model", "kind": "check",
         "consumes": ["mass_total"], "files": ["out/metrics.json"], "produces": ["check_score"],
         "reader": {"adapter": "json", "file": "out/metrics.json", "map": {"check_score": "score"}}},
        # Truly manual analysis (no command and no reader)
        {"name": "manual_step", "domain": "drawings", "produces": ["manual_val"]},
    ])

    # Dry run distinguishes collect vs manual
    dry = _cli(d.root, "rerun", "--stale")
    assert "collect (via adapter): model_reader" in dry
    assert "manual (record by hand): manual_step" in dry

    # Domain filter on "model" pulls in stale upstream prerequisite mass_calc in topo order, excludes drawings
    dry_mod = _cli(d.root, "rerun", "--stale", "--domain", "model")
    assert "mass_calc -> model_reader" in dry_mod
    assert "manual_step" not in dry_mod

    # Executing --domain model runs mass_calc AND collects model_reader without a dummy script
    out = _cli(d.root, "rerun", "--stale", "--domain", "model", "--yes", actor="agent:ci:v2")
    assert "mass_calc-0001" in out and "model_reader-0001" in out
    st = d.state()
    assert st.analysis_states["mass_calc"].status == "ok"
    assert st.analysis_states["model_reader"].status == "ok"
    assert st.params["check_score"].value == 42.0
    assert st.analysis_states["manual_step"].status == "never_run"


def test_decide_show_and_approve_ripple_and_atomicity(chain: Datum):
    record_all(chain)
    dec = chain.propose(
        "Increase input a", AGENT,
        change="a 1.0 -> 2.5",
        rationale="Updated component weigh-in",
        evidence=["R1", "B-0001"],
        set_values={"a": 2.5},
    )

    # CLI decide show text & JSON
    txt = _cli(chain.root, "decide", "show", dec.id)
    assert f"{dec.id} [PROPOSED]" in txt
    assert "a: 1 -> 2.5 kg" in txt
    assert "impact (will become stale): A -> B -> C" in txt
    assert "requirements affected: R1, R2" in txt

    js = json.loads(_cli(chain.root, "decide", "show", dec.id, "--json"))
    assert js["impact"] == ["A", "B", "C"]
    assert js["affected_requirements"] == ["R1", "R2"]

    # CLI decide approve reports newly stale analyses & rerun hint
    app_out = _cli(chain.root, "decide", "approve", dec.id, "--note", "confirmed")
    assert f"approved {dec.id}" in app_out
    assert "stale now: A, B, C" in app_out
    assert "datum rerun --stale" in app_out

    # Atomic validation: a decision setting a valid + an invalid parameter must not partially apply the first
    d_bad = chain.propose("Two params", AGENT, set_values={"a": 3.0, "b": 4.0})
    # Simulate b becoming owned by an analysis before approval
    params = chain.store.load_parameters()
    params["b"].owner = "A"
    chain.store.save_parameters(params)
    with pytest.raises(DatumError, match="cannot set 'b'"):
        chain.approve(d_bad.id, PERSON)
    # Neither parameter nor decision status was mutated
    assert chain.store.load_parameters()["a"].value == 2.5
    assert chain._decision(d_bad.id).status == "proposed"


def test_readiness_non_blocking_warn_info_and_precheck_summary(tmp_path: Path):
    fastapi = pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    assert fastapi is not None
    from fastapi.testclient import TestClient

    from datum.api.app import create_app

    d = Datum.init(tmp_path, "Warn Gate Synth")
    write_yaml(d.store.dir / "parameters.yaml", [
        {"id": "mass_kg", "value": 10.0, "unit": "kg"},
        {"id": "ref_ok", "value": 0},
        {"id": "gates_checked", "value": 10},
    ])
    write_yaml(d.store.dir / "requirements.yaml", [
        {"id": "MASS", "title": "Mass limit", "domain": "aircraft",
         "expression": "mass_kg", "op": "<=", "threshold": 15.0, "unit": "kg"},
        {"id": "ADVISORY", "title": "Reference benchmark", "domain": "aircraft",
         "expression": "ref_ok", "op": ">=", "threshold": 1, "gate": "warn"},
        {"id": "HARD_COV", "title": "All 12 gates checked", "domain": "build",
         "expression": "gates_checked", "op": ">=", "threshold": 12, "waivable": False},
    ])

    c = TestClient(create_app(d.root, web_dist=False))
    rd = c.get("/api/readiness").json()
    ac = next(p for p in rd["pillars"] if p["id"] == "aircraft")
    bld = next(p for p in rd["pillars"] if p["id"] == "build")
    # Aircraft has 1 failing warn-only req, 0 blocking failures -> READY (ok=True, status != fail)
    assert ac["ok"] is True
    assert ac["blocking_fail"] == 0 and ac["blockers"] == 0
    assert ac["status"] == "marginal"
    # Build has 1 non-waivable blocking failure -> BLOCKED (status == fail)
    assert bld["ok"] is False and bld["blocking_fail"] == 1 and bld["status"] == "fail"

    # Home pillar strip agrees with readiness
    home = c.get("/api/home").json()
    ac_home = next(p for p in home["pillars"] if p["id"] == "aircraft")
    assert ac_home["ok"] is True and ac_home["status"] == "marginal"

    # CLI precheck prints explicit non-waivable hard gate summary
    pre_txt = _cli(d.root, "issue", "precheck", code=3)
    assert "non-waivable hard gate(s)" in pre_txt and "HARD_COV" in pre_txt

    # Once HARD_COV passes, project is ready despite advisory warn failure
    d.set_parameter("gates_checked", 12, PERSON)
    pre_ok = _cli(d.root, "issue", "precheck", code=0)
    assert "ready to issue" in pre_ok

