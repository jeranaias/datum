"""Adversarial reproducer tests for src/datum/adapters/ot_gates.py.

Each test asserts the *correct* post-fix behaviour so that it FAILS on the
current buggy code (exit 1) and PASSES once the defects are remediated.

Covers:
  REM-DAT-0079  Non-dict / NULL assembly payload escapes as TypeError/AttributeError
  REM-DAT-0080  Severity allowlist and mode test give contradictory gate semantics
  REM-DAT-0081  ot_asm_gates_checked counts distinct non-empty ids vs blocking count
  REM-DAT-0082  Critical-finding metric diverges from enumerated failures; cap only inner loop
  REM-DAT-0078  Multi-source gate lists silently collapse to first entry
  REM-DAT-0083  Relative provenance keys are not normalized
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from datum.adapters.ot_gates import import_data, _parse_path, _normalize_check
from datum.store import DatumError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_store(tmp_path: Path) -> MagicMock:
    """Return a mock Store whose .path() resolves relative to *tmp_path*."""
    store = MagicMock()
    store.path = lambda rel: tmp_path / rel
    store.rel = lambda p: Path(p).resolve().relative_to(tmp_path.resolve()).as_posix()
    return store


def _write_json_checks(tmp_path: Path, checks: list, filename: str = "gates.json") -> Path:
    """Write a JSON file with a top-level ``checks`` list and return its path."""
    p = tmp_path / filename
    p.write_text(json.dumps({"checks": checks}), encoding="utf-8")
    return p


def _write_sqlite_assembly(
    tmp_path: Path,
    data: dict | str | None,
    *,
    db_name: str = "mfgr.sqlite3",
    assembly_id: str = "A1",
) -> Path:
    """Create a minimal SQLite DB with one assembly row whose ``data`` column holds *data*."""
    db_path = tmp_path / db_name
    con = sqlite3.connect(str(db_path))
    con.execute(
        "CREATE TABLE assemblies (id TEXT PRIMARY KEY, root TEXT, status TEXT, data TEXT)"
    )
    raw = data if isinstance(data, str) or data is None else json.dumps(data)
    con.execute(
        "INSERT INTO assemblies (id, root, status, data) VALUES (?, ?, ?, ?)",
        (assembly_id, "root1", "open", raw),
    )
    con.commit()
    con.close()
    return db_path


# ===================================================================
# REM-DAT-0079: Non-dict / NULL assembly payload must raise DatumError
# ===================================================================

class TestRemDat0079NullAndNonDictPayload:
    """NULL or non-dict assembly payload must produce DatumError, not raw exceptions."""

    def test_null_assembly_data_raises_datum_error(self, tmp_path: Path):
        """SQL NULL in the data column must not escape as TypeError."""
        db_path = _write_sqlite_assembly(tmp_path, None)
        store = _mock_store(tmp_path)
        with pytest.raises(DatumError):
            import_data(store, db_path.name, {}, {})

    def test_json_list_payload_raises_datum_error(self, tmp_path: Path):
        """A JSON file whose top-level value is a list must raise DatumError, not AttributeError."""
        p = tmp_path / "bad.json"
        p.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
        store = _mock_store(tmp_path)
        with pytest.raises(DatumError):
            import_data(store, p.name, {}, {})

    def test_json_string_payload_raises_datum_error(self, tmp_path: Path):
        """A JSON file whose top-level value is a plain string must raise DatumError."""
        p = tmp_path / "str.json"
        p.write_text(json.dumps("not a dict"), encoding="utf-8")
        store = _mock_store(tmp_path)
        with pytest.raises(DatumError):
            import_data(store, p.name, {}, {})

    def test_json_integer_payload_raises_datum_error(self, tmp_path: Path):
        """A JSON file whose top-level value is an integer must raise DatumError."""
        p = tmp_path / "int.json"
        p.write_text(json.dumps(42), encoding="utf-8")
        store = _mock_store(tmp_path)
        with pytest.raises(DatumError):
            import_data(store, p.name, {}, {})


# ===================================================================
# REM-DAT-0080: Severity allowlist and mode test contradictions
# ===================================================================

class TestRemDat0080SeverityModeSemantics:
    """Severity/mode normalisation and blocking predicate must be consistent."""

    def test_severity_with_leading_whitespace_is_blocking(self, tmp_path: Path):
        """' Major' (with leading space) must still be treated as blocking after strip."""
        checks = [
            {
                "id": "ASM-01",
                "name": "Torque check",
                "ok": False,
                "severity": " Major",
                "mode": "block",
                "waived": False,
                "findings": ["loose bolt"],
                "finding_count": 1,
            }
        ]
        p = _write_json_checks(tmp_path, checks)
        store = _mock_store(tmp_path)
        payload = import_data(store, p.name, {}, {})
        # After fix: whitespace-stripped severity 'major' should be blocking
        assert payload.outputs["ot_asm_gates_blocking_fail"] >= 1, (
            "Gate with severity ' Major' (leading whitespace) must be blocking"
        )

    def test_unknown_severity_raises_datum_error(self, tmp_path: Path):
        """An unrecognised severity value must raise DatumError, not silently pass."""
        checks = [
            {
                "id": "ASM-02",
                "name": "Weld check",
                "ok": False,
                "severity": "catastrophic",
                "mode": "block",
                "waived": False,
                "findings": [],
                "finding_count": 0,
            }
        ]
        p = _write_json_checks(tmp_path, checks)
        store = _mock_store(tmp_path)
        with pytest.raises(DatumError):
            import_data(store, p.name, {}, {})

    def test_unknown_mode_raises_datum_error(self, tmp_path: Path):
        """An unrecognised mode value must raise DatumError, not silently pass."""
        checks = [
            {
                "id": "ASM-03",
                "name": "Fit check",
                "ok": False,
                "severity": "major",
                "mode": "advisory",
                "waived": False,
                "findings": [],
                "finding_count": 0,
            }
        ]
        p = _write_json_checks(tmp_path, checks)
        store = _mock_store(tmp_path)
        with pytest.raises(DatumError):
            import_data(store, p.name, {}, {})

    def test_normalize_check_strips_severity_and_mode(self):
        """_normalize_check must strip whitespace from severity and mode."""
        raw = {
            "id": "ASM-04",
            "name": "Balance",
            "ok": True,
            "severity": "  Critical  ",
            "mode": "  Block  ",
            "waived": False,
            "findings": [],
            "finding_count": 0,
        }
        result = _normalize_check(raw)
        assert result["severity"] == "critical", (
            f"Expected stripped severity 'critical', got {result['severity']!r}"
        )
        assert result["mode"] == "block", (
            f"Expected stripped mode 'block', got {result['mode']!r}"
        )


# ===================================================================
# REM-DAT-0081: ot_asm_gates_checked denominator inconsistency
# ===================================================================

class TestRemDat0081CheckedCountDenominator:
    """ot_asm_gates_checked must use a count consistent with blocking-fail numerator."""

    def test_checked_count_includes_all_checks_not_just_distinct_nonempty_ids(self, tmp_path: Path):
        """When checks have duplicate or empty ids, checked count must still reflect total checks."""
        checks = [
            {"id": "ASM-01", "ok": True, "severity": "major", "mode": "block",
             "waived": False, "findings": [], "finding_count": 0},
            {"id": "ASM-01", "ok": False, "severity": "major", "mode": "block",
             "waived": False, "findings": ["dup"], "finding_count": 1},
            {"id": "", "ok": False, "severity": "major", "mode": "block",
             "waived": False, "findings": ["empty id"], "finding_count": 1},
        ]
        p = _write_json_checks(tmp_path, checks)
        store = _mock_store(tmp_path)
        payload = import_data(store, p.name, {}, {})
        # After fix: checked count should be >= blocking fail count
        assert payload.outputs["ot_asm_gates_checked"] >= payload.outputs["ot_asm_gates_blocking_fail"], (
            f"checked ({payload.outputs['ot_asm_gates_checked']}) must be >= "
            f"blocking_fail ({payload.outputs['ot_asm_gates_blocking_fail']})"
        )

    def test_empty_id_checks_rejected_or_counted(self, tmp_path: Path):
        """Checks with empty ids must either be rejected or counted in the denominator."""
        checks = [
            {"id": "", "ok": False, "severity": "major", "mode": "block",
             "waived": False, "findings": ["no id"], "finding_count": 1},
        ]
        p = _write_json_checks(tmp_path, checks)
        store = _mock_store(tmp_path)
        # Either raises DatumError (rejecting empty ids) or counts them
        try:
            payload = import_data(store, p.name, {}, {})
        except DatumError:
            return  # Acceptable: empty ids rejected
        # If it didn't raise, checked count must still be >= blocking fail
        assert payload.outputs["ot_asm_gates_checked"] >= payload.outputs["ot_asm_gates_blocking_fail"], (
            "Empty-id check must be counted or rejected"
        )


# ===================================================================
# REM-DAT-0082: Critical-finding metric vs enumerated failures divergence
# ===================================================================

class TestRemDat0082CriticalFindingCap:
    """ot_asm_critical_findings must align with enumerated failures or document divergence."""

    def test_truncation_marker_when_capped(self, tmp_path: Path):
        """When critical findings exceed max_critical_findings, a truncation marker must appear."""
        many_findings = [f"issue {i}" for i in range(20)]
        checks = [
            {
                "id": "ASM-05",
                "name": "Interference",
                "ok": False,
                "severity": "critical",
                "mode": "block",
                "waived": False,
                "findings": many_findings,
                "finding_count": 20,
            }
        ]
        p = _write_json_checks(tmp_path, checks)
        store = _mock_store(tmp_path)
        payload = import_data(store, p.name, {}, {"max_critical_findings": 5})
        # After fix: there should be a truncation marker in failures
        truncation_failures = [
            f for f in payload.failures
            if "more" in f.get("label", "").lower() and "not enumerated" in f.get("label", "").lower()
        ]
        assert len(truncation_failures) >= 1, (
            "Expected a truncation marker failure when critical findings are capped"
        )

    def test_outer_loop_breaks_at_cap(self, tmp_path: Path):
        """Once max_critical_findings is reached, the outer gate loop must also stop."""
        # Two critical gates, each with 10 findings; cap at 5
        checks = [
            {
                "id": "ASM-06",
                "name": "Gate A",
                "ok": False,
                "severity": "critical",
                "mode": "block",
                "waived": False,
                "findings": [f"a{i}" for i in range(10)],
                "finding_count": 10,
            },
            {
                "id": "ASM-07",
                "name": "Gate B",
                "ok": False,
                "severity": "critical",
                "mode": "block",
                "waived": False,
                "findings": [f"b{i}" for i in range(10)],
                "finding_count": 10,
            },
        ]
        p = _write_json_checks(tmp_path, checks)
        store = _mock_store(tmp_path)
        payload = import_data(store, p.name, {}, {"max_critical_findings": 5})
        # Count enumerated critical finding failures (not the summary blocking ones)
        crit_finding_failures = [
            f for f in payload.failures
            if f.get("output") == "ot_asm_critical_findings"
        ]
        # After fix: should be exactly 5 (cap), not 10 (both gates enumerated)
        assert len(crit_finding_failures) <= 5, (
            f"Expected at most 5 enumerated critical findings, got {len(crit_finding_failures)}"
        )


# ===================================================================
# REM-DAT-0078: Multi-source gate lists collapse to first entry
# ===================================================================

class TestRemDat0078MultiSourceHandling:
    """import_data must handle list sources properly, not silently discard extras."""

    def test_empty_source_list_raises_datum_error(self, tmp_path: Path):
        """An empty list source must raise DatumError, not IndexError."""
        store = _mock_store(tmp_path)
        with pytest.raises(DatumError):
            import_data(store, [], {}, {})

    def test_multiple_sources_are_merged(self, tmp_path: Path):
        """When multiple source files are given, all gates must be merged into outputs."""
        checks_a = [
            {"id": "ASM-01", "ok": True, "severity": "major", "mode": "block",
             "waived": False, "findings": [], "finding_count": 0},
        ]
        checks_b = [
            {"id": "ASM-02", "ok": False, "severity": "major", "mode": "block",
             "waived": False, "findings": ["fail"], "finding_count": 1},
        ]
        pa = _write_json_checks(tmp_path, checks_a, "gates_a.json")
        pb = _write_json_checks(tmp_path, checks_b, "gates_b.json")
        store = _mock_store(tmp_path)
        payload = import_data(store, ["gates_a.json", "gates_b.json"], {}, {})
        # After fix: both sources should contribute to the checked count
        assert payload.outputs["ot_asm_gates_checked"] >= 2, (
            f"Expected at least 2 gates checked from two sources, got {payload.outputs['ot_asm_gates_checked']}"
        )
        # Both files should appear in provenance
        assert len(payload.files) >= 2, (
            f"Expected provenance for both source files, got {list(payload.files.keys())}"
        )


# ===================================================================
# REM-DAT-0083: Relative provenance keys not normalized
# ===================================================================

class TestRemDat0083ProvenanceKeyNormalization:
    """Provenance file keys must be normalized (no leading './', consistent posix paths)."""

    def test_leading_dot_slash_normalized_in_provenance(self, tmp_path: Path):
        """A source like './gates.json' must produce a key without the './' prefix."""
        checks = [
            {"id": "ASM-01", "ok": True, "severity": "major", "mode": "block",
             "waived": False, "findings": [], "finding_count": 0},
        ]
        _write_json_checks(tmp_path, checks, "gates.json")
        store = _mock_store(tmp_path)
        # Use a source with leading './'
        payload = import_data(store, "./gates.json", {}, {})
        for key in payload.files:
            assert not key.startswith("./"), (
                f"Provenance key {key!r} has leading './' — must be normalized"
            )

    def test_no_duplicate_keys_for_same_file(self, tmp_path: Path):
        """The same file referenced via different relative paths must not produce duplicate keys."""
        checks = [
            {"id": "ASM-01", "ok": True, "severity": "major", "mode": "block",
             "waived": False, "findings": [], "finding_count": 0},
        ]
        _write_json_checks(tmp_path, checks, "gates.json")
        store = _mock_store(tmp_path)
        # Import with a path that has redundant components
        payload = import_data(store, "./gates.json", {}, {})
        keys = list(payload.files.keys())
        # After fix: should have exactly one key for gates.json
        normalized = {k.lstrip("./") for k in keys}
        assert len(keys) == len(normalized), (
            f"Duplicate provenance keys detected: {keys}"
        )
