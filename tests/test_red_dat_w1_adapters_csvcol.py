"""Reproducer for REM-DAT-0018: Ragged CSV rows yield None cell -> AttributeError on .strip().

DictReader fills short rows with ``restval=None`` (the default).  When a CSV
has a header with N columns but a data row with fewer than N fields, the
missing trailing cells are ``None``.  The current ``read()`` implementation
calls ``.strip()`` unconditionally on every cell value, which raises
``AttributeError: 'NoneType' object has attribute 'strip'`` on such rows
instead of handling the gap gracefully.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from datum.adapters.csvcol import read


class TestRaggedCsvRowsDoNotCrash:
    """csvcol.read must tolerate short (ragged) rows without raising AttributeError."""

    def test_short_row_missing_trailing_column_raises_no_attribute_error(
        self, tmp_path: Path
    ) -> None:
        """A data row with fewer fields than the header must not cause AttributeError.

        The CSV below has 3 header columns but the second data row only has
        2 fields.  DictReader sets the missing 'pressure_kpa' cell to None.
        Reading the 'thrust_n' column (which *is* present in both rows) should
        succeed without crashing.
        """
        csv_file = tmp_path / "ragged.csv"
        csv_file.write_text(
            textwrap.dedent(
                "thrust_n,mass_kg,pressure_kpa\n"
                "12.5,3.2,101.0\n"
                "14.0,3.5\n"          # <-- short row: pressure_kpa is missing
            ),
            encoding="utf-8",
        )

        # Should return the thrust_n value from the last row (14.0) without error.
        result = read(csv_file, "thrust_n")
        assert result == pytest.approx(14.0)

    def test_short_row_reading_the_missing_column_is_handled_gracefully(
        self, tmp_path: Path
    ) -> None:
        """When the selector targets a column that is None in the selected row,
        the function should raise a clear, informative error (KeyError or
        ValueError) rather than an opaque AttributeError traceback.
        """
        csv_file = tmp_path / "ragged2.csv"
        csv_file.write_text(
            textwrap.dedent(
                "thrust_n,mass_kg,pressure_kpa\n"
                "12.5,3.2,101.0\n"
                "14.0,3.5\n"          # pressure_kpa missing -> None
            ),
            encoding="utf-8",
        )

        # Reading 'pressure_kpa' from the last row (which is None) must NOT
        # produce a raw AttributeError.  A KeyError or ValueError with a useful
        # message is acceptable; a crash is not.
        with pytest.raises((KeyError, ValueError)):
            read(csv_file, "pressure_kpa")

    def test_ragged_row_with_where_filter_does_not_crash(
        self, tmp_path: Path
    ) -> None:
        """Ragged rows combined with a ``where`` filter must also be safe.

        The where clause selects the short row; reading a column that *is*
        present should succeed.
        """
        csv_file = tmp_path / "ragged3.csv"
        csv_file.write_text(
            textwrap.dedent(
                "id,thrust_n,mass_kg\n"
                "A,10.0,2.0\n"
                "B,20.0\n"            # short row: mass_kg missing
            ),
            encoding="utf-8",
        )

        result = read(csv_file, "thrust_n", where="id=B")
        assert result == pytest.approx(20.0)
