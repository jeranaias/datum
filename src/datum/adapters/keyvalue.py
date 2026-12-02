"""Generic ``key = value`` (or ``key: value``) log reader.

Options: ``occurrence`` (``last``, default, or ``first``). Numbers are returned as floats, other values
as stripped strings; a trailing unit word after a number is ignored (``mass = 12.5 kg``).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?")


def read(path: str | Path, selector: str, occurrence: str = "last", **_: Any) -> Any:
    pat = re.compile(r"(?:^|[\s,;])" + re.escape(selector) + r"\s*[=:]\s*(.+?)\s*(?:[,;]|$)")
    found: list[str] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = pat.search(line.rstrip("\n"))
            if m:
                found.append(m.group(1))
    if not found:
        raise KeyError(f"{path}: no key {selector!r}")
    raw = found[-1] if occurrence == "last" else found[0]
    m = _NUM.match(raw)
    return float(m.group(0)) if m else raw
