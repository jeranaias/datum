"""WP-4 tests: FastAPI /api/readiness, /api/waivers, 4-pillar precheck, audited waiver API, pack & report."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from datum.api.app import create_app  # noqa: E402
from datum.model import Actor  # noqa: E402
from datum.pack import render as render_pack  # noqa: E402
from datum.report import render as render_report  # noqa: E402
from datum.service import Datum  # noqa: E402
from datum.store import sha256_file  # noqa: E402

from conftest import write_yaml  # noqa: E402

PERSON_H = {"X-Datum-Actor": "person:Chief Reviewer"}
AGENT_H = {"X-Datum-Actor": "agent:ci-bot:v2"}
AGENT_A = Actor(kind="agent", name="ci-bot", model="v2")
PERSON_A = Actor(kind="person", name="Chief Reviewer")


def _build_four_pillar_app(tmp_path: Path, *, gates_checked=12, gates_fail=2, phys_fail=1, dwg_crit=1):
    d = Datum.init(tmp_path, "Synth Target")
    (tmp_path / "data").mkdir()
    for fname in ("model.json", "dwg.json", "gates.json", "proof.txt"):
        (tmp_path / "data" / fname).write_text("ok\n", encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [
        {"id": "mass_kg", "value": 12.0, "unit": "kg"},
        {"id": "stall_ms", "owner": "aero", "unit": "m/s"},
        {"id": "phys_fails", "owner": "phys_check"},
        {"id": "dwg_crit", "owner": "dwg_qa"},
        {"id": "gates_checked", "owner": "ot_gates"},
        {"id": "gates_fail", "owner": "ot_gates"},
    ])
    write_yaml(d.store.dir / "analyses.yaml", [
        {"name": "aero", "domain": "aircraft", "consumes": ["mass_kg"], "produces": ["stall_ms"]},
        {"name": "phys_check", "domain": "model", "kind": "check", "files": ["data/model.json"], "produces": ["phys_fails"]},
        {"name": "dwg_qa", "domain": "drawings", "kind": "check", "files": ["data/dwg.json"], "produces": ["dwg_crit"]},
        {"name": "ot_gates", "domain": "build", "kind": "gate", "files": ["data/gates.json"],
         "produces": ["gates_checked", "gates_fail"]},
    ])
    write_yaml(d.store.dir / "requirements.yaml", [
        {"id": "AC_STALL", "title": "Stall speed", "expression": "stall_ms", "op": "<=", "threshold": 15.0, "unit": "m/s"},
        {"id": "MOD_PHYS", "title": "Physics sign check", "expression": "phys_fails", "op": "<=", "threshold": 0},
        {"id": "DWG_CRIT", "title": "Drawing QA criticals", "expression": "dwg_crit", "op": "<=", "threshold": 0},
        {"id": "DWG_MANUAL", "title": "Drawing sign-off inspection", "domain": "drawings", "verification": "inspection"},
        {"id": "BLD_COV", "title": "All 12 build gates evaluated", "domain": "build", "expression": "gates_checked",
         "op": ">=", "threshold": 12, "waivable": False},
        {"id": "BLD_GATES", "title": "Zero blocking build gates", "expression": "gates_fail", "op": "<=", "threshold": 0},
    ])
    d.record({"analysis": "aero", "inputs": {"mass_kg": 12.0}, "outputs": {"stall_ms": 13.5}}, AGENT_A)
    d.record({
        "analysis": "phys_check",
        "inputs": {"files": {"data/model.json": sha256_file(tmp_path / "data/model.json")}},
        "outputs": {"phys_fails": phys_fail},
        "failures": [{"label": "Ixz sign inverted", "value": 0.5, "expected": -0.5, "error": "sign inverted",
                      "output": "phys_fails"}] if phys_fail else [],
    }, AGENT_A)
    d.record({
        "analysis": "dwg_qa",
        "inputs": {"files": {"data/dwg.json": sha256_file(tmp_path / "data/dwg.json")}},
        "outputs": {"dwg_crit": dwg_crit},
        "failures": [{"label": "SYN-001 missing balloon", "value": 1, "expected": 0, "error": "1 critical",
                      "output": "dwg_crit"}] if dwg_crit else [],
    }, AGENT_A)
    d.record({
        "analysis": "ot_gates",
        "inputs": {"files": {"data/gates.json": sha256_file(tmp_path / "data/gates.json")}},
        "outputs": {"gates_checked": gates_checked, "gates_fail": gates_fail},
        "failures": [{"label": "ASM-09 overlap: 4 findings", "value": 4, "expected": 0, "error": "critical",
                      "output": "gates_fail"}] if gates_fail else [],
    }, AGENT_A)
    d.add_evidence("DWG_MANUAL", "pass", PERSON_A, file="data/proof.txt", note="checked")
    return d, TestClient(create_app(d.root, web_dist=False))


def test_readiness_endpoint_contract_and_pillar_ordering(tmp_path):
    _, c = _build_four_pillar_app(tmp_path)
    r = c.get("/api/readiness")
    assert r.status_code == 200
    j = r.json()
    assert j["ready"] is False
    assert "blocked from issuing" in j["headline"]
    assert j["counts"]["pillars_total"] == 4
    assert j["counts"]["pillars_green"] == 1  # aircraft is green
    assert [p["id"] for p in j["pillars"]] == ["aircraft", "model", "drawings", "build"]
    assert j["pillars"][0]["ok"] is True and j["pillars"][0]["status"] == "pass"
    assert j["pillars"][1]["ok"] is False and j["pillars"][1]["status"] == "fail"
    assert j["pillars"][2]["ok"] is False and j["pillars"][3]["ok"] is False
    # Red requirement sorted before green in drawings
    dwg_reqs = j["pillars"][2]["requirements"]
    assert dwg_reqs[0]["id"] == "DWG_CRIT" and dwg_reqs[0]["status"] == "fail"
    assert dwg_reqs[0]["what_turns_green"] and dwg_reqs[0]["failures"]
    assert dwg_reqs[1]["id"] == "DWG_MANUAL" and dwg_reqs[1]["status"] == "pass"
    # Non-waivable metadata exposed on BLD_COV
    cov = next(x for x in j["pillars"][3]["requirements"] if x["id"] == "BLD_COV")
    assert cov["waivable"] is False and cov["gate"] == "block"


def test_home_includes_four_pillars_strip(tmp_path):
    _, c = _build_four_pillar_app(tmp_path)
    h = c.get("/api/home").json()
    assert "pillars" in h and len(h["pillars"]) == 4
    assert h["pillars"][0]["id"] == "aircraft" and h["pillars"][0]["ok"] is True
    assert h["pillars"][1]["id"] == "model" and h["pillars"][1]["blockers"] == 1


def test_precheck_includes_by_domain_non_waivable_and_blocked_unverified(tmp_path):
    _, c = _build_four_pillar_app(tmp_path, gates_checked=7)
    pre = c.get("/api/issues/precheck").json()
    assert pre["ok"] is False
    assert pre["non_waivable"] == ["BLD_COV"]
    assert set(pre["by_domain"]) == {"aircraft", "model", "drawings", "build"}
    assert pre["by_domain"]["build"]["non_waivable"] == ["BLD_COV"]
    assert pre["by_domain"]["aircraft"]["ok"] is True


def test_post_issue_refuses_non_waivable_409_and_agent_403(tmp_path):
    _, c = _build_four_pillar_app(tmp_path, gates_checked=7)
    # Agent gets 403
    r_ag = c.post("/api/issues", json={"name": "A.1", "waive": "auto"}, headers=AGENT_H)
    assert r_ag.status_code == 403 and r_ag.json()["human_only"] is True
    # Person still gets 409 on non-waivable gate even with waiver
    r_nw = c.post("/api/issues", json={"name": "A.1", "waive": "ground test"}, headers=PERSON_H)
    assert r_nw.status_code == 409 and "non-waivable" in r_nw.json()["detail"]


def test_post_issue_audited_waiver_and_waivers_endpoints(tmp_path):
    d, c = _build_four_pillar_app(tmp_path)
    # Incomplete waive_items returns 409
    r_inc = c.post("/api/issues", json={
        "name": "A.1",
        "waive": "ground test only",
        "waive_items": ["MOD_PHYS"],
    }, headers=PERSON_H)
    assert r_inc.status_code == 409 and "does not acknowledge" in r_inc.json()["detail"]

    # Complete audited waiver succeeds
    r_ok = c.post("/api/issues", json={
        "name": "A.1",
        "waive": "Ground-test build only; model, drawing & build items tracked",
        "waive_scope": "Static ground test only",
        "waive_mitigation": "Manual shop sign-off attached",
        "waive_expires": "2026-12-20",
        "waive_items": ["MOD_PHYS", "DWG_CRIT", "BLD_GATES"],
    }, headers=PERSON_H)
    assert r_ok.status_code == 200, r_ok.text
    iss = r_ok.json()
    assert iss["waiver_id"] == "W-0001"
    assert iss["signed_off"] is True and iss["imported"] is None
    assert iss["waiver_record"]["scope"] == "Static ground test only"
    assert iss["waiver_record"]["expires"] == "2026-12-20"
    assert len(iss["waiver_record"]["blockers"]) == 3
    assert iss["gate_summary"]["aircraft"]["pass"] == 1

    # GET /api/waivers and /api/waivers/{wid}
    ws = c.get("/api/waivers").json()
    assert len(ws) == 1 and ws[0]["id"] == "W-0001"
    w1 = c.get("/api/waivers/W-0001").json()
    assert w1["sha256"] == iss["waiver_record"]["sha256"]
    assert c.get("/api/waivers/W-9999").status_code == 404

    # Pack HTML renders 4-pillar matrix AND full audited waiver audit table
    pack_html = render_pack(d.state(), "A.1")
    assert "4-Pillar readiness matrix" in pack_html
    assert "Audited waiver" in pack_html and "W-0001" in pack_html
    assert "Static ground test only" in pack_html and "2026-12-20" in pack_html
    assert w1["sha256"] in pack_html

    # Static report HTML renders verification pillars band
    rep_html = render_report(d.state())
    assert "Verification pillars" in rep_html and "Software &amp; model" in rep_html


def test_evidence_stale_what_turns_green_and_evidence_failures(tmp_path):
    d, c = _build_four_pillar_app(tmp_path, phys_fail=0, dwg_crit=0, gates_fail=0)
    assert c.get("/api/readiness").json()["ready"] is True

    # Mutate manual evidence file -> DWG_MANUAL flips stale with clear guidance
    (tmp_path / "data" / "proof.txt").write_text("tampered\n", encoding="utf-8")
    req = c.get("/api/requirements/DWG_MANUAL").json()
    assert req["status"] == "stale"
    assert "Evidence file changed or missing" in req["what_turns_green"]
    assert c.get("/api/readiness").json()["ready"] is False


def test_imported_issue_distinguished_from_signed_off(tmp_path):
    d, c = _build_four_pillar_app(tmp_path)
    (tmp_path / "ISSUE.txt").write_text("rev A.0\n", encoding="utf-8")
    d.import_issue("A.0", "ISSUE.txt", AGENT_A, note="external mirror")
    det = c.get("/api/issues/A.0").json()
    assert det["signed_off"] is False and det["imported"]["record"] == "ISSUE.txt"


def test_evidence_failures_surfaced_on_requirement_and_work_queue(tmp_path):
    d, c = _build_four_pillar_app(tmp_path, phys_fail=0, dwg_crit=0, gates_fail=0)
    # Attach imported evidence with failures on DWG_MANUAL
    audit_path = Path(__file__).resolve().parent / "fixtures" / "v2" / "drawing_audit_v3.json"
    local_audit = tmp_path / "data" / "audit_v3.json"
    local_audit.write_text(audit_path.read_text(encoding="utf-8"), encoding="utf-8")
    d.import_evidence("drawing_review", "data/audit_v3.json", "DWG_MANUAL", PERSON_A)
    req = c.get("/api/requirements/DWG_MANUAL").json()
    assert req["status"] == "fail"
    assert len(req["failures"]) == 2
    assert "SYN-AVN-001" in req["failures"][0]["label"]
    home = c.get("/api/home").json()
    card = next(a for a in home["actions"] if a["id"] == "req-DWG_MANUAL")
    assert "SYN-AVN-001" in card["title"] or any("SYN-AVN-001" in w for w in card["why"])


@pytest.mark.parametrize("domain,expected_label", [
    ("aircraft", "Aircraft"),
    ("model", "Software & model"),
    ("drawings", "Drawings"),
    ("build", "Build & manufacturing"),
])
def test_readiness_pillar_labels_and_variant_param(tmp_path, domain, expected_label):
    _, c = _build_four_pillar_app(tmp_path, phys_fail=0, dwg_crit=0, gates_fail=0)
    j = c.get("/api/readiness?variant=baseline").json()
    assert j["ready"] is True
    assert "all 4 verification pillars are green" in j["headline"]
    p = next(x for x in j["pillars"] if x["id"] == domain)
    assert p["label"] == expected_label and p["ok"] is True


def test_readiness_invalid_variant_returns_409(tmp_path):
    _, c = _build_four_pillar_app(tmp_path)
    assert c.get("/api/readiness?variant=nonexistent").status_code == 409


def test_waiver_event_in_home_what_changed(tmp_path):
    _, c = _build_four_pillar_app(tmp_path)
    r = c.post("/api/issues", json={"name": "A.1", "waive": "ground test"}, headers=PERSON_H)
    assert r.status_code == 200
    home = c.get("/api/home").json()
    all_ev = home["changes"]["since"] + home["changes"]["earlier"]
    assert any("W-0001" in g["text"] for g in all_ev)
