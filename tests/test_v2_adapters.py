"""WP-2 tests: Verification importers & adapters (model_physics, drawing_review, ot_gates, ot_findings)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
import yaml

from datum.adapters import ADAPTERS, IMPORTERS, import_payload, read_all
from datum.service import Datum
from datum.store import DatumError, Store

from conftest import AGENT, PERSON, write_yaml

FIX = Path(__file__).resolve().parent / "fixtures" / "v2"


def _make_store(tmp_path: Path) -> Store:
    st = Store(tmp_path)
    st.init("Adapter Test")
    return st


# --------------------------------------------------------------------------- model_physics
def test_model_physics_suite_fail_and_pass(tmp_path):
    st = _make_store(tmp_path)
    p = import_payload("model_physics", st, str(FIX / "physics_check_fail.json"))
    assert p.outputs["sim_ixz_sign_failures"] == 1
    assert p.outputs["sim_ge_hb_failures"] == 1
    assert p.outputs["sim_physics_failures"] == 2
    assert p.outputs["sim_ixz_full_kgm2"] == 0.42
    assert len(p.failures) == 2
    assert {f["output"] for f in p.failures} == {"sim_ixz_sign_failures", "sim_ge_hb_failures"}
    assert len(p.files) == 1

    ok_file = tmp_path / "phys_ok.json"
    ok_file.write_text(json.dumps({
        "checks": [{"id": "c1", "group": "inertia_sign", "label": "Ixz", "passed": True}],
        "metrics": {"sim_ixz_full_kgm2": -0.42},
        "n_fail": 0,
        "passed": True,
    }), encoding="utf-8")
    p_ok = import_payload("model_physics", st, "phys_ok.json")
    assert p_ok.outputs["sim_physics_failures"] == 0 and p_ok.failures == []


@pytest.mark.parametrize("tag,exp_ixz_fail,exp_ge_fail", [
    ("old", 3, 2),     # full sign inverted, dry sign inverted, fuel shift reversed; kge_1b & phi_td fail
    ("fixed", 0, 0),   # matches CAD dry/full and ground-effect bounds
])
def test_model_physics_openloop_verify(tmp_path, tag, exp_ixz_fail, exp_ge_fail):
    st = _make_store(tmp_path)
    opts = {"format": "openloop_verify", "tag": tag, "cad_ixz_dry": -0.515, "cad_ixz_full": -0.510}
    p = import_payload("model_physics", st, str(FIX / "openloop_verify.json"), options=opts)
    assert p.outputs["sim_ixz_sign_failures"] == exp_ixz_fail
    assert p.outputs["sim_ge_hb_failures"] == exp_ge_fail
    assert p.outputs["sim_physics_failures"] == exp_ixz_fail + exp_ge_fail
    assert len(p.failures) == exp_ixz_fail + exp_ge_fail


def test_model_physics_model_check_pass_and_fail(tmp_path):
    st = _make_store(tmp_path)
    f = tmp_path / "mc.json"
    f.write_text(json.dumps({
        "items": [
            {"name": "Cn_beta", "alpha_deg": 3.0, "measured": 0.016, "cfd": 0.0159, "err_pct": 0.6, "passed": True, "unit": "per rad"},
            {"name": "Cmq", "alpha_deg": 6.0, "measured": -1.2, "cfd": -1.5, "err_pct": -20.0, "passed": False, "unit": "per rad"},
            {"name": "Cl_beta", "alpha_deg": 6.0, "measured": -0.04, "cfd": -0.06, "err_pct": -33.3, "passed": False, "unit": "per rad"},
        ],
        "n_fail": 2,
        "passed": False,
    }), encoding="utf-8")
    p = import_payload("model_physics", st, "mc.json")
    assert p.outputs["sim_model_check_failures"] == 2
    assert p.outputs["sim_model_check_items"] == 3
    assert len(p.failures) == 2 and p.failures[0]["label"] == "Cmq at 6 deg"
    assert p.failures[0]["expected_label"] == "CFD"


@pytest.mark.parametrize("payload,exp_fail", [
    ({"frozen_flat_final": {"yaw_damper": {"doublet": {"chosen": 1.4, "gains": {"1.4": {
        "zeta_on": 0.55, "wn_on": 2.0, "zeta_off": 0.35, "n_good_on": 5, "pass_": True
    }}}}}}, 0),
    ({"damper_on": {"zeta_mean": 0.52, "wn_mean": 2.05, "n_good": 5},
      "damper_off": {"zeta_mean": 0.35, "wn_mean": 2.0, "n_good": 4}, "pass": True}, 0),
    ({"damper_on": {"zeta_mean": 0.12, "wn_mean": 1.8, "n_good": 4},
      "damper_off": {"zeta_mean": 0.15, "wn_mean": 1.8, "n_good": 4}, "pass": False}, 3),
])
def test_model_physics_doublet_dialects(tmp_path, payload, exp_fail):
    st = _make_store(tmp_path)
    f = tmp_path / "dbl.json"
    f.write_text(json.dumps(payload), encoding="utf-8")
    p = import_payload("model_physics", st, "dbl.json", options={"format": "doublet"})
    assert p.outputs["sim_doublet_failures"] == exp_fail
    assert len(p.failures) == exp_fail


# --------------------------------------------------------------------------- drawing_review
def test_drawing_review_json_excludes_held_and_resolves_pass_note_bug(tmp_path):
    st = _make_store(tmp_path)
    p = import_payload("drawing_review", st, str(FIX / "drawing_audit_v3.json"))
    assert p.outputs["dwg_qa_issued_count"] == 3
    assert p.outputs["dwg_qa_held_count"] == 1
    assert p.outputs["dwg_qa_issued_critical"] == 1
    assert p.outputs["dwg_qa_issued_major"] == 1
    assert p.outputs["dwg_qa_issued_minor"] == 2
    assert p.outputs["dwg_qa_total_pages"] == 6
    # First failure is the critical defect, second resolves the PASS-note mismatch from boilerplate_issues
    assert "SYN-AVN-001" in p.failures[0]["label"]
    assert "SYN-JIG-002" in p.failures[1]["label"] and "boilerplate_issues" in p.failures[1]["label"]


def test_drawing_review_markdown_excludes_pending_and_draft(tmp_path):
    st = _make_store(tmp_path)
    p = import_payload("drawing_review", st, str(FIX / "drawing_review.md"),
                       options={"exclude_families": ["pending_A31"], "issued_only": True})
    assert p.outputs["dwg_rev_issued_sheets"] == 3
    assert p.outputs["dwg_rev_issued_rejected"] == 2
    assert p.outputs["dwg_rev_issued_critical"] == 12  # 5 + 7 (excludes 9 pending + 6 draft)
    assert p.outputs["dwg_rev_issued_major"] == 9      # 4 + 3 + 2
    assert p.outputs["dwg_rev_total_critical"] == 27   # all 5 rows
    # Sorted worst-first (7C before 5C)
    assert "SYN-AVN-001" in p.failures[0]["label"]
    assert "SYN-WNG-101" in p.failures[1]["label"]


# --------------------------------------------------------------------------- ot_gates
def _make_ot_sqlite(path: Path, checks: list[dict], root: str = "A-MAIN") -> Path:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE assemblies (id TEXT PRIMARY KEY, root TEXT, status TEXT, updated_at TEXT, data TEXT)")
    con.execute(
        "INSERT INTO assemblies VALUES (?, ?, ?, ?, ?)",
        ("asm_001", root, "drafted", "2026-11-01T12:00:00Z", json.dumps({"checks": checks})),
    )
    con.commit()
    con.close()
    return path


def test_ot_gates_sqlite_readonly_and_blocking_classification(tmp_path):
    checks = [
        {"id": f"ASM-{i:02d}", "name": f"Gate {i}", "ok": True, "severity": "major", "findings": [], "mode": "block", "waived": False}
        for i in range(1, 13)
    ]
    checks[4].update(ok=False, severity="major", findings=["mass delta -4%"])
    checks[8].update(ok=False, severity="critical", findings=["Part A overlaps Part B by 0.5 mm", "Part C overlaps Part D"])
    checks[10].update(ok=False, severity="major", mode="warn", findings=["advisory only"])
    checks[11].update(ok=False, severity="major", waived=True, findings=["waived in OT"])
    db = _make_ot_sqlite(tmp_path / "mfgr.sqlite3", checks)

    st = _make_store(tmp_path)
    p = import_payload("ot_gates", st, "mfgr.sqlite3", options={"root": "A-MAIN"})
    assert p.outputs["ot_asm_gates_checked"] == 12
    assert p.outputs["ot_asm_gates_blocking_fail"] == 2  # ASM-05 + ASM-09 (warn & waived excluded)
    assert p.outputs["ot_asm_gates_critical_fail"] == 1  # ASM-09
    assert p.outputs["ot_asm_critical_findings"] == 2
    assert p.outputs["ot_asm_total_findings"] == 4       # 1 + 2 + 1 (warn is unwaived; waived excluded)
    assert p.outputs["ot_asm_waived_gates"] == 1
    assert any(f["output"] == "ot_asm_gates_blocking_fail" and "ASM-09" in f["label"] for f in p.failures)
    assert any(f["output"] == "ot_asm_critical_findings" and "Part A overlaps" in f["label"] for f in p.failures)
    # Read-only open never creates -wal/-shm sidecars
    assert not (tmp_path / "mfgr.sqlite3-wal").exists()


def test_ot_gates_legacy_7_check_db_and_json_formats(tmp_path):
    st = _make_store(tmp_path)
    legacy_checks = [{"id": f"ASM-{i:02d}", "ok": True, "severity": "critical", "findings": []} for i in range(1, 8)]
    _make_ot_sqlite(tmp_path / "legacy.sqlite3", legacy_checks)
    p_leg = import_payload("ot_gates", st, "legacy.sqlite3")
    assert p_leg.outputs["ot_asm_gates_checked"] == 7
    assert p_leg.outputs["ot_asm_gates_blocking_fail"] == 0

    # Full check JSON format
    full_json = tmp_path / "ot_full.json"
    full_json.write_text(json.dumps({
        "checks": [
            {"id": "ASM-01", "name": "BOM", "ok": True, "severity": "critical", "finding_count": 0, "findings": []},
            {"id": "ASM-09", "name": "Overlap", "ok": False, "severity": "critical", "finding_count": 3, "findings": ["x1", "x2", "x3"]},
        ]
    }), encoding="utf-8")
    p_full = import_payload("ot_gates", st, "ot_full.json")
    assert p_full.outputs["ot_asm_gates_checked"] == 2 and p_full.outputs["ot_asm_critical_findings"] == 3

    # Tuple summary JSON format
    tup_json = tmp_path / "ot_tup.json"
    tup_json.write_text(json.dumps({
        "checks": [
            ["ASM-01", True, "critical", 0],
            ["ASM-05", False, "major", 1],
            ["ASM-09", False, "critical", 5],
        ]
    }), encoding="utf-8")
    p_tup = import_payload("ot_gates", st, "ot_tup.json")
    assert p_tup.outputs["ot_asm_gates_checked"] == 3
    assert p_tup.outputs["ot_asm_gates_blocking_fail"] == 2
    assert p_tup.outputs["ot_asm_critical_findings"] == 5


# --------------------------------------------------------------------------- ot_findings
def test_ot_findings_four_heterogeneous_csv_schemas_and_bom_filter(tmp_path):
    st = _make_store(tmp_path)
    rev = tmp_path / "review"
    for i in range(1, 5):
        (rev / f"items_{i}").mkdir(parents=True)

    # Dialect 1: explicit scope + where_fix_belongs
    (rev / "items_1" / "findings.csv").write_text(
        "finding_id,scope,item_id,draft_id,severity,category,what_is_wrong,fix,where_fix_belongs\n"
        "SYS-01,SYSTEMIC,ALL-METAL,shop.json,critical,routing,Missing machining rule,Add rule,shop_cfg\n"
        "F1-01,ITEM,SYN-001,d1,critical,material,Wrong alloy,Use 6061,bom.csv\n"
        "F1-02,ITEM,SYN-OLD,d2,critical,material,Obsolete part not in BOM,Ignore,bom.csv\n",
        encoding="utf-8",
    )
    # Dialect 2: part_number + fix_target + F-SYS-* prefix
    (rev / "items_2" / "findings.csv").write_text(
        "finding_id,item_id,draft_id,part_number,verdict_impact,category,severity,what_is_wrong,fix,fix_target\n"
        "F-SYS-01,ALL-PANELS,3 drafts,SYN-002; SYN-003,REJECT,geometry,critical,Panel thickness wrong,Align local frame,geom.py\n"
        "F2-01,d3,d3,SYN-002,REJECT,tooling,critical,Missing jig pin,Add pin,jig.py\n"
        "F2-02,d4,d4,SYN-003,WARN,finish,major,Missing coat spec,Add spec,spec.py\n",
        encoding="utf-8",
    )
    # Dialect 3: fix_file_or_function + all ITEM
    (rev / "items_3" / "findings.csv").write_text(
        "finding_id,item_id,index,make_buy,family,verdict,severity,category,what_is_wrong,fix,fix_file_or_function\n"
        "F3-01,SYN-003,1,buy,buy,REJECT,critical,procurement,Blank MPN,Set MPN,bom.csv\n"
        "F3-02,SYN-003,2,buy,buy,ACCEPT,minor,notes,Typo in note,Fix typo,bom.csv\n",
        encoding="utf-8",
    )
    # Dialect 4: item_verdict == SYSTEMIC + fix_target
    (rev / "items_4" / "findings.csv").write_text(
        "finding_id,item_id,part_description,make_buy,item_verdict,severity,category,what_is_wrong,fix,fix_target\n"
        "OT4-01,ALL-FLAT,ALL ITEMS,both,SYSTEMIC,critical,data,Thickness column blank,Fill thickness,bom.csv\n"
        "OT4-02,SYN-004,Bracket,make,REJECT,major,routing,Op order reversed,Swap ops,route.py\n",
        encoding="utf-8",
    )
    bom = tmp_path / "indented_BOM.csv"
    bom.write_text("part_number,qty\nSYN-001,1\nSYN-002,2\nSYN-003,1\nSYN-004,1\n", encoding="utf-8")

    p = import_payload(
        "ot_findings", st, "review/items_*/findings.csv",
        options={"issued_bom": "indented_BOM.csv", "include_systemic": True},
    )
    assert p.outputs["ot_findings_total"] == 10
    assert p.outputs["ot_findings_item_critical"] == 3      # SYN-001, SYN-002, SYN-003 (SYN-OLD filtered out!)
    assert p.outputs["ot_findings_systemic_critical"] == 3  # SYS-01, F-SYS-01, OT4-01
    assert p.outputs["ot_findings_issued_critical"] == 6
    assert p.outputs["ot_findings_major"] == 2
    assert p.outputs["ot_findings_minor"] == 1
    assert len(p.files) == 5  # 4 CSVs + indented_BOM.csv
    # Systemic findings listed first
    assert p.failures[0]["label"].startswith("SYS-01")

    # include_systemic=False counts item-level BOM criticals only
    p_nosys = import_payload(
        "ot_findings", st, "review/items_*/findings.csv",
        options={"issued_bom": "indented_BOM.csv", "include_systemic": False},
    )
    assert p_nosys.outputs["ot_findings_issued_critical"] == 3


# --------------------------------------------------------------------------- scalar ADAPTERS & service integration
@pytest.mark.parametrize("bad_src,kind,msg", [
    ("missing.json", "model_physics", "not found"),
    ("missing.md", "drawing_review", "not found"),
    ("missing.sqlite3", "ot_gates", "not found"),
    ("missing/*.csv", "ot_findings", "matched no CSV"),
])
def test_importers_missing_source_raise_datum_error(tmp_path, bad_src, kind, msg):
    st = _make_store(tmp_path)
    with pytest.raises(DatumError, match=msg):
        import_payload(kind, st, bad_src)


@pytest.mark.parametrize("selector,expected", [
    ("dwg_qa_issued_critical", 1),
    ("dwg_qa_issued_major", 1),
    ("dwg_qa_issued_minor", 2),
    ("dwg_qa_issued_count", 3),
    ("dwg_qa_held_count", 1),
    ("dwg_qa_total_pages", 6),
])
def test_drawing_review_scalar_read_all_metrics(selector, expected):
    assert read_all("drawing_review", FIX / "drawing_audit_v3.json", {"v": selector}) == {"v": expected}


@pytest.mark.parametrize("selector,expected", [
    ("sim_ixz_sign_failures", 1),
    ("sim_ge_hb_failures", 1),
    ("sim_physics_failures", 2),
    ("sim_ixz_full_kgm2", 0.42),
    ("sim_ge_kge_1b", 1.06),
    ("sim_ge_phi_td", 0.14),
])
def test_model_physics_scalar_read_all_metrics(selector, expected):
    assert read_all("model_physics", FIX / "physics_check_fail.json", {"v": selector}) == {"v": expected}


def test_scalar_adapter_registration_and_error_handling(tmp_path):
    for name in ("model_physics", "drawing_review", "ot_gates", "ot_findings"):
        assert name in ADAPTERS and name in IMPORTERS
    vals = read_all("drawing_review", FIX / "drawing_audit_v3.json", {"c": "dwg_qa_issued_critical", "n": "dwg_qa_issued_count"})
    assert vals == {"c": 1, "n": 3}

    st = _make_store(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(DatumError, match="invalid JSON"):
        import_payload("drawing_review", st, "bad.json")


def test_datum_collect_import_verification_and_import_evidence_e2e(tmp_path):
    d = Datum.init(tmp_path, "Adapter E2E")
    (tmp_path / "checks").mkdir()
    (tmp_path / "checks" / "audit.json").write_text((FIX / "drawing_audit_v3.json").read_text(encoding="utf-8"), encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [
        {"id": "dwg_qa_issued_critical", "owner": "dwg_qa"},
        {"id": "dwg_qa_issued_major", "owner": "dwg_qa"},
    ])
    write_yaml(d.store.dir / "analyses.yaml", [
        {
            "name": "dwg_qa", "domain": "drawings", "kind": "check",
            "files": ["checks/audit.json"],
            "produces": ["dwg_qa_issued_critical", "dwg_qa_issued_major"],
            "reader": {
                "adapter": "drawing_review",
                "file": "checks/audit.json",
                "map": {"dwg_qa_issued_critical": "dwg_qa_issued_critical", "dwg_qa_issued_major": "dwg_qa_issued_major"},
            },
        },
    ])
    write_yaml(d.store.dir / "requirements.yaml", [
        {"id": "DWG_CRIT", "title": "Zero critical drawing QA issues", "expression": "dwg_qa_issued_critical",
         "op": "<=", "threshold": 0},
        {"id": "DWG_REV", "title": "Independent drawing review", "domain": "drawings", "verification": "review"},
    ])

    # collect() invokes rich importer -> populates outputs, files, failures!
    res = d.collect("dwg_qa", AGENT)
    assert res.run.outputs["dwg_qa_issued_critical"] == 1
    assert len(res.run.failures) == 2
    assert d.state().results["DWG_CRIT"].status == "fail"

    # import_verification() with hyphenated alias works too
    res2 = d.import_verification("drawing-review", "checks/audit.json", "dwg_qa", AGENT, notes="re-imported")
    assert res2.run.id == "dwg_qa-0002" and "re-imported" in res2.run.notes

    # import_evidence() attaches hashed files + failures directly to expressionless requirement
    md_copy = tmp_path / "checks" / "review.md"
    md_copy.write_text((FIX / "drawing_review.md").read_text(encoding="utf-8"), encoding="utf-8")
    ev = d.import_evidence("drawing-review", "checks/review.md", "DWG_REV", PERSON)
    assert ev.result == "fail" and ev.source_kind == "drawing_review"
    assert "checks/review.md" in ev.files and len(ev.failures) == 2
    assert d.state().results["DWG_REV"].status == "fail"

    # Mutating the imported evidence file flips DWG_REV to stale!
    md_copy.write_text(md_copy.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert d.state().results["DWG_REV"].status == "stale"
