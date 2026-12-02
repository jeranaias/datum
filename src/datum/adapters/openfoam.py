"""OpenFOAM ``forceCoeffs`` reader: the mean of a coefficient over the last N iterations.

Reads ``coefficient.dat`` (or the older ``forceCoeffs.dat``): ``#`` comment lines, the last of which
names the columns (``# Time Cd Cs Cl ...``), then whitespace-separated rows. Options: ``last_n``
(default 100; fewer rows uses them all).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def read(path: str | Path, selector: str, last_n: int = 100, **_: Any) -> float:
    header: list[str] | None = None
    rows: list[list[str]] = []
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
            rows.append(s.split())
    if header is None:
        raise KeyError(f"{path}: no '# Time ...' header line")
    if selector not in header:
        raise KeyError(f"{path}: no column {selector!r} (have {', '.join(header)})")
    if not rows:
        raise KeyError(f"{path}: no data rows")
    i = header.index(selector)
    tail = [float(r[i]) for r in rows[-int(last_n):] if len(r) > i]
    return sum(tail) / len(tail)
