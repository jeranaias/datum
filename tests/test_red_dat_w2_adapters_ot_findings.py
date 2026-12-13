"""Adversarial reproducer tests for ot_findings adapter defects.

Each test asserts the *correct* post-fix behaviour and is expected to
FAIL against the current buggy implementation, proving the defect exists.

Covers:
  REM-DAT-0074  – non-glob relative source keys provenance by raw string
  REM-DAT-0071  – max_failures is unvalidated (non-numeric, negative)
  REM-DAT-0075  – rows with no part identifier silently dropped when issued_bom set
  REM-DAT-0073  – notes report systemic criticals even when include_systemic is false
  REM-DAT-0072  – read() passes store=None so relative issued_bom resolves against CWD
"""
from __future__ import annotations

import csv
import os
from pathlib import Path

import pytest

from datum.adapters.ot_findings import import_data, read
from datum.store import DatumError, Store

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_HEADER = [
    "finding_id",
    "item_id",
    "part_number",
    "scope",
    "severity",
    "category",
    "what_is_wrong",
    "fix",
    "where_fix_belongs",
]


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    """Write a list of dicts as a CSV with a standard header."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=_HEADER, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _critical_row(fid: str = "F-001", item: str = "PN-100", **kw: str) -> dict[str, str]:
    row = {
        "finding_id": fid,
        "item_id": item,
        "part_number": "",
        "scope": "ITEM",
        "severity": "critical",
        "category": "structural",
        "what_is_wrong": "crack detected",
        "fix": "replace",
        "where_fix_belongs": "wing spar",
    }
    row.update(kw)
    return row


def _major_row(fid: str = "F-010", item: str = "PN-200") -> dict[str, str]:
    return {
        "finding_id": fid,
        "item_id": item,
        "part_number": "",
        "scope": "ITEM",
        "severity": "major",
        "category": "finish",
        "what_is_wrong": "paint bubble",
        "fix": "re-coat",
        "where_fix_belongs": "fuselage",
    }


def _systemic_row(fid: str = "SYS-001", item: str = "ALL") -> dict[str, str]:
    return {
        "finding_id": fid,
        "item_id": item,
        "part_number": "",
        "scope": "SYSTEMIC",
        "severity": "critical",
        "category": "design",
        "what_is_wrong": "systemic flaw",
        "fix": "redesign",
        "where_fix_belongs": "architecture",
    }


def _write_bom(path: Path, part_numbers: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["part_number"])
        w.writeheader()
        for pn in part_numbers:
            w.writerow({"part_number": pn})


def _init_store(tmp_path: Path) -> Store:
    """Create a minimal .datum project under *tmp_path* and return the Store."""
    store = Store(tmp_path)
    store.init("test-project")
    return store


# ===================================================================
# REM-DAT-0074: Non-glob relative source keys provenance by raw string
# ===================================================================


class TestNonGlobRelativeSourceKeyNormalization:
    """REM-DAT-0074: L81-83 — non-glob relative sources key provenance by
    the raw string (e.g. ``./data/x.csv``) instead of the normalized rel path,
    so one file can be hashed under two different keys."""

    def test_dot_slash_prefix_normalized_in_files_dict(self, tmp_path: Path) -> None:
        """A source path with a leading ``./`` must produce the same key as
        the canonical relative path (no ``./`` prefix)."""
        store = _init_store(tmp_path)
        csv_path = tmp_path / "data" / "findings.csv"
        _write_csv(csv_path, [_critical_row()])

        # Use a dot-slash relative source string
        payload = import_data(
            store,
            "./data/findings.csv",
            mapping={},
            options={},
        )

        # The key in files should be the normalized relative path
        keys = list(payload.files.keys())
        assert len(keys) == 1, f"Expected exactly 1 file entry, got {keys}"
        assert keys[0] == "data/findings.csv", (
            f"Expected normalized key 'data/findings.csv', got {keys[0]!r}"
        )

    def test_same_file_two_source_strings_same_key(self, tmp_path: Path) -> None:
        """Two different relative representations of the same file must
        produce the same provenance key."""
        store = _init_store(tmp_path)
        csv_path = tmp_path / "data" / "findings.csv"
        _write_csv(csv_path, [_critical_row()])

        p1 = import_data(store, "data/findings.csv", mapping={}, options={})
        p2 = import_data(store, "./data/findings.csv", mapping={}, options={})

        keys1 = set(p1.files.keys())
        keys2 = set(p2.files.keys())
        assert keys1 == keys2, (
            f"Same file keyed differently: {keys1!r} vs {keys2!r}"
        )


# ===================================================================
# REM-DAT-0071: max_failures is unvalidated
# ===================================================================


class TestMaxFailuresValidation:
    """REM-DAT-0071: L160 — ``int(options.get("max_failures", 30))`` raises
    a bare ValueError on non-numeric input, and a negative value silently
    truncates from the end instead of returning no failures."""

    def test_non_numeric_max_failures_raises_datum_error(self, tmp_path: Path) -> None:
        """A non-numeric max_failures value must raise DatumError, not ValueError."""
        store = _init_store(tmp_path)
        _write_csv(tmp_path / "findings.csv", [_critical_row()])

        with pytest.raises(DatumError, match="max_failures"):
            import_data(
                store,
                "findings.csv",
                mapping={},
                options={"max_failures": "unbounded"},
            )

    def test_empty_string_max_failures_raises_datum_error(self, tmp_path: Path) -> None:
        """An empty-string max_failures must raise DatumError, not ValueError."""
        store = _init_store(tmp_path)
        _write_csv(tmp_path / "findings.csv", [_critical_row()])

        with pytest.raises(DatumError, match="max_failures"):
            import_data(
                store,
                "findings.csv",
                mapping={},
                options={"max_failures": ""},
            )

    def test_negative_max_failures_returns_no_failures(self, tmp_path: Path) -> None:
        """A negative max_failures should yield zero failures (clamped to 0),
        not silently drop trailing rows via Python's negative-index slicing."""
        store = _init_store(tmp_path)
        rows = [_critical_row(fid=f"F-{i:03d}") for i in range(5)]
        _write_csv(tmp_path / "findings.csv", rows)

        payload = import_data(
            store,
            "findings.csv",
            mapping={},
            options={"max_failures": -1},
        )

        assert payload.outputs["ot_findings_issued_critical"] == 5, (
            "All 5 criticals should be counted in outputs"
        )
        assert len(payload.failures) == 0, (
            "Negative max_failures should produce 0 failure entries, "
            f"got {len(payload.failures)}"
        )


# ===================================================================
# REM-DAT-0075: Rows with no part identifier silently dropped when
#              issued_bom is configured
# ===================================================================


class TestUnattributedCriticalsNotSilentlyDropped:
    """REM-DAT-0075: L188-189 — when ``issued_bom`` is configured, critical
    findings whose item_id / part_number fields are empty have no candidates
    that intersect bom_parts, so they vanish from the count and failures
    without any trace."""

    def test_critical_without_part_id_visible_in_outputs(self, tmp_path: Path) -> None:
        """A critical finding with no item_id or part_number must still be
        counted (as unattributed) when issued_bom is configured."""
        store = _init_store(tmp_path)
        _write_bom(tmp_path / "bom.csv", ["PN-100", "PN-200"])

        rows = [
            _critical_row(fid="F-001", item="PN-100"),   # matches BOM
            _critical_row(fid="F-002", item=""),           # no part id — currently dropped
            _critical_row(fid="F-003", item="PN-999"),     # not in BOM
        ]
        _write_csv(tmp_path / "findings.csv", rows)

        payload = import_data(
            store,
            "findings.csv",
            mapping={},
            options={"issued_bom": "bom.csv"},
        )

        # The unattributed critical (F-002) must be visible somewhere.
        # It should appear in a dedicated unattributed count or be included
        # in the total issued criticals.
        unattributed = payload.outputs.get("ot_findings_unattributed_critical", None)
        assert unattributed is not None, (
            "Expected 'ot_findings_unattributed_critical' in outputs to track "
            "criticals with no part identifier"
        )
        assert unattributed >= 1, (
            f"Expected at least 1 unattributed critical, got {unattributed}"
        )

    def test_critical_without_part_id_has_failure_entry(self, tmp_path: Path) -> None:
        """A critical finding with no part identifier must produce a failure
        entry so it remains visible to the release gate."""
        store = _init_store(tmp_path)
        _write_bom(tmp_path / "bom.csv", ["PN-100"])

        rows = [
            _critical_row(fid="F-001", item="PN-100"),
            _critical_row(fid="F-002", item=""),  # no part id
        ]
        _write_csv(tmp_path / "findings.csv", rows)

        payload = import_data(
            store,
            "findings.csv",
            mapping={},
            options={"issued_bom": "bom.csv"},
        )

        failure_labels = [f.get("label", "") for f in payload.failures]
        assert any("F-002" in lbl for lbl in failure_labels), (
            f"Expected failure entry for F-002 (no part id), "
            f"got labels: {failure_labels}"
        )


# ===================================================================
# REM-DAT-0073: Notes report systemic criticals as issued even when
#               include_systemic is false
# ===================================================================


class TestNotesConsistencyWithIncludeSystemic:
    """REM-DAT-0073: L214-218 — the notes string unconditionally reports
    systemic criticals inside the 'issued critical' clause even when
    ``include_systemic`` is False, contradicting the actual count."""

    def test_notes_do_not_claim_systemic_as_issued_when_excluded(self, tmp_path: Path) -> None:
        """When include_systemic=False, the notes must not report systemic
        criticals as part of the issued count."""
        store = _init_store(tmp_path)
        rows = [
            _critical_row(fid="F-001", item="PN-100"),
            _systemic_row(fid="SYS-001"),
        ]
        _write_csv(tmp_path / "findings.csv", rows)

        payload = import_data(
            store,
            "findings.csv",
            mapping={},
            options={"include_systemic": False},
        )

        # The actual issued count should be 1 (item only, no systemic)
        assert payload.outputs["ot_findings_issued_critical"] == 1

        # The notes must not say "1 issued critical (... + 1 systemic)"
        # because that implies 2 issued. It should either say 0 systemic
        # or explicitly note the exclusion.
        notes = payload.notes
        # Parse the issued critical count from notes
        # Expected: notes should not claim systemic is part of issued
        # when include_systemic is False
        if "issued critical" in notes:
            # Extract the parenthetical breakdown
            import re
            m = re.search(r"issued critical \((\d+) item \+ (\d+) systemic\)", notes)
            if m:
                reported_systemic = int(m.group(2))
                assert reported_systemic == 0, (
                    f"Notes claim {reported_systemic} systemic criticals as issued "
                    f"but include_systemic=False. Notes: {notes!r}"
                )


# ===================================================================
# REM-DAT-0072: read() passes store=None so relative issued_bom
#               resolves against CWD instead of project root
# ===================================================================


class TestReadIssuedBomResolution:
    """REM-DAT-0072: L248-253 — ``read()`` calls ``_parse_files(sources, None,
    options)`` so a relative ``issued_bom`` path resolves against CWD rather
    than the project root, yielding different results than ``import_data``."""

    def test_read_uses_project_root_for_relative_bom(self, tmp_path: Path) -> None:
        """When a project root is provided, read() should resolve a relative
        issued_bom path against that root, not CWD."""
        store = _init_store(tmp_path)
        _write_bom(tmp_path / "bom.csv", ["PN-100", "PN-200"])
        _write_csv(
            tmp_path / "findings.csv",
            [
                _critical_row(fid="F-001", item="PN-100"),
                _critical_row(fid="F-002", item="PN-999"),
            ],
        )

        csv_path = tmp_path / "findings.csv"
        original_cwd = os.getcwd()
        try:
            # Change CWD away from project root to simulate the bug
            os.chdir(tmp_path.parent)

            # read() should accept a project root or store so that
            # issued_bom resolves correctly.  After the fix, read() should
            # either accept a root/store parameter or resolve relative to
            # the CSV's location.
            import inspect
            sig = inspect.signature(read)
            params = list(sig.parameters.keys())

            # The fix should add a way to pass project context to read()
            has_project_context = (
                "store" in params
                or "root" in params
                or "project_root" in params
            )
            assert has_project_context, (
                f"read() signature {params} lacks a store/root/project_root "
                "parameter for resolving relative issued_bom paths against "
                "the project root instead of CWD"
            )
        finally:
            os.chdir(original_cwd)

    def test_read_relative_bom_matches_import_data(self, tmp_path: Path) -> None:
        """read() with a relative issued_bom should produce the same BOM
        membership result as import_data when CWD differs from project root."""
        store = _init_store(tmp_path)
        _write_bom(tmp_path / "bom.csv", ["PN-100"])
        _write_csv(
            tmp_path / "findings.csv",
            [
                _critical_row(fid="F-001", item="PN-100"),
                _critical_row(fid="F-002", item=""),
            ],
        )

        csv_path = tmp_path / "findings.csv"
        original_cwd = os.getcwd()
        try:
            os.chdir(tmp_path.parent)

            # import_data with store resolves BOM correctly
            payload = import_data(
                store,
                "findings.csv",
                mapping={},
                options={"issued_bom": "bom.csv"},
            )
            import_data_item_crit = payload.outputs["ot_findings_item_critical"]

            # read() currently passes store=None, so relative issued_bom
            # resolves against CWD (tmp_path.parent) where bom.csv doesn't
            # exist — this should raise DatumError or give wrong results.
            # After fix, read() should accept project context.
            import inspect
            sig = inspect.signature(read)
            params = list(sig.parameters.keys())
            has_context = "store" in params or "root" in params or "project_root" in params

            if has_context:
                # Try calling with the new parameter
                kwargs = {"issued_bom": "bom.csv"}
                if "store" in params:
                    kwargs["store"] = store
                elif "root" in params:
                    kwargs["root"] = tmp_path
                elif "project_root" in params:
                    kwargs["project_root"] = tmp_path

                result = read(csv_path, "ot_findings_item_critical", **kwargs)
                assert result == import_data_item_crit, (
                    f"read() got {result}, import_data got {import_data_item_crit}"
                )
            else:
                # Without the fix, read() cannot resolve relative BOM
                # correctly from a different CWD — prove the inconsistency
                # by showing read() fails or gives wrong answer
                with pytest.raises((DatumError, FileNotFoundError, KeyError)):
                    read(csv_path, "ot_findings_item_critical", issued_bom="bom.csv")
                # If we get here, read() failed as expected — the bug is proven.
                # But we want the test to FAIL on buggy code, so we assert
                # that the fix exists:
                pytest.fail(
                    "read() lacks a store/root/project_root parameter; "
                    "relative issued_bom cannot resolve against project root"
                )
        finally:
            os.chdir(original_cwd)
