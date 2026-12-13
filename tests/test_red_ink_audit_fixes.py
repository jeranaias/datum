"""Regression tests verifying verified cross-model audit fixes on Datum Wave 3."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from datum.adapters import import_payload, read_all
from datum.adapters.keyvalue import _numeric
from datum.model import Requirement, RunContract
from datum.pack import Frozen
from datum.report import _graph
from datum.service import Datum, State
from datum.store import Store


def test_frozen_slack_cache_includes_value() -> None:
    inst = type("FakeIssue", (), {"name": "A.1", "parameters": {}, "runs": {}})()
    fr = Frozen(inst, s=type("FakeState", (), {"runs": [], "requirements": {}})())
    q = Requirement(id="R_MASS", expression="mass", op="<=", threshold=10.0)
    s1 = fr.slack(q, 8.0)
    s2 = fr.slack(q, 9.5)
    assert s1 == pytest.approx(2.0)
    assert s2 == pytest.approx(0.5)


def test_external_actor_rejects_uppercase_person_prefix() -> None:
    with pytest.raises(ValueError, match="person provenance"):
        RunContract(analysis="sizing", actor="PERSON:alice")
    with pytest.raises(ValueError, match="person provenance"):
        RunContract(analysis="sizing", actor="Person:bob")
    rc = RunContract(analysis="sizing", actor="AGENT:worker-1")
    assert rc.actor == "AGENT:worker-1"


def test_store_runs_cache_separates_identical_basenames_in_subdirs(tmp_path: Path) -> None:
    d = Datum.init(tmp_path / "proj")
    runs_dir = d.store.dir / "runs"
    (runs_dir / "a1").mkdir(parents=True, exist_ok=True)
    (runs_dir / "a2").mkdir(parents=True, exist_ok=True)
    p1 = {
        "id": "a1-0001",
        "analysis": "a1",
        "time": "2026-12-13T00:00:00+00:00",
        "actor": "agent:test",
        "inputs": {},
        "outputs": {"x": 1},
    }
    p2 = {
        "id": "a2-0001",
        "analysis": "a2",
        "time": "2026-12-13T00:01:00+00:00",
        "actor": "agent:test",
        "inputs": {},
        "outputs": {"y": 2},
    }
    # Force identical filename under different subdirectories.
    (runs_dir / "a1" / "shared-0001.json").write_text(json.dumps(p1), encoding="utf-8")
    (runs_dir / "a2" / "shared-0001.json").write_text(json.dumps(p2), encoding="utf-8")

    loaded = d.store.load_runs()
    assert sorted(r.id for r in loaded) == ["a1-0001", "a2-0001"]
    loaded2 = d.store.load_runs()
    assert sorted(r.id for r in loaded2) == ["a1-0001", "a2-0001"]


def test_keyvalue_numeric_rejects_dangling_decimal_exponent() -> None:
    assert _numeric("12.5e") == "12.5e"
    assert _numeric("12.5E") == "12.5E"
    assert _numeric("12.5kg") == pytest.approx(12.5)
    assert _numeric("1.25e2") == pytest.approx(125.0)


def test_report_graph_handles_missing_analysis_state(tmp_path: Path) -> None:
    d = Datum.init(tmp_path / "proj")
    d.set("m", 1.0, unit="kg", actor="person:engineer")
    d.add_analysis("sizing", consumes=["m"], produces=["total"])
    s = State(
        project=d.store.load_project(),
        params=d.store.load_parameters(),
        analyses=d.store.load_analyses(),
        reqs=d.store.load_requirements(),
        runs=[],
        decisions=[],
        evidences=[],
        issues=[],
    )
    s.analysis_states = {}  # simulate missing analysis_states entry
    svg = _graph(s)
    assert "<svg" in svg


def test_adapter_plugin_normalizes_none_and_custom_exceptions(tmp_path: Path) -> None:
    seen: list[tuple] = []

    class DummyReport:
        importers = {"custom_imp": object()}
        adapters = {"custom_adp": object()}
        rejected_importers: dict[str, str] = {}
        rejected_adapters: dict[str, str] = {}

    def fake_imp(plugin, store, source, mapping, options, analysis):
        seen.append((mapping, options))
        return {"ok": True}

    def fake_adp(plugin, path, mapping, options):
        seen.append((mapping, options))
        return {"k": 1}

    with (
        patch("datum.adapters.discover_plugins", return_value=DummyReport()),
        patch("datum.adapters.invoke_importer_plugin", side_effect=fake_imp),
        patch("datum.adapters.invoke_adapter_plugin", side_effect=fake_adp),
    ):
        import_payload("custom_imp", None, "src.txt", None, None, None)
        read_all("custom_adp", tmp_path / "f.txt", {"k": "sel"}, None)

    assert seen == [({}, {}), ({"k": "sel"}, {})]
