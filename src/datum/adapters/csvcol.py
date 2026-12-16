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


def read(path: str | Path, selector: str, row: int = -1, where: str | None = None, agg: str | None = None,
         delimiter: str = ",", **_: Any) -> Any:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f, delimiter=delimiter))
    if where:
        col, _, val = where.partition("=")
        rows = [r for r in rows if (r.get(col.strip()) or "").strip() == val.strip()]
    if not rows:
        raise KeyError(f"{path}: no matching rows")
    if selector not in rows[0]:
        raise KeyError(f"{path}: no column {selector!r} (have {', '.join(rows[0])})")
    vals = []
    for i, r in enumerate(rows):
        v = r.get(selector)
        if v is None:
            raise KeyError(
                f"{path}: row {i} has no value for column {selector!r} "
                f"(ragged row: fewer fields than the header)"
            )
        vals.append(_num(v.strip()))
    if agg in (None, "row"):
        return vals[row]
    if agg == "first":
        return vals[0]
    if agg == "last":
        return vals[-1]
    nums = [float(v) for v in vals]
    return {"mean": lambda: sum(nums) / len(nums), "min": lambda: min(nums), "max": lambda: max(nums),
            "sum": lambda: sum(nums)}[agg]()
