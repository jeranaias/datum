"""Output readers: pull values out of files tools already write.

Each adapter is ``read(path, selector, **options) -> value``. ``read_all`` applies an
:class:`~datum.model.OutputReader` mapping ``{parameter_id: selector}``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .csvcol import read as read_csv
from .excel import read as read_excel
from .jsonpath import read as read_json
from .keyvalue import read as read_keyvalue
from .openfoam import read as read_openfoam

ADAPTERS: dict[str, Callable[..., Any]] = {
    "json": read_json,
    "csv": read_csv,
    "excel": read_excel,
    "openfoam": read_openfoam,
    "keyvalue": read_keyvalue,
}


def read_all(adapter: str, path: str | Path, mapping: dict[str, str], options: dict | None = None) -> dict[str, Any]:
    if adapter not in ADAPTERS:
        raise KeyError(f"unknown adapter {adapter!r}; known: {', '.join(sorted(ADAPTERS))}")
    fn = ADAPTERS[adapter]
    return {pid: fn(path, sel, **(options or {})) for pid, sel in mapping.items()}


__all__ = ["ADAPTERS", "read_all", "read_csv", "read_excel", "read_json", "read_keyvalue", "read_openfoam"]
