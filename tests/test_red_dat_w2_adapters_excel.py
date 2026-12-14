"""Reproducer tests for excel adapter defects REM-DAT-0041, 0038, 0040, 0036, 0037.

Each test asserts the *expected safe* behaviour so it FAILS on the current
buggy code and PASSES once the fix lands.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

import openpyxl
from openpyxl import Workbook
from openpyxl.workbook.defined_name import DefinedName

from datum.adapters.excel import read as excel_read


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_workbook(tmp_path: Path, name: str = "test.xlsx") -> Path:
    """Create a minimal .xlsx with a single-cell defined name 'Target'."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["A1"] = 42
    dn = DefinedName("Target", attr_text="Sheet1!$A$1")
    wb.defined_names.add(dn)
    path = tmp_path / name
    wb.save(str(path))
    wb.close()
    return path


def _make_range_workbook(tmp_path: Path, name: str = "range.xlsx") -> Path:
    """Create a .xlsx with a multi-cell defined range 'Block' (A1:B2)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["A1"] = 1
    ws["B1"] = 2
    ws["A2"] = 3
    ws["B2"] = 4
    dn = DefinedName("Block", attr_text="Sheet1!$A$1:$B$2")
    wb.defined_names.add(dn)
    path = tmp_path / name
    wb.save(str(path))
    wb.close()
    return path


def _make_xlsx_bytes(wb: Workbook) -> bytes:
    """Serialize an in-memory workbook to bytes without touching disk."""
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _patch_openpyxl_load(data_bytes: bytes, **load_kwargs):
    """Patch openpyxl.load_workbook to serve *data_bytes* regardless of path.

    Returns (patcher, captured_kwargs_list) so tests can inspect the kwargs
    the adapter passed to load_workbook.
    """
    captured: list[dict] = []
    original = openpyxl.load_workbook

    def _fake(path, **kwargs):
        captured.append(kwargs)
        return original(io.BytesIO(data_bytes), **kwargs)

    patcher = patch.object(openpyxl, "load_workbook", side_effect=_fake)
    return patcher, captured


# ===================================================================
# REM-DAT-0041 — **_ silently swallows options honoured by siblings
# ===================================================================

class TestRemDat0041OptionsSwallowed:
    """excel.read must not silently discard csvcol-style options."""

    def test_unknown_option_raises_or_warns(self, tmp_path: Path):
        """Passing a csvcol-only option (e.g. 'agg') must not be silently ignored."""
        path = _make_workbook(tmp_path)
        # csvcol.read honours 'agg'; excel.read should reject or warn
        with pytest.warns(UserWarning, match=r"(?i)(unknown|unsupported|ignored).*agg"):
            excel_read(path, "Target", agg="sum")

    def test_row_option_not_silently_ignored(self, tmp_path: Path):
        """Passing 'row' (csvcol-only) must not silently return the whole range."""
        path = _make_range_workbook(tmp_path)
        with pytest.warns(UserWarning, match=r"(?i)(unknown|unsupported|ignored).*row"):
            excel_read(path, "Block", row=0)

    def test_delimiter_option_not_silently_ignored(self, tmp_path: Path):
        """Passing 'delimiter' (csvcol-only) must not be silently ignored."""
        path = _make_workbook(tmp_path)
        with pytest.warns(UserWarning, match=r"(?i)(unknown|unsupported|ignored).*delimiter"):
            excel_read(path, "Target", delimiter=";")


# ===================================================================
# REM-DAT-0038 — read_only=False loads entire workbook into memory
# ===================================================================

class TestRemDat0038ReadOnlyMode:
    """excel.read should use read_only=True to avoid loading full workbook."""

    def test_load_workbook_called_with_read_only_true(self, tmp_path: Path):
        """The primary load_workbook call must pass read_only=True."""
        path = _make_workbook(tmp_path)
        data = _make_xlsx_bytes(openpyxl.load_workbook(str(path)))

        patcher, captured = _patch_openpyxl_load(data)
        with patcher:
            excel_read(path, "Target")

        assert captured, "load_workbook was never called"
        first_call = captured[0]
        assert first_call.get("read_only") is True, (
            f"Expected read_only=True but got {first_call.get('read_only')!r}"
        )


# ===================================================================
# REM-DAT-0040 — No size or zip-expansion guard on untrusted inputs
# ===================================================================

class TestRemDat0040SizeGuard:
    """excel.read must reject files exceeding a configurable size ceiling."""

    def test_oversized_file_rejected(self, tmp_path: Path):
        """A file larger than the configured ceiling must raise before loading."""
        path = _make_workbook(tmp_path)
        # Inflate the file on disk so stat() reports it as large
        with open(path, "ab") as f:
            f.write(b"\x00" * (10 * 1024 * 1024))  # pad to >10 MiB

        # The adapter should accept a max_bytes option (or use a sensible default)
        # and reject the oversized file
        with pytest.raises((ValueError, OSError), match=r"(?i)(too large|exceeds|size|limit)"):
            excel_read(path, "Target", max_bytes=1024)

    def test_zip_bomb_expansion_guard(self, tmp_path: Path):
        """A small .xlsx whose uncompressed content is huge must be rejected."""
        # Build a minimal but valid xlsx, then inflate a zip entry
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws["A1"] = 1
        dn = DefinedName("Target", attr_text="Sheet1!$A$1")
        wb.defined_names.add(dn)
        buf = io.BytesIO()
        wb.save(buf)
        original_bytes = buf.getvalue()

        # Re-pack with a bloated entry to simulate zip expansion
        bomb_path = tmp_path / "bomb.xlsx"
        with zipfile.ZipFile(str(bomb_path), "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # Write a large uncompressed entry (simulates zip bomb)
            zf.writestr("xl/worksheets/sheet1.xml", b"<x>" + b"\x00" * (50 * 1024 * 1024))
            # Also include the real entries so openpyxl doesn't crash on structure
            with zipfile.ZipFile(io.BytesIO(original_bytes), "r") as orig:
                for item in orig.namelist():
                    if item != "xl/worksheets/sheet1.xml":
                        zf.writestr(item, orig.read(item))

        file_size = bomb_path.stat().st_size
        # Even if the file itself is smallish, the uncompressed size is huge
        with pytest.raises((ValueError, OSError), match=r"(?i)(too large|exceeds|size|limit|expansion|bomb)"):
            excel_read(bomb_path, "Target", max_bytes=max(file_size, 1024))


# ===================================================================
# REM-DAT-0036 — defined_names API-version and sheet-scope drift
# ===================================================================

class TestRemDat0036DefinedNamesScope:
    """excel.read must handle both dict-like and list-like defined_names,
    and must consult sheet-local defined names."""

    def test_sheet_local_defined_name_found(self, tmp_path: Path):
        """A defined name that lives on a worksheet (not workbook-level) must resolve."""
        wb = Workbook()
        ws = wb.active
        ws.title = "Data"
        ws["B2"] = 99

        # Add a sheet-local defined name
        local_dn = DefinedName("LocalTarget", attr_text="Data!$B$2")
        ws.defined_names.add(local_dn)

        path = tmp_path / "local.xlsx"
        wb.save(str(path))
        wb.close()

        # Should find the sheet-local name, not raise KeyError
        result = excel_read(path, "LocalTarget")
        assert result == 99

    def test_missing_name_error_lists_available_names(self, tmp_path: Path):
        """When a defined name is not found, the error must list available names."""
        path = _make_workbook(tmp_path)

        with pytest.raises(KeyError) as exc_info:
            excel_read(path, "NonexistentName")

        error_msg = str(exc_info.value)
        # The error should mention the available names so the user can debug
        assert "Target" in error_msg, (
            f"Error message should list available defined names, got: {error_msg}"
        )


# ===================================================================
# REM-DAT-0037 — Unguarded wb[sheet][ref] on bad destinations
# ===================================================================

class TestRemDat0037UnguardedDestination:
    """excel.read must validate sheet/ref before indexing and give context on failure."""

    def test_missing_sheet_in_workbook_raises_contextual_error(self, tmp_path: Path):
        """A defined name pointing to a sheet not in the workbook must raise
        a KeyError with path, selector, sheet, and ref context."""
        wb = Workbook()
        ws = wb.active
        ws.title = "Real"
        ws["A1"] = 10

        # Create a defined name pointing to a sheet that doesn't exist
        bad_dn = DefinedName("BadRef", attr_text="GhostSheet!$A$1")
        wb.defined_names.add(bad_dn)

        path = tmp_path / "bad_sheet.xlsx"
        wb.save(str(path))
        wb.close()

        with pytest.raises(KeyError) as exc_info:
            excel_read(path, "BadRef")

        error_msg = str(exc_info.value)
        # Error should carry context: the selector name and the problematic sheet
        assert "BadRef" in error_msg, (
            f"Error should include the selector name, got: {error_msg}"
        )
        assert "GhostSheet" in error_msg, (
            f"Error should include the missing sheet name, got: {error_msg}"
        )

    def test_none_sheet_destination_raises_contextual_error(self, tmp_path: Path):
        """A defined name with sheet=None must not crash with a bare TypeError."""
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws["A1"] = 7

        # Manually craft a DefinedName with an empty/None sheet reference
        # attr_text without a sheet qualifier
        bad_dn = DefinedName("NoSheet", attr_text="$A$1")
        wb.defined_names.add(bad_dn)

        path = tmp_path / "no_sheet.xlsx"
        wb.save(str(path))
        wb.close()

        # Should raise a descriptive error, not a bare TypeError
        with pytest.raises((KeyError, ValueError)) as exc_info:
            excel_read(path, "NoSheet")

        error_msg = str(exc_info.value)
        assert "NoSheet" in error_msg, (
            f"Error should include the selector name, got: {error_msg}"
        )


class TestNamedRangeWithBlankCell:
    """read_only=True yields EmptyCell (no .coordinate) for blank cells inside a range."""

    def test_blank_cell_inside_range_reads_as_none(self, tmp_path: Path) -> None:
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws["A1"] = 1
        ws["A2"] = 3
        ws["B2"] = 99
        wb.defined_names.add(DefinedName("Gappy", attr_text="Sheet1!$A$1:$B$2"))
        path = tmp_path / "gappy.xlsx"
        wb.save(path)
        assert excel_read(path, "Gappy") == [1, None, 3, 99]
