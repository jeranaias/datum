"""Output readers: pull values out of files tools already write.

Each adapter is ``read(path, selector, **options) -> value``. ``read_all`` applies an
:class:`~datum.model.OutputReader` mapping ``{parameter_id: selector}``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..plugins import (
    DatumAdapterPlugin,
    DatumImporterPlugin,
    PluginError,
    discover_plugins,
    invoke_adapter_plugin,
    invoke_importer_plugin,
    normalize_plugin_name,
)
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


def discover_plugin_adapters() -> dict[str, DatumAdapterPlugin]:
    """Discover fail-closed external adapter plugins from ``datum.adapters`` and ``datum.plugins``."""
    return discover_plugins(builtin_adapters=ADAPTERS, builtin_importers=IMPORTERS).adapters


def discover_plugin_importers() -> dict[str, DatumImporterPlugin]:
    """Discover fail-closed external verification importer plugins from entry points."""
    return discover_plugins(builtin_adapters=ADAPTERS, builtin_importers=IMPORTERS).importers


def _is_builtin_name(norm: str) -> bool:
    """True for any built-in adapter or importer name; plugins can never claim these, so no discovery."""
    return norm in ADAPTERS or norm in IMPORTERS


def has_importer(kind: str) -> bool:
    """Return True if ``kind`` matches a built-in or discovered plugin verification importer.

    Built-in names answer without discovery, so resolving one never loads third-party code.
    """
    norm = normalize_importer_kind(kind)
    if norm in IMPORTERS:
        return True
    if _is_builtin_name(norm):
        return False
    return norm in discover_plugin_importers()


def import_payload(kind: str, store, source: str | list[str], mapping: dict[str, str] | None = None,
                   options: dict[str, Any] | None = None, analysis=None) -> ImportedPayload:
    norm = normalize_importer_kind(kind)
    if norm in IMPORTERS:
        return IMPORTERS[norm](store, source, mapping or {}, options or {}, analysis)
    if _is_builtin_name(norm):
        raise KeyError(f"{kind!r} is a built-in adapter, not a verification importer; "
                       f"known importers: {', '.join(sorted(IMPORTERS))}")
    report = discover_plugins(builtin_adapters=ADAPTERS, builtin_importers=IMPORTERS)
    if norm in report.importers:
        return invoke_importer_plugin(report.importers[norm], store, source, mapping or {}, options or {}, analysis)
    if norm in report.rejected_importers:
        raise PluginError(f"verification importer {kind!r} unavailable: {report.rejected_importers[norm]}")
    known = ", ".join(sorted([*IMPORTERS, *report.importers])) or "none"
    raise KeyError(f"unknown verification importer {kind!r}; known: {known}")


def read_all(adapter: str, path: str | Path, mapping: dict[str, str], options: dict | None = None) -> dict[str, Any]:
    norm = normalize_plugin_name(adapter)
    if norm in ADAPTERS:
        fn = ADAPTERS[norm]
        return {pid: fn(path, sel, **(options or {})) for pid, sel in mapping.items()}
    if _is_builtin_name(norm):
        raise KeyError(f"{adapter!r} is a built-in verification importer, not an adapter; "
                       f"known adapters: {', '.join(sorted(ADAPTERS))}")
    report = discover_plugins(builtin_adapters=ADAPTERS, builtin_importers=IMPORTERS)
    if norm in report.adapters:
        return invoke_adapter_plugin(report.adapters[norm], path, mapping, dict(options or {}))
    if norm in report.rejected_adapters:
        raise PluginError(f"adapter {adapter!r} unavailable: {report.rejected_adapters[norm]}")
    known = ", ".join(sorted([*ADAPTERS, *report.adapters]))
    raise KeyError(f"unknown adapter {adapter!r}; known: {known}")


__all__ = [
    "ADAPTERS", "DatumAdapterPlugin", "DatumImporterPlugin", "IMPORTERS", "ImportedPayload", "PluginError",
    "discover_plugin_adapters", "discover_plugin_importers", "has_importer", "import_payload",
    "normalize_importer_kind", "read_all", "read_csv", "read_drawing_review", "read_excel", "read_json",
    "read_keyvalue", "read_model_physics", "read_openfoam", "read_ot_findings", "read_ot_gates",
]
