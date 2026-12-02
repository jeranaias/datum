"""JSON reader by a dotted path with list indexes: ``results.cases[0].cd`` or ``polar[-1].cl``."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_TOKEN = re.compile(r"([^.\[\]]+)|\[(-?\d+)\]")


def dig(obj: Any, path: str) -> Any:
    if path in ("", "$"):
        return obj
    path = path[2:] if path.startswith("$.") else path
    for m in _TOKEN.finditer(path):
        key, idx = m.group(1), m.group(2)
        try:
            obj = obj[int(idx)] if idx is not None else obj[key]
        except (KeyError, IndexError, TypeError):
            raise KeyError(f"path {path!r}: no {key if idx is None else '[' + idx + ']'}") from None
    return obj


def read(path: str | Path, selector: str, **_: Any) -> Any:
    with open(path, encoding="utf-8") as f:
        return dig(json.load(f), selector)
