"""Regression tests verifying verified cross-model audit fixes on Datum Wave 3."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

from datum.adapters import import_payload, read_all
from datum.adapters.keyvalue import _numeric
from datum.model import Actor, Requirement, RunContract
from datum.pack import Frozen
from datum.report import _graph
from datum.service import Datum


def test_frozen_slack_cache_includes_value(chain: Datum) -> None:
    s = chain.state()
    inst = type(
        "FakeIssue",
        (),
        {"name": "A.1", "time": "2026-12-13T00:00:00Z", "parent": None, "parameters": {}, "runs": {}},
    )()
    fr = Frozen(s, inst)
    q = Requirement(id="R_MASS", title="Mass limit", expression="mass", op="<=", threshold=10.0)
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


def test_store_runs_cache_separates_identical_basenames_in_subdirs(chain: Datum) -> None:
    actor = Actor(kind="agent", name="bot", model="m1")
    h = "0" * 64
    chain.record(
        {"analysis": "A", "inputs": {"a": 1.0, "b": 2.0, "files": {"data/in.txt": h}}, "outputs": {"x": 3.0}},
        actor,
    )
    runs_dir = chain.store.dir / "runs"
    f_a = next((runs_dir / "A").glob("*.json"))
    raw_a = json.loads(f_a.read_text(encoding="utf-8"))
    shutil.rmtree(runs_dir / "A", ignore_errors=True)

    (runs_dir / "copy1").mkdir(parents=True, exist_ok=True)
    (runs_dir / "copy2").mkdir(parents=True, exist_ok=True)
    r1 = {**raw_a, "id": "A-0101"}
    r2 = {**raw_a, "id": "A-0201", "analysis": "B", "outputs": {"y": 6.0}}
    (runs_dir / "copy1" / "shared-0001.json").write_text(json.dumps(r1), encoding="utf-8")
    (runs_dir / "copy2" / "shared-0001.json").write_text(json.dumps(r2), encoding="utf-8")

    loaded = chain.store.load_runs()
    assert sorted(r.id for r in loaded) == ["A-0101", "A-0201"]
    loaded2 = chain.store.load_runs()
    assert sorted(r.id for r in loaded2) == ["A-0101", "A-0201"]


def test_keyvalue_numeric_rejects_dangling_decimal_exponent() -> None:
    assert _numeric("12.5e") == "12.5e"
    assert _numeric("12.5E") == "12.5E"
    assert _numeric("12.5kg") == pytest.approx(12.5)
    assert _numeric("1.25e2") == pytest.approx(125.0)


def test_report_graph_handles_missing_analysis_state(chain: Datum) -> None:
    s = chain.state()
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
