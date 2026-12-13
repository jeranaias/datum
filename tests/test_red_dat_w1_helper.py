"""Regression tests for run-provenance integrity in ``datum.helper``.

Two provenance defects are covered here:

* Missing input/artefact files must not be silently dropped from a run
  stanza. A run that claims SHA-256 provenance over files that do not
  exist is worse than one that refuses to be written: the staleness
  engine only checks hashes present in the run, so a run with empty
  file provenance can never go stale.
* The run stanza must record the variant whose parameter values were
  actually resolved. Without it, variant-scoped runs are attributed to
  the default variant by the engine's latest-run lookup, mixing values
  from different variants.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import datum
from datum import helper
from datum.store import DatumError

# Any of these is an acceptable "refuse to write" signal for absent files.
MISSING_FILE_ERRORS = (FileNotFoundError, ValueError, DatumError)


@pytest.fixture(autouse=True)
def isolated_helper_context(monkeypatch):
    """Start every test from a clean helper context and a clean environment."""
    helper._ctx.clear()
    for var in ("DATUM_INPUTS_FILE", "DATUM_RUN_FILE", "DATUM_ISSUE",
                "DATUM_ANALYSIS", "DATUM_ROOT"):
        monkeypatch.delenv(var, raising=False)
    yield
    helper._ctx.clear()


class _FakeParameter:
    """Parameter stand-in exposing only ``current(variant)``."""

    def __init__(self, values: dict[str, float]):
        self._values = values

    def current(self, variant: str) -> float:
        return self._values[variant]


class _FakeAnalysis:
    """Analysis stand-in exposing only ``consumes`` and ``files``."""

    def __init__(self, consumes: list[str], files: list[str]):
        self.consumes = consumes
        self.files = files


class _FakeStore:
    """Minimal store stand-in exposing only what ``helper.inputs`` reads.

    The project is pinned to the non-default ``heavy`` variant so a run
    stanza that omits ``variant`` cannot accidentally look correct.
    """

    def __init__(self, root):
        self.root = root

    def load_project(self):
        return SimpleNamespace(active_variant="heavy", working_issue=None)

    def load_parameters(self):
        return {"propulsion_mass_kg": _FakeParameter({"heavy": 2.14, "light": 1.8})}

    def load_analyses(self):
        return {"mass_rollup": _FakeAnalysis(consumes=["propulsion_mass_kg"], files=[])}


# --- REM-DAT-0133: absent files must not vanish from provenance -----------

def test_record_refuses_missing_declared_input_file(tmp_path, monkeypatch):
    """A declared input file that does not exist must abort the run write."""
    monkeypatch.setenv("DATUM_ROOT", str(tmp_path))

    with pytest.raises(MISSING_FILE_ERRORS):
        helper.record(
            {"mass_kg": 2.14},
            analysis="mass_rollup",
            files=["data/bom.csv"],
            path=tmp_path / "datum.run.json",
        )

    # Refusal must not leave a half-provenance run behind.
    assert not (tmp_path / "datum.run.json").exists()


def test_record_refuses_missing_declared_artefact_file(tmp_path, monkeypatch):
    """A declared artefact that does not exist must abort the run write."""
    monkeypatch.setenv("DATUM_ROOT", str(tmp_path))

    with pytest.raises(MISSING_FILE_ERRORS):
        helper.record(
            {"mass_kg": 2.14},
            analysis="mass_rollup",
            artefacts=["out/cost.csv"],
            path=tmp_path / "datum.run.json",
        )

    assert not (tmp_path / "datum.run.json").exists()


def test_record_refuses_when_any_declared_input_file_is_missing(tmp_path, monkeypatch):
    """One absent file among present ones must not be silently skipped."""
    monkeypatch.setenv("DATUM_ROOT", str(tmp_path))
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "bom.csv").write_text("part,qty\nbattery,2\n", encoding="utf-8")

    with pytest.raises(MISSING_FILE_ERRORS):
        helper.record(
            {"mass_kg": 2.14},
            analysis="mass_rollup",
            files=["data/bom.csv", "data/missing.csv"],
            path=tmp_path / "datum.run.json",
        )

    assert not (tmp_path / "datum.run.json").exists()


def test_record_hashes_files_that_exist(tmp_path, monkeypatch):
    """Positive control: present files are still hashed into the stanza."""
    monkeypatch.setenv("DATUM_ROOT", str(tmp_path))
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "bom.csv").write_text("part,qty\nbattery,2\n", encoding="utf-8")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "cost.csv").write_text("total,12.5\n", encoding="utf-8")

    out = helper.record(
        {"mass_kg": 2.14},
        analysis="mass_rollup",
        files=["data/bom.csv"],
        artefacts=["out/cost.csv"],
        path=tmp_path / "datum.run.json",
    )
    stanza = json.loads(out.read_text(encoding="utf-8"))
    assert stanza["inputs"]["files"]["data/bom.csv"]
    assert stanza["artefacts"]["out/cost.csv"]


# --- REM-DAT-0134: the stanza must carry the variant it resolved ----------

def test_record_stamps_variant_whose_values_were_used(tmp_path, monkeypatch):
    """The run stanza must record the active variant behind resolved inputs."""
    monkeypatch.setattr(datum.store, "find_root", lambda: tmp_path)
    monkeypatch.setattr(datum.store, "Store", _FakeStore)

    used = helper.inputs("mass_rollup")
    assert used["propulsion_mass_kg"] == 2.14  # heavy-variant value

    out = helper.record({"mass_kg": 2.14}, path=tmp_path / "datum.run.json")
    stanza = json.loads(out.read_text(encoding="utf-8"))
    assert stanza.get("variant") == "heavy", (
        "run stanza must record the variant whose parameter values were used; "
        "without it the engine attributes the run to the default variant and "
        "mixes values across variants"
    )


def test_variant_stamped_even_when_inputs_come_from_runner_snapshot(tmp_path, monkeypatch):
    """A runner-supplied input snapshot must still be stamped with the variant."""
    monkeypatch.setattr(datum.store, "find_root", lambda: tmp_path)
    monkeypatch.setattr(datum.store, "Store", _FakeStore)

    snapshot = tmp_path / "inputs.json"
    snapshot.write_text(json.dumps({
        "analysis": "mass_rollup",
        "issue": None,
        "inputs": {"propulsion_mass_kg": 2.14},
        "files": {},
        "root": str(tmp_path),
    }), encoding="utf-8")
    monkeypatch.setenv("DATUM_INPUTS_FILE", str(snapshot))
    monkeypatch.setenv("DATUM_ANALYSIS", "mass_rollup")

    helper.inputs()
    out = helper.record({"mass_kg": 2.14}, path=tmp_path / "datum.run.json")
    stanza = json.loads(out.read_text(encoding="utf-8"))
    assert stanza.get("variant") == "heavy"
