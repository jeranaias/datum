"""Datum data model.

Every object here is a plain pydantic model that round-trips to YAML or JSON. The files under
``.datum/`` are the source of truth; nothing is stored anywhere else (the SQLite index is a cache
rebuilt from the files).
"""
from __future__ import annotations

import datetime as _dt
import math
import warnings
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = 2
THRESHOLD_REF = "param:"  # prefix of a requirement threshold that names a parameter
INPUT_OWNER = "input"  # owner of parameters set by people (design inputs) rather than by an analysis

DEFAULT_DOMAINS: list[dict[str, Any]] = [
    {"id": "aircraft", "label": "Aircraft", "order": 1},
    {"id": "model", "label": "Software & model", "order": 2},
    {"id": "drawings", "label": "Drawings", "order": 3},
    {"id": "build", "label": "Build & manufacturing", "order": 4},
]


_CLOCK: _dt.datetime | None = None  # set by set_clock() for seeding and tests; None = real time


def set_clock(when: _dt.datetime | None) -> None:
    """Pin the clock used for new timestamps (``None`` restores real time). For seeding examples and tests."""
    global _CLOCK
    _CLOCK = when if when is None or when.tzinfo else when.replace(tzinfo=_dt.timezone.utc)


def now_iso() -> str:
    """Current UTC time as an ISO-8601 string with millisecond precision."""
    t = _CLOCK or _dt.datetime.now(_dt.timezone.utc)
    return t.isoformat(timespec="milliseconds")


def parse_time(value: str) -> _dt.datetime:
    t = _dt.datetime.fromisoformat(value)
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    return t


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# --------------------------------------------------------------------------- actors
class Actor(_Model):
    """Who did something. Agents may run and propose; only people approve and issue."""

    kind: Literal["person", "agent"] = "person"
    name: str
    model: str | None = None  # for agents: the model or tool version, for an honest audit trail

    @classmethod
    def parse(cls, text: str) -> "Actor":
        """Parse ``person:name``, ``agent:name`` or ``agent:name:model`` (bare ``name`` = person)."""
        parts = text.split(":", 2)
        if len(parts) == 1:
            return cls(kind="person", name=parts[0])
        kind = parts[0].strip().lower()
        if kind not in ("person", "agent"):
            raise ValueError(f"actor kind must be 'person' or 'agent', got {parts[0]!r}")
        return cls(kind=kind, name=parts[1], model=parts[2] if len(parts) > 2 else None)

    def label(self) -> str:
        s = f"{self.kind}:{self.name}"
        return f"{s} ({self.model})" if self.model else s

    @property
    def is_person(self) -> bool:
        return self.kind == "person"


# --------------------------------------------------------------------------- project and configuration
class RunnerSettings(_Model):
    """How ``datum run`` executes declared commands."""

    priority: Literal["normal", "low", "idle"] = "low"
    threads: int = 2  # exported as OMP_NUM_THREADS and friends
    timeout_s: float | None = None
    allow_agent_runs: bool = True


class DomainSpec(_Model):
    """A verification pillar grouping analyses and requirements (e.g. aircraft, model, drawings, build)."""

    id: str
    label: str
    order: int = 0
    description: str = ""


class IssuePolicy(_Model):
    """Release-gating policy for ``datum issue``."""

    block_unverified_requirements: bool = True
    min_waiver_chars: int = Field(default=1, ge=1)
    require_explicit_waivable: bool = False


class Project(_Model):
    schema_version: int = SCHEMA_VERSION
    name: str
    description: str = ""
    current_issue: str | None = None  # last frozen issue name
    working_issue: str = "draft"  # label stamped on new runs
    variants: list[str] = Field(default_factory=lambda: ["baseline"])
    active_variant: str = "baseline"
    runner: RunnerSettings = Field(default_factory=RunnerSettings)
    domains: list[DomainSpec] = Field(default_factory=lambda: [DomainSpec(**d) for d in DEFAULT_DOMAINS])
    policy: IssuePolicy = Field(default_factory=IssuePolicy)

    @field_validator("schema_version")
    @classmethod
    def _schema_version(cls, v: int) -> int:
        if v not in (1, 2):
            raise ValueError(f"unsupported schema_version {v!r}; expected 1 or 2")
        return v

    @model_validator(mode="after")
    def _active_variant_in_variants(self) -> Project:
        # Stores written before this check existed (or hand-edited) may name a variant that was since removed.
        # Refusing to load would also lock out ``datum variant``, the command that fixes it, so warn and fall back.
        if not self.variants:
            fallback = self.active_variant or "baseline"
            warnings.warn(f"project defines no variants; using {fallback!r}", UserWarning, stacklevel=2)
            self.variants = [fallback]
        if self.active_variant not in self.variants:
            fallback = "baseline" if "baseline" in self.variants else self.variants[0]
            warnings.warn(
                f"active_variant {self.active_variant!r} is not one of {self.variants!r}; "
                f"falling back to {fallback!r} (run `datum variant <name>` to choose)",
                UserWarning, stacklevel=2,
            )
            self.active_variant = fallback
        return self


class Tolerance(_Model):
    """Allowed difference before a value counts as changed: ok if ``|d| <= max(abs, rel*|current|)``."""

    abs: float | None = Field(default=None, ge=0.0)
    rel: float | None = Field(default=None, ge=0.0)
    text: Literal["exact", "normalized"] = "exact"  # normalized: ignore case, spaces and punctuation

    @field_validator("abs", "rel")
    @classmethod
    def _finite_non_neg(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError(f"tolerance value must be finite, got {v!r}")
        return v

    def band(self, reference: float) -> float:
        a = self.abs or 0.0
        r = (self.rel or 0.0) * abs(reference)
        return max(a, r)

    def describe(self, unit: str = "") -> str:
        bits = []
        if self.abs is not None:
            bits.append(f"+-{self.abs:g}{(' ' + unit) if unit else ''}")
        if self.rel is not None:
            bits.append(f"+-{self.rel * 100:g} %")
        if self.text == "normalized":
            bits.append("text ignoring case, spaces and punctuation")
        return " or ".join(bits) if bits else "exact"


class HistoryEntry(_Model):
    time: str = Field(default_factory=now_iso)
    value: Any
    source: str  # run id, decision id or "set"
    actor: str | None = None
    note: str = ""


class Parameter(_Model):
    """A key number: unit, owner (an analysis name or ``input``), tolerance and value history."""

    id: str
    name: str = ""
    label: str = ""  # short display name ("Take-off mass"); falls back to name, then the humanised id
    unit: str = ""
    value: Any = None
    owner: str = INPUT_OWNER
    tolerance: Tolerance = Field(default_factory=Tolerance)
    description: str = ""
    variant_values: dict[str, Any] = Field(default_factory=dict)
    history: list[HistoryEntry] = Field(default_factory=list)

    def current(self, variant: str | None = None) -> Any:
        if variant and variant in self.variant_values:
            return self.variant_values[variant]
        return self.value

    def last_changed(self) -> str | None:
        return self.history[-1].time if self.history else None


class OutputReader(_Model):
    """Read an analysis's outputs with an adapter when the tool cannot write ``datum.run.json``.

    ``map`` is ``{parameter_id: selector}``; the selector's meaning depends on the adapter
    (a JSON path, a CSV column, an Excel name, an OpenFOAM field or a log key).
    """

    adapter: str
    file: str
    map: dict[str, str]
    options: dict[str, Any] = Field(default_factory=dict)


class Analysis(_Model):
    """Anything that turns inputs into outputs: a script, a solver run, a spreadsheet, a manual check."""

    name: str
    title: str = ""
    label: str = ""  # short display name ("Flight simulation"); falls back to the humanised name
    owner: str = ""  # who runs it (a person or team), shown on the work queue
    command: str | None = None  # None = manual analysis, recorded with ``datum record``
    cwd: str = "."
    consumes: list[str] = Field(default_factory=list)  # parameter ids
    files: list[str] = Field(default_factory=list)  # input files, hashed (project-relative)
    file_labels: dict[str, str] = Field(default_factory=dict)  # path -> what it is ("aerodynamic model")
    produces: list[str] = Field(default_factory=list)  # parameter ids this analysis owns
    artefacts: list[str] = Field(default_factory=list)  # output files, hashed after a run
    reader: OutputReader | None = None
    description: str = ""
    # Kept on purpose as a baseline (for example a pre-CFD sizing): the reason. Its staleness checks are
    # still shown, but it is reported as "baseline", is not counted as stale and does not propagate.
    baseline: str | None = None
    domain: str = ""  # verification pillar id (empty defaults to "aircraft" in views)
    kind: Literal["analysis", "check", "review", "gate"] = "analysis"
    files_glob: list[str] = Field(default_factory=list)  # project-relative glob patterns hashed & watched
    tolerate_exit_codes: list[int] = Field(default_factory=list)  # non-zero exit codes allowed when recording checks


# --------------------------------------------------------------------------- runs
class Failure(_Model):
    """One item a run checked and found outside tolerance, so a not-met card can say what failed."""

    label: str  # human name: "Pitch damping at 4 deg"
    value: Any = None  # what was found
    expected: Any = None  # what it should have been
    error: str = ""  # how far off, already worded: "+20 %"
    unit: str = ""
    value_label: str = ""  # what the value is ("model"); default "found"
    expected_label: str = ""  # what it was compared with ("CFD"); default "expected"
    output: str | None = None  # the output parameter it explains, if the run produces several


class Run(_Model):
    """One execution of an analysis and exactly what it was built from."""

    id: str
    analysis: str
    issue: str | None = None
    variant: str | None = None
    time: str = Field(default_factory=now_iso)
    actor: Actor
    inputs: dict[str, Any] = Field(default_factory=dict)  # parameter id -> value used
    files: dict[str, str] = Field(default_factory=dict)  # path -> sha256 of input files used
    outputs: dict[str, Any] = Field(default_factory=dict)
    artefacts: dict[str, str] = Field(default_factory=dict)  # path -> sha256 of produced files
    command: str | None = None
    exit_code: int | None = None
    duration_s: float | None = None
    source_sha256: str | None = None  # hash of the ingested datum.run.json, to refuse duplicates
    notes: str = ""
    log: str = ""  # tail of the command's output when run by `datum run`
    failures: list[Failure] = Field(default_factory=list)  # items found outside tolerance, worst first


class RunContract(BaseModel):
    """The zero-dependency ``datum.run.json`` stanza any tool may write.

    REM-DAT-0156: an external contract may never assert ``person`` provenance.  The actor is
    normalised to ``agent:*`` (or refused outright) so a tool-authored run cannot launder itself
    into an indistinguishable human sign-off; the service layer still stamps the real caller when
    the actor is omitted.

    REM-DAT-0157: ``files``, ``variant`` and ``exit_code`` are declared fields so input-file
    SHA-256 provenance, variant attribution and the command exit status survive ingest into
    :class:`Run` instead of being silently swallowed by ``extra="allow"``.
    """

    model_config = ConfigDict(extra="allow")

    analysis: str
    issue: str | None = None
    variant: str | None = None  # which variant this run belongs to (None = the project's active one)
    inputs: dict[str, Any] = Field(default_factory=dict)  # may contain "files": {path: sha256}
    outputs: dict[str, Any] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)  # path -> sha256 of the input files used
    artefacts: dict[str, str] = Field(default_factory=dict)
    actor: str | dict | None = None  # agent-only provenance; see _external_actor() below
    exit_code: int | None = None  # command exit status, preserved through the contract boundary
    time: str | None = None
    notes: str = ""
    failures: list[dict] = Field(default_factory=list)  # [{label, value, expected, error, ...}], worst first

    @field_validator("actor", mode="before")
    @classmethod
    def _external_actor(cls, v: Any) -> Any:
        """Force external run provenance to ``agent:*``; refuse any claim of person identity."""
        if v is None:
            return None
        if isinstance(v, str):
            text = v.strip()
            if not text:
                return None
            if text.lower().startswith("person:"):
                raise ValueError(
                    "a datum.run.json actor may not claim person provenance; "
                    "declare 'agent:<name>' or omit the actor so the caller is stamped"
                )
            return text if text.lower().startswith("agent:") else f"agent:{text}"
        if isinstance(v, dict):
            kind = str(v.get("kind") or "agent").strip().lower()
            if kind != "agent":
                raise ValueError(
                    f"a datum.run.json actor may not claim {kind!r} provenance; "
                    "declare kind 'agent' or omit the actor so the caller is stamped"
                )
            name = str(v.get("name") or "").strip() or "external"
            out: dict[str, Any] = {"kind": "agent", "name": name}
            model = v.get("model")
            if model:
                out["model"] = str(model)
            return out
        raise TypeError(f"actor must be a string, a mapping or None, got {type(v).__name__}")


# --------------------------------------------------------------------------- requirements and evidence
Op = Literal["<=", "<", ">=", ">", "==", "!="]
Verification = Literal["analysis", "test", "inspection", "demonstration", "review"]


class Requirement(_Model):
    """A threshold on an expression of parameters, verified by a method.

    ``expression`` is a parameter id or a small arithmetic expression of parameter ids
    (``+ - * / ** abs min max``). ``margin`` defines the marginal band next to the threshold.
    """

    id: str
    title: str
    expression: str | None = None
    op: Op = "<="
    threshold: float | str | None = None  # a number, or "param:<id>" to compare against another parameter
    unit: str = ""
    margin: Tolerance = Field(default_factory=Tolerance)
    verification: Verification = "analysis"
    notes: str = ""
    provisional: str = ""  # why the threshold is not yet confirmed (e.g. "assumed, pending owner confirmation")
    domain: str = ""  # verification pillar id; inherits backing analysis domain if empty
    gate: Literal["block", "warn", "info"] = "block"
    waivable: bool = True
    block_unverified: bool | None = None  # None inherits project.policy.block_unverified_requirements

    @field_validator("threshold", mode="before")
    @classmethod
    def _threshold(cls, v: Any) -> Any:
        if isinstance(v, str):
            t = v.strip()
            if t.startswith(THRESHOLD_REF):
                ref = t[len(THRESHOLD_REF):].strip()
                if not ref:
                    raise ValueError("threshold 'param:' needs a parameter id")
                return THRESHOLD_REF + ref
            try:
                return float(t)
            except ValueError:
                raise ValueError(f"threshold must be a number or 'param:<id>', got {v!r}") from None
        return v

    @property
    def threshold_ref(self) -> str | None:
        """The parameter id the threshold refers to, or None for a fixed number."""
        if isinstance(self.threshold, str):
            return self.threshold[len(THRESHOLD_REF):]
        return None

    def describe(self) -> str:
        if self.expression is None:
            return f"({self.verification})"
        unit = f" {self.unit}" if self.unit else ""
        if self.threshold_ref:
            return f"{self.expression} {self.op} {self.threshold_ref}"
        return f"{self.expression} {self.op} {self.threshold:g}{unit}"


Status = Literal["pass", "marginal", "fail", "stale", "unverified"]


class Evidence(_Model):
    """A link from a requirement to proof outside the run graph (a test, an inspection, or an imported review)."""

    id: str
    requirement: str
    result: Literal["pass", "fail", "marginal"]
    file: str | None = None
    sha256: str | None = None
    files: dict[str, str] = Field(default_factory=dict)  # multi-file {rel_path: sha256} map
    run: str | None = None
    note: str = ""
    actor: Actor
    time: str = Field(default_factory=now_iso)
    failures: list[Failure] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    source_kind: str = ""


# --------------------------------------------------------------------------- decisions, artefacts, issues
class Decision(_Model):
    id: str
    title: str
    change: str = ""
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)  # run ids, requirement ids, evidence ids, files
    affects: list[str] = Field(default_factory=list)  # parameter, analysis or requirement ids
    set: dict[str, Any] = Field(default_factory=dict)  # parameter values applied on approval
    status: Literal["proposed", "approved", "rejected"] = "proposed"
    proposed_by: Actor
    proposed_at: str = Field(default_factory=now_iso)
    approved_by: Actor | None = None
    approved_at: str | None = None
    resolution_note: str = ""


class Artefact(_Model):
    path: str
    sha256: str
    produced_by: str | None = None  # run id
    kind: str = ""


class ImportedRecord(_Model):
    """The external record an imported issue mirrors (project-relative path or opaque external reference)."""

    record: str  # project-relative path or opaque external reference
    sha256: str | None = None
    record_time: str | None = None  # the record's own date, if known
    note: str = ""

    @field_validator("record")
    @classmethod
    def _record_reference(cls, v: str) -> str:
        # The record is a label attested by ``sha256``; nothing opens it after import. Older stores recorded
        # absolute paths ("project-relative or absolute"), so those must still load: warn instead of refusing.
        # ``Datum.import_issue`` is what confines new imports to the project root.
        s = (v or "").strip()
        posix = s.replace("\\", "/")
        if s.startswith(("/", "\\")) or PureWindowsPath(s).drive:
            warnings.warn(f"imported record is an absolute path (legacy store): {v!r}", UserWarning, stacklevel=2)
        elif ".." in PurePosixPath(posix).parts:
            warnings.warn(f"imported record points outside the project: {v!r}", UserWarning, stacklevel=2)
        return s


class WaivedBlocker(_Model):
    """Frozen snapshot of one active blocker waived at issue freeze."""

    id: str  # requirement id or analysis name
    kind: Literal["requirement", "analysis"]
    domain: str = "aircraft"
    status: Literal["fail", "stale", "unverified", "never_run", "upstream"]
    value: Any = None
    threshold: Any = None
    detail: str = ""


class Waiver(_Model):
    """Immutable, human-signed audit record authorizing an issue despite active waivable blockers."""

    id: str  # W-0001
    issue: str
    blockers: list[WaivedBlocker] = Field(default_factory=list)
    reason: str
    scope: str = ""
    mitigation: str = ""
    expires: str | None = None
    actor: Actor
    time: str = Field(default_factory=now_iso)
    sha256: str = ""  # canonical sha256 over all fields except sha256

    @field_validator("expires")
    @classmethod
    def _validate_expires(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            return None
        try:
            if len(s) == 10 and s[4] == "-" and s[7] == "-":
                _dt.date.fromisoformat(s)
            else:
                parse_time(s)
        except ValueError as e:
            raise ValueError(f"waiver expires must be ISO date (YYYY-MM-DD) or ISO timestamp, got {v!r}") from e
        return s


class Issue(_Model):
    """A frozen configuration: parameters, the runs behind them, file hashes and requirement status."""

    name: str
    variant: str
    parent: str | None = None
    time: str = Field(default_factory=now_iso)
    actor: Actor
    parameters: dict[str, Any] = Field(default_factory=dict)
    runs: dict[str, str] = Field(default_factory=dict)  # analysis -> run id
    run_hashes: dict[str, str] = Field(default_factory=dict)  # run id -> sha256 of the run file
    files: dict[str, str] = Field(default_factory=dict)  # input file -> sha256
    artefacts: list[Artefact] = Field(default_factory=list)
    requirements: dict[str, str] = Field(default_factory=dict)  # requirement id -> status
    stale: list[str] = Field(default_factory=list)
    failing: list[str] = Field(default_factory=list)
    blocked_unverified: list[str] = Field(default_factory=list)
    waiver: str | None = None
    waiver_id: str | None = None
    waiver_record: Waiver | None = None
    gate_summary: dict[str, dict[str, int]] = Field(default_factory=dict)
    unverified: list[str] = Field(default_factory=list)  # analyses whose inputs could not be confirmed
    baselines: dict[str, str] = Field(default_factory=dict)  # analysis -> reason it is kept as a baseline
    imported: ImportedRecord | None = None  # set when the issue mirrors an external record
    manifest_sha256: str = ""

    @field_validator("manifest_sha256")
    @classmethod
    def _require_manifest_sha256(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            raise ValueError("issue manifest_sha256 must be non-empty")
        return s

    @model_validator(mode="after")
    def _sync_waiver_state(self) -> Issue:
        if self.waiver_record is not None:
            if self.waiver_id is None:
                self.waiver_id = self.waiver_record.id
            elif self.waiver_id != self.waiver_record.id:
                raise ValueError(
                    f"issue waiver_id {self.waiver_id!r} does not match waiver_record.id {self.waiver_record.id!r}"
                )
            if self.waiver is None:
                self.waiver = self.waiver_record.reason
            elif self.waiver != self.waiver_record.reason:
                raise ValueError("issue waiver text does not match waiver_record.reason")
        elif self.waiver_id is not None and not self.waiver:
            raise ValueError("issue specifies waiver_id without waiver reason or waiver_record")
        return self
