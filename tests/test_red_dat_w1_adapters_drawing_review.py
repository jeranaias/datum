"""Tests for REM-DAT-0032: drawing_review adapter must raise DatumError (not bare KeyError)
and must not leak raw selector names in failure output fields after remapping."""

import json
import textwrap
from pathlib import Path

import pytest

from datum.adapters.drawing_review import _remap, import_data, read
from datum.store import DatumError


# ---------------------------------------------------------------------------
# Helpers to build minimal valid drawing-review source files
# ---------------------------------------------------------------------------

def _write_json_qa(path: Path, records: list[dict] | None = None) -> None:
    """Write a minimal drawing-QA JSON file with one critical-defect record."""
    if records is None:
        records = [
            {
                "pn": "DWG-001",
                "family": "structure",
                "state": "ISSUED",
                "r3_c": 2,
                "r3_m": 1,
                "r3_mn": 0,
                "r3_notes": "missing weld callout on frame joint",
            }
        ]
    data = {"records": records, "total_pdf_pages": 10}
    path.write_text(json.dumps(data), encoding="utf-8")


_MD_HEADER = textwrap.dedent(
    """\
    # Drawing Review

    | # | Sheet | Family | Rev | Size | Verdict | C / M / m | Notes |
    |---|-------|--------|-----|------|---------|-----------|-------|
    """
)


def _write_md_review(path: Path, rows: list[str] | None = None) -> None:
    """Write a minimal Markdown drawing review with one critical-defect row."""
    if rows is None:
        rows = [
            "| 1 | `DWG-001` | structure | A | A3 | **REJECT** | **2** / **1** / **0** | missing weld callout |"
        ]
    path.write_text(_MD_HEADER + "\n".join(rows) + "\n", encoding="utf-8")


# ===========================================================================
# 1. _remap must raise DatumError (not KeyError) for an unknown selector
# ===========================================================================

class TestRemapRaisesDatumError:
    """_remap should raise DatumError when a mapping selector is not in metrics."""

    def test_unknown_selector_raises_datum_error_not_key_error(self):
        metrics = {"dwg_qa_issued_critical": 3}
        failures: list[dict] = []
        mapping = {"my_param": "nonexistent_metric"}

        with pytest.raises(DatumError):
            _remap(metrics, failures, mapping)

    def test_unknown_selector_error_message_mentions_metric(self):
        metrics = {"dwg_qa_issued_critical": 3}
        failures: list[dict] = []
        mapping = {"my_param": "nonexistent_metric"}

        with pytest.raises(DatumError, match="nonexistent_metric"):
            _remap(metrics, failures, mapping)


# ===========================================================================
# 2. read() must raise DatumError (not KeyError) for an unknown selector
# ===========================================================================

class TestReadRaisesDatumError:
    """read() should raise DatumError when the requested selector is not in metrics."""

    def test_unknown_selector_raises_datum_error_not_key_error(self, tmp_path: Path):
        qa_file = tmp_path / "qa.json"
        _write_json_qa(qa_file)

        with pytest.raises(DatumError):
            read(qa_file, "totally_bogus_selector")

    def test_unknown_selector_error_message_mentions_selector(self, tmp_path: Path):
        qa_file = tmp_path / "qa.json"
        _write_json_qa(qa_file)

        with pytest.raises(DatumError, match="totally_bogus_selector"):
            read(qa_file, "totally_bogus_selector")


# ===========================================================================
# 3. _remap must not leave raw selector names in failure output fields
# ===========================================================================

class TestRemapFailureOutputSanitization:
    """After remapping, every failure's 'output' must reference a mapped param
    or a controlled placeholder — never a raw selector that has no mapping."""

    def test_unmapped_failure_output_does_not_contain_raw_selector(self):
        metrics = {
            "dwg_qa_issued_critical": 5,
            "dwg_qa_issued_major": 2,
        }
        failures = [
            {
                "label": "DWG-001: critical defect",
                "value": 5,
                "expected": 0,
                "error": "5 critical",
                "unit": "",
                "value_label": "found",
                "expected_label": "limit",
                "output": "dwg_qa_issued_critical",  # this IS mapped
            },
            {
                "label": "DWG-002: major defect",
                "value": 2,
                "expected": 0,
                "error": "2 major",
                "unit": "",
                "value_label": "found",
                "expected_label": "limit",
                "output": "dwg_qa_issued_major",  # this is NOT mapped
            },
        ]
        # Only map the critical metric; major is unmapped
        mapping = {"my_critical": "dwg_qa_issued_critical"}

        _, out_failures = _remap(metrics, failures, mapping)

        mapped_params = set(mapping.keys())
        for f in out_failures:
            out = f.get("output", "")
            # The output must either be a mapped param name or a safe placeholder,
            # but must NOT be a raw selector that was not mapped.
            if out not in mapped_params:
                # If it's not a mapped param, it should be a controlled placeholder
                # (e.g. empty string, None, or a known sentinel), not a raw selector.
                assert out not in metrics, (
                    f"failure output {out!r} is a raw selector that was not remapped; "
                    f"it should be rewritten to a controlled placeholder"
                )

    def test_all_mapped_failure_outputs_reference_mapped_params(self):
        metrics = {
            "dwg_qa_issued_critical": 5,
            "dwg_qa_issued_major": 2,
        }
        failures = [
            {
                "label": "DWG-001: critical defect",
                "value": 5,
                "expected": 0,
                "error": "5 critical",
                "unit": "",
                "value_label": "found",
                "expected_label": "limit",
                "output": "dwg_qa_issued_critical",
            },
            {
                "label": "DWG-002: major defect",
                "value": 2,
                "expected": 0,
                "error": "2 major",
                "unit": "",
                "value_label": "found",
                "expected_label": "limit",
                "output": "dwg_qa_issued_major",
            },
        ]
        mapping = {
            "param_crit": "dwg_qa_issued_critical",
            "param_maj": "dwg_qa_issued_major",
        }

        _, out_failures = _remap(metrics, failures, mapping)

        valid_outputs = set(mapping.keys())
        for f in out_failures:
            assert f["output"] in valid_outputs, (
                f"failure output {f['output']!r} is not a mapped param name"
            )


# ===========================================================================
# 4. import_data end-to-end: DatumError on bad mapping, no raw selectors leak
# ===========================================================================

class TestImportDataEndToEnd:
    """import_data should surface DatumError for bad mappings and sanitize outputs."""

    def test_import_data_bad_mapping_raises_datum_error(self, tmp_path: Path):
        qa_file = tmp_path / "qa.json"
        _write_json_qa(qa_file)

        # We need a minimal store-like object with .path() and .rel()
        class FakeStore:
            def __init__(self, root: Path):
                self.root = root

            def path(self, rel: str) -> Path:
                return self.root / rel

            def rel(self, p: Path) -> str:
                return str(p.relative_to(self.root))

        store = FakeStore(tmp_path)

        with pytest.raises(DatumError):
            import_data(
                store,
                "qa.json",
                mapping={"p": "nonexistent_metric"},
                options={},
            )

    def test_import_data_unmapped_failure_output_is_safe(self, tmp_path: Path):
        qa_file = tmp_path / "qa.json"
        _write_json_qa(qa_file)

        class FakeStore:
            def __init__(self, root: Path):
                self.root = root

            def path(self, rel: str) -> Path:
                return self.root / rel

            def rel(self, p: Path) -> str:
                return str(p.relative_to(self.root))

        store = FakeStore(tmp_path)

        # Map only the critical metric; major is unmapped
        payload = import_data(
            store,
            "qa.json",
            mapping={"my_crit": "dwg_qa_issued_critical"},
            options={},
        )

        mapped_params = set(["my_crit"])
        for f in payload.failures:
            out = f.get("output", "")
            if out not in mapped_params:
                assert out not in payload.outputs, (
                    f"failure output {out!r} is a raw selector not present in mapped params"
                )
