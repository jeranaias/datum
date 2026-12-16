"""Output readers: pull values out of files tools already write.

Each adapter is ``read(path, selector, **options) -> value``. ``read_all`` applies an
:class:`~datum.model.OutputReader` mapping ``{parameter_id: selector}``.
"""
from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import Any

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
from .drawing_review import _parse_path as _parse_drawing_review_path
from .drawing_review import import_data as import_drawing_review
from .drawing_review import read as read_drawing_review
from .excel import read as read_excel
from .jsonpath import _load_bounded_json, dig
from .jsonpath import read as read_json
from .keyvalue import read as read_keyvalue
from .model_physics import _parse_path as _parse_model_physics_path
from .model_physics import import_data as import_model_physics
from .model_physics import read as read_model_physics
from .openfoam import read as read_openfoam
from .ot_findings import import_data as import_ot_findings
from .ot_findings import read as read_ot_findings
from .ot_gates import import_data as import_ot_gates
from .ot_gates import read as read_ot_gates
from ..store import DatumError

ADAPTERS = MappingProxyType({
    "json": read_json,
    "csv": read_csv,
    "excel": read_excel,
    "openfoam": read_openfoam,
    "keyvalue": read_keyvalue,
    "model_physics": read_model_physics,
    "drawing_review": read_drawing_review,
    "ot_gates": read_ot_gates,
    "ot_findings": read_ot_findings,
})

IMPORTERS = MappingProxyType({
    "model_physics": import_model_physics,
    "drawing_review": import_drawing_review,
    "ot_gates": import_ot_gates,
    "ot_findings": import_ot_findings,
})


def normalize_importer_kind(kind: Any) -> str:
    if not isinstance(kind, str):
        kind = "" if kind is None else str(kind)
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


def _read_with_single_pass_cache(norm: str, path: str | Path, mapping: dict[str, str], opts: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    cached_doc: Any = None
    cached_metrics: dict[str, Any] | None = None
    if norm == "json":
        cached_doc = _load_bounded_json(path, **opts)
    elif norm == "model_physics":
        cached_metrics, _, _ = _parse_model_physics_path(Path(path), opts)
    elif norm == "drawing_review":
        cached_metrics, _, _ = _parse_drawing_review_path(Path(path), opts)

    fn = ADAPTERS[norm]
    for pid, sel in mapping.items():
        try:
            if norm == "json":
                out[pid] = dig(cached_doc, sel)
            elif cached_metrics is not None:
                if sel not in cached_metrics:
                    raise DatumError(
                        f"{norm} metric {sel!r} not available (have: {', '.join(sorted(cached_metrics))})"
                    )
                out[pid] = cached_metrics[sel]
            else:
                out[pid] = fn(path, sel, **opts)
        except Exception as exc:
            msg = f"adapter {norm} selector {sel!r} for parameter {pid!r}: {exc}"
            try:
                raise type(exc)(msg) from exc
            except TypeError:
                raise DatumError(msg) from exc
    return out


def read_all(adapter: str, path: str | Path, mapping: dict[str, str], options: dict | None = None) -> dict[str, Any]:
    norm = normalize_plugin_name(adapter)
    opts = dict(options or {})
    if norm in ADAPTERS:
        return _read_with_single_pass_cache(norm, path, mapping, opts)
    if _is_builtin_name(norm):
        raise KeyError(f"{adapter!r} is a built-in verification importer, not an adapter; "
                       f"known adapters: {', '.join(sorted(ADAPTERS))}")
    report = discover_plugins(builtin_adapters=ADAPTERS, builtin_importers=IMPORTERS)
    if norm in report.adapters:
        return invoke_adapter_plugin(report.adapters[norm], path, mapping, opts)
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
