"""Excel reader by defined (named) range, using openpyxl (``pip install openpyxl``).

Returns a scalar for a single cell and a list (row-major, flattened) for a range. Values are the
cached results of formulas, so save the workbook in Excel (or LibreOffice) before reading.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def read(path: str | Path, selector: str, **_: Any) -> Any:
    try:
        import openpyxl
    except ImportError as e:  # pragma: no cover
        raise ImportError("the excel adapter needs openpyxl: pip install openpyxl") from e
    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    try:
        dn = wb.defined_names.get(selector) if hasattr(wb.defined_names, "get") else None
        if dn is None or not getattr(dn, "value", None):
            raise KeyError(f"{path}: no defined name {selector!r}")
        refs: list[tuple[str, str, Any]] = []
        for sheet, ref in dn.destinations:
            cells = wb[sheet][ref.replace("$", "")]
            if not isinstance(cells, tuple):
                refs.append((sheet, cells.coordinate, cells.value))
                continue
            for r in cells:
                if isinstance(r, tuple):
                    refs.extend((sheet, c.coordinate, c.value) for c in r)
                else:
                    refs.append((sheet, r.coordinate, r.value))
        if not refs:
            raise KeyError(f"{path}: defined name {selector!r} resolved to no cells")
        if any(val is None for _, _, val in refs):
            wb_formulas = openpyxl.load_workbook(path, data_only=False, read_only=True)
            try:
                for sheet, coord, val in refs:
                    if val is not None:
                        continue
                    f_cell = wb_formulas[sheet][coord]
                    f_val = getattr(f_cell, "value", None)
                    if getattr(f_cell, "data_type", None) == "f" or (isinstance(f_val, str) and f_val.startswith("=")):
                        raise KeyError(
                            f"{path}: uncached formula at {sheet}!{coord} for {selector!r} (save workbook in Excel)"
                        )
            finally:
                wb_formulas.close()
        values = [val for _, _, val in refs]
        return values[0] if len(values) == 1 else values
    finally:
        wb.close()
