"""Regression tests for Excel uncached formula and empty named-range checks (REM-DAT-0034, REM-DAT-0035)."""

from __future__ import annotations

from pathlib import Path

import pytest

from datum.adapters.excel import read as read_excel


def test_uncached_single_cell_formula_raises_key_error(tmp_path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.workbook.defined_name import DefinedName

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Calc"
    ws["A1"] = 10
    ws["B2"] = "=A1*2"
    wb.defined_names["total_mass"] = DefinedName("total_mass", attr_text="Calc!$B$2")
    p = tmp_path / "uncached_single.xlsx"
    wb.save(p)

    with pytest.raises(KeyError, match="uncached formula"):
        read_excel(p, "total_mass")


def test_uncached_multi_cell_formula_range_raises_key_error(tmp_path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.workbook.defined_name import DefinedName

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Calc"
    ws["C1"] = 1.0
    ws["C2"] = "=C1+1"
    ws["C3"] = 3.0
    wb.defined_names["series"] = DefinedName("series", attr_text="Calc!$C$1:$C$3")
    p = tmp_path / "uncached_range.xlsx"
    wb.save(p)

    with pytest.raises(KeyError, match="uncached formula"):
        read_excel(p, "series")


def test_empty_defined_name_destinations_raises_key_error(tmp_path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.workbook.defined_name import DefinedName

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Calc"
    wb.defined_names["empty_ref"] = DefinedName("empty_ref", attr_text="")
    p = tmp_path / "empty_ref.xlsx"
    wb.save(p)

    with pytest.raises(KeyError):
        read_excel(p, "empty_ref")
