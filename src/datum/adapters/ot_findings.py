"""Verification importer for heterogeneous shop-floor / manufacturing review CSV findings.

Handles multiple CSV column dialects seamlessly across single files, directories, lists, or globs:
* Finding ID: ``finding_id`` or ``id``
* Item / part number: ``part_number`` and/or ``item_id``
* Scope: explicit ``scope`` column, ``item_verdict == "SYSTEMIC"``, or ``SYS-`` / ``F-SYS-`` / ``ALL-`` prefixes
* Summary: ``what_is_wrong``, ``summary``, or ``description``
* Target: ``where_fix_belongs``, ``fix_target``, or ``fix_file_or_function``
"""
from __future__ import annotations

import csv
import glob as _glob
import os
import re
from pathlib import Path
from typing import Any

from ..store import DatumError, sha256_file
from .base import ImportedPayload

_HAS_GLOB = re.compile(r"[*?\[\]]")


def _as_bool(v: Any, default: bool = True) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() not in ("false", "0", "no", "off", "")


def _load_bom_parts(path: Path) -> set[str]:
    if not path.is_file():
        raise DatumError(f"issued_bom file not found: {path}")
    parts: set[str] = set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        for row in rd:
            for col in ("part_number", "Part Number", "part_no", "item_id", "pn", "PN"):
                val = (row.get(col) or "").strip()
                if val:
                    parts.add(val.upper())
                    break
    return parts


def _resolve_sources(store, source: str | list[str], analysis=None) -> list[tuple[str, Path]]:
    raw_list = list(source) if isinstance(source, list) else [source]
    if analysis is not None and getattr(analysis, "files_glob", None):
        # If the configured reader file is empty or matches a glob, expand analysis globs too
        if not raw_list or all(not s for s in raw_list):
            raw_list = list(analysis.files_glob)
    found: dict[str, Path] = {}
    for raw in raw_list:
        s = str(raw).replace("\\", "/").strip()
        if not s:
            continue
        if _HAS_GLOB.search(s):
            if store is not None:
                for rel in store.expand_globs([s]):
                    found[rel] = store.path(rel)
            else:
                for m in sorted(_glob.glob(s, recursive=True)):
                    mp = Path(m)
                    if mp.is_file():
                        found[mp.as_posix()] = mp
        else:
            p = store.path(s) if store is not None else Path(s)
            if p.is_dir():
                for child in sorted(p.rglob("*.csv")):
                    if child.is_file():
                        if store is not None:
                            try:
                                rel = os.path.relpath(child.resolve(), store.root).replace("\\", "/")
                            except ValueError:
                                rel = child.resolve().as_posix()
                        else:
                            rel = child.as_posix()
                        found[rel] = child
            elif p.is_file():
                rel = store.rel(p) if store is not None else p.as_posix()
                found[rel] = p
            else:
                raise DatumError(f"ot_findings source not found: {raw}")
    if not found:
        raise DatumError(f"ot_findings matched no CSV files for {source!r}")
    return sorted(found.items(), key=lambda kv: kv[0])


_CRITICAL_SEVS = {
    "critical", "crit", "blocker", "fatal", "sev1", "sev-1", "s1", "p0", "p1", "high", "urgent", "emergency",
}
_MAJOR_SEVS = {"major", "maj", "sev2", "sev-2", "s2", "p2", "medium", "med", "moderate", "warn", "warning"}
_MINOR_SEVS = {"minor", "min", "low", "sev3", "sev-3", "sev4", "s3", "s4", "p3", "p4", "info", "informational", "note", "notes", "trivial", "cosmetic"}


def _cell_text(val: Any) -> str:
    """Coerces scalar or DictReader overflow list cells cleanly to text without AttributeError."""
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, (list, tuple)):
        return ",".join(str(x).strip() for x in val if x is not None and str(x).strip()).strip()
    return str(val).strip()


def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    if None in row and _cell_text(row[None]):
        raise DatumError(f"ragged CSV row has unexpected overflow columns: {row[None]!r}")
    # Lowercase lookup helper while keeping original keys accessible
    low = {_cell_text(k).lower(): _cell_text(v) for k, v in row.items() if k is not None}
    fid = low.get("finding_id") or low.get("id") or "FINDING"
    item_id = low.get("item_id") or ""
    part_number = low.get("part_number") or low.get("pn") or ""
    display_item = item_id or part_number or "unknown"

    scope_raw = low.get("scope", "").upper()
    verdict_raw = (low.get("item_verdict") or low.get("verdict") or "").upper()
    fid_u = fid.upper()
    item_u = display_item.upper()
    if scope_raw in ("SYSTEMIC", "ITEM"):
        scope = scope_raw
    elif verdict_raw == "SYSTEMIC" or fid_u.startswith(("SYS-", "F-SYS-")) or item_u.startswith(("ALL-", "SYSTEMIC")):
        scope = "SYSTEMIC"
    else:
        scope = "ITEM"

    sev_raw = (low.get("severity") or "").strip().lower()
    if sev_raw in _CRITICAL_SEVS or "crit" in sev_raw:
        sev = "critical"
    elif sev_raw in _MAJOR_SEVS or "maj" in sev_raw:
        sev = "major"
    elif not sev_raw or sev_raw in _MINOR_SEVS:
        # A blank cell or a CSV without a severity column defaults to minor (original behaviour);
        # only a non-blank value nobody recognises is refused.
        sev = "minor"
    else:
        raise DatumError(f"unrecognized finding severity {sev_raw!r} for finding {fid!r}")

    category = low.get("category") or ""
    summary = low.get("what_is_wrong") or low.get("summary") or low.get("description") or ""
    fix = low.get("fix") or ""
    target = low.get("where_fix_belongs") or low.get("fix_target") or low.get("fix_file_or_function") or ""

    # Candidate part numbers for BOM matching
    candidates: set[str] = set()
    for raw_field in (item_id, part_number):
        if not raw_field:
            continue
        candidates.add(raw_field.strip().upper())
        for tok in re.split(r"[;,|\s]+", raw_field):
            t = tok.strip("()[] ").upper()
            if t:
                candidates.add(t)

    return {
        "finding_id": fid,
        "item_id": display_item,
        "candidates": candidates,
        "scope": scope,
        "severity": sev,
        "category": category,
        "summary": summary,
        "fix": fix,
        "target": target,
    }


def _parse_files(sources: list[tuple[str, Path]], store, options: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, str], str]:
    hashed: dict[str, str] = {}
    bom_parts: set[str] | None = None
    bom_opt = options.get("issued_bom")
    if bom_opt:
        bom_str = str(bom_opt).replace("\\", "/").strip()
        bom_path = store.path(bom_str) if store is not None else Path(bom_str)
        bom_parts = _load_bom_parts(bom_path)
        bom_rel = (store.rel(bom_path) if Path(bom_str).is_absolute() else bom_str) if store is not None else bom_path.as_posix()
        hashed[bom_rel] = sha256_file(bom_path)

    include_systemic = _as_bool(options.get("include_systemic", True), True)
    try:
        max_failures = int(options.get("max_failures", 30))
    except (TypeError, ValueError) as exc:
        raise DatumError(f"invalid max_failures: {options.get('max_failures')!r}") from exc
    max_failures = max(0, max_failures)

    rows: list[dict[str, Any]] = []
    for rel, path in sources:
        hashed[rel] = sha256_file(path)
        with path.open(encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            if not rd.fieldnames:
                continue
            for raw in rd:
                if not any(_cell_text(v) for v in raw.values()):
                    continue
                rows.append(_normalize_row(raw))

    item_crit_rows: list[dict[str, Any]] = []
    sys_crit_rows: list[dict[str, Any]] = []
    unattributed_crit_rows: list[dict[str, Any]] = []
    major_cnt = 0
    minor_cnt = 0

    for r in rows:
        if r["severity"] == "major":
            major_cnt += 1
        elif r["severity"] == "minor":
            minor_cnt += 1
        elif r["severity"] == "critical":
            if r["scope"] == "SYSTEMIC":
                sys_crit_rows.append(r)
            else:
                if bom_parts is None:
                    item_crit_rows.append(r)
                elif not r["candidates"]:
                    unattributed_crit_rows.append(r)
                elif bool(r["candidates"] & bom_parts):
                    item_crit_rows.append(r)

    issued_crit_rows = (sys_crit_rows if include_systemic else []) + item_crit_rows + unattributed_crit_rows
    failures: list[dict[str, Any]] = []
    for r in issued_crit_rows[:max_failures]:
        cat = f" {r['category']}" if r["category"] else ""
        failures.append({
            "label": f"{r['finding_id']} [{r['item_id']}]{cat}",
            "value": "critical",
            "expected": "resolved",
            "error": r["summary"][:120],
            "unit": "",
            "value_label": "severity",
            "expected_label": "required",
            "output": "ot_findings_issued_critical",
        })

    outputs = {
        "ot_findings_issued_critical": len(issued_crit_rows),
        "ot_findings_item_critical": len(item_crit_rows),
        "ot_findings_systemic_critical": len(sys_crit_rows),
        "ot_findings_unattributed_critical": len(unattributed_crit_rows),
        "ot_findings_major": major_cnt,
        "ot_findings_minor": minor_cnt,
        "ot_findings_total": len(rows),
    }
    issued_sys = len(sys_crit_rows) if include_systemic else 0
    notes = (
        f"ot_findings ({len(sources)} CSVs): {len(rows)} total, "
        f"{len(issued_crit_rows)} issued critical ({len(item_crit_rows)} item + {issued_sys} systemic), "
        f"{major_cnt} major, {minor_cnt} minor"
    )
    return outputs, failures, hashed, notes


def _remap(metrics: dict[str, Any], failures: list[dict[str, Any]], mapping: dict[str, str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not mapping:
        return metrics, failures
    outputs: dict[str, Any] = {}
    sel_to_param: dict[str, str] = {}
    for pid, sel in mapping.items():
        if sel not in metrics:
            raise KeyError(f"ot_findings metric {sel!r} not available (have: {', '.join(sorted(metrics))})")
        outputs[pid] = metrics[sel]
        sel_to_param[sel] = pid
    out_fails = []
    for f in failures:
        nf = dict(f)
        if nf.get("output") in sel_to_param:
            nf["output"] = sel_to_param[nf["output"]]
        out_fails.append(nf)
    return outputs, out_fails


def import_data(store, source: str | list[str], mapping: dict[str, str], options: dict[str, Any], analysis=None) -> ImportedPayload:
    sources = _resolve_sources(store, source, analysis)
    metrics, failures, hashed, notes = _parse_files(sources, store, options)
    outputs, failures = _remap(metrics, failures, mapping)
    return ImportedPayload(outputs=outputs, files=hashed, failures=failures, notes=notes)


def read(path: str | Path, selector: str, store=None, **options: Any) -> Any:
    sources = _resolve_sources(store, str(path), None)
    metrics, _, _, _ = _parse_files(sources, store, options)
    if selector not in metrics:
        raise KeyError(f"ot_findings metric {selector!r} not found (have: {', '.join(sorted(metrics))})")
    return metrics[selector]
