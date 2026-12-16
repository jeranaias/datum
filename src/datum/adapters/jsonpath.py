"""JSON reader by a dotted path with list indexes: ``results.cases[0].cd`` or ``polar[-1].cl``."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_TOKEN = re.compile(r"([^.\[\]]+)|\[(-?\d+)\]")
# Strict selector grammar (REM-DAT-0042): key tokens and ``[idx]`` segments,
# with a ``.`` separator required before keys and never before ``[idx]``.
_PATH = re.compile(r"(?:[^.\[\]]+|\[-?\d+\])(?:\.[^.\[\]]+|\[-?\d+\])*")


def _missing(path: str, token: str) -> KeyError:
    return KeyError(f"path {path!r}: no {token}")


def dig(obj: Any, path: str) -> Any:
    if path in ("", "$"):
        return obj
    if path.startswith("$."):
        path = path[2:]
    elif path.startswith("$["):
        # Root marker before an index. A bare leading ``$`` is part of the key
        # (``$schema``, ``$ref``) and must not be stripped.
        path = path[1:]
    if not path or not _PATH.fullmatch(path):
        raise _missing(path, path)
    for m in _TOKEN.finditer(path):
        key, idx = m.group(1), m.group(2)
        token = key if idx is None else "[" + idx + "]"
        if idx is not None:
            if isinstance(obj, (str, bytes)):
                raise _missing(path, token)
            try:
                obj = obj[int(idx)]
            except (IndexError, KeyError, TypeError):
                raise _missing(path, token) from None
        else:
            try:
                obj = obj[key]
            except (KeyError, TypeError):
                raise _missing(path, token) from None
    return obj


def read(path: str | Path, selector: str, **_: Any) -> Any:
    with open(path, encoding="utf-8") as f:
        return dig(json.load(f), selector)
