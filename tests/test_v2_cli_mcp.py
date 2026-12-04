"""WP-3 tests: v2 CLI subcommands (import, evidence import, issue precheck, waivers, req --domain) & MCP release_readiness."""
from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from datum.cli import app
from datum.mcp import TOOLS, DatumMCPServer
from datum.model import Actor
from datum.service import Datum

from conftest import write_yaml

FIX = Path(__file__).resolve().parent / "fixtures" / "v2"
runner = CliRunner()


def _cli(root: Path, *args: str, actor: str = "person:Chief Reviewer", code: int = 0) -> str:
    res = runner.invoke(app, ["--root", str(root), "--actor", actor, *args])
    assert res.exit_code == code, f"datum {' '.join(args)} -> {res.exit_code}\n{res.output}"
    return res.output


def _setup_v2_cli_project(tmp_path: Path) -> Datum:
    d = Datum.init(tmp_path, "CLI v2 Synth")
    (tmp_path / "checks").mkdir()
    (tmp_path / "checks" / "physics.json").write_text(
        (FIX / "physics_check_fail.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (tmp_path / "checks" / "audit.json").write_text(
        (FIX / "drawing_audit_v3.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    write_yaml(d.store.dir / "parameters.yaml", [
        {"id": "mass_kg", "value": 10.0, "unit": "kg"},
        {"id": "sim_ixz_sign_failures", "owner": "phys"},
        {"id": "sim_ge_hb_failures", "owner": "phys"},
        {"id": "dwg_qa_issued_critical", "owner": "dwg_qa"},
    ])
    write_yaml(d.store.dir / "analyses.yaml", [
        {"name": "phys", "domain": "model", "kind": "check", "files": ["checks/physics.json"],
         "produces": ["sim_ixz_sign_failures", "sim_ge_hb_failures"]},
        {"name": "dwg_qa", "domain": "drawings", "kind": "check", "files": ["checks/audit.json"],
         "produces": ["dwg_qa_issued_critical"]},
    ])
    write_yaml(d.store.dir / "requirements.yaml", [
        {"id": "MASS", "title": "Mass limit", "domain": "aircraft", "expression": "mass_kg", "op": "<=", "threshold": 15.0, "unit": "kg"},
        {"id": "MOD_IXZ", "title": "Inertia sign", "expression": "sim_ixz_sign_failures", "op": "<=", "threshold": 0},
        {"id": "MOD_GE", "title": "Ground effect", "expression": "sim_ge_hb_failures", "op": "<=", "threshold": 0},
        {"id": "DWG_CRIT", "title": "Drawing QA criticals", "expression": "dwg_qa_issued_critical", "op": "<=", "threshold": 0},
        {"id": "DWG_REV", "title": "Independent review", "domain": "drawings", "verification": "review"},
    ])
    return d


def test_cli_import_evidence_import_precheck_waive_and_waivers(tmp_path):
    d = _setup_v2_cli_project(tmp_path)

    # 1. datum import model-physics and drawing-review
    out = _cli(d.root, "import", "model-physics", "checks/physics.json", "--analysis", "phys", actor="agent:ci:v2")
    assert "imported phys-0001" in out and "2 failure(s)" in out
    out = _cli(d.root, "import", "drawing-review", "checks/audit.json", "--analysis", "dwg_qa", actor="agent:ci:v2")
    assert "imported dwg_qa-0001" in out

    # 2. datum evidence import drawing-review
    md_path = d.root / "checks" / "review.md"
    md_path.write_text((FIX / "drawing_review.md").read_text(encoding="utf-8"), encoding="utf-8")
    out = _cli(
        d.root, "evidence", "import", "drawing-review", "checks/review.md",
        "--req", "DWG_REV", "--option", "issued_only=true",
    )
    assert "recorded E-0001 for DWG_REV: fail" in out

    # 3. datum status shows 4-pillar banner; datum req --domain filters cleanly
    st_out = _cli(d.root, "status")
    assert "pillars" in st_out and "Software & model" in st_out and "Drawings" in st_out
    req_ac = _cli(d.root, "req", "--domain", "aircraft", code=0)
    assert "MASS" in req_ac and "MOD_IXZ" not in req_ac
    req_mod = _cli(d.root, "req", "--domain", "model", code=3)
    assert "MOD_IXZ" in req_mod and "MASS" not in req_mod

    # 4. datum issue precheck exits 3 when blocked (text and --json)
    pre_txt = _cli(d.root, "issue", "precheck", code=3)
    assert "BLOCKED" in pre_txt and "MOD_IXZ" in pre_txt and "DWG_CRIT" in pre_txt
    pre_json = json.loads(_cli(d.root, "issue", "precheck", "--json", code=3))
    assert pre_json["ok"] is False and pre_json["ready"] is False and len(pre_json["pillars"]) == 4

    # 5. Agent refused on issue --waive
    ag_err = _cli(d.root, "issue", "A.1", "--waive", "auto", actor="agent:ci:v2", code=1)
    assert "human-only" in ag_err

    # 6. Human clean issue refused; incomplete --waive-items refused
    _cli(d.root, "issue", "A.1", code=1)
    _cli(d.root, "issue", "A.1", "--waive", "partial", "--waive-items", "MOD_IXZ", code=1)

    # 7. Audited human waiver succeeds & datum waivers lists it
    w_out = _cli(
        d.root, "issue", "A.1",
        "--waive", "Ground test build only",
        "--waive-scope", "Static taxi only",
        "--waive-mitigation", "Manual QA sign-off",
        "--waive-expires", "2026-12-20",
        "--waive-items", "MOD_IXZ,MOD_GE,DWG_CRIT,DWG_REV",
    )
    assert "WAIVED (W-0001" in w_out and "Static taxi only" in w_out
    wv_txt = _cli(d.root, "waivers")
    assert "W-0001" in wv_txt and "Static taxi only" in wv_txt and "2026-12-20" in wv_txt
    wv_json = json.loads(_cli(d.root, "waivers", "--json"))
    assert len(wv_json) == 1 and wv_json[0]["id"] == "W-0001"


def test_cli_precheck_exits_0_when_ready(tmp_path):
    d = Datum.init(tmp_path, "Clean CLI")
    write_yaml(d.store.dir / "parameters.yaml", [{"id": "m", "value": 5.0, "unit": "kg"}])
    write_yaml(d.store.dir / "requirements.yaml", [
        {"id": "R1", "title": "Mass", "expression": "m", "op": "<=", "threshold": 10.0, "unit": "kg"},
    ])
    out = _cli(d.root, "issue", "precheck", code=0)
    assert "ready to issue" in out
    assert "no waivers recorded" in _cli(d.root, "waivers", code=0)


def test_mcp_release_readiness_and_human_only_exclusions(tmp_path):
    d = _setup_v2_cli_project(tmp_path)
    _cli(d.root, "import", "model-physics", "checks/physics.json", "--analysis", "phys", actor="agent:ci:v2")
    srv = DatumMCPServer(d.root, actor=Actor(kind="agent", name="bot", model="v2"))
    tool_names = {t["name"] for t in TOOLS}
    assert "release_readiness" in tool_names
    assert not (tool_names & {"issue", "waive", "freeze_issue", "approve_decision", "reject_decision"})

    resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "release_readiness", "arguments": {}}})
    assert resp["result"]["isError"] is False
    payload = json.loads(resp["result"]["content"][0]["text"])
    assert payload["ready"] is False and len(payload["pillars"]) == 4
    mod = next(p for p in payload["pillars"] if p["id"] == "model")
    assert mod["ok"] is False and mod["requirements"][0]["what_turns_green"]

    # Calling disallowed issue/waive tools returns clean MCP isError: True
    for bad_tool in ("issue", "waive", "freeze_issue"):
        err = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                  "params": {"name": bad_tool, "arguments": {}}})
        assert err["result"]["isError"] is True
