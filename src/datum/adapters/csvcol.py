"""CSV reader by column name.

Options: ``row`` (int index, default -1 = last row), ``where`` (``"column=value"`` to pick the row),
``agg`` (``last``/``first``/``mean``/``min``/``max``/``sum`` over all matching rows), ``delimiter``.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any


def _num(v: str) -> Any:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    return int(f) if f.is_integer() and "." not in v and "e" not in v.lower() else f


_ALLOWED_KWARGS = frozenset({"row", "where", "agg", "delimiter"})
_VALID_AGGS = frozenset({None, "row", "first", "last", "mean", "min", "max", "sum"})


def read(path: str | Path, selector: str, row: int = -1, where: str | None = None, agg: str | None = None,
         delimiter: str = ",", **kwargs: Any) -> Any:
    # REM-DAT-0023: reject unknown / misspelled options before any I/O
    for key in kwargs:
        if key not in _ALLOWED_KWARGS:
            raise TypeError(
                f"{path}: unknown option {key!r} for csvcol adapter "
                f"(valid: {', '.join(sorted(_ALLOWED_KWARGS))})"
            )

    # REM-DAT-0022: validate agg before any work
    if agg not in _VALID_AGGS:
        raise ValueError(
            f"{path}: unknown agg {agg!r} for selector {selector!r} "
            f"(valid: {', '.join(str(a) for a in sorted(_VALID_AGGS, key=str))})"
        )

    # REM-DAT-0021: require '=' in where clause
    if where is not None and "=" not in where:
        raise ValueError(
            f"{path}: where clause {where!r} must contain '=' (column=value)"
        )

    # REM-DAT-0025: stream rows — single pass, no full materialisation
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter=delimiter)

        # REM-DAT-0024: validate selector against fieldnames (None-safe)
        if reader.fieldnames is None:
            raise KeyError(f"{path}: empty CSV (no header row)")
        fieldnames = [str(fn) for fn in reader.fieldnames if fn is not None]
        if selector not in fieldnames:
            raise KeyError(
                f"{path}: no column {selector!r} "
                f"(have {', '.join(fieldnames)})"
            )

        # Parse where clause into (col, val) for matching
        where_col: str | None = None
        where_val: str | None = None
        where_num: float | None = None
        if where is not None:
            where_col, _, where_val = where.partition("=")
            where_col = where_col.strip()
            where_val = where_val.strip()
            try:
                where_num = float(where_val)
            except (TypeError, ValueError):
                where_num = None

        # Accumulate values in a single streaming pass
        vals: list[Any] = []
        for r in reader:
            if where_col is not None:
                cell = (r.get(where_col) or "").strip()
                if where_num is not None:
                    try:
                        if float(cell) != where_num:
                            continue
                    except (TypeError, ValueError):
                        if cell != where_val:
                            continue
                else:
                    if cell != where_val:
                        continue
            v = r.get(selector)
            if v is None:
                raise KeyError(
                    f"{path}: row has no value for column {selector!r} "
                    f"(ragged row: fewer fields than the header)"
                )
            vals.append(_num(v.strip()))

    if not vals:
        raise KeyError(f"{path}: no matching rows")

    # REM-DAT-0019: bounds-check row index with descriptive error
    if agg in (None, "row"):
        if not (-len(vals) <= row < len(vals)):
            raise KeyError(
                f"{path}: row {row} out of range "
                f"({len(vals)} matching rows)"
            )
        return vals[row]
    if agg == "first":
        return vals[0]
    if agg == "last":
        return vals[-1]

    # REM-DAT-0020: validate numeric cells with context before aggregation
    nums: list[float] = []
    for v in vals:
        try:
            nums.append(float(v))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"{path}: selector {selector!r} non-numeric cell {v!r} "
                f"(cannot aggregate with agg={agg!r})"
            ) from exc

    return {"mean": lambda: sum(nums) / len(nums), "min": lambda: min(nums), "max": lambda: max(nums),
            "sum": lambda: sum(nums)}[agg]()
