"""Excel reader by defined (named) range, using openpyxl (``pip install openpyxl``).

Returns a scalar for a single cell and a list (row-major, flattened) for a range. Values are the
cached results of formulas, so save the workbook in Excel (or LibreOffice) before reading.
"""
from __future__ import annotations

import warnings
import zipfile
from pathlib import Path
from typing import Any

_DEFAULT_MAX_BYTES = 50 * 1024 * 1024  # 50 MiB


def _check_file_size(path: Path, max_bytes: int) -> None:
    """Reject files exceeding *max_bytes* on disk or in uncompressed zip content."""
    stat = path.stat()
    if stat.st_size > max_bytes:
        raise ValueError(
            f"{path}: file too large ({stat.st_size} bytes, limit {max_bytes})"
        )
    try:
        with zipfile.ZipFile(str(path)) as zf:
            total = sum(info.file_size for info in zf.infolist())
        if total > max_bytes:
            raise ValueError(
                f"{path}: uncompressed size too large ({total} bytes, "
                f"limit {max_bytes})"
            )
    except zipfile.BadZipFile:
        pass


def _find_defined_name(wb, selector: str):
    """Search workbook-level and sheet-local defined names for *selector*.

    Handles both dict-like (openpyxl >= 3.1) and list-like (< 3.1) APIs.
    Returns (DefinedName, scope_label) or (None, available_names_list).
    """
    available: list[str] = []

    # --- workbook-level ---
    wb_dn = wb.defined_names
    if hasattr(wb_dn, "get"):
        dn = wb_dn.get(selector)
        if dn is not None:
            return dn, "workbook"
        try:
            available.extend(k for k in wb_dn)
        except TypeError:
            pass
    elif isinstance(wb_dn, (list, tuple)):
        for item in wb_dn:
            name = getattr(item, "name", None)
            if name:
                available.append(name)
            if name == selector:
                return item, "workbook"

    # --- sheet-local ---
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        local = getattr(ws, "defined_names", None)
        if local is None:
            continue
        if hasattr(local, "get"):
            dn = local.get(selector)
            if dn is not None:
                return dn, f"sheet:{sheet_name}"
            try:
                available.extend(k for k in local)
            except TypeError:
                pass
        elif isinstance(local, (list, tuple)):
            for item in local:
                name = getattr(item, "name", None)
                if name:
                    available.append(name)
                if name == selector:
                    return item, f"sheet:{sheet_name}"

    return None, available


def _resolve_destinations(dn, wb, path: Path, selector: str):
    """Safely resolve DefinedName destinations, guarding against bad refs."""
    try:
        raw_destinations = list(dn.destinations)
    except (AttributeError, TypeError, Exception) as exc:
        raise KeyError(
            f"{path}: cannot resolve destinations for {selector!r}: {exc}"
        ) from exc

    refs: list[tuple[str, str, Any]] = []
    for dest in raw_destinations:
        sheet = getattr(dest, "sheetname", None) or (
            dest[0] if isinstance(dest, (tuple, list)) and len(dest) >= 1 else None
        )
        ref = getattr(dest, "ref", None) or (
            dest[1] if isinstance(dest, (tuple, list)) and len(dest) >= 2 else None
        )
        if sheet is None:
            raise KeyError(
                f"{path}: defined name {selector!r} has no sheet reference"
            )
        if sheet not in wb.sheetnames:
            raise KeyError(
                f"{path}: defined name {selector!r} references missing "
                f"sheet {sheet!r}"
            )
        clean_ref = ref.replace("$", "") if ref else ref
        try:
            cells = wb[sheet][clean_ref]
        except (KeyError, TypeError, ValueError) as exc:
            raise KeyError(
                f"{path}: cannot resolve {selector!r} at "
                f"{sheet}!{ref}: {exc}"
            ) from exc
        # In read_only mode a blank cell inside a range is an EmptyCell, which has no
        # coordinate; it also cannot hold a formula, so a None coordinate is safe.
        if not isinstance(cells, tuple):
            refs.append((sheet, getattr(cells, "coordinate", None), cells.value))
            continue
        for r in cells:
            if isinstance(r, tuple):
                refs.extend((sheet, getattr(c, "coordinate", None), c.value) for c in r)
            else:
                refs.append((sheet, getattr(r, "coordinate", None), r.value))
    return refs


def read(path: str | Path, selector: str, **kwargs: Any) -> Any:
    # REM-DAT-0041: warn on unknown / csvcol-only options
    _KNOWN_OPTIONS = {"max_bytes"}
    for key in kwargs:
        if key not in _KNOWN_OPTIONS:
            warnings.warn(
                f"excel adapter: unknown/unsupported option {key!r} "
                f"(ignored)",
                UserWarning,
                stacklevel=2,
            )

    max_bytes = kwargs.get("max_bytes", _DEFAULT_MAX_BYTES)
    path = Path(path)

    # REM-DAT-0040: size / zip-expansion guard
    _check_file_size(path, max_bytes)

    try:
        import openpyxl
    except ImportError as e:  # pragma: no cover
        raise ImportError(
            "the excel adapter needs openpyxl: pip install openpyxl"
        ) from e

    # REM-DAT-0038: read_only=True to avoid loading full workbook
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        # REM-DAT-0036: search workbook-level and sheet-local defined names
        dn, scope_or_names = _find_defined_name(wb, selector)
        if dn is None:
            names_str = ", ".join(sorted(set(scope_or_names))) or "(none)"
            raise KeyError(
                f"{path}: no defined name {selector!r} "
                f"(available: {names_str})"
            )

        # REM-DAT-0037: guarded destination resolution
        refs = _resolve_destinations(dn, wb, path, selector)

        if not refs:
            raise KeyError(
                f"{path}: defined name {selector!r} resolved to no cells"
            )

        if any(val is None for _, _, val in refs):
            wb_formulas = openpyxl.load_workbook(
                path, data_only=False, read_only=True
            )
            try:
                for sheet, coord, val in refs:
                    if val is not None or coord is None:
                        continue
                    f_cell = wb_formulas[sheet][coord]
                    f_val = getattr(f_cell, "value", None)
                    if getattr(
                        f_cell, "data_type", None
                    ) == "f" or (
                        isinstance(f_val, str)
                        and f_val.startswith("=")
                    ):
                        raise KeyError(
                            f"{path}: uncached formula at "
                            f"{sheet}!{coord} for {selector!r} "
                            f"(save workbook in Excel)"
                        )
            finally:
                wb_formulas.close()

        values = [val for _, _, val in refs]
        return values[0] if len(values) == 1 else values
    finally:
        wb.close()
