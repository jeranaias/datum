"""OpenFOAM ``forceCoeffs`` reader: the mean of a coefficient over the last N iterations.

Reads ``coefficient.dat`` (or the older ``forceCoeffs.dat``): ``#`` comment lines, the last of which
names the columns (``# Time Cd Cs Cl ...``), then whitespace-separated rows. Options: ``last_n``
(default 100; must be >= 1; fewer rows uses them all).
"""
from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any


def _column_index(header: list[str], selector: str) -> int | None:
    """Index of ``selector`` in ``header``, tolerating ``(Cd)``-style and case aliases."""
    want = selector.strip().strip("()").strip().lower()
    for i, token in enumerate(header):
        if token.strip().strip("()").strip().lower() == want:
            return i
    return None


def read(path: str | Path, selector: str, last_n: int = 100, **_: Any) -> float:
    try:
        n = int(last_n)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{path}: last_n must be an integer >= 1 (got {last_n!r})") from exc
    if n < 1:
        raise ValueError(f"{path}: last_n must be >= 1 (got {last_n!r})")
    header: list[str] | None = None
    tail: deque[list[str]] = deque(maxlen=n)
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            if s.startswith("#"):
                toks = s.lstrip("#").split()
                if toks and toks[0].lower() == "time":
                    header = toks
                continue
            tail.append(s.split())
    if header is None:
        raise KeyError(f"{path}: no '# Time ...' header line")
    i = _column_index(header, selector)
    if i is None:
        raise KeyError(f"{path}: no column {selector!r} (have {', '.join(header)})")
    if not tail:
        raise KeyError(f"{path}: no data rows")
    values: list[float] = []
    dropped = 0
    for r in tail:
        if len(r) > i:
            values.append(float(r[i]))
        else:
            dropped += 1
    if dropped:
        raise KeyError(
            f"{path}: {dropped} of the last {len(tail)} rows lack column {selector!r} "
            "(malformed or truncated rows)"
        )
    if not values:
        raise KeyError(f"{path}: no numeric values for column {selector!r} in the last {n} rows")
    return sum(values) / len(values)
