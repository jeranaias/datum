"""Verification importer for OpenTraveler assembly release gates (``ASM-01..12``).

Supports all three OpenTraveler output formats:
* Read-only SQLite database (``mfgr.sqlite3`` opened strictly with ``mode=ro`` URI to avoid WAL/lock contention)
* Full check JSON export (``checks[]`` of dicts with ``id, name, ok, severity, findings, finding_count, mode, waived``)
* Tuple summary JSON (``checks[]`` of 4-tuples ``[gate_id, ok, severity, finding_count]``)
"""
from __future__ import annotations

import json
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

from ..store import DatumError, sha256_file
from .base import ImportedPayload

_SQLITE_MAGIC = b"SQLite format 3\x00"


def _is_sqlite(path: Path) -> bool:
    if path.suffix.lower() in (".sqlite", ".sqlite3", ".db"):
        return True
    try:
        with path.open("rb") as f:
            return f.read(16) == _SQLITE_MAGIC
    except OSError:
        return False


def _load_checks_from_sqlite(path: Path, options: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    uri = f"file:{urllib.parse.quote(path.resolve().as_posix(), safe='/:')}?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as e:
        raise DatumError(f"{path}: failed to open SQLite read-only ({e})") from None
    try:
        cols = {row[1] for row in con.execute("PRAGMA table_info(assemblies)").fetchall()}
        if not cols:
            raise DatumError(f"{path}: no 'assemblies' table found")
        order_col = "updated_at DESC" if "updated_at" in cols else "rowid DESC"
        asm_id = options.get("assembly_id")
        root_name = options.get("root")
        if asm_id:
            row = con.execute("SELECT id, root, status, data FROM assemblies WHERE id = ?", (str(asm_id),)).fetchone()
        elif root_name:
            row = con.execute(
                f"SELECT id, root, status, data FROM assemblies WHERE root = ? ORDER BY {order_col} LIMIT 1",
                (str(root_name),),
            ).fetchone()
        else:
            row = con.execute(
                f"SELECT id, root, status, data FROM assemblies ORDER BY {order_col} LIMIT 1"
            ).fetchone()
    except sqlite3.Error as e:
        raise DatumError(f"{path}: SQLite query failed ({e})") from None
    finally:
        con.close()
    if row is None:
        raise DatumError(f"{path}: no matching assembly record found")
    rec_id, rec_root, rec_status, raw_data = row
    try:
        data = json.loads(raw_data)
    except (ValueError, TypeError) as e:
        raise DatumError(f"{path}: invalid JSON in assembly {rec_id!r} ({e})") from None
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
        raise DatumError(f"{path}: assembly {rec_id!r} data is not a dict with a 'checks' list")
    checks = data["checks"]
    return list(checks), f"sqlite assembly {rec_id} (root={rec_root}, status={rec_status})"


_FALSE_TOKENS = {"false", "0", "no", "n", "off", ""}
_TRUE_TOKENS = {"true", "1", "yes", "y", "on"}


def _as_bool(v: Any, default: bool = False) -> bool:
    """Interpret a gate verdict flag by meaning, never by Python truthiness.

    ``bool("false")`` is ``True``, so naive coercion records a failing gate as
    passing or silently treats an unwaived gate as waived. Unrecognized strings
    are refused rather than guessed.
    """
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        token = v.strip().lower()
        if token in _FALSE_TOKENS:
            return False
        if token in _TRUE_TOKENS:
            return True
    raise DatumError(f"ot_gates: unrecognized boolean flag {v!r}")


_VALID_SEVERITIES = {"critical", "major", "minor", "info"}
_VALID_MODES = {"block", "warn"}


def _normalize_check(raw: Any) -> dict[str, Any]:
    if isinstance(raw, (list, tuple)) and len(raw) >= 4:
        gid, ok, severity, count = raw[0], raw[1], raw[2], raw[3]
        sev = str(severity or "major").strip().lower()
        if sev not in _VALID_SEVERITIES:
            raise DatumError(f"ot_gates: unknown severity {severity!r}")
        return {
            "id": str(gid),
            "name": str(gid),
            "ok": _as_bool(ok),
            "severity": sev,
            "finding_count": int(count or 0),
            "findings": [],
            "mode": "block",
            "waived": False,
        }
    if isinstance(raw, dict):
        findings = raw.get("findings") or []
        f_count = raw.get("finding_count")
        if f_count is None:
            f_count = len(findings) if isinstance(findings, list) else 0
        sev = str(raw.get("severity") or "major").strip().lower()
        if sev not in _VALID_SEVERITIES:
            raise DatumError(f"ot_gates: unknown severity {raw.get('severity')!r}")
        mode = str(raw.get("mode") or "block").strip().lower()
        if mode not in _VALID_MODES:
            raise DatumError(f"ot_gates: unknown mode {raw.get('mode')!r}")
        return {
            "id": str(raw.get("id") or ""),
            "name": str(raw.get("name") or raw.get("id") or ""),
            "ok": _as_bool(raw.get("ok", False)),
            "severity": sev,
            "finding_count": int(f_count),
            "findings": list(findings) if isinstance(findings, list) else [],
            "mode": mode,
            "waived": _as_bool(raw.get("waived", False)),
        }
    raise DatumError(f"unsupported check entry in ot_gates: {raw!r}")


def _parse_path(path: Path, options: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    if not path.is_file():
        raise DatumError(f"ot_gates source file not found: {path}")
    if _is_sqlite(path):
        raw_checks, src_note = _load_checks_from_sqlite(path, options)
    else:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise DatumError(f"{path}: invalid JSON ({e})") from None
        if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
            raise DatumError(f"{path}: expected JSON object with a 'checks' list")
        raw_checks = data["checks"]
        src_note = f"json ({path.name})"

    checks = [_normalize_check(c) for c in raw_checks]
    blocking: list[dict[str, Any]] = []
    critical_gates: list[dict[str, Any]] = []
    waived_count = 0
    crit_findings_sum = 0
    total_findings_sum = 0

    for c in checks:
        if c["waived"]:
            waived_count += 1
        is_blocking = (not c["ok"]) and (c["mode"] != "warn") and (not c["waived"]) and (c["severity"] in ("critical", "major"))
        is_critical = (not c["ok"]) and (not c["waived"]) and (c["severity"] == "critical")
        if is_blocking:
            blocking.append(c)
        if is_critical:
            critical_gates.append(c)
            crit_findings_sum += c["finding_count"]
        if (not c["ok"]) and (not c["waived"]):
            total_findings_sum += c["finding_count"]

    blocking.sort(key=lambda c: (0 if c["severity"] == "critical" else 1, -c["finding_count"], c["id"]))
    max_crit_items = int(options.get("max_critical_findings", 10))
    failures: list[dict[str, Any]] = []
    for c in blocking:
        title = f"{c['id']} {c['name']}" if c["name"] and c["name"] != c["id"] else c["id"]
        failures.append({
            "label": f"{title}: {c['finding_count']} finding{'s' if c['finding_count'] != 1 else ''}",
            "value": c["finding_count"],
            "expected": 0,
            "error": f"{c['severity']} (blocking)",
            "unit": "",
            "value_label": "findings",
            "expected_label": "limit",
            "output": "ot_asm_gates_blocking_fail",
        })
    added_crit = 0
    for c in critical_gates:
        if added_crit >= max_crit_items:
            break
        for item in c["findings"]:
            if added_crit >= max_crit_items:
                break
            text = str(item).strip()
            failures.append({
                "label": f"{c['id']}: {text[:120]}",
                "value": 1,
                "expected": 0,
                "error": "critical interference/finding",
                "unit": "",
                "value_label": "found",
                "expected_label": "limit",
                "output": "ot_asm_critical_findings",
            })
            added_crit += 1
    if crit_findings_sum > added_crit:
        remaining = crit_findings_sum - added_crit
        failures.append({
            "label": f"{remaining} more critical findings not enumerated",
            "value": remaining,
            "expected": 0,
            "error": "truncated",
            "unit": "",
            "value_label": "remaining",
            "expected_label": "limit",
            "output": "ot_asm_critical_findings_truncated",
        })

    outputs = {
        "ot_asm_gates_checked": len(checks),
        "ot_asm_gates_blocking_fail": len(blocking),
        "ot_asm_gates_critical_fail": len(critical_gates),
        "ot_asm_critical_findings": crit_findings_sum,
        "ot_asm_total_findings": total_findings_sum,
        "ot_asm_waived_gates": waived_count,
    }
    notes = f"ot_gates ({src_note}): {len(checks)} gates checked, {len(blocking)} blocking fail, {crit_findings_sum} critical findings"
    return outputs, failures, notes


def _remap(metrics: dict[str, Any], failures: list[dict[str, Any]], mapping: dict[str, str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not mapping:
        return metrics, failures
    outputs: dict[str, Any] = {}
    sel_to_param: dict[str, str] = {}
    for pid, sel in mapping.items():
        if sel not in metrics:
            raise KeyError(f"ot_gates metric {sel!r} not available (have: {', '.join(sorted(metrics))})")
        outputs[pid] = metrics[sel]
        sel_to_param[sel] = pid
    out_fails = []
    for f in failures:
        nf = dict(f)
        if nf.get("output") in sel_to_param:
            nf["output"] = sel_to_param[nf["output"]]
        out_fails.append(nf)
    return outputs, out_fails


def _provenance_files(store, path: Path, src: str) -> dict[str, str]:
    """Hash the source plus any existing SQLite WAL/SHM sidecars.

    In WAL mode committed gate results can live in ``<db>-wal``; hashing only the
    main database file means gate flips never change the recorded hash, so stale
    evidence is never flagged. Sidecars are only read, never created.
    """
    files: dict[str, str] = {}
    rel = store.rel(path)
    files[rel] = sha256_file(path)
    for suffix in ("-wal", "-shm"):
        sidecar = path.with_name(path.name + suffix)
        if not sidecar.is_file():
            continue
        try:
            side_rel = store.rel(sidecar)
        except Exception:  # pragma: no cover - store without rel()
            side_rel = sidecar.name
        files[side_rel] = sha256_file(sidecar)
    return files


def import_data(store, source: str | list[str], mapping: dict[str, str], options: dict[str, Any], analysis=None) -> ImportedPayload:
    if isinstance(source, list):
        if not source:
            raise DatumError("ot_gates: empty source list")
        all_outputs: dict[str, Any] = {}
        all_failures: list[dict[str, Any]] = []
        all_files: dict[str, str] = {}
        all_notes: list[str] = []
        for src in source:
            p = store.path(src)
            metrics, failures, notes = _parse_path(p, options)
            outputs, failures = _remap(metrics, failures, mapping)
            for k, v in outputs.items():
                all_outputs[k] = all_outputs.get(k, 0) + v if isinstance(v, (int, float)) else v
            all_failures.extend(failures)
            all_files.update(_provenance_files(store, p, str(src)))
            all_notes.append(notes)
        return ImportedPayload(
            outputs=all_outputs,
            files=all_files,
            failures=all_failures,
            notes="; ".join(all_notes),
        )
    p = store.path(source)
    metrics, failures, notes = _parse_path(p, options)
    outputs, failures = _remap(metrics, failures, mapping)
    return ImportedPayload(
        outputs=outputs,
        files=_provenance_files(store, p, str(source)),
        failures=failures,
        notes=notes,
    )


def read(path: str | Path, selector: str, **options: Any) -> Any:
    metrics, _, _ = _parse_path(Path(path), options)
    if selector not in metrics:
        raise KeyError(f"ot_gates metric {selector!r} not found (have: {', '.join(sorted(metrics))})")
    return metrics[selector]
