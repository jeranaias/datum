"""Generic ``key = value`` (or ``key: value``) log reader.

Options: ``occurrence`` (``last``, default, or ``first``). Numbers are returned as floats, other values
as stripped strings; a trailing unit word after a number is ignored (``mass = 12.5 kg``).
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?")
_OCCURRENCES = ("first", "last")


@lru_cache(maxsize=256)
def _pattern(selector: str) -> "re.Pattern[str]":
    """Compile (and cache) the selector pattern for *selector*.

    Caching keeps the rerun loop from recompiling an identical escaped-selector
    pattern once per analysis.
    """
    return re.compile(r"(?:^|[\s,;])" + re.escape(selector) + r"\s*[=:]\s*(.+?)\s*(?:[,;]|$)")


def _numeric(raw: str) -> Any:
    """Return *raw* as a float when it is a clean numeric token, else the raw string.

    The numeric match must be consumed in full: whatever follows the number may only be
    empty, whitespace, a delimiter, or a directly attached unit word (``12.5kg``).  A
    directly attached unit word is trusted only when the number itself is unambiguous
    (it carries a decimal point or an exponent), so malformed or glued tokens such as
    ``12.5.3``, ``3.14.159``, ``1e``, ``12abc`` and ``0x1F`` are returned as strings
    instead of being silently truncated into recorded run inputs.
    """
    m = _NUM.match(raw)
    if not m:
        return raw
    token = m.group(0)
    rest = raw[m.end():]
    if not rest or rest[0].isspace() or rest[0] in ",;":
        return float(token)
    unambiguous = "." in token or "e" in token.lower()
    if unambiguous and rest.isalpha() and rest.lower() != "e":
        return float(token)
    return raw


def read(path: str | Path, selector: str, occurrence: str = "last", **_: Any) -> Any:
    if occurrence not in _OCCURRENCES:
        raise ValueError(f"unknown occurrence {occurrence!r}; expected 'first' or 'last'")
    pat = _pattern(selector)
    found: list[str] = []
    # Strict UTF-8: undecodable bytes must surface as an adapter error rather than a
    # silent U+FFFD substitution that would disagree with the file's SHA-256.
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = pat.search(line.rstrip("\n"))
            if m:
                found.append(m.group(1))
                if occurrence == "first":
                    break
    if not found:
        raise KeyError(f"{path}: no key {selector!r}")
    raw = found[-1] if occurrence == "last" else found[0]
    return _numeric(raw)
