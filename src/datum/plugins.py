"""Apache-2.0 open-core plugin discovery for Datum adapters and verification importers.

Discovery relies exclusively on Python's standard ``importlib.metadata.entry_points`` for the
``datum.adapters`` and ``datum.plugins`` groups. Built-in adapters/importers cannot be shadowed or
overwritten by external plugins, and any failing, malformed, or conflicting plugin entry point fails
closed without breaking core Datum commands.
"""
from __future__ import annotations

import importlib.metadata as _metadata
import inspect
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

from .store import DatumError

if TYPE_CHECKING:
    from .adapters.base import ImportedPayload

ADAPTER_ENTRY_POINT_GROUP = "datum.adapters"
PLUGIN_ENTRY_POINT_GROUP = "datum.plugins"
_SAFE_PLUGIN_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

BUILTIN_ADAPTER_NAMES: frozenset[str] = frozenset({
    "json",
    "csv",
    "excel",
    "openfoam",
    "keyvalue",
    "model_physics",
    "drawing_review",
    "ot_gates",
    "ot_findings",
})

BUILTIN_IMPORTER_NAMES: frozenset[str] = frozenset({
    "model_physics",
    "drawing_review",
    "ot_gates",
    "ot_findings",
})


class PluginError(DatumError):
    """Raised when an external Datum plugin fails to load, violates protocol, or conflicts."""


@runtime_checkable
class DatumAdapterPlugin(Protocol):
    """Runtime-checkable protocol for output adapter plugins."""

    def read_all(
        self,
        path: str | Path,
        mapping: dict[str, str],
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


@runtime_checkable
class DatumImporterPlugin(Protocol):
    """Runtime-checkable protocol for verification importer plugins."""

    def import_payload(
        self,
        store: Any,
        source: str | list[str],
        mapping: dict[str, str] | None = None,
        options: dict[str, Any] | None = None,
        analysis: Any = None,
    ) -> ImportedPayload: ...


def normalize_plugin_name(name: str) -> str:
    return str(name).strip().lower().replace("-", "_")


def _validate_plugin_name(raw_name: str) -> str:
    cleaned = str(raw_name or "").strip()
    if not _SAFE_PLUGIN_NAME_RE.match(cleaned):
        raise PluginError(f"invalid plugin name {raw_name!r}")
    return normalize_plugin_name(cleaned)


class _ScalarAdapterBridge:
    """Adapt a scalar ``read(path, selector, **options)`` callable to ``DatumAdapterPlugin``."""

    def __init__(self, reader: Callable[..., Any]):
        self._reader = reader

    def read(self, path: str | Path, selector: str, **options: Any) -> Any:
        return self._reader(path, selector, **options)

    def read_all(
        self,
        path: str | Path,
        mapping: dict[str, str],
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        opts = dict(options or {})
        return {pid: self._reader(path, sel, **opts) for pid, sel in mapping.items()}


class _MappingCallableBridge:
    """Adapt a callable ``fn(path, mapping, options)`` to ``DatumAdapterPlugin``."""

    def __init__(self, fn: Callable[..., dict[str, Any]]):
        self._fn = fn

    def read_all(
        self,
        path: str | Path,
        mapping: dict[str, str],
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return _call_read_all(self._fn, path, mapping, options)


class _ImporterDataBridge:
    """Adapt an ``import_data(...)`` callable to ``DatumImporterPlugin``."""

    def __init__(self, fn: Callable[..., Any]):
        self._fn = fn

    def import_payload(
        self,
        store: Any,
        source: str | list[str],
        mapping: dict[str, str] | None = None,
        options: dict[str, Any] | None = None,
        analysis: Any = None,
    ) -> ImportedPayload:
        return _call_import_fn(self._fn, store, source, mapping, options, analysis)


def _call_read_all(
    fn: Callable[..., Any],
    path: str | Path,
    mapping: dict[str, str],
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    opts = dict(options or {})
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        res = fn(path, mapping, opts)
    else:
        params = list(sig.parameters.values())
        pos = [p for p in params if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
        if len(pos) >= 3 or has_varargs:
            res = fn(path, mapping, opts)
        elif len(pos) == 2 and has_varkw:
            res = fn(path, mapping, **opts)
        elif len(pos) == 2:
            res = fn(path, mapping)
        else:
            res = fn(path, mapping, opts)
    if not isinstance(res, dict):
        raise PluginError(f"plugin adapter must return a dict payload, got {type(res).__name__}")
    return dict(res)


def _call_import_fn(
    fn: Callable[..., Any],
    store: Any,
    source: str | list[str],
    mapping: dict[str, str] | None = None,
    options: dict[str, Any] | None = None,
    analysis: Any = None,
) -> ImportedPayload:
    from .adapters.base import ImportedPayload

    mp = dict(mapping or {})
    opts = dict(options or {})
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        res = fn(store, source, mp, opts, analysis)
    else:
        params = list(sig.parameters.values())
        pos = [p for p in params if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        kw_names = {p.name for p in params}
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
        first_name = pos[0].name.lower() if pos else ""
        if has_varargs or first_name == "store" or len(pos) >= 4:
            if len(pos) >= 5 or has_varargs:
                res = fn(store, source, mp, opts, analysis)
            elif len(pos) == 4:
                res = fn(store, source, mp, opts)
            else:
                res = fn(store, source, mp, opts, analysis)
        else:
            src_arg: Any = source
            if first_name == "path" and isinstance(source, (str, Path)) and store is not None:
                src_arg = store.path(str(source))
            kwargs: dict[str, Any] = {}
            if "store" in kw_names or has_varkw:
                kwargs["store"] = store
            if "analysis" in kw_names or has_varkw:
                kwargs["analysis"] = analysis
            if len(pos) >= 3:
                res = fn(src_arg, mp, opts, **kwargs)
            elif len(pos) == 2:
                res = fn(src_arg, mp, **kwargs)
            elif len(pos) == 1:
                res = fn(src_arg, **kwargs)
            else:
                res = fn(store, source, mp, opts, analysis)
    if not isinstance(res, ImportedPayload):
        raise PluginError(f"plugin importer must return ImportedPayload, got {type(res).__name__}")
    return res


def invoke_adapter_plugin(
    plugin: DatumAdapterPlugin,
    path: str | Path,
    mapping: dict[str, str],
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Invoke a ``DatumAdapterPlugin`` and verify its return type fail-closed."""
    return _call_read_all(plugin.read_all, path, mapping, options)


def invoke_importer_plugin(
    plugin: DatumImporterPlugin,
    store: Any,
    source: str | list[str],
    mapping: dict[str, str] | None = None,
    options: dict[str, Any] | None = None,
    analysis: Any = None,
) -> ImportedPayload:
    """Invoke a ``DatumImporterPlugin`` and verify its return type fail-closed."""
    return _call_import_fn(plugin.import_payload, store, source, mapping, options, analysis)


def _instantiate_if_zero_arg_type(obj: Any) -> Any:
    if not isinstance(obj, type):
        return obj
    try:
        sig = inspect.signature(obj)
    except (TypeError, ValueError):
        return obj()
    required = [
        p for p in sig.parameters.values()
        if p.default is inspect.Parameter.empty
        and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    ]
    if required:
        raise PluginError(f"plugin class {obj.__name__} requires constructor arguments {[p.name for p in required]}")
    return obj()


def _coerce_adapter(obj: Any) -> DatumAdapterPlugin | None:
    if isinstance(obj, DatumAdapterPlugin) and callable(getattr(obj, "read_all", None)):
        return obj
    read_fn = getattr(obj, "read", None)
    if callable(read_fn):
        return _ScalarAdapterBridge(read_fn)
    if callable(obj) and not isinstance(obj, type):
        try:
            sig = inspect.signature(obj)
        except (TypeError, ValueError):
            return None
        params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(params) < 2:
            return None
        first_name = params[0].name.lower()
        second_name = params[1].name.lower()
        if first_name == "store":
            return None
        if second_name in ("selector", "sel", "field", "key"):
            return _ScalarAdapterBridge(obj)
        if second_name in ("mapping", "selectors", "map"):
            return _MappingCallableBridge(obj)
    return None


def _coerce_importer(obj: Any) -> DatumImporterPlugin | None:
    if isinstance(obj, DatumImporterPlugin) and callable(getattr(obj, "import_payload", None)):
        return obj
    import_data_fn = getattr(obj, "import_data", None)
    if callable(import_data_fn):
        return _ImporterDataBridge(import_data_fn)
    if callable(obj) and not isinstance(obj, type):
        try:
            sig = inspect.signature(obj)
        except (TypeError, ValueError):
            return None
        params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if params and params[0].name.lower() == "store" and len(params) >= 2:
            return _ImporterDataBridge(obj)
    return None


@dataclass
class PluginEntryRecord:
    """Metadata and load status for one discovered entry point."""

    group: str
    name: str
    value: str
    dist: str
    status: Literal["loaded", "error", "rejected"]
    provides_adapters: list[str] = field(default_factory=list)
    provides_importers: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class PluginDiscoveryReport:
    """Aggregated fail-closed discovery result across ``datum.adapters`` and ``datum.plugins``."""

    entries: list[PluginEntryRecord] = field(default_factory=list)
    adapters: dict[str, DatumAdapterPlugin] = field(default_factory=dict)
    importers: dict[str, DatumImporterPlugin] = field(default_factory=dict)
    rejected_adapters: dict[str, str] = field(default_factory=dict)
    rejected_importers: dict[str, str] = field(default_factory=dict)


class PluginRegistry:
    """Registry passed to imperative ``datum.plugins`` entry-point hooks."""

    def __init__(self) -> None:
        self.adapters: dict[str, Any] = {}
        self.importers: dict[str, Any] = {}

    def register_adapter(self, name: str, adapter: Any) -> None:
        self.adapters[name] = adapter

    def register_importer(self, name: str, importer: Any) -> None:
        self.importers[name] = importer


def _select_entry_points(group: str) -> list[Any]:
    try:
        raw = _metadata.entry_points(group=group)
    except TypeError:
        all_eps = _metadata.entry_points()
        if hasattr(all_eps, "select"):
            raw = all_eps.select(group=group)
        elif isinstance(all_eps, Mapping):
            raw = all_eps.get(group, ())
        else:
            raw = [ep for ep in all_eps if getattr(ep, "group", None) == group]
    items = list(raw)
    seen: set[tuple[str, str, str]] = set()
    deduped: list[Any] = []
    for ep in items:
        key = (str(getattr(ep, "group", group) or group), str(getattr(ep, "name", "")), str(getattr(ep, "value", "")))
        if key not in seen:
            seen.add(key)
            deduped.append(ep)
    deduped.sort(key=lambda ep: (str(getattr(ep, "name", "")), str(getattr(ep, "value", ""))))
    return deduped


def _dist_label(ep: Any) -> str:
    dist = getattr(ep, "dist", None)
    if dist is None:
        return "-"
    name = getattr(dist, "name", None)
    version = getattr(dist, "version", None)
    if name and version:
        return f"{name}=={version}"
    return str(name or "-")


def _extract_bundle(obj: Any) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Extract ``(adapters, importers, is_bundle)`` from a ``datum.plugins`` target."""
    if isinstance(obj, Mapping):
        raw_a = obj.get("adapters") or {}
        raw_i = obj.get("importers") or {}
        if not isinstance(raw_a, Mapping) or not isinstance(raw_i, Mapping):
            raise PluginError("plugin mapping must have dict 'adapters'/'importers'")
        return dict(raw_a), dict(raw_i), True

    if any(hasattr(obj, attr) for attr in ("adapters", "importers", "get_adapters", "get_importers")):
        get_a = getattr(obj, "get_adapters", None)
        get_i = getattr(obj, "get_importers", None)
        raw_a = get_a() if callable(get_a) else getattr(obj, "adapters", {}) or {}
        raw_i = get_i() if callable(get_i) else getattr(obj, "importers", {}) or {}
        if not isinstance(raw_a, Mapping) or not isinstance(raw_i, Mapping):
            raise PluginError("plugin bundle 'adapters'/'importers' must be mappings")
        return dict(raw_a), dict(raw_i), True

    return {}, {}, False


def _mark_prior_collision(entries: list[PluginEntryRecord], norm: str, kind_label: str, msg: str) -> None:
    for rec in entries:
        bucket = rec.provides_adapters if kind_label == "adapter" else rec.provides_importers
        if norm in bucket:
            bucket.remove(norm)
            rec.status = "error"
            rec.error = f"{rec.error}; {msg}" if rec.error else msg


def _register_candidates(
    report: PluginDiscoveryReport,
    raw_items: dict[str, Any],
    *,
    kind_label: Literal["adapter", "importer"],
    reserved: Mapping[str, str],
    entry_label: str,
    coerce_fn: Callable[[Any], Any],
    protocol_name: str,
) -> tuple[list[str], list[str], Literal["loaded", "error", "rejected"]]:
    target_map = report.adapters if kind_label == "adapter" else report.importers
    rejected_map = report.rejected_adapters if kind_label == "adapter" else report.rejected_importers
    provided: list[str] = []
    errs: list[str] = []
    worst: Literal["loaded", "error", "rejected"] = "loaded"

    for raw_name, raw_obj in raw_items.items():
        try:
            norm = _validate_plugin_name(raw_name)
        except PluginError as exc:
            errs.append(str(exc))
            worst = "rejected" if worst == "loaded" else worst
            continue
        if norm in reserved:
            errs.append(
                f"plugin {entry_label} cannot register {kind_label} {norm!r}: "
                f"the name is reserved by {reserved[norm]}"
            )
            worst = "rejected" if worst == "loaded" else worst
            continue
        try:
            inst = _instantiate_if_zero_arg_type(raw_obj)
            coerced = coerce_fn(inst)
        except Exception as exc:
            msg = f"{kind_label} {raw_name!r} failed: {type(exc).__name__}: {exc}"
            errs.append(msg)
            rejected_map.setdefault(norm, msg)
            worst = "error"
            continue
        if coerced is None:
            msg = f"{kind_label} {raw_name!r} does not implement {protocol_name}"
            errs.append(msg)
            rejected_map.setdefault(norm, msg)
            worst = "error"
            continue
        if norm in rejected_map:
            errs.append(rejected_map[norm])
            worst = "error"
            continue
        if norm in target_map:
            del target_map[norm]
            msg = f"conflicting plugin {kind_label} registrations for {norm!r}"
            rejected_map[norm] = msg
            _mark_prior_collision(report.entries, norm, kind_label, msg)
            errs.append(msg)
            worst = "error"
            continue
        target_map[norm] = coerced
        provided.append(norm)

    return provided, errs, worst


def _resolve_plugin_group_target(ep_name: str, loaded: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    if callable(loaded) and _coerce_adapter(loaded) is None and _coerce_importer(loaded) is None:
        sig = inspect.signature(loaded)
        pos = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        required_pos = [p for p in pos if p.default is inspect.Parameter.empty]
        if len(required_pos) == 1:
            reg = PluginRegistry()
            loaded(reg)
            return reg.adapters, reg.importers
        if len(required_pos) == 0:
            loaded = _instantiate_if_zero_arg_type(loaded())
        else:
            raise PluginError("plugin callable must accept 0 arguments or a single registry argument")

    raw_adapters, raw_importers, is_bundle = _extract_bundle(loaded)
    if is_bundle:
        return raw_adapters, raw_importers

    a_one = _coerce_adapter(loaded)
    i_one = _coerce_importer(loaded)
    if a_one is None and i_one is None:
        raise PluginError("entry point does not expose adapters, importers, or plugin protocols")
    return ({ep_name: a_one} if a_one is not None else {}), ({ep_name: i_one} if i_one is not None else {})


def _worst_status(a: Literal["loaded", "error", "rejected"], b: Literal["loaded", "error", "rejected"]) -> Literal["loaded", "error", "rejected"]:
    rank = {"loaded": 0, "rejected": 1, "error": 2}
    return a if rank[a] >= rank[b] else b


def _reserved_builtin_names(builtin_adapters: Iterable[str], builtin_importers: Iterable[str]) -> dict[str, str]:
    """Map every normalised built-in adapter or importer name to a description of what owns it.

    The union is reserved for both plugin kinds: an importer named ``json`` would otherwise be
    routed ahead of the built-in json adapter, because readers consult importers first.
    """
    adapters = {normalize_plugin_name(x) for x in builtin_adapters}
    importers = {normalize_plugin_name(x) for x in builtin_importers}
    out: dict[str, str] = {}
    for norm in sorted(adapters | importers):
        owners = [label for label, names in (("adapter", adapters), ("importer", importers)) if norm in names]
        out[norm] = " and ".join(f"built-in {o} {norm!r}" for o in owners)
    return out


def discover_plugins(
    *,
    builtin_adapters: Iterable[str] = BUILTIN_ADAPTER_NAMES,
    builtin_importers: Iterable[str] = BUILTIN_IMPORTER_NAMES,
) -> PluginDiscoveryReport:
    """Discover and validate ``datum.adapters`` and ``datum.plugins`` entry points fail-closed."""
    reserved = _reserved_builtin_names(builtin_adapters, builtin_importers)
    report = PluginDiscoveryReport()

    for ep in _select_entry_points(ADAPTER_ENTRY_POINT_GROUP):
        ep_name = str(getattr(ep, "name", "") or "")
        ep_val = str(getattr(ep, "value", "") or "")
        dist_lbl = _dist_label(ep)
        entry_label = f"entry point {ep_name!r} ({ep_val}, dist {dist_lbl})"
        try:
            loaded = _instantiate_if_zero_arg_type(ep.load())
            a_obj = _coerce_adapter(loaded)
            i_obj = _coerce_importer(loaded)
            if a_obj is None and i_obj is None:
                raise PluginError("entry point does not implement DatumAdapterPlugin or DatumImporterPlugin")
            raw_a = {ep_name: a_obj} if a_obj is not None else {}
            raw_i = {ep_name: i_obj} if i_obj is not None else {}
            prov_a, errs_a, st_a = _register_candidates(
                report, raw_a, kind_label="adapter", reserved=reserved, entry_label=entry_label,
                coerce_fn=_coerce_adapter, protocol_name="DatumAdapterPlugin",
            )
            prov_i, errs_i, st_i = _register_candidates(
                report, raw_i, kind_label="importer", reserved=reserved, entry_label=entry_label,
                coerce_fn=_coerce_importer, protocol_name="DatumImporterPlugin",
            )
            errs = [*errs_a, *errs_i]
            report.entries.append(
                PluginEntryRecord(
                    group=ADAPTER_ENTRY_POINT_GROUP,
                    name=ep_name,
                    value=ep_val,
                    dist=dist_lbl,
                    status=_worst_status(st_a, st_i) if errs else "loaded",
                    provides_adapters=prov_a,
                    provides_importers=prov_i,
                    error="; ".join(errs) if errs else None,
                )
            )
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            try:
                norm = _validate_plugin_name(ep_name)
            except PluginError:
                norm = ""
            if norm and norm not in reserved:
                report.rejected_adapters.setdefault(norm, err_msg)
                report.rejected_importers.setdefault(norm, err_msg)
            report.entries.append(
                PluginEntryRecord(
                    group=ADAPTER_ENTRY_POINT_GROUP,
                    name=ep_name,
                    value=ep_val,
                    dist=dist_lbl,
                    status="error",
                    error=err_msg,
                )
            )

    for ep in _select_entry_points(PLUGIN_ENTRY_POINT_GROUP):
        ep_name = str(getattr(ep, "name", "") or "")
        ep_val = str(getattr(ep, "value", "") or "")
        dist_lbl = _dist_label(ep)
        entry_label = f"entry point {ep_name!r} ({ep_val}, dist {dist_lbl})"
        try:
            loaded = _instantiate_if_zero_arg_type(ep.load())
            raw_a, raw_i = _resolve_plugin_group_target(ep_name, loaded)
            if not raw_a and not raw_i:
                raise PluginError("plugin declared neither adapters nor importers")
            prov_a, errs_a, st_a = _register_candidates(
                report, raw_a, kind_label="adapter", reserved=reserved, entry_label=entry_label,
                coerce_fn=_coerce_adapter, protocol_name="DatumAdapterPlugin",
            )
            prov_i, errs_i, st_i = _register_candidates(
                report, raw_i, kind_label="importer", reserved=reserved, entry_label=entry_label,
                coerce_fn=_coerce_importer, protocol_name="DatumImporterPlugin",
            )
            errs = [*errs_a, *errs_i]
            report.entries.append(
                PluginEntryRecord(
                    group=PLUGIN_ENTRY_POINT_GROUP,
                    name=ep_name,
                    value=ep_val,
                    dist=dist_lbl,
                    status=_worst_status(st_a, st_i) if errs else "loaded",
                    provides_adapters=prov_a,
                    provides_importers=prov_i,
                    error="; ".join(errs) if errs else None,
                )
            )
        except Exception as exc:
            report.entries.append(
                PluginEntryRecord(
                    group=PLUGIN_ENTRY_POINT_GROUP,
                    name=ep_name,
                    value=ep_val,
                    dist=dist_lbl,
                    status="error",
                    error=f"{type(exc).__name__}: {exc}",
                )
            )

    return report


def list_plugin_entry_points() -> list[PluginEntryRecord]:
    """Return discovery records for all ``datum.adapters`` and ``datum.plugins`` entry points."""
    return discover_plugins().entries


__all__ = [
    "ADAPTER_ENTRY_POINT_GROUP",
    "BUILTIN_ADAPTER_NAMES",
    "BUILTIN_IMPORTER_NAMES",
    "DatumAdapterPlugin",
    "DatumImporterPlugin",
    "PLUGIN_ENTRY_POINT_GROUP",
    "PluginDiscoveryReport",
    "PluginEntryRecord",
    "PluginError",
    "PluginRegistry",
    "discover_plugins",
    "invoke_adapter_plugin",
    "invoke_importer_plugin",
    "list_plugin_entry_points",
    "normalize_plugin_name",
]
