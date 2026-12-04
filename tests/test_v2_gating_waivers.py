"""WP-1 tests: 4-domain issue gating, unverified blocking, non-waivable gates, audited waivers & index."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
import yaml

from datum.model import Project, Waiver
from datum.service import Datum
from datum.store import DatumError, HumanOnly, sha256_bytes

from conftest import AGENT, PERSON, record_all, write_yaml


def _make_four_pillar_project(tmp_path: Path) -> Datum:
    d = Datum.init(tmp_path, "Four-Pillar Synth")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "model.txt").write_text("m1\n", encoding="utf-8")
    (tmp_path / "data" / "dwg.txt").write_text("d1\n", encoding="utf-8")
    (tmp_path / "data" / "bld.txt").write_text("b1\n", encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [
        {"id": "mass_kg", "value": 10.0, "unit": "kg"},
        {"id": "stall_ms", "owner": "aero", "unit": "m/s"},
        {"id": "phys_fails", "owner": "phys_check"},
        {"id": "dwg_crit", "owner": "dwg_check"},
        {"id": "gates_checked", "owner": "bld_gates"},
        {"id": "gates_fail", "owner": "bld_gates"},
    ])
    write_yaml(d.store.dir / "analyses.yaml", [
        {"name": "aero", "domain": "aircraft", "consumes": ["mass_kg"], "produces": ["stall_ms"]},
        {"name": "phys_check", "domain": "model", "kind": "check", "files": ["data/model.txt"],
         "produces": ["phys_fails"]},
        {"name": "dwg_check", "domain": "drawings", "kind": "review", "files": ["data/dwg.txt"],
         "produces": ["dwg_crit"]},
        {"name": "bld_gates", "domain": "build", "kind": "gate", "files": ["data/bld.txt"],
         "produces": ["gates_checked", "gates_fail"]},
    ])
    write_yaml(d.store.dir / "requirements.yaml", [
        {"id": "AC_STALL", "title": "Stall speed", "expression": "stall_ms", "op": "<=", "threshold": 15.0,
         "unit": "m/s"},
        {"id": "MOD_PHYS", "title": "Model physics", "expression": "phys_fails", "op": "<=", "threshold": 0},
        {"id": "DWG_CRIT", "title": "Drawing criticals", "expression": "dwg_crit", "op": "<=", "threshold": 0},
        {"id": "BLD_COV", "title": "All 12 build gates checked", "domain": "build", "expression": "gates_checked",
         "op": ">=", "threshold": 12, "waivable": False},
        {"id": "BLD_GATES", "title": "Zero failing build gates", "expression": "gates_fail", "op": "<=",
         "threshold": 0},
    ])
    return d


def _record_four_pillars(d: Datum, *, stall=13.0, phys=0, dwg=0, gates_checked=12, gates_fail=0):
    from datum.store import sha256_file
    d.record({"analysis": "aero", "inputs": {"mass_kg": 10.0}, "outputs": {"stall_ms": stall}}, AGENT)
    d.record({"analysis": "phys_check", "inputs": {"files": {"data/model.txt": sha256_file(d.root / "data/model.txt")}},
              "outputs": {"phys_fails": phys}}, AGENT)
    d.record({"analysis": "dwg_check", "inputs": {"files": {"data/dwg.txt": sha256_file(d.root / "data/dwg.txt")}},
              "outputs": {"dwg_crit": dwg}}, AGENT)
    d.record({"analysis": "bld_gates", "inputs": {"files": {"data/bld.txt": sha256_file(d.root / "data/bld.txt")}},
              "outputs": {"gates_checked": gates_checked, "gates_fail": gates_fail}}, AGENT)


def test_schema_v1_backward_compat_and_v2_defaults(tmp_path):
    p1 = Project.model_validate({"schema_version": 1, "name": "Legacy"})
    assert p1.schema_version == 1
    assert [d.id for d in p1.domains] == ["aircraft", "model", "drawings", "build"]
    assert p1.policy.block_unverified_requirements is True
    with pytest.raises(ValueError, match="unsupported schema_version"):
        Project.model_validate({"schema_version": 99, "name": "Bad"})


def test_requirement_domain_inheritance(tmp_path):
    d = _make_four_pillar_project(tmp_path)
    s = d.state()
    assert s.req_domain("AC_STALL") == "aircraft"
    assert s.req_domain("MOD_PHYS") == "model"
    assert s.req_domain("DWG_CRIT") == "drawings"
    assert s.req_domain("BLD_COV") == "build"
    assert s.req_domain("BLD_GATES") == "build"


@pytest.mark.parametrize("bad_kwargs,bad_domain,bad_req", [
    ({"stall": 18.0}, "aircraft", "AC_STALL"),
    ({"phys": 2}, "model", "MOD_PHYS"),
    ({"dwg": 3}, "drawings", "DWG_CRIT"),
    ({"gates_fail": 4}, "build", "BLD_GATES"),
])
def test_red_check_in_any_pillar_blocks_issue(tmp_path, bad_kwargs, bad_domain, bad_req):
    d = _make_four_pillar_project(tmp_path)
    _record_four_pillars(d, **bad_kwargs)
    pre = d.issue_precheck()
    assert pre["ok"] is False
    assert bad_req in pre["failing"]
    assert pre["by_domain"][bad_domain]["ok"] is False
    assert bad_req in pre["by_domain"][bad_domain]["failing"]
    with pytest.raises(DatumError, match=f"failing: {bad_req}"):
        d.issue("R1.0", PERSON)


def test_non_waivable_gate_refuses_even_with_waive(tmp_path):
    d = _make_four_pillar_project(tmp_path)
    _record_four_pillars(d, gates_checked=7, gates_fail=0)
    pre = d.issue_precheck()
    assert pre["ok"] is False
    assert pre["non_waivable"] == ["BLD_COV"]
    assert pre["by_domain"]["build"]["non_waivable"] == ["BLD_COV"]
    with pytest.raises(DatumError, match="non-waivable blocker.*BLD_COV"):
        d.issue("R1.0", PERSON, waive="trying to waive a hard stop")
    assert not d.store.issue_file("R1.0").exists()
    assert d.store.load_waivers() == []


def test_unverified_blocking_requirement_blocks_and_respects_overrides(tmp_path):
    d = _make_four_pillar_project(tmp_path)
    reqs = yaml.safe_load((d.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs.append({"id": "MANUAL_REV", "title": "Independent review", "domain": "drawings", "verification": "review"})
    write_yaml(d.store.dir / "requirements.yaml", reqs)
    _record_four_pillars(d)
    pre = d.issue_precheck()
    assert pre["ok"] is False
    assert pre["blocked_unverified"] == ["MANUAL_REV"]
    with pytest.raises(DatumError, match="unverified: MANUAL_REV"):
        d.issue("R1.0", PERSON)

    # Override per requirement: block_unverified=False allows clean issue
    reqs[-1]["block_unverified"] = False
    write_yaml(d.store.dir / "requirements.yaml", reqs)
    assert d.issue_precheck()["ok"] is True
    iss = d.issue("R1.0", PERSON)
    assert iss.waiver is None and iss.blocked_unverified == []


def test_warn_and_info_gate_requirements_do_not_block_issue(tmp_path):
    d = _make_four_pillar_project(tmp_path)
    reqs = yaml.safe_load((d.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs.append({"id": "INFO_CHECK", "title": "Advisory check", "domain": "model", "expression": "phys_fails",
                 "op": "<=", "threshold": 0, "gate": "warn"})
    write_yaml(d.store.dir / "requirements.yaml", reqs)
    _record_four_pillars(d, phys=0)
    # Fail MOD_PHYS only? No, make MOD_PHYS warn too and fail phys_fails
    reqs[1]["gate"] = "info"
    write_yaml(d.store.dir / "requirements.yaml", reqs)
    _record_four_pillars(d, phys=2)
    pre = d.issue_precheck()
    assert pre["ok"] is True
    iss = d.issue("R1.0", PERSON)
    assert iss.waiver is None


def test_audited_waiver_creation_immutability_sha256_and_manifest(tmp_path):
    d = _make_four_pillar_project(tmp_path)
    _record_four_pillars(d, phys=1, dwg=2)

    # Agent cannot waive
    with pytest.raises(HumanOnly):
        d.issue("R1.0", AGENT, waive="agent attempt")

    # Incomplete waive_items refuses
    with pytest.raises(DatumError, match="does not acknowledge active blocker.*DWG_CRIT"):
        d.issue("R1.0", PERSON, waive="only saw physics", waive_items=["MOD_PHYS"])
    assert d.store.load_waivers() == []

    # Complete audited waiver succeeds
    iss = d.issue(
        "R1.0", PERSON,
        waive="Ground-test build only; physics and drawing items tracked",
        waive_scope="Ground taxi only",
        waive_mitigation="Manual QA sign-off attached",
        waive_expires="2026-12-20",
        waive_items=["MOD_PHYS", "DWG_CRIT"],
    )
    assert iss.waiver_id == "W-0001"
    assert iss.waiver_record is not None
    w = iss.waiver_record
    assert w.id == "W-0001" and w.issue == "R1.0"
    assert w.scope == "Ground taxi only"
    assert w.mitigation == "Manual QA sign-off attached"
    assert w.expires == "2026-12-20"
    assert {b.id for b in w.blockers} == {"MOD_PHYS", "DWG_CRIT"}
    assert {b.domain for b in w.blockers} == {"model", "drawings"}

    # Verify canonical SHA-256 of waiver and manifest
    w_body = json.dumps(w.model_dump(mode="json", exclude={"sha256"}), sort_keys=True)
    assert w.sha256 == sha256_bytes(w_body.encode("utf-8"))
    i_body = json.dumps(iss.model_dump(mode="json", exclude={"manifest_sha256"}), sort_keys=True)
    assert iss.manifest_sha256 == sha256_bytes(i_body.encode("utf-8"))
    assert iss.gate_summary["model"]["fail"] == 1
    assert iss.gate_summary["drawings"]["fail"] == 1
    assert iss.gate_summary["aircraft"]["pass"] == 1

    # Persisted immutably on disk
    wf = d.store.waiver_file("W-0001")
    assert wf.is_file()
    loaded = d.store.load_waivers()
    assert len(loaded) == 1 and loaded[0].sha256 == w.sha256
    with pytest.raises(DatumError, match="immutable"):
        d.store.save_waiver(w)


def test_min_waiver_chars_policy(tmp_path):
    d = _make_four_pillar_project(tmp_path)
    p = d.store.load_project()
    p.policy.min_waiver_chars = 15
    d.store.save_project(p)
    _record_four_pillars(d, phys=1)
    with pytest.raises(DatumError, match="at least 15 characters"):
        d.issue("R1.0", PERSON, waive="too short")
    iss = d.issue("R1.0", PERSON, waive="Detailed justification for ground test only")
    assert iss.waiver_id == "W-0001"


def test_index_sqlite_roundtrip_v2_tables_and_columns(tmp_path):
    d = _make_four_pillar_project(tmp_path)
    reqs = yaml.safe_load((d.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs.append({"id": "LAB_EV", "title": "Lab check", "domain": "model", "verification": "test"})
    write_yaml(d.store.dir / "requirements.yaml", reqs)
    (tmp_path / "lab.txt").write_text("ok\n", encoding="utf-8")
    d.add_evidence("LAB_EV", "pass", PERSON, file="lab.txt", note="bench ok")
    _record_four_pillars(d, phys=1)
    d.issue("R1.0", PERSON, waive="ground test only", waive_scope="ground", waive_expires="2026-12-31")
    idx = d.index()
    con = sqlite3.connect(idx)
    try:
        an_rows = dict(con.execute("SELECT name, domain FROM analyses").fetchall())
        assert an_rows == {"aero": "aircraft", "phys_check": "model", "dwg_check": "drawings", "bld_gates": "build"}
        req_rows = {r[0]: (r[1], r[2], r[3]) for r in con.execute("SELECT id, domain, gate, waivable FROM requirements")}
        assert req_rows["BLD_COV"] == ("build", "block", 0)
        assert req_rows["MOD_PHYS"] == ("model", "block", 1)
        ev = con.execute("SELECT id, requirement, result, file FROM evidence").fetchall()
        assert len(ev) == 1 and ev[0][1] == "LAB_EV"
        wv = con.execute("SELECT id, issue, scope, expires, n_blockers, sha256 FROM waivers").fetchall()
        assert len(wv) == 1 and wv[0][0] == "W-0001" and wv[0][2] == "ground" and wv[0][4] == 1
        iss_row = con.execute("SELECT name, waiver_id, imported FROM issues").fetchone()
        assert iss_row == ("R1.0", "W-0001", 0)
    finally:
        con.close()


def test_clean_issue_creates_no_waiver(chain):
    record_all(chain)
    iss = chain.issue("A.1", PERSON)
    assert iss.waiver is None and iss.waiver_id is None and iss.waiver_record is None
    assert chain.store.load_waivers() == []
    assert iss.gate_summary["aircraft"]["pass"] == 2
