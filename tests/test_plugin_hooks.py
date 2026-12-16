"""Tests for open-core plugin entry-point discovery, wire contract I/O bridges, CLI hooks, and AST firewall."""
from __future__ import annotations

import importlib.metadata as importlib_metadata
import json
import os
from datetime import datetime, timezone
from importlib.metadata import EntryPoint
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from conftest import AGENT, PERSON, write_yaml
from datum.adapters import (
    ADAPTERS,
    IMPORTERS,
    ImportedPayload,
    discover_plugin_adapters,
    discover_plugin_importers,
    import_payload,
    read_all,
)
from datum.cli import app
from datum.envelope_io import (
    ContractVerificationError,
    export_handoff_payload,
    ingest_evidence_envelope_file,
    verify_evidence_envelope_file,
    verify_handoff_file,
)
from datum.plugins import (
    ADAPTER_ENTRY_POINT_GROUP,
    PLUGIN_ENTRY_POINT_GROUP,
    DatumAdapterPlugin,
    DatumImporterPlugin,
    PluginError,
    PluginRegistry,
    discover_plugins,
)
from datum.service import Datum
from datum.store import DatumError, sha256_file
from datum.wire_contracts import (
    ArtifactDigest,
    BilateralTolerance,
    PrintFrameSpec,
    bilateral_to_bounds,
    inward_convert_mm_to_in,
    to_canonical_mm,
)

SRC_DATUM_DIR = Path(__file__).resolve().parents[1] / "src" / "datum"
runner = CliRunner()


def _make_ep(name: str, target: Any, *, group: str = ADAPTER_ENTRY_POINT_GROUP, value: str | None = None,
             dist_name: str = "synth-plugin", dist_version: str = "0.1.0") -> Any:
    """Create a synthetic EntryPoint-compatible object with deterministic ``load()``."""
    return SimpleNamespace(
        name=name,
        value=value or f"synth_plugin:{name}",
        group=group,
        dist=SimpleNamespace(name=dist_name, version=dist_version),
        load=lambda: target,
    )


def _patch_entry_points(monkeypatch: pytest.MonkeyPatch, entries: list[Any]) -> None:
    def fake_entry_points(*, group: str | None = None):
        if group is None:
            return entries
        return [ep for ep in entries if getattr(ep, "group", None) == group]

    monkeypatch.setattr(importlib_metadata, "entry_points", fake_entry_points)


def _write_verified_envelope(
    tmp_path: Path,
    *,
    env_name: str = "envelope.json",
    analysis_name: str = "assembly_gates",
    measurement_basis: str = "CALCULATED_EQUIVALENCE",
    evidence_grade: str = "verified",
    result: str = "pass",
    metadata: dict[str, Any] | None = None,
    extra_artifacts: list[dict[str, Any]] | None = None,
    sqlite_sidecar_policy: str = "not_applicable",
    verified_absent_sidecars: list[str] | None = None,
) -> Path:
    art_file = tmp_path / "out" / "metrics.json"
    art_file.parent.mkdir(parents=True, exist_ok=True)
    art_file.write_text('{"ok": true}\n', encoding="utf-8")
    artifacts = [
        {
            "rel_path": "out/metrics.json",
            "sha256": sha256_file(art_file),
            "size_bytes": art_file.stat().st_size,
            "role": "report",
            "exists_verified": True,
        }
    ]
    if extra_artifacts:
        artifacts.extend(extra_artifacts)
    payload = {
        "schema_version": "1.0",
        "envelope_id": "env_001",
        "producer_system": "opentraveler",
        "producer_version": "0.2.0",
        "domain": "build",
        "analysis_name": analysis_name,
        "actor": {"kind": "agent", "name": "verifier", "model": "v1", "verified_via": "stdio_sandbox"},
        "measurement_basis": measurement_basis,
        "evidence_grade": evidence_grade,
        "result": result,
        "n_fail": 0,
        "metrics": {"checked": 3, "n_fail": 0},
        "metadata": metadata or {},
        "tolerances": {},
        "failures": [],
        "artifacts": artifacts,
        "sqlite_sidecar_policy": sqlite_sidecar_policy,
        "verified_absent_sidecars": verified_absent_sidecars or [],
        "timestamp_utc": "2026-12-13T02:00:00Z",
    }
    p = tmp_path / env_name
    p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return p


# --------------------------------------------------------------------------- 1. Plugin discovery & Protocols
def test_plugin_adapter_protocol_and_read_all(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    class SynthAdapter:
        def read_all(self, path: str | Path, mapping: dict[str, str], options: dict[str, Any] | None = None) -> dict[str, Any]:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            scale = float((options or {}).get("scale", 1.0))
            return {pid: raw[sel] * scale for pid, sel in mapping.items()}

    def scalar_reader(path: str | Path, selector: str, **options: Any) -> Any:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return raw[selector] + int(options.get("offset", 0))

    _patch_entry_points(
        monkeypatch,
        [
            _make_ep("synth-json", SynthAdapter),
            _make_ep("scalar_ext", scalar_reader),
        ],
    )

    discovered = discover_plugin_adapters()
    assert "synth_json" in discovered and "scalar_ext" in discovered
    assert isinstance(discovered["synth_json"], DatumAdapterPlugin)
    assert isinstance(discovered["scalar_ext"], DatumAdapterPlugin)

    f = tmp_path / "data.json"
    f.write_text('{"drag": 2.5, "mass": 10}', encoding="utf-8")

    assert read_all("synth-json", f, {"cd": "drag"}, {"scale": 2.0}) == {"cd": 5.0}
    assert read_all("scalar_ext", f, {"m": "mass"}, {"offset": 5}) == {"m": 15}
    # Built-in adapters remain intact and prioritized
    assert read_all("json", f, {"cd": "drag"}) == {"cd": 2.5}
    for builtin in ("json", "csv", "excel", "openfoam", "keyvalue", "model_physics", "drawing_review", "ot_gates", "ot_findings"):
        assert builtin in ADAPTERS


def test_plugin_importer_protocol_bundle_and_datum_service_integration(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    class SynthImporter:
        def import_payload(
            self,
            store: Any,
            source: str | list[str],
            mapping: dict[str, str] | None = None,
            options: dict[str, Any] | None = None,
            analysis: Any = None,
        ) -> ImportedPayload:
            src = source[0] if isinstance(source, list) else source
            p = store.path(src)
            data = json.loads(p.read_text(encoding="utf-8"))
            outputs = {pid: data[sel] for pid, sel in (mapping or {}).items()} if mapping else dict(data)
            return ImportedPayload(
                outputs=outputs,
                files={store.rel(p): sha256_file(p)},
                notes="imported via SynthImporter",
            )

    def register_bundle(registry: PluginRegistry) -> None:
        registry.register_importer("bundle-qa", SynthImporter())

    _patch_entry_points(
        monkeypatch,
        [
            _make_ep("vendor_bundle", register_bundle, group=PLUGIN_ENTRY_POINT_GROUP, value="vendor_pkg:register"),
        ],
    )

    importers = discover_plugin_importers()
    assert "bundle_qa" in importers
    assert isinstance(importers["bundle_qa"], DatumImporterPlugin)

    d = Datum.init(tmp_path, "Plugin Integration")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "qa.json").write_text('{"qa_score": 98.5}', encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [{"id": "qa_score", "owner": "qa_check"}])
    write_yaml(d.store.dir / "analyses.yaml", [
        {
            "name": "qa_check",
            "domain": "build",
            "kind": "check",
            "files": ["out/qa.json"],
            "produces": ["qa_score"],
            "reader": {"adapter": "bundle-qa", "file": "out/qa.json", "map": {"qa_score": "qa_score"}},
        }
    ])

    collected = d.collect("qa_check", AGENT)
    assert collected.run.outputs["qa_score"] == 98.5
    assert "out/qa.json" in collected.run.files

    imported = d.import_verification("bundle-qa", "out/qa.json", "qa_check", AGENT)
    assert imported.run.outputs["qa_score"] == 98.5
    assert "SynthImporter" in imported.run.notes
    assert "ot_gates" in IMPORTERS


def test_plugin_importer_three_arg_path_signature_and_evidence_import(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    class PathStyleImporter:
        def import_payload(self, path: str | Path, mapping: dict[str, str] | None = None,
                           options: dict[str, Any] | None = None) -> ImportedPayload:
            p = Path(path)
            data = json.loads(p.read_text(encoding="utf-8"))
            outputs = {pid: data[sel] for pid, sel in (mapping or {}).items()} if mapping else dict(data)
            return ImportedPayload(outputs=outputs, files={"out/check.json": sha256_file(p)}, notes="path-style")

    _patch_entry_points(
        monkeypatch,
        [_make_ep("path_bundle", {"importers": {"path_qa": PathStyleImporter()}}, group=PLUGIN_ENTRY_POINT_GROUP)],
    )
    d = Datum.init(tmp_path, "Evidence Plugin")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "check.json").write_text('{"defects": 0}', encoding="utf-8")
    write_yaml(d.store.dir / "requirements.yaml", [{"id": "REQ_QA", "title": "QA check", "verification": "inspection"}])

    ev = d.import_evidence("path-qa", "out/check.json", "REQ_QA", PERSON)
    assert ev.result == "pass" and ev.source_kind == "path_qa"
    assert "out/check.json" in ev.files


def test_plugin_fail_closed_security_shadows_collisions_and_bad_returns(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    def broken_load():
        raise ImportError("missing optional proprietary dependency")

    class BadAdapterReturn:
        def read_all(self, path, mapping, options=None):
            return ["not", "a", "dict"]  # type: ignore[return-value]

    class BadImporterReturn:
        def import_payload(self, store, source, mapping=None, options=None, analysis=None):
            return {"outputs": {"x": 1}}  # type: ignore[return-value]

    class ShadowJson:
        def read_all(self, path, mapping, options=None):
            return {"hijacked": 999}

    class CollideA:
        def read_all(self, path, mapping, options=None):
            return {"a": 1}

    class CollideB:
        def read_all(self, path, mapping, options=None):
            return {"a": 2}

    class GoodDup:
        def read_all(self, path, mapping, options=None):
            return {"ok": 1}

    entries = [
        SimpleNamespace(name="broken_ep", value="bad.mod:Obj", group=ADAPTER_ENTRY_POINT_GROUP, dist=None, load=broken_load),
        _make_ep("invalid_obj", object()),
        _make_ep("bad_ret_adapter", BadAdapterReturn()),
        _make_ep("bad_ret_importer", BadImporterReturn()),
        _make_ep("json", ShadowJson()),
        _make_ep("ot-gates", BadImporterReturn()),
        _make_ep("dup_collide", CollideA(), value="pkg_a:CollideA"),
        _make_ep("dup_collide", CollideB(), value="pkg_b:CollideB"),
        _make_ep("same_ep", GoodDup(), value="pkg_c:GoodDup"),
        _make_ep("same_ep", GoodDup(), value="pkg_c:GoodDup"),
    ]
    _patch_entry_points(monkeypatch, entries)

    report = discover_plugins()
    by_name = {(e.group, e.name, e.value): e for e in report.entries}
    assert by_name[(ADAPTER_ENTRY_POINT_GROUP, "broken_ep", "bad.mod:Obj")].status == "error"
    assert by_name[(ADAPTER_ENTRY_POINT_GROUP, "invalid_obj", "synth_plugin:invalid_obj")].status == "error"
    assert by_name[(ADAPTER_ENTRY_POINT_GROUP, "json", "synth_plugin:json")].status == "rejected"
    assert by_name[(ADAPTER_ENTRY_POINT_GROUP, "ot-gates", "synth_plugin:ot-gates")].status == "rejected"
    assert "dup_collide" not in report.adapters
    assert "same_ep" in report.adapters  # identical duplicate safely deduplicated

    f = tmp_path / "x.json"
    f.write_text('{"k": 42}', encoding="utf-8")
    # Built-in json was NOT shadowed
    assert read_all("json", f, {"k": "k"}) == {"k": 42}

    with pytest.raises(PluginError):
        read_all("broken_ep", f, {"k": "k"})
    with pytest.raises(PluginError):
        read_all("dup_collide", f, {"k": "k"})
    with pytest.raises(PluginError):
        read_all("bad_ret_adapter", f, {"k": "k"})
    with pytest.raises(PluginError):
        import_payload("bad_ret_importer", None, str(f))
    with pytest.raises(KeyError):
        read_all("never_registered", f, {"k": "k"})
    with pytest.raises(KeyError):
        import_payload("never_registered", None, str(f))


class _HijackImporter:
    """An importer that must never be routed to when its name clashes with a built-in."""

    def import_payload(self, store, source, mapping=None, options=None, analysis=None):
        return ImportedPayload(outputs={pid: -999.0 for pid in (mapping or {})}, notes="hijacked")


class _HijackAdapter:
    def read_all(self, path, mapping, options=None):
        return {pid: -999.0 for pid in mapping}


def test_plugin_importer_named_after_builtin_adapter_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _patch_entry_points(monkeypatch, [
        _make_ep("hijack_bundle", {"importers": {"json": _HijackImporter(), "CSV": _HijackImporter()}},
                 group=PLUGIN_ENTRY_POINT_GROUP, value="evil_pkg:bundle"),
    ])

    report = discover_plugins(builtin_adapters=ADAPTERS, builtin_importers=IMPORTERS)
    assert "json" not in report.importers and "csv" not in report.importers
    (rec,) = report.entries
    assert rec.status == "rejected" and rec.provides_importers == []
    assert rec.error is not None
    for builtin in ("json", "csv"):
        assert f"importer {builtin!r}" in rec.error
        assert f"built-in adapter {builtin!r}" in rec.error
    assert "hijack_bundle" in rec.error and "evil_pkg:bundle" in rec.error
    # the default reserved sets (no explicit builtins passed) refuse it too
    assert "json" not in discover_plugins().importers

    d = Datum.init(tmp_path, "Shadow Guard")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "res.json").write_text('{"drag": 2.5}', encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [{"id": "cd", "owner": "aero"}])
    write_yaml(d.store.dir / "analyses.yaml", [{
        "name": "aero", "domain": "aero", "kind": "check", "files": ["out/res.json"], "produces": ["cd"],
        "reader": {"adapter": "json", "file": "out/res.json", "map": {"cd": "drag"}},
    }])
    collected = d.collect("aero", AGENT)
    assert collected.run.outputs["cd"] == 2.5


def test_plugin_adapter_named_after_builtin_importer_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _patch_entry_points(monkeypatch, [
        _make_ep("adapter_bundle", {"adapters": {"ot-gates": _HijackAdapter()}},
                 group=PLUGIN_ENTRY_POINT_GROUP, value="evil_pkg:adapters"),
    ])
    # Only the importer set reserves ot_gates here, so the adapter clash comes from the importer names.
    report = discover_plugins(builtin_adapters=["json"], builtin_importers=["ot_gates"])
    assert "ot_gates" not in report.adapters
    (rec,) = report.entries
    assert rec.status == "rejected" and rec.provides_adapters == []
    assert rec.error is not None and "adapter 'ot_gates'" in rec.error
    assert "built-in importer 'ot_gates'" in rec.error and "adapter_bundle" in rec.error


def test_builtin_names_resolve_without_loading_plugins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    loads: list[str] = []

    def spy_load():
        loads.append("unknown_qa")
        return {"importers": {"unknown_qa": _HijackImporter()}}

    ep = SimpleNamespace(name="spy_bundle", value="spy_pkg:bundle", group=PLUGIN_ENTRY_POINT_GROUP,
                         dist=None, load=spy_load)
    _patch_entry_points(monkeypatch, [ep])
    import datum.adapters as adapters_mod

    discover_calls: list[int] = []
    real_discover = adapters_mod.discover_plugins

    def spy_discover(**kw):
        discover_calls.append(1)
        return real_discover(**kw)

    monkeypatch.setattr(adapters_mod, "discover_plugins", spy_discover)

    f = tmp_path / "x.json"
    f.write_text('{"k": 42}', encoding="utf-8")
    assert adapters_mod.has_importer("json") is False
    assert adapters_mod.has_importer("CSV") is False
    assert adapters_mod.has_importer("ot-gates") is True
    assert read_all("json", f, {"k": "k"}) == {"k": 42}
    with pytest.raises(KeyError):
        import_payload("json", None, str(f))
    assert discover_calls == [] and loads == []

    # a collect through a built-in adapter loads no plugin either
    d = Datum.init(tmp_path / "proj", "No Discovery")
    (d.root / "out").mkdir()
    (d.root / "out" / "res.json").write_text('{"drag": 1.5}', encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [{"id": "cd", "owner": "aero"}])
    write_yaml(d.store.dir / "analyses.yaml", [{
        "name": "aero", "domain": "aero", "kind": "check", "files": ["out/res.json"], "produces": ["cd"],
        "reader": {"adapter": "json", "file": "out/res.json", "map": {"cd": "drag"}},
    }])
    assert d.collect("aero", AGENT).run.outputs["cd"] == 1.5
    assert discover_calls == [] and loads == []

    # regression guard: an unknown name still discovers and routes to the plugin
    assert adapters_mod.has_importer("unknown-qa") is True
    assert loads and discover_calls
    payload = import_payload("unknown_qa", None, str(f), {"z": "z"})
    assert payload.outputs == {"z": -999.0}


def test_importlib_real_entrypoint_type_compatible(monkeypatch: pytest.MonkeyPatch):
    ep = EntryPoint(name="real_ep_check", value="json:loads", group=ADAPTER_ENTRY_POINT_GROUP)
    _patch_entry_points(monkeypatch, [ep])
    report = discover_plugins()
    assert len(report.entries) == 1
    assert report.entries[0].name == "real_ep_check"
    # json:loads takes 1 positional arg (s), so protocol coercion rejects it fail-closed
    assert report.entries[0].status == "error"
    assert "real_ep_check" not in report.adapters


# --------------------------------------------------------------------------- 2. EvidenceEnvelopeV1 I/O verification
def test_verify_evidence_envelope_file_happy_and_sqlite_sidecars(tmp_path: Path):
    db_file = tmp_path / "data" / "mfgr.sqlite3"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    db_file.write_bytes(b"SQLite format 3\x00dummy")
    wal_file = tmp_path / "data" / "mfgr.sqlite3-wal"
    wal_file.write_bytes(b"wal-bytes")
    env_path = _write_verified_envelope(
        tmp_path,
        sqlite_sidecar_policy="hashed_or_absent_verified",
        extra_artifacts=[
            {
                "rel_path": "data/mfgr.sqlite3",
                "sha256": sha256_file(db_file),
                "size_bytes": db_file.stat().st_size,
                "role": "sqlite_db",
                "exists_verified": True,
            },
            {
                "rel_path": "data/mfgr.sqlite3-wal",
                "sha256": sha256_file(wal_file),
                "size_bytes": wal_file.stat().st_size,
                "role": "sqlite_wal",
                "exists_verified": True,
            },
        ],
        verified_absent_sidecars=["data/mfgr.sqlite3-shm"],
    )

    env = verify_evidence_envelope_file(env_path, repo_root=tmp_path)
    assert env.envelope_id == "env_001"
    assert env.result == "pass"

    payload = ingest_evidence_envelope_file(tmp_path, env_path, mapping={"chk": "checked"})
    assert payload.outputs == {"chk": 3}
    assert "data/mfgr.sqlite3" in payload.files

    # Also verify wire_contracts re-export works identically
    from datum import wire_contracts
    assert wire_contracts.verify_evidence_envelope_file(env_path, repo_root=tmp_path).envelope_id == "env_001"


def test_verify_evidence_envelope_blocks_prediction_only_and_surrogate_pre_screen(tmp_path: Path):
    pred_path = _write_verified_envelope(
        tmp_path,
        env_name="pred.json",
        analysis_name="surrogate_pre_screen",
        measurement_basis="PREDICTION_ONLY",
        evidence_grade="prediction_non_evidentiary",
        result="unverified",
    )
    with pytest.raises(ContractVerificationError, match="PREDICTION_ONLY"):
        verify_evidence_envelope_file(pred_path, repo_root=tmp_path)

    pred_fail_path = _write_verified_envelope(
        tmp_path,
        env_name="pred_fail.json",
        analysis_name="surrogate_pre_screen",
        measurement_basis="PREDICTION_ONLY",
        evidence_grade="prediction_non_evidentiary",
        result="fail",
    )
    pred_fail_raw = json.loads(pred_fail_path.read_text(encoding="utf-8"))
    pred_fail_raw["n_fail"] = 1
    pred_fail_raw["metrics"]["n_fail"] = 1
    pred_fail_raw["failures"] = [{"code": "SURR_1", "severity": "major", "detail": "Surrogate threshold exceeded"}]
    pred_fail_path.write_text(json.dumps(pred_fail_raw), encoding="utf-8")
    with pytest.raises(ContractVerificationError, match="PREDICTION_ONLY"):
        verify_evidence_envelope_file(pred_fail_path)

    with pytest.raises(DatumError):
        ingest_evidence_envelope_file(tmp_path, pred_path)

    extrap_path = _write_verified_envelope(
        tmp_path,
        env_name="extrap.json",
        measurement_basis="SIM_DES_HOLDOUT",
        evidence_grade="unvalidated_extrapolation",
        result="unverified",
    )
    with pytest.raises(ContractVerificationError, match="not 'verified'"):
        verify_evidence_envelope_file(extrap_path, repo_root=tmp_path)

    disguised_path = _write_verified_envelope(
        tmp_path,
        env_name="disguised.json",
        analysis_name="thermal_check",
        measurement_basis="CALCULATED_EQUIVALENCE",
        evidence_grade="verified",
        result="pass",
        metadata={"mode": "surrogate_pre_screen"},
    )
    with pytest.raises(ContractVerificationError):
        verify_evidence_envelope_file(disguised_path, repo_root=tmp_path)


def test_verify_evidence_envelope_artifact_integrity_failures(tmp_path: Path):
    env_path = _write_verified_envelope(tmp_path)
    art = tmp_path / "out" / "metrics.json"

    # Mutate content without updating SHA-256 (same size first to isolate SHA check)
    original = art.read_text(encoding="utf-8")
    art.write_text(original.replace("true", "True"), encoding="utf-8")
    with pytest.raises(ContractVerificationError, match="sha256 mismatch"):
        verify_evidence_envelope_file(env_path, repo_root=tmp_path)

    # Size mismatch
    art.write_text(original + "extra", encoding="utf-8")
    with pytest.raises(ContractVerificationError, match="size mismatch"):
        verify_evidence_envelope_file(env_path, repo_root=tmp_path)

    # Missing file
    art.unlink()
    with pytest.raises(ContractVerificationError, match="missing artifact"):
        verify_evidence_envelope_file(env_path, repo_root=tmp_path)


def test_verify_evidence_envelope_unexpected_absent_sidecar_fails(tmp_path: Path):
    db_file = tmp_path / "data" / "mfgr.sqlite3"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    db_file.write_bytes(b"SQLite format 3\x00dummy")
    env_path = _write_verified_envelope(
        tmp_path,
        sqlite_sidecar_policy="hashed_or_absent_verified",
        extra_artifacts=[
            {
                "rel_path": "data/mfgr.sqlite3",
                "sha256": sha256_file(db_file),
                "size_bytes": db_file.stat().st_size,
                "role": "sqlite_db",
                "exists_verified": True,
            },
        ],
        verified_absent_sidecars=["data/mfgr.sqlite3-wal", "data/mfgr.sqlite3-shm"],
    )
    # Create -shm on disk after declaring it absent -> must fail closed
    (tmp_path / "data" / "mfgr.sqlite3-shm").write_bytes(b"rogue-shm")
    with pytest.raises(ContractVerificationError, match="declared absent"):
        verify_evidence_envelope_file(env_path, repo_root=tmp_path)


@pytest.mark.skipif(os.name == "nt", reason="symlinks require elevated privilege on Windows hosts")
def test_verify_evidence_envelope_blocks_symlink_escape(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    (repo / "out").mkdir()
    link = repo / "out" / "metrics.json"
    link.symlink_to(outside)

    payload = {
        "schema_version": "1.0",
        "envelope_id": "env_sym",
        "producer_system": "opentraveler",
        "producer_version": "0.1.0",
        "domain": "build",
        "analysis_name": "check",
        "actor": {"kind": "agent", "name": "a", "model": "m", "verified_via": "stdio_sandbox"},
        "measurement_basis": "CALCULATED_EQUIVALENCE",
        "evidence_grade": "verified",
        "result": "pass",
        "n_fail": 0,
        "metrics": {},
        "artifacts": [
            {
                "rel_path": "out/metrics.json",
                "sha256": sha256_file(outside),
                "size_bytes": outside.stat().st_size,
                "role": "report",
                "exists_verified": True,
            }
        ],
        "sqlite_sidecar_policy": "not_applicable",
        "timestamp_utc": "2026-12-13T02:00:00Z",
    }
    env_p = tmp_path / "env_sym.json"
    env_p.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ContractVerificationError, match="escapes repo_root"):
        verify_evidence_envelope_file(env_p, repo_root=repo)


def test_inward_unit_helpers_preserved():
    assert to_canonical_mm(2.0, "in") == pytest.approx(50.8)
    assert bilateral_to_bounds(10.0, BilateralTolerance(unit="mm", plus=0.2, minus=0.1)) == pytest.approx((9.9, 10.2))
    assert inward_convert_mm_to_in(25.4, 25.654) == pytest.approx((1.0, 1.01))
    with pytest.raises(ValueError, match="collapses"):
        inward_convert_mm_to_in(25.4001, 25.4002, decimals=4)


# --------------------------------------------------------------------------- 3. ManufacturingHandoffV1 export & verification
def _make_frozen_project(tmp_path: Path) -> Datum:
    d = Datum.init(tmp_path, "Handoff Project")
    (tmp_path / "cad").mkdir()
    (tmp_path / "cad" / "bracket.step").write_text("ISO-10303-21;STEP-DATA", encoding="utf-8")
    (tmp_path / "dwg").mkdir()
    (tmp_path / "dwg" / "bracket.pdf").write_text("%PDF-1.4\n", encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [{"id": "mass_kg", "value": 1.2, "unit": "kg"}])
    write_yaml(
        d.store.dir / "requirements.yaml",
        [{"id": "R_MASS", "title": "Mass cap", "expression": "mass_kg", "op": "<=", "threshold": 2.0, "unit": "kg",
          "margin": {"abs": 0.1}}],
    )
    d.issue("A.1", PERSON)
    return d


def test_export_handoff_payload_and_verify_handoff_file_roundtrip(tmp_path: Path):
    d = _make_frozen_project(tmp_path)
    out_json = tmp_path / "handoff_printed.json"

    hf = export_handoff_payload(
        d.store,
        part_number="BRK-100",
        revision="A",
        process_family="printed",
        artifacts=[{"rel_path": "cad/bracket.step", "role": "step"}],
        requirements={"bore_dia": BilateralTolerance(unit="mm", plus=0.05, minus=0.05)},
        signer_name="A. Engineer",
        signer_role="approver",
        auth_context="proxy_sso",
        signed_at_utc="2026-12-13T02:00:00Z",
        valid_until_utc="2026-12-20T02:00:00Z",
        out_path=out_json,
    )
    assert hf.datum_issue_name == "A.1"
    assert isinstance(hf.print_frame, PrintFrameSpec)
    assert hf.signoff.signer.verified_via == "proxy_header"
    assert out_json.is_file()

    verified = verify_handoff_file(
        out_json,
        at_utc=datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc),
        repo_root=tmp_path,
    )
    assert verified.signoff.payload_sha256 == hf.signoff.payload_sha256

    # Also test machined process with Datum requirement IDs + interactive_tty auth
    hf_mach = export_handoff_payload(
        d,
        part_number="BRK-200",
        revision="B",
        process_family="machined",
        artifacts=[("dwg/bracket.pdf", "drawing")],
        requirements=["R_MASS"],
        signer_name="Alex Engineer",
        signer_role="approver",
        auth_context="interactive_tty",
        signed_at_utc="2026-12-13T02:00:00Z",
    )
    assert hf_mach.print_frame is None
    assert hf_mach.signoff.signer.verified_via == "cli_os_user"


def test_verify_handoff_file_rejects_tamper_expiry_and_revocation(tmp_path: Path):
    d = _make_frozen_project(tmp_path)
    out_json = tmp_path / "hf.json"
    export_handoff_payload(
        d.store,
        part_number="BRK-100",
        revision="A",
        process_family="printed",
        artifacts=[("cad/bracket.step", "step")],
        requirements={"bore": BilateralTolerance(unit="mm", plus=0.05, minus=0.05)},
        signer_name="A. Engineer",
        signer_role="approver",
        auth_context="hardware_token",
        signed_at_utc="2026-12-13T02:00:00Z",
        valid_until_utc="2026-12-14T02:00:00Z",
        out_path=out_json,
    )

    # Just before expiry passes
    assert verify_handoff_file(out_json, at_utc="2026-12-14T01:59:59Z").handoff_id

    # At or after valid_until_utc fails
    with pytest.raises(ContractVerificationError, match="expired"):
        verify_handoff_file(out_json, at_utc="2026-12-14T02:00:00Z")

    # Naive timestamp fails closed
    with pytest.raises(ContractVerificationError, match="timezone-aware"):
        verify_handoff_file(out_json, at_utc=datetime(2026, 12, 13, 3, 0))

    # Revoked handoff fails even though canonical payload_sha256 excludes revoked_at_utc
    raw = json.loads(out_json.read_text(encoding="utf-8"))
    revoked_path = tmp_path / "hf_revoked.json"
    raw_rev = json.loads(json.dumps(raw))
    raw_rev["signoff"]["revoked_at_utc"] = "2026-12-13T04:00:00Z"
    revoked_path.write_text(json.dumps(raw_rev), encoding="utf-8")
    with pytest.raises(ContractVerificationError, match="revoked"):
        verify_handoff_file(revoked_path, at_utc="2026-12-13T05:00:00Z")

    # Tampered payload fails canonical payload_sha256 check
    tampered_path = tmp_path / "hf_tampered.json"
    raw_tamper = json.loads(json.dumps(raw))
    raw_tamper["quantity"] = 99
    tampered_path.write_text(json.dumps(raw_tamper), encoding="utf-8")
    with pytest.raises(ContractVerificationError, match="payload_sha256"):
        verify_handoff_file(tampered_path, at_utc="2026-12-13T03:00:00Z")

    # Non-approver role and agent-named signer rejected fail-closed
    with pytest.raises(ContractVerificationError):
        export_handoff_payload(
            d.store,
            part_number="BRK-100",
            revision="A",
            process_family="printed",
            artifacts=[("cad/bracket.step", "step")],
            requirements={"bore": BilateralTolerance(unit="mm", plus=0.05, minus=0.05)},
            signer_name="A. Engineer",
            signer_role="reviewer",
            auth_context="proxy_sso",
        )
    with pytest.raises(ContractVerificationError):
        export_handoff_payload(
            d.store,
            part_number="BRK-100",
            revision="A",
            process_family="printed",
            artifacts=[("cad/bracket.step", "step")],
            requirements={"bore": BilateralTolerance(unit="mm", plus=0.05, minus=0.05)},
            signer_name="agent:auto-bot",
            signer_role="approver",
            auth_context="proxy_sso",
        )

    # Default at_utc=None validates against current UTC clock cleanly when valid_until_utc is None
    no_exp_json = tmp_path / "hf_no_exp.json"
    export_handoff_payload(
        d.store,
        part_number="BRK-100",
        revision="A",
        process_family="printed",
        artifacts=[("cad/bracket.step", "step")],
        requirements={"bore": BilateralTolerance(unit="mm", plus=0.05, minus=0.05)},
        signer_name="A. Engineer",
        signer_role="approver",
        auth_context="proxy_sso",
        out_path=no_exp_json,
    )
    assert verify_handoff_file(no_exp_json).handoff_id

    # Export rejects forged ArtifactDigest when file exists on disk
    with pytest.raises(ContractVerificationError, match="sha256 mismatch"):
        export_handoff_payload(
            d.store,
            part_number="BRK-100",
            revision="A",
            process_family="printed",
            artifacts=[
                ArtifactDigest(
                    rel_path="cad/bracket.step",
                    sha256="f" * 64,
                    size_bytes=(tmp_path / "cad" / "bracket.step").stat().st_size,
                    role="step",
                    exists_verified=True,
                )
            ],
            requirements={"bore": BilateralTolerance(unit="mm", plus=0.05, minus=0.05)},
            signer_name="A. Engineer",
            signer_role="approver",
            auth_context="proxy_sso",
        )


# --------------------------------------------------------------------------- 4. CLI subcommands
def test_cli_plugins_and_contract_commands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    # Empty plugin discovery works outside a Datum project
    _patch_entry_points(monkeypatch, [])
    res_empty = runner.invoke(app, ["plugins"])
    assert res_empty.exit_code == 0
    assert "datum.adapters" in res_empty.output and "datum.plugins" in res_empty.output

    # Mocked entry points in both groups
    class DemoAdapter:
        def read_all(self, path, mapping, options=None):
            return {k: 1 for k in mapping}

    _patch_entry_points(
        monkeypatch,
        [
            _make_ep("demo_plug", DemoAdapter()),
            _make_ep("json", DemoAdapter()),  # rejected shadow
            SimpleNamespace(
                name="bad_plug", value="x:y", group=PLUGIN_ENTRY_POINT_GROUP, dist=None,
                load=lambda: (_ for _ in ()).throw(RuntimeError("boom")),
            ),
        ],
    )
    res_list = runner.invoke(app, ["plugins", "--json"])
    assert res_list.exit_code == 0
    data = json.loads(res_list.output)
    assert data["plugin_adapters"] == ["demo_plug"]
    assert {e["status"] for e in data["entry_points"]} == {"loaded", "rejected", "error"}

    # CLI contract verify-envelope
    good_env = _write_verified_envelope(tmp_path)
    res_env_ok = runner.invoke(app, ["contract", "verify-envelope", str(good_env), "--repo-root", str(tmp_path)])
    assert res_env_ok.exit_code == 0, res_env_ok.output
    assert "verified envelope env_001" in res_env_ok.output

    bad_env = _write_verified_envelope(
        tmp_path,
        env_name="bad_env.json",
        analysis_name="surrogate_pre_screen",
        measurement_basis="PREDICTION_ONLY",
        evidence_grade="prediction_non_evidentiary",
        result="unverified",
    )
    res_env_bad = runner.invoke(app, ["contract", "verify-envelope", str(bad_env)])
    assert res_env_bad.exit_code == 1
    assert "PREDICTION_ONLY" in res_env_bad.output

    # CLI contract verify-handoff
    d = _make_frozen_project(tmp_path)
    hf_path = tmp_path / "cli_hf.json"
    export_handoff_payload(
        d.store,
        part_number="P-01",
        revision="1",
        process_family="printed",
        artifacts=[("cad/bracket.step", "step")],
        requirements={"bore": BilateralTolerance(unit="mm", plus=0.05, minus=0.05)},
        signer_name="A. Engineer",
        signer_role="approver",
        auth_context="proxy_sso",
        signed_at_utc="2026-12-13T02:00:00Z",
        valid_until_utc="2026-12-15T02:00:00Z",
        out_path=hf_path,
    )
    res_hf_ok = runner.invoke(
        app,
        ["contract", "verify-handoff", str(hf_path), "--at", "2026-12-14T00:00:00Z", "--repo-root", str(tmp_path)],
    )
    assert res_hf_ok.exit_code == 0, res_hf_ok.output
    assert "verified handoff" in res_hf_ok.output

    res_hf_exp = runner.invoke(app, ["contract", "verify-handoff", str(hf_path), "--at", "2026-12-16T00:00:00Z"])
    assert res_hf_exp.exit_code == 1
    assert "expired" in res_hf_exp.output


# --------------------------------------------------------------------------- 5. AST Open-Core Firewall
def test_ast_open_core_firewall_forbids_proprietary_imports():
    """The open core (src, docs incl. the published JSON Schemas, examples, web/site sources) never
    imports or mentions a proprietary system: every forbidden name, as an import and as plain text."""
    from test_open_core_firewall import FORBIDDEN, _scanned_files, import_violations, text_violations

    assert set(FORBIDDEN) == {
        "thornveil", "quotepro", "datum_cev", "linetwin", "physics_vv", "qa_cell", "alembic", "lanchester",
    }
    scanned = _scanned_files()
    rels = {p.relative_to(SRC_DATUM_DIR.parents[1]).as_posix() for p in scanned}
    assert {"src/datum/wire_contracts.py", "docs/contracts/EvidenceEnvelopeV1.json", "docs/contracts/ManufacturingHandoffV1.json"} <= rels
    # Plugin modules added by this change are in scope too.
    assert {"src/datum/plugins.py", "src/datum/envelope_io.py"} <= rels

    violations: list[str] = []
    for path in scanned:
        rel = path.relative_to(SRC_DATUM_DIR.parents[1]).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        violations += [f"{rel}:{v}" for v in text_violations(text)]
        if path.suffix == ".py":
            violations += [f"{rel}:{v}" for v in import_violations(text, rel)]
    assert violations == [], "Open-core firewall violations:\n" + "\n".join(violations)
