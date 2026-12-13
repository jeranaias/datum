"""Regression tests for remaining Datum Wave 3 scripts (`cost.py`, `collect_noop.py`, `demo.py`, `seed.py`, `export_demo_data.py`)."""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

REPO = Path(__file__).resolve().parents[1]


def _load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _copy_delta_example(dest: Path) -> Path:
    src = REPO / "examples" / "delta_uav"
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("out", "tmp", "__pycache__", "index.sqlite"))
    for f in (dest / ".datum").rglob("*.json"):
        f.unlink()
    return dest


def test_cost_script_validates_env_bounds_bom_and_writes_atomically(tmp_path: Path):
    proj = _copy_delta_example(tmp_path / "uav")
    cost_script = proj / "analyses" / "cost.py"

    # Missing DATUM_INPUTS_FILE -> structured failure payload, non-zero exit
    env = {k: v for k, v in os.environ.items() if k != "DATUM_INPUTS_FILE"}
    env["DATUM_PROJECT_ROOT"] = str(proj)
    res_missing = subprocess.run([sys.executable, str(cost_script)], env=env, capture_output=True, text=True)
    assert res_missing.returncode != 0
    err_payload = json.loads(res_missing.stderr)
    assert err_payload["failures"][0]["code"] == "MISSING_DATUM_INPUTS_FILE"

    # Non-positive / absurd MTOW rejected
    res_neg = subprocess.run([sys.executable, str(cost_script), "-5"], env=env, capture_output=True, text=True)
    assert res_neg.returncode != 0
    assert json.loads(res_neg.stderr)["failures"][0]["code"] == "MASS_OUT_OF_RANGE"

    # Gram unit scaling supported when mtow_g provided
    inputs_file = proj / "inputs.json"
    inputs_file.write_text(json.dumps({"inputs": {"mtow_g": 12000.0}}), encoding="utf-8")
    env["DATUM_INPUTS_FILE"] = str(inputs_file)
    res_ok = subprocess.run([sys.executable, str(cost_script)], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert res_ok.returncode == 0, res_ok.stderr
    with (proj / "out" / "cost.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    assert float(rows[0]["assembly_usd"]) == pytest.approx(720.0)
    assert not list((proj / "out").glob("*.tmp"))

    # Currency/comma BOM normalization & invalid cell rejection
    bom = proj / "data" / "bom.csv"
    bom.write_text("item,qty,unit_cost_usd\nairframe,1,\"$1,200.50\"\n", encoding="utf-8")
    res_comma = subprocess.run([sys.executable, str(cost_script), "10"], env=env, capture_output=True, text=True)
    assert res_comma.returncode == 0
    with (proj / "out" / "cost.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert float(rows[0]["parts_usd"]) == pytest.approx(1200.5)

    bom.write_text("item,qty,unit_cost_usd\nairframe,1,\n", encoding="utf-8")
    res_bad = subprocess.run([sys.executable, str(cost_script), "10"], env=env, capture_output=True, text=True)
    assert res_bad.returncode != 0
    assert "unit_cost_usd" in res_bad.stderr


def test_collect_noop_validates_artefacts_and_fails_when_missing(tmp_path: Path):
    proj = _copy_delta_example(tmp_path / "uav_collect")
    mod = _load_module("collect_noop_test", "examples/delta_uav/checks/collect_noop.py")

    code, payload = mod.collect(proj, "drawing_audit")
    assert code == 0
    assert payload["collected_count"] == 1
    assert payload["missing_count"] == 0
    assert "drawing_review" in payload["adapter_kinds"]

    (proj / "checks" / "drawing_audit.json").unlink()
    code_missing, payload_missing = mod.collect(proj, "drawing_audit")
    assert code_missing == 1
    assert payload_missing["missing_count"] == 1


def test_demo_copy_clears_waivers_and_enforces_out_guard(tmp_path: Path):
    demo_mod = _load_module("demo_test_mod", "examples/delta_uav/demo.py")
    dest = tmp_path / "demo_dest"
    demo_mod.copy_example(dest)
    waivers_dir = dest / ".datum" / "waivers"
    waivers_dir.mkdir(parents=True, exist_ok=True)
    (waivers_dir / "W-0001.json").write_text("{}", encoding="utf-8")

    # Running copy_example again must clear waivers/*.json too
    demo_mod.copy_example(dest)
    assert not list((dest / ".datum").rglob("*.json"))


def test_seed_handles_safe_out_guard_keyed_checks_and_restores_clock(tmp_path: Path, monkeypatch):
    import datum.model as datum_model

    seed_mod = _load_module("seed_test_mod", "examples/delta_uav/seed.py")

    # If we force a fake existing non-temp directory outside temp/.demo, seed refuses without force=True
    guard_dir = tmp_path / "non_temp_like"
    guard_dir.mkdir()
    monkeypatch.setattr(seed_mod, "_is_safe_auto_clean_target", lambda p: False)
    with pytest.raises(ValueError, match="force=True"):
        seed_mod.seed(guard_dir, force=False)

    # Restore real helper and run clean seed, verifying _CLOCK is restored to None afterward
    monkeypatch.undo()
    seeded = seed_mod.seed(tmp_path / "clean_seed")
    assert (seeded / ".datum" / "runs").is_dir()
    assert datum_model._CLOCK is None


def test_export_demo_data_sanitizes_keys_prunes_stale_packs_and_blocks_traversal(tmp_path: Path, monkeypatch):
    export_mod = _load_module("export_demo_test_mod", "web/scripts/export_demo_data.py")

    sanitized = export_mod._sanitize({"/tmp/datum-demo-export-abc/delta_uav/x": "file:///tmp/datum-demo-export-abc/delta_uav/y"}, "/tmp/datum-demo-export-abc/delta_uav")
    assert "examples/delta_uav/x" in sanitized
    assert sanitized["examples/delta_uav/x"] == "examples/delta_uav/y"

    with pytest.raises(ValueError, match="unsafe issue filename"):
        export_mod._safe_pack_filename("../escape")

    # Mocked TestClient check: verifies TestClient context entry, stale pack pruning, and atomic demoData.json write
    web_dir = tmp_path / "web"
    (web_dir / "src").mkdir(parents=True)
    (web_dir / "public" / "packs").mkdir(parents=True)
    (web_dir / "public" / "packs" / "ORPHAN.html").write_text("stale", encoding="utf-8")

    class _FakeResp:
        def __init__(self, payload=None, text=""):
            self._payload = payload
            self.text = text

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class _FakeClient:
        entered = False
        exited = False

        def __enter__(self):
            _FakeClient.entered = True
            return self

        def __exit__(self, *args):
            _FakeClient.exited = True

        def get(self, url: str):
            if url == "/api/summary":
                return _FakeResp({"project": {"variants": ["baseline"], "issues": ["A.1"]}})
            if url in ("/api/waivers", "/api/requirements", "/api/parameters", "/api/analyses", "/api/runs", "/api/decisions"):
                return _FakeResp([])
            if url == "/api/issues":
                return _FakeResp([{"name": "A.1"}])
            if url.endswith("/pack"):
                return _FakeResp(text="<html>A.1 pack</html>")
            return _FakeResp({"ok": True})

    fake_seed = MagicMock()
    monkeypatch.setattr(export_mod, "_load_seed", lambda: fake_seed)
    monkeypatch.setattr(export_mod, "create_app", lambda **kwargs: object())
    monkeypatch.setattr(export_mod, "TestClient", lambda app: _FakeClient())

    res = export_mod.export_demo(web_dir=web_dir)
    assert res == {"routes": 21, "packs": 1}
    assert _FakeClient.entered and _FakeClient.exited
    assert not (web_dir / "public" / "packs" / "ORPHAN.html").exists()
    assert (web_dir / "public" / "packs" / "A.1.html").is_file()
    assert (web_dir / "src" / "demoData.json").is_file()
