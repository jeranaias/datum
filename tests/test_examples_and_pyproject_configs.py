"""Validation tests for pyproject.toml and examples/delta_uav YAML/JSON configurations."""
from __future__ import annotations

import json
import math
import re
import shutil
import tomllib
from pathlib import Path

import pytest
import yaml
from packaging.specifiers import SpecifierSet

from datum import expr
from datum.adapters import ADAPTERS, IMPORTERS, normalize_importer_kind, read_all, read_csv
from datum.engine import _judge, topo_order
from datum.model import Actor, Tolerance
from datum.service import Datum
from datum.store import DatumError, Store
from datum.wire_contracts import _assert_no_local_path_leaks

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "delta_uav"
PYPROJECT = REPO / "pyproject.toml"
CONSTRAINTS = REPO / "ci" / "constraints.txt"

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@(?:gmail|yahoo|outlook|hotmail|icloud|protonmail)\.com", re.IGNORECASE)
_SESS_URL_RE = re.compile(r"https?://[^\s)]*(?:/code/sess[a-z]+_[0-9a-zA-Z]+|/c/[0-9a-f-]{16,})", re.IGNORECASE)


def _load_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


# --------------------------------------------------------------------------- pyproject.toml
def test_pyproject_metadata_dependencies_and_tool_configs():
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))

    # PEP 639 Apache-2.0 metadata & license files shipped in distribution
    build_reqs = data["build-system"]["requires"]
    assert any(r.startswith("setuptools>=77") for r in build_reqs)

    proj = data["project"]
    assert proj["name"] == "datum"
    assert proj["license"] == "Apache-2.0"
    lic_files = proj["license-files"]
    assert "LICENSE" in lic_files and "NOTICE" in lic_files
    for rel in lic_files:
        assert (REPO / rel).is_file(), f"Missing declared license file: {rel}"

    # Core runtime dependencies carry lower and upper major bounds
    deps = {re.split(r"[<>=!~]+", d, maxsplit=1)[0].lower(): d for d in proj["dependencies"]}
    for pkg in ("pydantic", "typer", "pyyaml"):
        assert pkg in deps, f"Missing core dependency {pkg}"
        assert ">=" in deps[pkg] and "<" in deps[pkg], f"{deps[pkg]} must bound major versions"

    # Optional extras: web includes openpyxl so shipped excel adapter never ImportErrors
    opt = proj["optional-dependencies"]
    assert any(d.startswith("openpyxl") for d in opt["excel"])
    assert any(d.startswith("openpyxl") for d in opt["web"])
    assert any(d.startswith("openpyxl") for d in opt["dev"])
    for extra_name, items in opt.items():
        for spec in items:
            assert "<" in spec, f"Optional dependency {extra_name}:{spec} should define an upper bound"

    # If ci/constraints.txt is present, every pinned version must satisfy pyproject.toml ranges
    if CONSTRAINTS.is_file():
        pinned: dict[str, str] = {}
        for line in CONSTRAINTS.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "==" not in s:
                continue
            name, ver = s.split("==", 1)
            pinned[name.strip().lower().replace("_", "-")] = ver.strip()
        for req_str in [*proj["dependencies"], *(s for grp in opt.values() for s in grp)]:
            pkg, spec = re.split(r"(?=[<>=!~])", req_str, maxsplit=1)
            norm = pkg.strip().lower().replace("_", "-")
            if norm in pinned:
                assert pinned[norm] in SpecifierSet(spec), f"{norm}=={pinned[norm]} violates {req_str}"

    # Scoped package discovery under src/
    pkg_find = data["tool"]["setuptools"]["packages"]["find"]
    assert pkg_find["where"] == ["src"]
    assert pkg_find["include"] == ["datum*"]
    assert pkg_find["namespaces"] is False

    # Pytest promotes warnings to errors except the specific Starlette httpx deprecation
    filters = data["tool"]["pytest"]["ini_options"]["filterwarnings"]
    assert filters[0] == "error"
    assert not any(f == "ignore::DeprecationWarning:fastapi.testclient" for f in filters)

    # Ruff enables bugbear (B) and bandit (S) rules alongside core E4/E7/E9/F
    lint = data["tool"]["ruff"]["lint"]
    for code in ("E4", "E7", "E9", "F", "B", "S"):
        assert code in lint["select"]
    assert "S101" in lint["per-file-ignores"]["tests/**"]


# --------------------------------------------------------------------------- .datum/*.yaml
def test_delta_uav_datum_yaml_schema_and_cross_references():
    st = Store(EXAMPLE)
    proj = st.load_project()
    params = st.load_parameters()
    analyses = st.load_analyses()
    reqs = st.load_requirements()

    assert proj.schema_version == 2
    assert proj.active_variant in proj.variants
    assert "long_range" in proj.variants
    assert [d.id for d in proj.domains] == ["aircraft", "model", "drawings", "build"]
    assert proj.policy.block_unverified_requirements is True
    assert proj.policy.min_waiver_chars >= 20

    # Parameter owners, variants, numeric types, and unit parity
    for pid, p in params.items():
        if p.owner != "input":
            assert p.owner in analyses, f"{pid} references unknown owner {p.owner!r}"
            assert pid in analyses[p.owner].produces, f"{pid} not in {p.owner}.produces"
        else:
            assert isinstance(p.value, float), f"Input parameter {pid} should be float, got {type(p.value)}"
            assert math.isfinite(p.value)
        for v in p.variant_values:
            assert v in proj.variants, f"{pid} variant {v!r} missing from project.variants"

    # Analyses DAG, declared files/globs, scripts, and readers
    order = topo_order(analyses, params)
    assert len(order) == len(analyses) == 9
    for name, a in analyses.items():
        for cid in a.consumes:
            assert cid in params, f"{name} consumes unknown parameter {cid!r}"
        for pid in a.produces:
            assert pid in params, f"{name} produces unknown parameter {pid!r}"
        for rel in a.files:
            assert st.path(rel).is_file(), f"{name} missing declared file {rel!r}"
        if a.files_glob:
            assert st.expand_globs(a.files_glob), f"{name} glob {a.files_glob!r} matched no files"
        if a.command:
            parts = a.command.split()
            if parts[0] == "python":
                assert (EXAMPLE / parts[1]).is_file(), f"{name} script {parts[1]!r} missing"
        if a.reader:
            norm = normalize_importer_kind(a.reader.adapter)
            assert a.reader.adapter in ADAPTERS or norm in IMPORTERS
            assert set(a.reader.map).issubset(set(a.produces))

    # Explicit cost CSV row selector protects against appended summary/blank rows
    cost_reader = analyses["cost"].reader
    assert cost_reader is not None and cost_reader.options.get("row") == 0
    assert analyses["model_physics"].tolerate_exit_codes == [1]

    # Requirements domains, expressions, units, and hard-gate policies
    dom_ids = {d.id for d in proj.domains}
    for rid, r in reqs.items():
        if r.domain:
            assert r.domain in dom_ids
        if r.expression:
            for ref in expr.names(r.expression):
                assert ref in params, f"{rid} expression references unknown parameter {ref!r}"
    assert reqs["R3"].unit == params["static_margin"].unit == "MAC"
    assert reqs["R6"].waivable is False
    assert reqs["B1"].waivable is False
    assert reqs["B3"].waivable is True  # intentionally waivable so seed.py demo can demonstrate waivers

    # Verify engine._judge never passes static_margin < 0.05 despite abs margin 0.02
    assert _judge(0.04, reqs["R3"])[0] == "fail"
    assert _judge(0.05, reqs["R3"])[0] == "marginal"
    assert _judge(0.069, reqs["R3"])[0] == "marginal"
    assert _judge(0.07, reqs["R3"])[0] == "pass"


def test_delta_uav_min_waiver_chars_enforced_and_csv_row_selector(tmp_path: Path):
    dest = tmp_path / "delta_uav"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("out", "tmp", "__pycache__", "index.sqlite"))
    for f in (dest / ".datum").rglob("*.json"):
        f.unlink()

    d = Datum(dest)
    d.rerun(Actor(kind="agent", name="ci", model="v1"))
    d.add_evidence("R6", "pass", Actor(kind="person", name="Reviewer"), file="data/proof_load_test.txt")

    # Introduce a waivable model check failure to trigger waiver validation
    phys_path = dest / "checks" / "model_physics.json"
    phys = _load_json(phys_path)
    phys["checks"][1]["passed"] = False
    phys["n_fail"] = 1
    phys["passed"] = False
    phys_path.write_text(json.dumps(phys, indent=2), encoding="utf-8")
    d.run("model_physics", Actor(kind="agent", name="ci", model="v1"))

    with pytest.raises(DatumError, match="at least 20 characters"):
        d.issue("A.1-TEST", Actor(kind="person", name="Reviewer"), waive="too short")

    # Cost CSV row=0 reader ignores trailing appended summary/comment rows
    cost_csv = tmp_path / "cost.csv"
    cost_csv.write_text("parts_usd,assembly_usd,unit_cost_usd\n2800,700,3500\nTOTAL,0,9999\n", encoding="utf-8")
    row_opt = d.store.load_analyses()["cost"].reader.options
    assert read_csv(cost_csv, "unit_cost_usd", **row_opt) == 3500


# --------------------------------------------------------------------------- checks/*.json & data/*.json
def test_delta_uav_checks_json_schemas_and_importers():
    # drawing_audit.json
    dwg = _load_json(EXAMPLE / "checks" / "drawing_audit.json")
    assert isinstance(dwg.get("generated_at"), str)
    records = dwg["records"]
    assert isinstance(records, list) and len(records) == 8
    assert dwg["total_pdf_pages"] == sum(r["pages"] for r in records)
    for rec in records:
        assert {"pn", "family", "state", "pages", "r3_c", "r3_m", "r3_mn", "r3_notes"}.issubset(rec)
        assert isinstance(rec["pages"], int) and rec["pages"] >= 1
        for k in ("r3_c", "r3_m", "r3_mn"):
            assert isinstance(rec[k], int) and rec[k] >= 0
    dwg_vals = read_all(
        "drawing_review",
        EXAMPLE / "checks" / "drawing_audit.json",
        {"crit": "dwg_qa_issued_critical", "held": "dwg_qa_held_count", "pages": "dwg_qa_total_pages"},
        options={"exclude_states": ["HELD", "VOID"]},
    )
    assert dwg_vals == {"crit": 0, "held": 1, "pages": 10}

    # model_physics.json
    phys = _load_json(EXAMPLE / "checks" / "model_physics.json")
    checks = phys["checks"]
    assert phys["n_fail"] == sum(1 for c in checks if not c["passed"]) == 0
    assert phys["passed"] is (phys["n_fail"] == 0) is True
    metrics = phys["metrics"]
    for c in checks:
        assert math.isfinite(c["measured"]) and math.isfinite(c["expected"])
    assert metrics["sim_ixz_full_kgm2"] == pytest.approx(checks[0]["measured"])
    assert metrics["sim_ge_kge_1b"] == pytest.approx(checks[1]["measured"])
    assert metrics["sim_ge_phi_td"] == pytest.approx(checks[2]["measured"])
    assert metrics["sim_aero_mono_per_deg"] == pytest.approx(checks[3]["measured"])
    phys_vals = read_all(
        "model_physics",
        EXAMPLE / "checks" / "model_physics.json",
        {
            "ixz": "sim_ixz_sign_failures",
            "ge": "sim_ge_hb_failures",
            "tot": "sim_physics_failures",
            "mono": "sim_aero_mono_per_deg",
        },
    )
    assert phys_vals == {"ixz": 0, "ge": 0, "tot": 0, "mono": 0.072}

    # ot_gates.json
    gates = _load_json(EXAMPLE / "checks" / "ot_gates.json")
    assert gates["assembly"] == "DUAV-AIRFRAME"
    assert gates["provenance"] == "synthetic-demo"
    assert gates["revision"] == "A"
    assert gates["units"] == {"mass": "kg", "length": "m"}
    assert isinstance(gates["frame"], str) and gates["frame"]
    gate_checks = gates["checks"]
    assert len(gate_checks) == 12
    assert [c["id"] for c in gate_checks] == [f"ASM-{i:02d}" for i in range(1, 13)]
    for c in gate_checks:
        assert {"id", "name", "ok", "severity", "findings", "mode", "waived"}.issubset(c)
        assert c["ok"] is True and c["findings"] == []
    gate_vals = read_all(
        "ot_gates",
        EXAMPLE / "checks" / "ot_gates.json",
        {"checked": "ot_asm_gates_checked", "fail": "ot_asm_gates_blocking_fail", "crit": "ot_asm_critical_findings"},
    )
    assert gate_vals == {"checked": 12, "fail": 0, "crit": 0}


def test_delta_uav_data_json_schemas_provenance_and_bounds():
    geom = _load_json(EXAMPLE / "data" / "geometry.json")
    assert geom["provenance"] == "synthetic-demo"
    assert geom["units"] == {"length": "m"}
    assert geom["frame"] == "x_aft_apex"
    for k in ("apex_x_m", "oswald_e", "skin_friction_cf", "swet_over_sref", "cd_misc", "clmax"):
        assert isinstance(geom[k], (int, float)) and not isinstance(geom[k], bool) and math.isfinite(geom[k])
    assert 0 < geom["oswald_e"] <= 1.0
    assert 0 < geom["skin_friction_cf"] < 0.1
    assert 1.5 <= geom["swet_over_sref"] <= 4.0
    assert 0 <= geom["cd_misc"] < 0.5
    assert 0 < geom["clmax"] <= 2.5

    layout = _load_json(EXAMPLE / "data" / "mass_layout.json")
    assert layout["provenance"] == "synthetic-demo"
    assert layout["units"] == {"mass": "kg", "length": "m"}
    assert layout["frame"] == "x_aft_apex"
    x_m = layout["x_m"]
    assert set(x_m) == {"payload", "battery", "airframe", "propulsion"}
    for arm in x_m.values():
        assert isinstance(arm, (int, float)) and not isinstance(arm, bool) and math.isfinite(arm) and arm >= 0
    fixed = layout["fixed_items"]
    assert isinstance(fixed, dict) and fixed
    fixed_mass = 0.0
    for item in fixed.values():
        m, x = item["mass_kg"], item["x_m"]
        assert isinstance(m, (int, float)) and math.isfinite(m) and m > 0
        assert isinstance(x, (int, float)) and math.isfinite(x) and x >= 0
        fixed_mass += float(m)

    params = Store(EXAMPLE).load_parameters()
    var_mass = sum(float(params[p].value) for p in ("payload_mass_kg", "battery_mass_kg", "airframe_mass_kg", "propulsion_mass_kg"))
    assert var_mass + fixed_mass > 0


# --------------------------------------------------------------------------- leak & hygiene scan
def test_pyproject_and_delta_uav_no_local_paths_or_private_leaks():
    toml_obj = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    _assert_no_local_path_leaks(toml_obj, field_path="pyproject.toml")

    for p in sorted(EXAMPLE.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        if p.suffix == ".json":
            _assert_no_local_path_leaks(_load_json(p), field_path=p.relative_to(REPO).as_posix())
        elif p.suffix in {".yaml", ".yml"}:
            _assert_no_local_path_leaks(yaml.safe_load(p.read_text(encoding="utf-8")), field_path=p.relative_to(REPO).as_posix())
        if p.suffix in {".yaml", ".yml", ".json", ".csv", ".txt", ".md"}:
            txt = p.read_text(encoding="utf-8")
            assert not _EMAIL_RE.search(txt), f"Personal email leak in {p}"
            assert not _SESS_URL_RE.search(txt), f"Session URL leak in {p}"
    assert Tolerance().describe() == "exact"
