"""JSON reader by a dotted/quoted path with list indexes: ``results.cases[0].cd`` or ``polar[-1].cl``."""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

MAX_JSON_BYTES = 10 * 1024 * 1024
_INT_INDEX_RE = re.compile(r"^-?\d+$")
_BARE_KEY_RE = re.compile(r"[^.\[\]\"'\s]+")
_ALLOWED_OPTIONS = frozenset({"max_bytes"})


def _parse_tokens(orig: str) -> list[tuple[str, Any]]:
    # Strip only a JSONPath root marker ("$", "$.", "$["); "$schema" / "$ref" are ordinary keys.
    p = orig[1:] if orig == "$" or orig.startswith(("$.", "$[")) else orig
    if not p:
        return []
    tokens: list[tuple[str, Any]] = []
    pos = 0
    expect_sep = False
    n = len(p)

    while pos < n:
        ch = p[pos]
        if ch == ".":
            if not tokens and not orig.startswith("$"):
                raise KeyError(f"malformed selector {orig!r}: unexpected leading '.'")
            pos += 1
            if pos >= n or p[pos] in (".", "["):
                raise KeyError(f"malformed selector {orig!r}: invalid token after '.' at {pos}")
            expect_sep = False
            ch = p[pos]

        if ch == "[":
            end = p.find("]", pos + 1)
            if end == -1:
                raise KeyError(f"malformed selector {orig!r}: unclosed '[' at {pos}")
            inner = p[pos + 1 : end]
            if (len(inner) >= 2 and inner[0] == inner[-1] and inner[0] in ('"', "'")):
                tokens.append(("key", inner[1:-1]))
            elif _INT_INDEX_RE.match(inner):
                tokens.append(("idx", int(inner)))
            else:
                raise KeyError(f"malformed selector {orig!r}: invalid bracket segment [{inner}]")
            pos = end + 1
            expect_sep = True
            continue

        if expect_sep:
            raise KeyError(f"malformed selector {orig!r}: expected '.' or '[' at position {pos}")

        if ch in ('"', "'"):
            quote = ch
            pos += 1
            buf: list[str] = []
            closed = False
            while pos < n:
                c = p[pos]
                if c == "\\" and pos + 1 < n:
                    buf.append(p[pos + 1])
                    pos += 2
                    continue
                if c == quote:
                    closed = True
                    pos += 1
                    break
                buf.append(c)
                pos += 1
            if not closed:
                raise KeyError(f"malformed selector {orig!r}: unterminated quoted key")
            tokens.append(("key", "".join(buf)))
            expect_sep = True
            continue

        m = _BARE_KEY_RE.match(p, pos)
        if not m:
            raise KeyError(f"malformed selector {orig!r}: unexpected token at position {pos}")
        tokens.append(("key", m.group(0)))
        pos = m.end()
        expect_sep = True

    return tokens


def dig(obj: Any, path: str) -> Any:
    if path in ("", "$"):
        return obj
    for kind, val in _parse_tokens(path):
        try:
            if kind == "idx":
                if not isinstance(obj, (list, tuple)):
                    raise KeyError(f"path {path!r}: cannot index {type(obj).__name__} with [{val}]")
                obj = obj[val]
            else:
                if not isinstance(obj, Mapping):
                    raise KeyError(f"path {path!r}: no {val!r}")
                obj = obj[val]
        except (KeyError, IndexError, TypeError):
            lbl = val if kind == "key" else f"[{val}]"
            raise KeyError(f"path {path!r}: no {lbl}") from None
    return obj


def _load_bounded_json(path: str | Path, **options: Any) -> Any:
    unknown = set(options) - _ALLOWED_OPTIONS
    if unknown:
        raise ValueError(f"unsupported jsonpath option(s): {', '.join(sorted(unknown))}")
    cap = int(options.get("max_bytes", MAX_JSON_BYTES))
    p = Path(path)
    sz = p.stat().st_size
    if sz > cap:
        raise ValueError(f"{p}: JSON file {sz} bytes exceeds max_bytes limit ({cap})")
    with p.open(encoding="utf-8") as f:
        return json.load(f)


def read(path: str | Path, selector: str, **options: Any) -> Any:
    return dig(_load_bounded_json(path, **options), selector)
