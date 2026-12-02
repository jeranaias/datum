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
        if dn is None:
            raise KeyError(f"{path}: no defined name {selector!r}")
        values: list[Any] = []
        for sheet, ref in dn.destinations:
            cells = wb[sheet][ref.replace("$", "")]
            if not isinstance(cells, tuple):
                values.append(cells.value)
                continue
            for r in cells:
                if isinstance(r, tuple):
                    values.extend(c.value for c in r)
                else:
                    values.append(r.value)
        return values[0] if len(values) == 1 else values
    finally:
        wb.close()
