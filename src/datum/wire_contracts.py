"""Apache-2.0 Open-Core Wire Contracts for Datum <-> OpenTraveler / Plugin Integration.

Contains strictly the Apache-2.0 interop wire layer (`EvidenceEnvelopeV1`, `ManufacturingHandoffV1`,
`PrintFrameSpec`, `ToleranceBand`, `ArtifactDigest`, `ContractActor`, `HumanSignoffBinding`) without
any proprietary downstream simulation, quoting, or printer-specific schemas (`DEC-02`).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

SAFE_TOKEN_PATTERN = r"^[A-Za-z0-9._-]{1,64}$"
SHA256_PATTERN = r"^[0-9a-f]{64}$"
_SEG = r"(?:\.[A-Za-z0-9_-]|[A-Za-z0-9_-])(?:[A-Za-z0-9_-]|\.[A-Za-z0-9_-])*"
REL_POSIX_PATTERN = rf"^{_SEG}(?:/{_SEG})*$"

SAFE_TOKEN_RE = re.compile(SAFE_TOKEN_PATTERN)
SHA256_RE = re.compile(SHA256_PATTERN)
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
# Machine-local paths anywhere in a free-text value: a drive letter followed by a separator
# ("C:/x", "see C:\\x"), a well-known host root at the start of a token (so "https://h/data/x"
# is not a leak but "out=/tmp/u/x" is), file: URLs, home-relative paths and UNC shares.
# A bare "Q: note" (no separator after the colon) is not a path.
LOCAL_PATH_LEAK_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]"
    r"|(?:^|[\s\"'=(\[,;:])(?:/home/|/Users/|/tmp/|/var/|/etc/|/mnt/|/data/|/root/|/private/)"
    r"|\bfile:/"
    r"|(?:^|[\s\"'=(\[,;:])~/"
    r"|(?:^|[\s\"'=(\[,;:])\\\\[A-Za-z0-9._$-]+\\"
)
# Producer systems: core producers are named; third-party and commercial plugins use an x- prefix.
PRODUCER_SYSTEM_PATTERN = r"^(datum|opentraveler|x-[a-z0-9][a-z0-9_-]{0,62})$"

SafeToken = Annotated[str, Field(min_length=1, max_length=64, pattern=SAFE_TOKEN_PATTERN)]
Sha256Hex = Annotated[str, Field(min_length=64, max_length=64, pattern=SHA256_PATTERN)]
RelPosixPath = Annotated[str, Field(min_length=1, max_length=240, pattern=REL_POSIX_PATTERN)]
ProducerSystem = Annotated[str, Field(pattern=PRODUCER_SYSTEM_PATTERN)]

MM_PER_IN = 25.4


def canonical_sha256(payload: Any) -> str:
    """Deterministic SHA-256 over canonical JSON (sorted keys, Python backend authority)."""
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _validate_rel_posix_path(v: str) -> str:
    if not v or not isinstance(v, str) or len(v) > 240:
        raise ValueError("path must be a 1..240 char relative POSIX path")
    norm = v.replace("\\", "/").strip()
    if WINDOWS_DRIVE_RE.match(norm) or norm.startswith("/"):
        raise ValueError(f"machine-local or absolute path forbidden in wire contract: {v!r}")
    p = PurePosixPath(norm)
    if ".." in p.parts or "." in p.parts:
        raise ValueError(f"path traversal segments forbidden: {v!r}")
    return str(p)


_SURROGATE_META_KEYS = ("mode", "stage", "kind", "analysis_kind", "method", "workflow")


def is_surrogate_pre_screen(analysis_name: str, metadata: dict[str, Any] | None = None) -> bool:
    """Return True if an envelope identifies a surrogate pre-screen rather than physical/verified evidence."""
    if str(analysis_name or "").strip().lower() == "surrogate_pre_screen":
        return True
    if not metadata:
        return False
    if metadata.get("surrogate_pre_screen") is True:
        return True
    return any(str(metadata.get(k, "")).strip().lower() == "surrogate_pre_screen" for k in _SURROGATE_META_KEYS)


def _assert_no_local_path_leaks(obj: Any, *, field_path: str = "metadata") -> None:
    if isinstance(obj, str):
        if LOCAL_PATH_LEAK_RE.search(obj):
            raise ValueError(f"machine-local path leak forbidden in {field_path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, val in obj.items():
            _assert_no_local_path_leaks(val, field_path=f"{field_path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, val in enumerate(obj):
            _assert_no_local_path_leaks(val, field_path=f"{field_path}[{i}]")


class StrictWireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PersonActor(StrictWireModel):
    """Human actor verified via authenticated middleware/SSO or interactive CLI TTY."""

    kind: Literal["person"] = "person"
    name: str = Field(min_length=1, max_length=80)
    verified_via: Literal["proxy_header", "cli_os_user", "explicit_api_token"]

    @field_validator("name")
    @classmethod
    def _reject_machine_tokens(cls, v: str) -> str:
        s = v.strip()
        low = s.lower()
        if not s:
            raise ValueError("person actor.name cannot be blank")
        if low.startswith(("agent:", "agent-", "svc:", "svc-", "bot:", "bot-", "service:", "service-")) or low.endswith(".py"):
            raise ValueError(f"service/agent token {s!r} cannot claim kind='person'")
        return s


class AgentActor(StrictWireModel):
    """Autonomous or sandboxed agent actor (cannot authenticate as proxy human)."""

    kind: Literal["agent"] = "agent"
    name: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=80)
    verified_via: Literal["explicit_api_token", "stdio_sandbox"]

    @field_validator("name", "model")
    @classmethod
    def _non_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("agent name and model must be non-blank")
        return s


ContractActor = Annotated[PersonActor | AgentActor, Field(discriminator="kind")]


class ArtifactDigest(StrictWireModel):
    """Provenance-bound file digest (`exists_verified` pinned to True in JSON Schema)."""

    rel_path: RelPosixPath
    sha256: Sha256Hex
    size_bytes: int = Field(ge=0)
    role: Literal["input", "output", "drawing", "step", "3mf", "sqlite_db", "sqlite_wal", "sqlite_shm", "report"]
    exists_verified: Literal[True]

    @field_validator("rel_path")
    @classmethod
    def _rel(cls, v: str) -> str:
        return _validate_rel_posix_path(v)


TolUnit = Literal["mm", "in", "deg", "kg", "g", "N", "W", "min", "s", "ea", "dimensionless"]


class BilateralTolerance(StrictWireModel):
    mode: Literal["bilateral"] = "bilateral"
    unit: TolUnit
    plus: float = Field(ge=0.0)
    minus: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _finite(self) -> "BilateralTolerance":
        if not (math.isfinite(self.plus) and math.isfinite(self.minus)):
            raise ValueError("bilateral tolerance bounds must be finite")
        return self


class SymmetricTolerance(StrictWireModel):
    mode: Literal["symmetric"] = "symmetric"
    unit: TolUnit
    abs: float | None = Field(default=None, ge=0.0)
    rel: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def _finite_and_non_empty(self) -> "SymmetricTolerance":
        for k in ("abs", "rel"):
            val = getattr(self, k)
            if val is not None and not math.isfinite(val):
                raise ValueError(f"symmetric tolerance.{k} must be finite")
        if self.abs is None and self.rel is None:
            raise ValueError("symmetric tolerance requires abs and/or rel")
        return self


class TextTolerance(StrictWireModel):
    mode: Literal["text"] = "text"
    unit: TolUnit
    text: str = Field(min_length=1, max_length=240)

    @field_validator("text")
    @classmethod
    def _non_blank_text(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("text tolerance cannot be blank whitespace")
        return s


ToleranceBand = Annotated[
    BilateralTolerance | SymmetricTolerance | TextTolerance,
    Field(discriminator="mode"),
]


class EnvelopeFailure(StrictWireModel):
    code: SafeToken
    severity: Literal["critical", "major", "minor"]
    detail: str = Field(min_length=1, max_length=500)
    metric_name: str | None = None
    observed: Any = None
    expected: Any = None


class EvidenceEnvelopeV1(StrictWireModel):
    """EvidenceEnvelope v1: Datum, OpenTraveler and x- plugin producers -> Datum verification DAG."""

    schema_version: Literal["1.0"] = "1.0"
    envelope_id: SafeToken
    producer_system: ProducerSystem
    producer_version: SafeToken
    domain: SafeToken
    requirement_id: SafeToken | None = None
    analysis_name: SafeToken
    actor: ContractActor
    measurement_basis: Literal[
        "MEAS_PHYSICAL",
        "SIM_SOLVER_CONVERGED",
        "SIM_DES_HOLDOUT",
        "CALCULATED_EQUIVALENCE",
        "PREDICTION_ONLY",
    ]
    evidence_grade: Literal["verified", "unvalidated_extrapolation", "prediction_non_evidentiary"]
    result: Literal["pass", "fail", "marginal", "unverified"]
    n_fail: StrictInt = Field(ge=0)
    metrics: dict[str, float | int | bool | str]
    metadata: dict[str, Any] = Field(default_factory=dict)
    tolerances: dict[str, ToleranceBand] = Field(default_factory=dict)
    failures: list[EnvelopeFailure] = Field(default_factory=list)
    artifacts: list[ArtifactDigest] = Field(default_factory=list)
    sqlite_sidecar_policy: Literal["not_applicable", "hashed_or_absent_verified"]
    verified_absent_sidecars: list[RelPosixPath] = Field(default_factory=list)
    timestamp_utc: AwareDatetime

    @model_validator(mode="after")
    def _enforce_evidence_integrity(self) -> "EvidenceEnvelopeV1":
        if is_surrogate_pre_screen(self.analysis_name, self.metadata):
            if self.measurement_basis != "PREDICTION_ONLY" or self.evidence_grade != "prediction_non_evidentiary":
                raise ValueError(
                    "surrogate_pre_screen MUST use measurement_basis='PREDICTION_ONLY' "
                    "and evidence_grade='prediction_non_evidentiary'"
                )
        if self.measurement_basis == "PREDICTION_ONLY":
            if self.evidence_grade != "prediction_non_evidentiary":
                raise ValueError("PREDICTION_ONLY requires evidence_grade='prediction_non_evidentiary'")
            if self.result in ("pass", "marginal"):
                raise ValueError("PREDICTION_ONLY surrogate/prediction cannot pass a requirement")
        elif self.evidence_grade == "prediction_non_evidentiary":
            raise ValueError(f"{self.measurement_basis} cannot use prediction_non_evidentiary grade")

        if self.evidence_grade == "unvalidated_extrapolation" and self.result == "pass":
            raise ValueError("unvalidated_extrapolation cannot return result='pass'")
        if self.evidence_grade == "verified" and len(self.artifacts) < 1:
            raise ValueError("evidence_grade='verified' requires at least 1 SHA-256 verified ArtifactDigest")

        for k, v in self.metrics.items():
            if isinstance(v, float) and not math.isfinite(v):
                raise ValueError(f"NaN/Inf metric forbidden on {k!r}")
        if "n_fail" in self.metrics:
            mf = self.metrics["n_fail"]
            if isinstance(mf, bool) or mf != self.n_fail:
                raise ValueError(f"metrics['n_fail']={mf!r} disagrees with top-level n_fail={self.n_fail}")
        if self.n_fail != len(self.failures):
            raise ValueError(f"n_fail={self.n_fail} disagrees with len(failures)={len(self.failures)}")
        for mk, mv in self.metrics.items():
            if (mk == "n_fail" or mk.endswith(("_blocking_fail", "_fail_count"))) and isinstance(mv, int) and not isinstance(mv, bool):
                if mv > 0 and self.result == "pass":
                    raise ValueError(f"metric {mk}={mv} forbids result='pass'")

        _assert_no_local_path_leaks(self.metrics, field_path="metrics")
        _assert_no_local_path_leaks(self.metadata, field_path="metadata")

        if self.failures and self.result == "pass":
            raise ValueError("non-empty failures[] forbids result='pass'")
        if self.result == "fail" and not self.failures:
            raise ValueError("result='fail' requires at least one entry in failures[]")
        crit_or_major = [f for f in self.failures if f.severity in ("critical", "major")]
        if crit_or_major and self.result != "fail":
            raise ValueError("critical or major failures require result='fail'")

        by_path: dict[str, ArtifactDigest] = {}
        for a in self.artifacts:
            if a.rel_path in by_path:
                raise ValueError(f"duplicate ArtifactDigest.rel_path forbidden: {a.rel_path!r}")
            by_path[a.rel_path] = a

        absent_set = set(self.verified_absent_sidecars)
        db_paths = [
            a.rel_path
            for a in self.artifacts
            if a.role == "sqlite_db" or a.rel_path.lower().endswith((".db", ".sqlite", ".sqlite3"))
        ]
        if db_paths:
            if self.sqlite_sidecar_policy != "hashed_or_absent_verified":
                raise ValueError("sqlite DB artifacts require sqlite_sidecar_policy='hashed_or_absent_verified'")
            for db_p in db_paths:
                wal_p = f"{db_p}-wal"
                shm_p = f"{db_p}-shm"
                wal_ok = (wal_p in by_path and by_path[wal_p].role == "sqlite_wal") or (wal_p in absent_set)
                shm_ok = (shm_p in by_path and by_path[shm_p].role == "sqlite_shm") or (shm_p in absent_set)
                if not wal_ok:
                    raise ValueError(f"SQLite DB {db_p!r} missing sibling -wal ArtifactDigest or verified_absent_sidecars entry")
                if not shm_ok:
                    raise ValueError(f"SQLite DB {db_p!r} missing sibling -shm ArtifactDigest or verified_absent_sidecars entry")
        return self


class PrintFrameSpec(StrictWireModel):
    """Aligns Y-up/m GLB vs Z-up/mm STEP/OpenTraveler print frame and overhang gates."""

    unit: Literal["millimeter"] = "millimeter"
    axis_frame: Literal["z_up_right_handed"] = "z_up_right_handed"
    origin_convention: Literal["xy_centered_min_z_zero"] = "xy_centered_min_z_zero"
    ot_namespace: Literal["urn:opentraveler:print-settings:1"] = "urn:opentraveler:print-settings:1"
    slicer_project_settings_mode: Literal["hydrate_from_profile", "embedded_present"] = "hydrate_from_profile"
    overhang_check_angle_deg: float = Field(default=45.0, ge=15.0, le=60.0)
    slicer_support_angle_deg: float = Field(default=45.0, ge=15.0, le=60.0)

    @model_validator(mode="after")
    def _angle_alignment(self) -> "PrintFrameSpec":
        if self.slicer_support_angle_deg > self.overhang_check_angle_deg + 10.0:
            raise ValueError("slicer support threshold angle cannot exceed QA overhang gate by >10 deg")
        return self


class HumanSignoffBinding(StrictWireModel):
    handoff_id: SafeToken
    signer: PersonActor
    role: Literal["approver"]
    auth_context: Literal["proxy_sso", "hardware_token", "interactive_tty"] = "proxy_sso"
    signed_at_utc: AwareDatetime
    valid_until_utc: AwareDatetime | None = None
    revoked_at_utc: AwareDatetime | None = None
    payload_sha256: Sha256Hex
    waiver_ids: list[SafeToken] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_temporal_signoff(self) -> "HumanSignoffBinding":
        if self.signer.verified_via == "cli_os_user" and self.auth_context != "interactive_tty":
            raise ValueError("cli_os_user signoff requires interactive_tty auth_context")
        if self.revoked_at_utc is not None and self.revoked_at_utc < self.signed_at_utc:
            raise ValueError("revoked_at_utc cannot precede signed_at_utc")
        if self.valid_until_utc is not None and self.valid_until_utc <= self.signed_at_utc:
            raise ValueError("valid_until_utc must be strictly after signed_at_utc")
        return self


class ManufacturingHandoffV1(StrictWireModel):
    """ManufacturingHandoff v1: Datum Frozen Issue -> OpenTraveler and x- plugin consumers."""

    schema_version: Literal["1.0"] = "1.0"
    handoff_id: SafeToken
    datum_issue_name: SafeToken
    datum_manifest_sha256: Sha256Hex
    shop_config_sha256: Sha256Hex | None = None
    part_number: SafeToken
    revision: SafeToken
    canonical_unit: Literal["mm", "in"]
    quantity: int = Field(ge=1)
    process_family: Literal[
        "machined",
        "routed_panel",
        "printed",
        "moulded_shell",
        "wound_tube",
        "cored_control_surface",
        "buy",
        "consumable",
    ]
    print_frame: PrintFrameSpec | None = None
    requirements: dict[str, ToleranceBand] = Field(min_length=1)
    artifacts: list[ArtifactDigest] = Field(min_length=1)
    signoff: HumanSignoffBinding

    def expected_payload_sha256(self) -> str:
        body = self.model_dump(
            mode="json",
            exclude={"signoff": {"payload_sha256", "revoked_at_utc"}},
            exclude_none=True,
        )
        return canonical_sha256(body)

    def is_authorized_at(self, now_utc: AwareDatetime) -> bool:
        if now_utc.tzinfo is None or now_utc.utcoffset() is None:
            raise ValueError("now_utc must be timezone-aware")
        if self.signoff.revoked_at_utc is not None:
            return False
        if self.signoff.valid_until_utc is not None and now_utc >= self.signoff.valid_until_utc:
            return False
        return self.signoff.payload_sha256.lower() == self.expected_payload_sha256()

    @model_validator(mode="after")
    def _check_domain_rules(self) -> "ManufacturingHandoffV1":
        if self.signoff.handoff_id != self.handoff_id:
            raise ValueError("signoff.handoff_id must match parent handoff_id")
        rel_paths = [a.rel_path for a in self.artifacts]
        if len(rel_paths) != len(set(rel_paths)):
            raise ValueError("duplicate ArtifactDigest.rel_path forbidden in ManufacturingHandoff")
        roles = {a.role for a in self.artifacts}
        if self.process_family == "printed":
            if self.canonical_unit != "mm":
                raise ValueError("printed handoffs MUST use canonical_unit='mm'")
            if self.print_frame is None:
                raise ValueError("printed handoff requires explicit PrintFrameSpec")
            if not roles.intersection({"3mf", "step"}):
                raise ValueError("printed handoff requires at least one '3mf' or 'step' primary CAD artifact")
        else:
            if self.print_frame is not None:
                raise ValueError(f"non-printed process_family={self.process_family!r} forbids print_frame")
            if self.process_family in ("machined", "routed_panel", "moulded_shell", "wound_tube", "cored_control_surface"):
                if not roles.intersection({"step", "drawing"}):
                    raise ValueError(f"{self.process_family} handoff requires at least one 'step' or 'drawing' artifact")
        for req_name, tol in self.requirements.items():
            if tol.unit in ("mm", "in") and tol.unit != self.canonical_unit:
                raise ValueError(f"unit mismatch on requirement {req_name!r}: expected {self.canonical_unit}, got {tol.unit}")
        if self.signoff.payload_sha256.lower() != self.expected_payload_sha256():
            raise ValueError("signoff.payload_sha256 does not match canonical handoff payload hash")
        return self


def to_canonical_mm(value: float, unit: Literal["mm", "in"]) -> float:
    if not math.isfinite(value):
        raise ValueError(f"non-finite dimension value: {value!r}")
    return value if unit == "mm" else value * MM_PER_IN


def bilateral_to_bounds(nominal: float, tol: ToleranceBand) -> tuple[float, float]:
    if not math.isfinite(nominal):
        raise ValueError(f"non-finite nominal: {nominal!r}")
    if isinstance(tol, BilateralTolerance):
        return (nominal - tol.minus, nominal + tol.plus)
    if isinstance(tol, SymmetricTolerance):
        band = max(tol.abs or 0.0, (tol.rel or 0.0) * abs(nominal))
        return (nominal - band, nominal + band)
    raise ValueError("text tolerance cannot convert directly to numeric bounds")


def inward_convert_mm_to_in(lower_mm: float, upper_mm: float, decimals: int = 4) -> tuple[float, float]:
    if not (math.isfinite(lower_mm) and math.isfinite(upper_mm)) or lower_mm > upper_mm:
        raise ValueError(f"invalid mm tolerance interval [{lower_mm}, {upper_mm}]")
    scale = 10**decimals
    lo_in = math.ceil((lower_mm / MM_PER_IN) * scale - 1e-9) / scale
    hi_in = math.floor((upper_mm / MM_PER_IN) * scale + 1e-9) / scale
    if lo_in > hi_in:
        raise ValueError(f"inch conversion collapses tolerance zone [{lower_mm}, {upper_mm}] mm at {decimals} dp")
    return (lo_in, hi_in)


CONTRACT_MODELS: dict[str, type[StrictWireModel]] = {
    "EvidenceEnvelopeV1": EvidenceEnvelopeV1,
    "ManufacturingHandoffV1": ManufacturingHandoffV1,
}


def contract_json_schema_text(name: str) -> str:
    """The published JSON Schema for a wire contract, exactly as stored in docs/contracts/<name>.json."""
    return json.dumps(CONTRACT_MODELS[name].model_json_schema(), indent=2, ensure_ascii=False)


def write_contract_schemas(out_dir: str) -> None:
    """Regenerate the published schemas: ``python -c "from datum.wire_contracts import write_contract_schemas as w; w('docs/contracts')"``."""
    from pathlib import Path

    for name in CONTRACT_MODELS:
        Path(out_dir, f"{name}.json").write_text(contract_json_schema_text(name), encoding="utf-8", newline="\n")


_LAZY_IO_EXPORTS = frozenset({
    "ContractVerificationError",
    "envelope_to_imported_payload",
    "export_handoff_payload",
    "ingest_evidence_envelope_file",
    "verify_evidence_envelope_file",
    "verify_handoff_file",
})


def __getattr__(name: str) -> Any:
    if name in _LAZY_IO_EXPORTS:
        from . import envelope_io

        return getattr(envelope_io, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
