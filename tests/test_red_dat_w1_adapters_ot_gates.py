"""Regression tests for the OpenTraveler gate importer (``datum.adapters.ot_gates``).

Two correctness guarantees are exercised here:

1. Gate verdict flags arriving as JSON strings (``"false"`` / ``"true"``) must be
   interpreted by their meaning, not by Python truthiness. ``bool("false")`` is
   ``True``, so naive coercion records a failing gate as passing, or silently
   treats an unwaived gate as waived — a false green on the release gate.

2. SQLite provenance must cover WAL sidecars. In WAL mode committed gate results
   can live in ``<db>-wal``; hashing only the main database file means gate flips
   never change the recorded hash, so stale evidence is never flagged.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from datum.adapters import ot_gates
from datum.store import sha256_file


class _FakeStore:
    """Minimal project-store stand-in: resolves source paths under a root."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, src: str) -> Path:
        p = Path(src)
        return p if p.is_absolute() else self.root / p

    def rel(self, path: Path) -> str:
        try:
            return str(Path(path).resolve().relative_to(self.root.resolve()))
        except ValueError:
            return str(path)


def _write_checks_json(tmp_path: Path, checks: list[Any], name: str = "gates.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps({"checks": checks}), encoding="utf-8")
    return path


def _import(tmp_path: Path, source: str, options: dict[str, Any] | None = None):
    store = _FakeStore(tmp_path)
    return ot_gates.import_data(store, source, {}, options or {}, analysis=None)


def _files_by_name(payload) -> dict[str, str]:
    return {Path(name).name: digest for name, digest in payload.files.items()}


# ---------------------------------------------------------------------------
# REM-DAT-0076: string truthiness on ok/waived must not produce false greens
# ---------------------------------------------------------------------------


def test_string_false_ok_is_recorded_as_a_blocking_failure(tmp_path: Path) -> None:
    """A gate exported with ``ok: "false"`` is failing, not passing."""
    _write_checks_json(
        tmp_path,
        [
            {
                "id": "ASM-01",
                "name": "Fastener torque verification",
                "ok": "false",
                "severity": "critical",
                "finding_count": 3,
                "findings": ["loose fastener at station 4"],
                "mode": "block",
                "waived": "false",
            },
            {
                "id": "ASM-02",
                "name": "Wiring clearance",
                "ok": True,
                "severity": "major",
                "finding_count": 0,
                "findings": [],
                "mode": "block",
                "waived": "true",
            },
        ],
    )

    payload = _import(tmp_path, "gates.json")

    assert payload.outputs["ot_asm_gates_blocking_fail"] == 1
    assert payload.outputs["ot_asm_gates_critical_fail"] == 1
    assert payload.outputs["ot_asm_critical_findings"] == 3
    # Only ASM-02 is genuinely waived; ASM-01 must not be swept in.
    assert payload.outputs["ot_asm_waived_gates"] == 1
    assert any("ASM-01" in f["label"] for f in payload.failures)


def test_string_false_waived_does_not_drop_gate_from_blocking(tmp_path: Path) -> None:
    """A gate exported with ``waived: "false"`` is not waived and must block."""
    _write_checks_json(
        tmp_path,
        [
            {
                "id": "ASM-07",
                "name": "Bonding resistance",
                "ok": False,
                "severity": "major",
                "finding_count": 2,
                "findings": ["high resistance on harness ground"],
                "mode": "block",
                "waived": "false",
            },
        ],
    )

    payload = _import(tmp_path, "gates.json")

    assert payload.outputs["ot_asm_gates_blocking_fail"] == 1
    assert payload.outputs["ot_asm_waived_gates"] == 0
    assert any("ASM-07" in f["label"] for f in payload.failures)


def test_tuple_summary_with_string_false_ok_is_blocking(tmp_path: Path) -> None:
    """Tuple-form gate summaries carry the same verdict semantics as dicts."""
    _write_checks_json(tmp_path, [["ASM-09", "false", "critical", 4]])

    payload = _import(tmp_path, "gates.json")

    assert payload.outputs["ot_asm_gates_blocking_fail"] == 1
    assert payload.outputs["ot_asm_gates_critical_fail"] == 1


def test_string_true_flags_are_honored_as_pass_and_waived(tmp_path: Path) -> None:
    """Control: ``"true"`` strings mean passing/waived and must stay green."""
    _write_checks_json(
        tmp_path,
        [
            {
                "id": "ASM-03",
                "name": "Harness routing",
                "ok": "true",
                "severity": "critical",
                "finding_count": 0,
                "findings": [],
                "mode": "block",
                "waived": "false",
            },
            {
                "id": "ASM-04",
                "name": "Label legibility",
                "ok": False,
                "severity": "minor",
                "finding_count": 1,
                "findings": ["faded label"],
                "mode": "warn",
                "waived": "true",
            },
        ],
    )

    payload = _import(tmp_path, "gates.json")

    assert payload.outputs["ot_asm_gates_blocking_fail"] == 0
    assert payload.outputs["ot_asm_waived_gates"] == 1


# ---------------------------------------------------------------------------
# REM-DAT-0077: SQLite provenance must cover WAL sidecars
# ---------------------------------------------------------------------------


def _make_gate_db(path: Path) -> None:
    con = sqlite3.connect(path)
    try:
        con.execute(
            "CREATE TABLE assemblies (id TEXT PRIMARY KEY, root TEXT, status TEXT, data TEXT)"
        )
        data = json.dumps(
            {
                "checks": [
                    {
                        "id": "ASM-01",
                        "name": "Fastener torque verification",
                        "ok": True,
                        "severity": "critical",
                        "finding_count": 0,
                        "findings": [],
                        "mode": "block",
                        "waived": False,
                    }
                ]
            }
        )
        con.execute(
            "INSERT INTO assemblies (id, root, status, data) VALUES (?, ?, ?, ?)",
            ("A-1", "/work/ot", "released", data),
        )
        con.commit()
    finally:
        con.close()


def test_sqlite_provenance_covers_wal_sidecar(tmp_path: Path) -> None:
    """Committed gate results can live in ``<db>-wal``; provenance must hash it."""
    db = tmp_path / "mfgr.sqlite3"
    _make_gate_db(db)
    wal = db.with_name(db.name + "-wal")
    wal.write_bytes(b"wal-frame-v1")

    payload = _import(tmp_path, "mfgr.sqlite3")

    covered = _files_by_name(payload)
    assert db.name in covered
    assert covered[db.name] == sha256_file(db)
    assert wal.name in covered, (
        "WAL sidecar must be part of provenance so gate flips recorded in the "
        "write-ahead log are visible to staleness detection"
    )
    assert covered[wal.name] == sha256_file(wal)


def test_wal_sidecar_change_changes_recorded_hash(tmp_path: Path) -> None:
    """Flipping gates inside the WAL must change the recorded provenance hash."""
    db = tmp_path / "mfgr.sqlite3"
    _make_gate_db(db)
    wal = db.with_name(db.name + "-wal")
    wal.write_bytes(b"wal-frame-v1")

    before = _files_by_name(_import(tmp_path, "mfgr.sqlite3"))
    wal.write_bytes(b"wal-frame-v2-committed-gate-flip")
    after = _files_by_name(_import(tmp_path, "mfgr.sqlite3"))

    assert wal.name in before and wal.name in after
    assert before[wal.name] != after[wal.name], (
        "a WAL-only change must alter the recorded hash so stale evidence is flagged"
    )
    # The main DB file is unchanged, so its hash must stay stable.
    assert before[db.name] == after[db.name] == sha256_file(db)
