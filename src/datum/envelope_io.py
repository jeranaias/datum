"""Apache-2.0 open-core file I/O, verification, and handoff export helpers for Datum wire contracts."""
from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import AwareDatetime, TypeAdapter, ValidationError

from .adapters.base import ImportedPayload
from .store import DatumError, Store, sha256_file
from .wire_contracts import (
    SHA256_RE,
    ArtifactDigest,
    EvidenceEnvelopeV1,
    HumanSignoffBinding,
    ManufacturingHandoffV1,
    PersonActor,
    PrintFrameSpec,
    SymmetricTolerance,
    TextTolerance,
    ToleranceBand,
    TolUnit,
    is_surrogate_pre_screen,
)

_AWARE_DT_ADAPTER = TypeAdapter(AwareDatetime)
_TOLERANCE_ADAPTER = TypeAdapter(ToleranceBand)
_VALID_TOL_UNITS: frozenset[str] = frozenset(TolUnit.__args__)  # type: ignore[attr-defined]
_BAD_TOKEN_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")
_REPORT_LIKE_ROLES = frozenset({"output", "report", "drawing", "step", "3mf"})


class ContractVerificationError(DatumError, ValueError):
    """Raised when an open wire contract file fails schema, hash, temporal, or policy verification."""


def _read_json_object(path: str | os.PathLike, label: str) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise ContractVerificationError(f"{label} file not found: {p}")
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ContractVerificationError(f"cannot read {label} file {p}: {exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ContractVerificationError(f"{p}: invalid JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ContractVerificationError(f"{p}: expected a JSON object, got {type(data).__name__}")
    return data


def _parse_aware_utc(val: datetime | str, *, field_name: str = "timestamp") -> datetime:
    if isinstance(val, datetime):
        if val.tzinfo is None or val.utcoffset() is None:
            raise ContractVerificationError(f"{field_name} must be timezone-aware")
        return val.astimezone(timezone.utc)
    if isinstance(val, str):
        try:
            dt = _AWARE_DT_ADAPTER.validate_python(val)
        except ValidationError as exc:
            raise ContractVerificationError(f"invalid timezone-aware {field_name} {val!r}: {exc}") from exc
        return dt.astimezone(timezone.utc)
    raise ContractVerificationError(f"invalid {field_name} type {type(val).__name__}")


def _resolve_safe_repo_path(repo_root: Path, rel_path: str) -> Path:
    root_resolved = repo_root.resolve()
    rel = PurePosixPath(rel_path)
    if rel.is_absolute() or ".." in rel.parts or "." in rel.parts:
        raise ContractVerificationError(f"unsafe relative path in contract: {rel_path!r}")
    candidate = root_resolved.joinpath(*rel.parts)
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise ContractVerificationError(f"cannot resolve artifact path {rel_path!r}: {exc}") from exc
    if not resolved.is_relative_to(root_resolved):
        raise ContractVerificationError(f"artifact path escapes repo_root: {rel_path!r}")
    return resolved


def _verify_artifacts_on_disk(
    artifacts: Sequence[ArtifactDigest],
    repo_root: Path,
    verified_absent_sidecars: Sequence[str] = (),
) -> None:
    if not repo_root.is_dir():
        raise ContractVerificationError(f"repo_root does not exist or is not a directory: {repo_root}")
    for art in artifacts:
        target = _resolve_safe_repo_path(repo_root, art.rel_path)
        if not target.is_file():
            raise ContractVerificationError(f"missing artifact on disk: {art.rel_path}")
        actual_size = target.stat().st_size
        if actual_size != art.size_bytes:
            raise ContractVerificationError(
                f"artifact size mismatch for {art.rel_path}: expected {art.size_bytes}, got {actual_size}"
            )
        actual_sha = sha256_file(target)
        if actual_sha.lower() != art.sha256.lower():
            raise ContractVerificationError(
                f"artifact sha256 mismatch for {art.rel_path}: expected {art.sha256}, got {actual_sha}"
            )
    for sidecar_rel in verified_absent_sidecars:
        sidecar = _resolve_safe_repo_path(repo_root, sidecar_rel)
        if sidecar.exists():
            raise ContractVerificationError(f"SQLite sidecar declared absent exists on disk: {sidecar_rel}")


def verify_evidence_envelope_file(
    path: str | os.PathLike,
    *,
    repo_root: str | os.PathLike | None = None,
    require_verified: bool = True,
) -> EvidenceEnvelopeV1:
    """Load and strictly verify an ``EvidenceEnvelopeV1`` JSON file.

    Blocks ``PREDICTION_ONLY`` / ``surrogate_pre_screen`` envelopes from passing as verified
    evidence, and verifies every ``ArtifactDigest`` (and absent SQLite sidecar) on disk when
    ``repo_root`` is provided.
    """
    data = _read_json_object(path, "EvidenceEnvelopeV1")
    try:
        env = EvidenceEnvelopeV1.model_validate(data)
    except ValidationError as exc:
        raise ContractVerificationError(f"invalid EvidenceEnvelopeV1: {exc}") from exc

    if require_verified:
        if (
            is_surrogate_pre_screen(env.analysis_name, env.metadata)
            or env.measurement_basis == "PREDICTION_ONLY"
            or env.evidence_grade == "prediction_non_evidentiary"
        ):
            raise ContractVerificationError(
                "PREDICTION_ONLY / surrogate_pre_screen envelopes cannot be used as verified evidence"
            )
        if env.evidence_grade != "verified":
            raise ContractVerificationError(
                f"envelope evidence_grade={env.evidence_grade!r} is not 'verified'"
            )
        if env.result == "unverified":
            raise ContractVerificationError("envelope with result='unverified' cannot pass verified evidence check")

    if repo_root is not None:
        _verify_artifacts_on_disk(env.artifacts, Path(repo_root), env.verified_absent_sidecars)

    return env


def envelope_to_imported_payload(
    env: EvidenceEnvelopeV1,
    *,
    mapping: Mapping[str, str] | None = None,
) -> ImportedPayload:
    """Convert a verified ``EvidenceEnvelopeV1`` into a Datum ``ImportedPayload``."""
    if mapping:
        outputs: dict[str, Any] = {}
        sel_to_pid: dict[str, str] = {}
        for pid, sel in mapping.items():
            if sel not in env.metrics:
                raise KeyError(f"envelope metric {sel!r} not found (have: {', '.join(sorted(env.metrics))})")
            outputs[pid] = env.metrics[sel]
            sel_to_pid[sel] = pid
    else:
        outputs = dict(env.metrics)
        sel_to_pid = {}

    files = {a.rel_path: a.sha256 for a in env.artifacts}
    artefacts = {a.rel_path: a.sha256 for a in env.artifacts if a.role in _REPORT_LIKE_ROLES}
    failures: list[dict[str, Any]] = []
    for f in env.failures:
        out_name = sel_to_pid.get(f.metric_name, f.metric_name) if f.metric_name else None
        failures.append({
            "label": f"{f.code}: {f.detail}",
            "value": f.observed,
            "expected": f.expected,
            "error": f.severity,
            "output": out_name,
        })
    notes = (
        f"envelope {env.envelope_id} ({env.producer_system} {env.producer_version}, "
        f"{env.measurement_basis}, {env.evidence_grade}): {env.result}"
    )
    return ImportedPayload(outputs=outputs, files=files, artefacts=artefacts, failures=failures, notes=notes)


def ingest_evidence_envelope_file(
    store: Store | Any,
    path: str | os.PathLike,
    *,
    mapping: Mapping[str, str] | None = None,
    verify_artifacts: bool = True,
) -> ImportedPayload:
    """Verify an ``EvidenceEnvelopeV1`` JSON file and convert it to ``ImportedPayload`` for Datum."""
    st = _coerce_store(store) if store is not None else None
    src = st.path(str(path)) if (st is not None and not Path(path).is_absolute()) else Path(path)
    repo_root = st.root if (st is not None and verify_artifacts) else None
    env = verify_evidence_envelope_file(src, repo_root=repo_root, require_verified=True)
    return envelope_to_imported_payload(env, mapping=mapping)


def _coerce_store(datum_store: Any) -> Store:
    if isinstance(datum_store, Store):
        return datum_store
    inner = getattr(datum_store, "store", None)
    if isinstance(inner, Store):
        return inner
    if isinstance(datum_store, (str, os.PathLike)):
        return Store(datum_store)
    raise ContractVerificationError("datum_store must be a Store, Datum instance, or project root path")


def _sanitize_token(raw: str, fallback: str = "hf_handoff") -> str:
    cleaned = _BAD_TOKEN_CHARS_RE.sub("_", raw).strip("_")
    return (cleaned or fallback)[:64]


def _resolve_handoff_artifacts(
    store: Store,
    artifacts: Sequence[ArtifactDigest | Mapping[str, Any] | tuple[str, str]],
    *,
    verify_artifacts: bool,
) -> list[ArtifactDigest]:
    if not artifacts:
        raise ContractVerificationError("ManufacturingHandoffV1 requires at least one artifact")
    resolved: list[ArtifactDigest] = []
    for item in artifacts:
        if isinstance(item, ArtifactDigest):
            art = item
            check_disk = verify_artifacts or _resolve_safe_repo_path(store.root, art.rel_path).exists()
        elif isinstance(item, tuple) and len(item) == 2:
            rel_path, role = str(item[0]), str(item[1])
            art = _hash_artifact_from_store(store, rel_path, role)
            check_disk = False
        elif isinstance(item, Mapping):
            rel_path = str(item.get("rel_path") or "")
            role = str(item.get("role") or "")
            if item.get("sha256") is not None and item.get("size_bytes") is not None:
                try:
                    art = ArtifactDigest.model_validate(dict(item))
                except ValidationError as exc:
                    raise ContractVerificationError(f"invalid ArtifactDigest: {exc}") from exc
                check_disk = verify_artifacts or _resolve_safe_repo_path(store.root, art.rel_path).exists()
            else:
                art = _hash_artifact_from_store(store, rel_path, role)
                check_disk = False
        else:
            raise ContractVerificationError(f"unsupported artifact specification: {item!r}")

        if check_disk:
            _verify_artifacts_on_disk([art], store.root)
        resolved.append(art)
    return resolved


def _hash_artifact_from_store(store: Store, rel_path: str, role: str) -> ArtifactDigest:
    try:
        probe = ArtifactDigest.model_validate({
            "rel_path": rel_path,
            "sha256": "0" * 64,
            "size_bytes": 0,
            "role": role,
            "exists_verified": True,
        })
    except ValidationError as exc:
        raise ContractVerificationError(f"invalid artifact spec ({rel_path!r}, {role!r}): {exc}") from exc
    target = _resolve_safe_repo_path(store.root, probe.rel_path)
    if not target.is_file():
        raise ContractVerificationError(f"missing artifact on disk under {store.root}: {probe.rel_path}")
    return ArtifactDigest(
        rel_path=probe.rel_path,
        sha256=sha256_file(target),
        size_bytes=target.stat().st_size,
        role=probe.role,
        exists_verified=True,
    )


def _resolve_handoff_requirements(
    store: Store,
    requirements: Mapping[str, ToleranceBand | Mapping[str, Any]] | Sequence[str],
) -> dict[str, ToleranceBand]:
    if isinstance(requirements, Mapping):
        if not requirements:
            raise ContractVerificationError("ManufacturingHandoffV1 requires at least one requirement tolerance")
        out: dict[str, ToleranceBand] = {}
        for key, band in requirements.items():
            try:
                out[str(key)] = _TOLERANCE_ADAPTER.validate_python(band)
            except ValidationError as exc:
                raise ContractVerificationError(f"invalid requirement tolerance for {key!r}: {exc}") from exc
        return out

    if isinstance(requirements, Sequence) and not isinstance(requirements, (str, bytes)):
        if not requirements:
            raise ContractVerificationError("ManufacturingHandoffV1 requires at least one requirement")
        stored_reqs = store.load_requirements()
        out = {}
        for rid in requirements:
            req = stored_reqs.get(str(rid))
            if req is None:
                raise ContractVerificationError(f"unknown Datum requirement {rid!r}")
            unit_raw = req.unit.strip() if req.unit else ""
            if unit_raw and unit_raw not in _VALID_TOL_UNITS:
                raise ContractVerificationError(
                    f"requirement {rid!r} unit {unit_raw!r} is not a wire-contract TolUnit; pass an explicit ToleranceBand"
                )
            unit: TolUnit = unit_raw if unit_raw else "dimensionless"  # type: ignore[assignment]
            if req.margin.abs is not None or req.margin.rel is not None:
                out[req.id] = SymmetricTolerance(unit=unit, abs=req.margin.abs, rel=req.margin.rel)
            else:
                out[req.id] = TextTolerance(unit=unit, text=req.describe())
        return out

    raise ContractVerificationError("requirements must be a mapping {name: ToleranceBand} or sequence of requirement IDs")


def export_handoff_payload(
    datum_store: Store | Any,
    *,
    part_number: str,
    revision: str,
    process_family: str,
    artifacts: Sequence[ArtifactDigest | Mapping[str, Any] | tuple[str, str]],
    requirements: Mapping[str, ToleranceBand | Mapping[str, Any]] | Sequence[str],
    signer_name: str,
    signer_role: str = "approver",
    auth_context: Literal["proxy_sso", "hardware_token", "interactive_tty"] = "proxy_sso",
    verified_via: Literal["proxy_header", "cli_os_user", "explicit_api_token"] | None = None,
    handoff_id: str | None = None,
    issue_name: str | None = None,
    canonical_unit: Literal["mm", "in"] = "mm",
    quantity: int = 1,
    print_frame: PrintFrameSpec | Mapping[str, Any] | None = None,
    shop_config_sha256: str | None = None,
    signed_at_utc: datetime | str | None = None,
    valid_until_utc: datetime | str | None = None,
    waiver_ids: Sequence[str] | None = None,
    verify_artifacts: bool = False,
    out_path: str | os.PathLike | None = None,
) -> ManufacturingHandoffV1:
    """Export a canonically hashed, human-signed ``ManufacturingHandoffV1`` bound to a frozen Datum issue."""
    store = _coerce_store(datum_store)
    if not store.exists():
        raise ContractVerificationError(f"no .datum project found under {store.root}")

    project = store.load_project()
    issues = store.load_issues()
    target_issue_name = issue_name or project.current_issue or (issues[-1].name if issues else None)
    if not target_issue_name:
        raise ContractVerificationError("no frozen Datum issue found; run 'datum issue <NAME>' before exporting a handoff")
    issue = next((it for it in issues if it.name == target_issue_name), None)
    if issue is None:
        raise ContractVerificationError(f"unknown Datum issue {target_issue_name!r}")
    if not SHA256_RE.match(issue.manifest_sha256 or ""):
        raise ContractVerificationError(f"Datum issue {issue.name!r} has missing or invalid manifest_sha256")

    resolved_artifacts = _resolve_handoff_artifacts(store, artifacts, verify_artifacts=verify_artifacts)
    resolved_reqs = _resolve_handoff_requirements(store, requirements)

    hid = handoff_id if handoff_id is not None else _sanitize_token(f"hf_{part_number}_{revision}_{issue.name}")

    if verified_via is None:
        verified_via = {
            "interactive_tty": "cli_os_user",
            "proxy_sso": "proxy_header",
            "hardware_token": "explicit_api_token",
        }.get(auth_context, "proxy_header")

    signed_dt = _parse_aware_utc(signed_at_utc, field_name="signed_at_utc") if signed_at_utc is not None else datetime.now(timezone.utc)
    valid_dt = _parse_aware_utc(valid_until_utc, field_name="valid_until_utc") if valid_until_utc is not None else None
    resolved_waivers = list(waiver_ids) if waiver_ids is not None else ([issue.waiver_id] if issue.waiver_id else [])

    if process_family == "printed" and print_frame is None:
        resolved_pf: PrintFrameSpec | None = PrintFrameSpec()
    elif isinstance(print_frame, Mapping):
        try:
            resolved_pf = PrintFrameSpec.model_validate(dict(print_frame))
        except ValidationError as exc:
            raise ContractVerificationError(f"invalid PrintFrameSpec: {exc}") from exc
    else:
        resolved_pf = print_frame

    try:
        signer = PersonActor(name=signer_name, verified_via=verified_via)
        signoff_draft = HumanSignoffBinding(
            handoff_id=hid,
            signer=signer,
            role=signer_role,  # type: ignore[arg-type]
            auth_context=auth_context,
            signed_at_utc=signed_dt,
            valid_until_utc=valid_dt,
            revoked_at_utc=None,
            payload_sha256="0" * 64,
            waiver_ids=resolved_waivers,
        )
        draft = ManufacturingHandoffV1.model_construct(
            schema_version="1.0",
            handoff_id=hid,
            datum_issue_name=issue.name,
            datum_manifest_sha256=issue.manifest_sha256,
            shop_config_sha256=shop_config_sha256,
            part_number=part_number,
            revision=revision,
            canonical_unit=canonical_unit,
            quantity=quantity,
            process_family=process_family,  # type: ignore[arg-type]
            print_frame=resolved_pf,
            requirements=resolved_reqs,
            artifacts=resolved_artifacts,
            signoff=signoff_draft,
        )
        digest = draft.expected_payload_sha256()
        signoff_final = signoff_draft.model_copy(update={"payload_sha256": digest})
        handoff = ManufacturingHandoffV1(
            schema_version="1.0",
            handoff_id=hid,
            datum_issue_name=issue.name,
            datum_manifest_sha256=issue.manifest_sha256,
            shop_config_sha256=shop_config_sha256,
            part_number=part_number,
            revision=revision,
            canonical_unit=canonical_unit,
            quantity=quantity,
            process_family=process_family,  # type: ignore[arg-type]
            print_frame=resolved_pf,
            requirements=resolved_reqs,
            artifacts=resolved_artifacts,
            signoff=signoff_final,
        )
    except ValidationError as exc:
        raise ContractVerificationError(f"invalid ManufacturingHandoffV1: {exc}") from exc

    if out_path is not None:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_text(handoff.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, dest)

    return handoff


def verify_handoff_file(
    path: str | os.PathLike,
    *,
    at_utc: datetime | str | None = None,
    repo_root: str | os.PathLike | None = None,
) -> ManufacturingHandoffV1:
    """Load and verify a ``ManufacturingHandoffV1`` JSON file (canonical SHA-256, expiry, and revocation)."""
    data = _read_json_object(path, "ManufacturingHandoffV1")
    try:
        handoff = ManufacturingHandoffV1.model_validate(data)
    except ValidationError as exc:
        raise ContractVerificationError(f"invalid ManufacturingHandoffV1: {exc}") from exc

    actual_sha = handoff.expected_payload_sha256()
    if actual_sha.lower() != handoff.signoff.payload_sha256.lower():
        raise ContractVerificationError(
            f"ManufacturingHandoffV1 payload_sha256 mismatch: expected {actual_sha}, got {handoff.signoff.payload_sha256}"
        )

    check_time = _parse_aware_utc(at_utc, field_name="at_utc") if at_utc is not None else datetime.now(timezone.utc)

    if handoff.signoff.revoked_at_utc is not None:
        raise ContractVerificationError(
            f"handoff {handoff.handoff_id!r} was revoked at {handoff.signoff.revoked_at_utc.isoformat()}"
        )
    if handoff.signoff.valid_until_utc is not None and check_time >= handoff.signoff.valid_until_utc:
        raise ContractVerificationError(
            f"handoff {handoff.handoff_id!r} expired at {handoff.signoff.valid_until_utc.isoformat()}"
        )
    if not handoff.is_authorized_at(check_time):
        raise ContractVerificationError(
            f"handoff {handoff.handoff_id!r} is not authorized at {check_time.isoformat()}"
        )

    if repo_root is not None:
        _verify_artifacts_on_disk(handoff.artifacts, Path(repo_root))

    return handoff


__all__ = [
    "ContractVerificationError",
    "envelope_to_imported_payload",
    "export_handoff_payload",
    "ingest_evidence_envelope_file",
    "verify_evidence_envelope_file",
    "verify_handoff_file",
]
