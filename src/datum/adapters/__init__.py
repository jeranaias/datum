"""Output readers: pull values out of files tools already write.

Each adapter is ``read(path, selector, **options) -> value``. ``read_all`` applies an
:class:`~datum.model.OutputReader` mapping ``{parameter_id: selector}``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .base import ImportedPayload
from .csvcol import read as read_csv
from .drawing_review import import_data as import_drawing_review
from .drawing_review import read as read_drawing_review
from .excel import read as read_excel
from .jsonpath import read as read_json
from .keyvalue import read as read_keyvalue
from .model_physics import import_data as import_model_physics
from .model_physics import read as read_model_physics
from .openfoam import read as read_openfoam
from .ot_findings import import_data as import_ot_findings
from .ot_findings import read as read_ot_findings
from .ot_gates import import_data as import_ot_gates
from .ot_gates import read as read_ot_gates

ADAPTERS: dict[str, Callable[..., Any]] = {
    "json": read_json,
    "csv": read_csv,
    "excel": read_excel,
    "openfoam": read_openfoam,
    "keyvalue": read_keyvalue,
    "model_physics": read_model_physics,
    "drawing_review": read_drawing_review,
    "ot_gates": read_ot_gates,
    "ot_findings": read_ot_findings,
}

IMPORTERS: dict[str, Callable[..., ImportedPayload]] = {
    "model_physics": import_model_physics,
    "drawing_review": import_drawing_review,
    "ot_gates": import_ot_gates,
    "ot_findings": import_ot_findings,
}


def normalize_importer_kind(kind: str) -> str:
    return kind.strip().lower().replace("-", "_")


def import_payload(kind: str, store, source: str | list[str], mapping: dict[str, str] | None = None,
                   options: dict[str, Any] | None = None, analysis=None) -> ImportedPayload:
    norm = normalize_importer_kind(kind)
    if norm not in IMPORTERS:
        known = ", ".join(sorted(IMPORTERS)) or "none"
        raise KeyError(f"unknown verification importer {kind!r}; known: {known}")
    return IMPORTERS[norm](store, source, mapping or {}, options or {}, analysis)


def read_all(adapter: str, path: str | Path, mapping: dict[str, str], options: dict | None = None) -> dict[str, Any]:
    if adapter not in ADAPTERS:
        raise KeyError(f"unknown adapter {adapter!r}; known: {', '.join(sorted(ADAPTERS))}")
    fn = ADAPTERS[adapter]
    return {pid: fn(path, sel, **(options or {})) for pid, sel in mapping.items()}


__all__ = [
    "ADAPTERS", "IMPORTERS", "ImportedPayload", "import_payload", "normalize_importer_kind",
    "read_all", "read_csv", "read_drawing_review", "read_excel", "read_json", "read_keyvalue",
    "read_model_physics", "read_openfoam", "read_ot_findings", "read_ot_gates",
]
