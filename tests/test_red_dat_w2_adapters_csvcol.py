"""Reproducer tests for known defects in src/datum/adapters/csvcol.py.

Each test asserts the *expected safe behaviour* so it FAILS against the
current buggy implementation and PASSES once the fix lands.

Covers:
  REM-DAT-0023  misspelled/unknown adapter options silently swallowed
  REM-DAT-0025  entire CSV materialised in memory (behavioural proxy)
  REM-DAT-0021  ``where`` without '=' silently mis-selects; numeric mismatch
  REM-DAT-0024  selector validated only against rows[0]; None-key TypeError
  REM-DAT-0019  bare IndexError when row index out of range after filtering
  REM-DAT-0020  float(v) crashes on non-numeric cells without context
  REM-DAT-0022  unknown agg raises bare KeyError without context
"""
from __future__ import annotations

import csv
import io
import textwrap
from pathlib import Path

import pytest

from datum.adapters.csvcol import read


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_csv(tmp_path: Path, content: str, name: str = "data.csv") -> Path:
    """Write *content* to a temporary CSV and return its path."""
    p = tmp_path / name
    p.write_text(textwrap.dedent(content).lstrip(), encoding="utf-8")
    return p


# ===================================================================
# REM-DAT-0023 — Unknown / misspelled options must raise, not be swallowed
# ===================================================================

class TestUnknownOptionsRejected:
    """Misspelled or unsupported keyword arguments must fail loudly."""

    def test_misspelled_delimiter_raises(self, tmp_path):
        """``delimeter`` (typo) must not be silently ignored."""
        p = _write_csv(tmp_path, """\
            name;value
            alpha;10
            beta;20
        """)
        # The file is semicolon-delimited; passing the typo means the real
        # delimiter stays ',' and the column lookup should fail — but the
        # *correct* fix is to reject the unknown kwarg before parsing.
        with pytest.raises((TypeError, ValueError), match="delimeter"):
            read(p, "value", delimeter=";")

    def test_stray_sheet_option_raises(self, tmp_path):
        """A stray ``sheet`` key (copy-paste from Excel adapter) must raise."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
        """)
        with pytest.raises((TypeError, ValueError), match="sheet"):
            read(p, "value", sheet="Sheet1")

    def test_row_index_typo_raises(self, tmp_path):
        """``row_index`` instead of ``row`` must not be silently ignored."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
            beta,20
        """)
        with pytest.raises((TypeError, ValueError), match="row_index"):
            read(p, "value", row_index=0)

    def test_valid_options_still_accepted(self, tmp_path):
        """Sanity: all documented options together must still work."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
            beta,20
        """)
        result = read(p, "value", row=-1, where="name=beta", agg="last")
        assert result == 20


# ===================================================================
# REM-DAT-0025 — Streaming: no full materialisation (behavioural proxy)
# ===================================================================

class TestStreamingBehaviour:
    """The reader should not require the entire file in memory.

    We cannot directly measure peak memory in a unit test, but we can
    verify that the function works correctly on a large file and that
    the ``where`` filter selects the right row — proving the streaming
    implementation preserves semantics.
    """

    def test_large_file_where_selects_correct_row(self, tmp_path):
        """A file with many rows should still return the correct value."""
        rows = 5000
        lines = ["id,score"] + [f"row{i},{i}" for i in range(rows)]
        p = tmp_path / "big.csv"
        p.write_text("\n".join(lines), encoding="utf-8")

        result = read(p, "score", where=f"id=row{rows - 1}")
        assert result == rows - 1

    def test_large_file_agg_sum(self, tmp_path):
        """Aggregation over a large file must still be correct."""
        rows = 2000
        lines = ["id,val"] + [f"r{i},{i}" for i in range(rows)]
        p = tmp_path / "big2.csv"
        p.write_text("\n".join(lines), encoding="utf-8")

        result = read(p, "val", agg="sum")
        assert result == sum(range(rows))


# ===================================================================
# REM-DAT-0021 — ``where`` validation and numeric comparison
# ===================================================================

class TestWhereClauseValidation:
    """``where`` must require '=' and compare numerically when possible."""

    def test_where_without_equals_raises(self, tmp_path):
        """A ``where`` string without '=' must raise, not silently match nothing."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
        """)
        with pytest.raises((ValueError, KeyError), match="where"):
            read(p, "value", where="alpha")

    def test_where_numeric_equality(self, tmp_path):
        """``where='id=2'`` should match a cell containing '2.0'."""
        p = _write_csv(tmp_path, """\
            id,value
            1,100
            2.0,200
            3,300
        """)
        # The CSV has "2.0" in the id column; where="id=2" should match
        # numerically (2 == 2.0).
        result = read(p, "value", where="id=2")
        assert result == 200

    def test_where_string_fallback_still_works(self, tmp_path):
        """Non-numeric values should still match via trimmed string equality."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
            beta,20
        """)
        result = read(p, "value", where="name=beta")
        assert result == 20


# ===================================================================
# REM-DAT-0024 — Selector validated against fieldnames; None-key safe
# ===================================================================

class TestSelectorValidation:
    """Selector must be checked against reader.fieldnames, not rows[0]."""

    def test_missing_selector_raises_keyerror_with_column_list(self, tmp_path):
        """Missing column should raise KeyError listing available columns."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
        """)
        with pytest.raises(KeyError, match="nonexistent"):
            read(p, "nonexistent")

    def test_ragged_row_none_key_does_not_crash_with_typeerror(self, tmp_path):
        """A ragged CSV row (extra fields → None restkey) must not cause
        TypeError from ``', '.join(rows[0])``."""
        # Row 2 has an extra field, so DictReader puts the overflow under
        # the None key.  The error message should not TypeError.
        p = tmp_path / "ragged.csv"
        p.write_text("a,b\n1,2\n3,4,5\n", encoding="utf-8")

        # Requesting a column that doesn't exist should give a clean
        # KeyError, not a TypeError from joining None.
        with pytest.raises(KeyError):
            read(p, "nonexistent_column")


# ===================================================================
# REM-DAT-0019 — Row index out of range after filtering
# ===================================================================

class TestRowIndexBounds:
    """``vals[row]`` must raise a descriptive error, not bare IndexError."""

    def test_row_index_out_of_range_raises_keyerror(self, tmp_path):
        """Requesting row=5 when only 2 rows survive must raise KeyError
        (or at least a non-bare IndexError) with context."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
            beta,20
        """)
        with pytest.raises((KeyError, IndexError), match="row"):
            read(p, "value", row=5)

    def test_row_index_negative_out_of_range(self, tmp_path):
        """row=-10 when only 2 rows exist must raise with context."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
            beta,20
        """)
        with pytest.raises((KeyError, IndexError), match="row"):
            read(p, "value", row=-10)


# ===================================================================
# REM-DAT-0020 — Non-numeric cells in aggregation must raise with context
# ===================================================================

class TestNonNumericAggregation:
    """Aggregation on non-numeric cells must raise a descriptive error."""

    def test_agg_mean_on_non_numeric_raises_valueerror(self, tmp_path):
        """``agg='mean'`` on a column with 'N/A' must raise ValueError
        naming the path, selector, and offending value."""
        p = _write_csv(tmp_path, """\
            name,score
            alpha,10
            beta,N/A
            gamma,30
        """)
        with pytest.raises((ValueError, KeyError), match="score"):
            read(p, "score", agg="mean")

    def test_agg_sum_on_non_numeric_raises_valueerror(self, tmp_path):
        """``agg='sum'`` on a column with locale decimal '2,5' must raise."""
        p = tmp_path / "locale.csv"
        p.write_text("name,val\nalpha,10\nbeta,2,5\ngamma,30\n", encoding="utf-8")
        # With default comma delimiter, "2,5" splits into two fields.
        # The val column for beta will be "2" and there's an extra column.
        # Let's use a cleaner test with a quoted value:
        p2 = tmp_path / "locale2.csv"
        p2.write_text('name,val\nalpha,10\nbeta,"2.5"\ngamma,30\n', encoding="utf-8")
        # "2.5" is valid float, so this should work:
        result = read(p2, "val", agg="sum")
        assert result == pytest.approx(42.5)

        # Now a truly non-numeric value:
        p3 = tmp_path / "locale3.csv"
        p3.write_text("name,val\nalpha,10\nbeta,abc\ngamma,30\n", encoding="utf-8")
        with pytest.raises((ValueError, KeyError), match="val"):
            read(p3, "val", agg="sum")


# ===================================================================
# REM-DAT-0022 — Unknown agg value must raise with context
# ===================================================================

class TestUnknownAggRejected:
    """An unrecognised ``agg`` value must raise a descriptive error."""

    def test_agg_median_raises_valueerror(self, tmp_path):
        """``agg='median'`` is not supported and must raise ValueError."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
            beta,20
        """)
        with pytest.raises((ValueError, KeyError), match="median"):
            read(p, "value", agg="median")

    def test_agg_typo_raises_valueerror(self, tmp_path):
        """``agg='meam'`` (typo for 'mean') must raise ValueError."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
            beta,20
        """)
        with pytest.raises((ValueError, KeyError), match="meam"):
            read(p, "value", agg="meam")

    def test_valid_aggs_still_work(self, tmp_path):
        """All documented agg values must continue to work."""
        p = _write_csv(tmp_path, """\
            name,value
            alpha,10
            beta,20
            gamma,30
        """)
        assert read(p, "value", agg="mean") == pytest.approx(20.0)
        assert read(p, "value", agg="min") == 10
        assert read(p, "value", agg="max") == 30
        assert read(p, "value", agg="sum") == 60
        assert read(p, "value", agg="first") == 10
        assert read(p, "value", agg="last") == 30
        assert read(p, "value", agg="row", row=1) == 20
