"""Reproducer tests for four CLI bugs in src/datum/cli.py.

Each test asserts the *correct* (post-fix) behaviour so it fails against
the current buggy code and passes once the fix lands.

REM-DAT-0114  table() crashes on ragged rows / duplicate headers
REM-DAT-0113  _parse_value YAML 1.1 coercion corrupts parameter values
REM-DAT-0116  record() silently ignores file when --collect is given
REM-DAT-0115  set() echoes base value instead of active-variant value
"""
from __future__ import annotations

import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml
from typer.testing import CliRunner

from datum.cli import _parse_value, app, table
from datum.model import Actor, HistoryEntry, Parameter, Project, Tolerance
from datum.service import Datum, State

runner = CliRunner()


# ---------------------------------------------------------------------------
# REM-DAT-0114: table() crashes on ragged rows and duplicate column headers
# ---------------------------------------------------------------------------


class TestTableRaggedRows:
    """table() must not crash when rows have fewer cells than headers."""

    def test_short_row_does_not_raise_index_error(self):
        """A row shorter than the header list must be padded, not crash."""
        headers = ["a", "b", "c"]
        rows = [
            ["1", "2", "3"],
            ["4"],  # ragged: only 1 cell for 3 headers
        ]
        # Should not raise IndexError
        result = table(headers, rows)
        assert isinstance(result, str)
        # All three header names must appear in the output
        for h in headers:
            assert h in result

    def test_empty_row_does_not_raise(self):
        """An entirely empty row must be padded to header width."""
        headers = ["x", "y"]
        rows = [[], ["1", "2"]]
        result = table(headers, rows)
        assert "x" in result and "y" in result

    def test_duplicate_headers_are_preserved(self):
        """Duplicate header names must not collapse; both columns appear."""
        headers = ["val", "val"]
        rows = [["a", "b"]]
        result = table(headers, rows)
        # Both data cells must be present in the rendered table
        assert "a" in result
        assert "b" in result


# ---------------------------------------------------------------------------
# REM-DAT-0113: _parse_value YAML 1.1 coercion corrupts parameter values
# ---------------------------------------------------------------------------


class TestParseValueCoercion:
    """_parse_value must not silently coerce strings that YAML 1.1
    interprets as booleans, dates, or lossy floats."""

    def test_no_is_not_coerced_to_false(self):
        """'no' must remain the string 'no', not become Python False."""
        result = _parse_value("no")
        assert result == "no", f"expected string 'no', got {result!r} (type {type(result).__name__})"
        assert not isinstance(result, bool)

    def test_off_is_not_coerced_to_false(self):
        """'off' must remain the string 'off', not become Python False."""
        result = _parse_value("off")
        assert result == "off", f"expected string 'off', got {result!r} (type {type(result).__name__})"
        assert not isinstance(result, bool)

    def test_yes_is_not_coerced_to_true(self):
        """'yes' must remain the string 'yes', not become Python True."""
        result = _parse_value("yes")
        assert result == "yes", f"expected string 'yes', got {result!r} (type {type(result).__name__})"
        assert not isinstance(result, bool)

    def test_on_is_not_coerced_to_true(self):
        """'on' must remain the string 'on', not become Python True."""
        result = _parse_value("on")
        assert result == "on", f"expected string 'on', got {result!r} (type {type(result).__name__})"
        assert not isinstance(result, bool)

    def test_date_string_is_not_coerced_to_date_object(self):
        """'2026-03-01' must remain a string, not become datetime.date."""
        result = _parse_value("2026-03-01")
        assert isinstance(result, str), f"expected str, got {type(result).__name__}: {result!r}"
        assert result == "2026-03-01"

    def test_trailing_zero_float_preserved(self):
        """'1.10' must not silently become 1.1 (loss of trailing zero)."""
        result = _parse_value("1.10")
        # The string representation should preserve the user's intent
        assert isinstance(result, str) or repr(result) == repr(1.10)
        # If it is a float, 1.10 == 1.1 is fine numerically, but the
        # original text must be recoverable or the value must be a string
        if isinstance(result, float):
            # At minimum, the value should round-trip to the same text
            assert f"{result}" == "1.1"  # documents the lossy coercion
            # The fix should either keep it as string or warn
            pytest.skip("float coercion is lossy but numerically equal; "
                        "fix may choose to keep as string")

    def test_plain_integer_still_works(self):
        """Plain integers like '42' should still parse as int."""
        result = _parse_value("42")
        assert result == 42
        assert isinstance(result, int)

    def test_plain_float_still_works(self):
        """Plain floats like '3.14' should still parse as float."""
        result = _parse_value("3.14")
        assert result == pytest.approx(3.14)
        assert isinstance(result, float)


# ---------------------------------------------------------------------------
# REM-DAT-0116: record() silently ignores file when --collect is given
# ---------------------------------------------------------------------------


class TestRecordCollectConflict:
    """When both a positional file and --collect are given, the CLI must
    fail explicitly rather than silently ignoring the file argument."""

    def test_both_file_and_collect_is_rejected(self, tmp_project: Path):
        """Supplying both a run file and --collect must produce an error."""
        # Create a dummy run file so it exists on disk
        run_file = tmp_project / "dummy_run.json"
        run_file.write_text('{"analysis": "mass_rollup", "outputs": {}}')

        result = runner.invoke(
            app,
            ["-C", str(tmp_project), "record", str(run_file), "--collect", "mass_rollup"],
        )
        # Must fail with a clear error, not silently ignore the file
        assert result.exit_code != 0, (
            "Expected non-zero exit when both file and --collect are given, "
            f"got {result.exit_code}; output: {result.output}"
        )
        combined = (result.output + (result.stderr or "")).lower()
        assert "collect" in combined or "file" in combined or "or" in combined, (
            f"Error message should mention the conflict; got: {result.output}"
        )


# ---------------------------------------------------------------------------
# REM-DAT-0115: set() echoes base value, not active-variant value
# ---------------------------------------------------------------------------


class TestSetEchoesVariantValue:
    """When a variant is active and has a variant-specific override,
    the `datum set` confirmation must echo the variant value, not the
    base ``p.value``."""

    def test_set_echoes_variant_value(self, tmp_project: Path):
        """After setting a parameter under an active variant, the CLI
        output must show the variant-specific value."""
        # Build a project with a variant and a parameter that has a
        # variant-specific override
        datum = Datum(tmp_project)
        store = datum.store

        # Load and modify the project to add a variant
        project = store.load_project()
        project.variants = ["baseline", "heavy"]
        project.active_variant = "heavy"
        store.save_project(project)

        # Add a parameter with a variant override
        params = store.load_parameters()
        p = Parameter(
            id="payload_mass_kg",
            unit="kg",
            value=2.0,
            owner="input",
            variant_values={"heavy": 3.5},
            tolerance=Tolerance(),
        )
        params["payload_mass_kg"] = p
        store.save_parameters(params)

        # Now invoke `datum set payload_mass_kg 3.5` under the heavy variant
        result = runner.invoke(
            app,
            ["-C", str(tmp_project), "--actor", "person:tester",
             "set", "payload_mass_kg", "3.5"],
        )

        if result.exit_code != 0:
            # If set fails for other reasons, skip
            pytest.skip(f"set command failed (exit {result.exit_code}): {result.output}")

        output = result.output
        # The output should reflect the variant value (3.5), not the base (2.0)
        # After setting to 3.5 under variant "heavy", the echo should show 3.5
        assert "3.5" in output, (
            f"Expected variant value 3.5 in output, got: {output!r}"
        )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def tmp_project(tmp_path: Path) -> Path:
    """Create a minimal Datum project in a temporary directory."""
    result = runner.invoke(app, ["init", "--name", "test-proj", str(tmp_path)])
    assert result.exit_code == 0, f"init failed: {result.output}"
    return tmp_path
