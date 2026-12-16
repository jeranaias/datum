"""The service layer: every Datum operation, independent of any user interface.

The CLI is a thin shell over :class:`Datum`. A later MCP server or web UI calls the same methods.
Methods that change state take an :class:`~datum.model.Actor`; human-only operations (approving a
decision, issuing a configuration) refuse agents.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None

from . import engine
from .adapters import has_importer, import_payload, normalize_importer_kind, read_all
from .model import (DEFAULT_DOMAINS, INPUT_OWNER, Actor, Analysis, Artefact, Decision, DomainSpec, Evidence, Failure,
                    HistoryEntry, ImportedRecord, Issue, Parameter, Project, Requirement, Run, RunContract,
                    WaivedBlocker, Waiver, now_iso)
from .store import DatumError, HumanOnly, NotFound, Store, find_root, norm_sha, sha256_bytes, sha256_file

STORE_LOCK_FILE = ".lock"  # inside the project's .datum directory
STORE_LOCK_TIMEOUT_S = 30.0  # how long to wait for another process before giving up
_LOCK_POLL_S = 0.02
_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()
_LOCK_TLS = threading.local()
_SAFE_ENV_KEYS = frozenset({
    "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR",
    "LANG", "TERM", "TMPDIR", "TEMP", "TMP", "VIRTUAL_ENV", "CONDA_PREFIX",
    "PYTHONPATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "WM_PROJECT_DIR", "FOAM_ETC",
})
_SECRET_ENV_RE = re.compile(
    r"(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?|AUTH|COOKIE|SESSION|_PAT|_DSN)$"
    # connection strings that embed user:password@host
    r"|^(?:DATABASE|DB|REDIS|MONGO(?:DB)?|POSTGRES(?:QL)?|PG|MYSQL|AMQP|RABBITMQ|(?:CELERY_)?BROKER)_URLS?$"
    r"|^(?:AWS_|AZURE_|GCP_|GOOGLE_|ANTHROPIC_|OPENAI_|GH_|GITHUB_|GITLAB_|HF_)",
    re.IGNORECASE,
)


def _try_os_lock(fd: int) -> bool:
    """Take an exclusive, non-blocking OS lock on ``fd``; False if another holder has it."""
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True
    if msvcrt is not None:  # pragma: no cover - exercised on Windows
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    return True  # pragma: no cover - no OS lock primitive available


def _release_os_lock(fd: int) -> None:
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
    elif msvcrt is not None:  # pragma: no cover - exercised on Windows
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


@contextlib.contextmanager
def store_lock(store_dir: Path, timeout: float | None = None):
    """Exclusive lock on one store, across threads and processes; re-entrant within a thread.

    Hold it only around loading and saving store files, never across a solver subprocess. The lock is
    ``<store>/.lock`` taken with ``fcntl.flock`` (POSIX) or ``msvcrt.locking`` (Windows); the OS drops it
    when the holder dies, so a crashed process cannot leave a stale lock. Waits up to ``timeout`` seconds
    (default :data:`STORE_LOCK_TIMEOUT_S`) and then raises :class:`DatumError`.
    """
    store_dir = Path(store_dir)
    key = os.path.normcase(str(store_dir.resolve()))
    depths: dict[str, int] | None = getattr(_LOCK_TLS, "depths", None)
    if depths is None:
        depths = _LOCK_TLS.depths = {}
    if depths.get(key, 0) > 0:
        depths[key] += 1
        try:
            yield
        finally:
            depths[key] -= 1
        return
    wait = STORE_LOCK_TIMEOUT_S if timeout is None else timeout
    deadline = time.monotonic() + wait
    with _THREAD_LOCKS_GUARD:
        tlock = _THREAD_LOCKS.setdefault(key, threading.Lock())
    if not tlock.acquire(timeout=max(wait, 0.0)):
        raise DatumError(f"store {store_dir} is busy (lock not acquired within {wait:g} s)")
    try:
        store_dir.mkdir(parents=True, exist_ok=True)
        fd = os.open(store_dir / STORE_LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            while not _try_os_lock(fd):
                if time.monotonic() >= deadline:
                    raise DatumError(f"store {store_dir} is locked by another process "
                                     f"(waited {wait:g} s for {STORE_LOCK_FILE})")
                time.sleep(_LOCK_POLL_S)
            depths[key] = 1
            try:
                yield
            finally:
                depths.pop(key, None)
                _release_os_lock(fd)
        finally:
            os.close(fd)
    finally:
        tlock.release()


_store_lock = store_lock


def _safe_subprocess_env(project: Project, a: Analysis, actor: Actor, root: Path,
                         inputs_file: Path, run_file: Path) -> dict[str, str]:
    """Build sanitized environment for solver/script execution without leaking host secrets."""
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if _SECRET_ENV_RE.search(k):
            continue
        if k in _SAFE_ENV_KEYS or k.startswith(("LC_", "WM_", "FOAM_")) or (
            actor.is_person and not _SECRET_ENV_RE.search(k)
        ):
            env[k] = v
    threads = str(max(1, project.runner.threads))
    env.update(
        DATUM_ROOT=str(root),
        DATUM_ANALYSIS=a.name,
        DATUM_INPUTS_FILE=str(inputs_file),
        DATUM_RUN_FILE=str(run_file),
        DATUM_ISSUE=project.working_issue,
        DATUM_ACTOR=actor.label(),
        OMP_NUM_THREADS=threads,
        OPENBLAS_NUM_THREADS=threads,
        MKL_NUM_THREADS=threads,
        NUMEXPR_NUM_THREADS=threads,
        PYTHONIOENCODING="utf-8",
    )
    src = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _hash_and_mtime(path: Path) -> tuple[str, float]:
    """Compute SHA-256 and mtime from a single open file descriptor (no open+stat TOCTOU)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        st_mtime = os.fstat(f.fileno()).st_mtime
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest(), st_mtime


@dataclass
class State:
    """A consistent snapshot: everything loaded plus the computed staleness and requirement results."""

    project: Project
    params: dict[str, Parameter]
    analyses: dict[str, Analysis]
    requirements: dict[str, Requirement]
    runs: list[Run]
    analysis_states: dict[str, engine.AnalysisState]
    results: dict[str, engine.ReqResult]
    decisions: list[Decision]
    evidence: list[Evidence]
    issues: list[Issue]
    order: list[str] = field(default_factory=list)
    waivers: list[Waiver] = field(default_factory=list)
    _req_dom_cache: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    @property
    def stale(self) -> list[str]:
        return [n for n, s in self.analysis_states.items() if s.is_stale]

    @property
    def never_run(self) -> list[str]:
        return [n for n, s in self.analysis_states.items() if s.status == "never_run"]

    def req_counts(self) -> dict[str, int]:
        out = {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")}
        for r in self.results.values():
            out[r.status] += 1
        return out

    def req_domain(self, rid: str) -> str:
        cached = self._req_dom_cache.get(rid)
        if cached is not None:
            return cached
        q = self.requirements.get(rid)
        dom = "aircraft" if q is None else engine.requirement_domain(q, self.params, self.analyses)
        self._req_dom_cache[rid] = dom
        return dom

    def gate_summary(self) -> dict[str, dict[str, int]]:
        specs = engine.domain_specs(self.project, self.analyses, self.requirements, self.params)
        summary = {d.id: {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")} for d in specs}
        for rid, res in self.results.items():
            dom = self.req_domain(rid)
            summary.setdefault(dom, {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")})
            summary[dom][res.status] += 1
        return summary

    def run_by_id(self, run_id: str) -> Run | None:
        return next((r for r in self.runs if r.id == run_id), None)

    def waiver_by_id(self, wid: str) -> Waiver | None:
        return next((w for w in self.waivers if w.id == wid), None)


@dataclass
class RunResult:
    run: Run
    stdout: str = ""
    stderr: str = ""
    warnings: list[str] = field(default_factory=list)


def _require_person(actor: Actor, what: str) -> None:
    if not actor.is_person:
        raise HumanOnly(f"{what} is human-only; {actor.label()} is an agent "
                         f"(agents may run analyses and propose decisions)")


def default_actor() -> Actor:
    env = os.environ.get("DATUM_ACTOR")
    if env:
        return Actor.parse(env)
    try:
        import getpass
        return Actor(kind="person", name=getpass.getuser() or "unknown")
    except Exception:  # pragma: no cover
        return Actor(kind="person", name="unknown")


class Datum:
    def __init__(self, root: str | os.PathLike | None = None):
        self.store = Store(find_root(root))

    @property
    def root(self) -> Path:
        return self.store.root

    @staticmethod
    def init(path: str | os.PathLike, name: str, description: str = "") -> "Datum":
        st = Store(path)
        st.root.mkdir(parents=True, exist_ok=True)
        st.init(name, description)
        return Datum(st.root)

    # ----------------------------------------------------------------- state
    def state(self) -> State:
        return self.state_for(None)

    # ----------------------------------------------------------------- parameters
    def set_parameter(self, pid: str, value: Any, actor: Actor, note: str = "", source: str = "set",
                      force: bool = False) -> Parameter:
        with _store_lock(self.store.dir):
            params = self.store.load_parameters()
            if pid not in params:
                raise DatumError(f"unknown parameter {pid!r}")
            p = params[pid]
            if p.owner != INPUT_OWNER and not force:
                raise DatumError(f"{pid} is owned by analysis {p.owner!r}; its value comes from runs "
                                 f"(use force to override)")
            variant = self.store.load_project().active_variant
            self._apply_value(p, value, variant, source, actor, note)
            self.store.save_parameters(params)
            return p

    def _apply_value(self, p: Parameter, value: Any, variant: str, source: str, actor: Actor, note: str = "") -> bool:
        project_default = self.store.load_project().variants[0]
        variant = variant or project_default
        old = p.current(variant)
        if variant != project_default or variant in p.variant_values:
            p.variant_values[variant] = value
        else:
            p.value = value
        if old == value and p.history:
            return False
        if not p.history and old is not None and old != value:
            p.history.append(HistoryEntry(value=old, source="initial", note="value before the first recorded change"))
        p.history.append(HistoryEntry(value=value, source=source, actor=actor.label(),
                                      note=note if variant == project_default else f"[{variant}] {note}".strip()))
        return True

    # ----------------------------------------------------------------- runs
    def record(self, payload: dict | str | os.PathLike, actor: Actor | None = None, *, command: str | None = None,
               exit_code: int | None = None, duration_s: float | None = None, extra_artefacts: dict | None = None,
               notes: str = "", check_duplicate: bool = True) -> RunResult:
        """Ingest a ``datum.run.json`` stanza (a dict or a file path) as a new run."""
        source_sha = None
        if not isinstance(payload, dict):
            raw = Path(payload).read_bytes()
            source_sha = sha256_bytes(raw)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError as e:
                raise DatumError(f"{payload}: not valid JSON ({e})") from None
        try:
            c = RunContract.model_validate(payload)
        except Exception as e:
            raise DatumError(f"run stanza invalid: {e}") from None
        with _store_lock(self.store.dir):
            analyses = self.store.load_analyses()
            if c.analysis not in analyses:
                raise DatumError(f"unknown analysis {c.analysis!r} (declared: {', '.join(analyses) or 'none'})")
            a = analyses[c.analysis]
            runs = self.store.load_runs()
            if check_duplicate and source_sha and any(r.source_sha256 == source_sha for r in runs):
                raise DatumError("this run file has already been recorded")
            inputs = dict(c.inputs)
            files = inputs.pop("files", None) or {}
            files.update(getattr(c, "files", None) or {})
            if not isinstance(files, dict):
                raise DatumError("inputs.files must be an object {path: sha256}")
            files = {self.store.rel(k): norm_sha(v) for k, v in files.items()}
            arts = {self.store.rel(k): norm_sha(v) for k, v in {**c.artefacts, **(extra_artefacts or {})}.items()}
            if c.actor is None:
                who = actor or default_actor()
            elif isinstance(c.actor, dict):
                who = Actor.model_validate(c.actor)
            else:
                who = Actor.parse(c.actor)
            project = self.store.load_project()
            run = Run(id=self.store.next_run_id(a.name), analysis=a.name, issue=c.issue or project.working_issue,
                      variant=project.active_variant, time=c.time or now_iso(), actor=who, inputs=inputs, files=files,
                      outputs=dict(c.outputs), artefacts=arts, command=command, exit_code=exit_code,
                      duration_s=duration_s, source_sha256=source_sha, notes=" ".join(x for x in (c.notes, notes) if x),
                      failures=[Failure.model_validate(f) for f in c.failures])
            warnings = self._apply_outputs(run, a, who)
            missing = [p for p in a.produces if p not in run.outputs]
            if missing:
                warnings.append(f"run has no value for declared output(s): {', '.join(missing)}")
            unrecorded = [p for p in a.consumes if p not in run.inputs]
            if unrecorded:
                warnings.append(f"run does not record consumed input(s): {', '.join(unrecorded)}")
            self.store.save_run(run)
            return RunResult(run, warnings=warnings)

    def _apply_outputs(self, run: Run, a: Analysis, actor: Actor) -> list[str]:
        params = self.store.load_parameters()
        warnings = []
        changed = False
        for pid, v in run.outputs.items():
            p = params.get(pid)
            if p is None:
                if pid in a.produces:
                    val_kind = type(v).__name__ if v is not None else "value"
                    p = params[pid] = Parameter(
                        id=pid,
                        label=pid.replace("_", " "),
                        owner=a.name,
                        description=f"Auto-registered {val_kind} output from {a.name}; declare unit/tolerance in parameters.yaml",
                    )
                else:
                    continue  # extra outputs stay in the run only
            if p.owner != a.name:
                if pid in a.produces:
                    warnings.append(f"{pid} is owned by {p.owner!r}, not {a.name!r}; register not updated")
                continue
            changed |= self._apply_value(p, v, run.variant or "", run.id, actor)
        if changed:
            self.store.save_parameters(params)
        return warnings

    def collect(self, analysis: str, actor: Actor, notes: str = "") -> RunResult:
        """Record a run of an analysis executed elsewhere by reading its outputs with its reader."""
        a = self._analysis(analysis)
        if a.reader is None:
            raise DatumError(f"analysis {analysis!r} has no reader; record a datum.run.json instead")
        with _store_lock(self.store.dir):
            inputs, files = self._snapshot(a)
        payload = self._read_outputs(a, inputs, files)
        return self.record(payload, actor, extra_artefacts=self._hash_artefacts(a),
                           notes=notes or "inputs are the register values at collection time")

    def _analysis(self, name: str) -> Analysis:
        analyses = self.store.load_analyses()
        if name not in analyses:
            raise NotFound(f"unknown analysis {name!r}")
        return analyses[name]

    def _snapshot(self, a: Analysis) -> tuple[dict, dict]:
        project = self.store.load_project()
        params = self.store.load_parameters()
        inputs = {pid: params[pid].current(project.active_variant) for pid in a.consumes if pid in params}
        all_files = list(dict.fromkeys([*a.files, *self.store.expand_globs(a.files_glob)]))
        files = {rel: sha256_file(self.store.path(rel)) for rel in all_files if self.store.path(rel).is_file()}
        return inputs, files

    def _hash_artefacts(self, a: Analysis) -> dict[str, str]:
        return {rel: sha256_file(self.store.path(rel)) for rel in a.artefacts if self.store.path(rel).is_file()}

    def _read_outputs(self, a: Analysis, inputs: dict, files: dict) -> dict:
        r = a.reader
        assert r is not None
        norm = normalize_importer_kind(r.adapter)
        if has_importer(norm):
            try:
                payload = import_payload(norm, self.store, r.file, r.map, r.options, a)
            except (DatumError, OSError, KeyError, ValueError) as e:
                raise DatumError(f"{a.name}: reading outputs with the {r.adapter} importer failed: {e}") from None
            all_inputs = {**inputs, **payload.inputs}
            all_files = {**files, **payload.files}
            stanza: dict[str, Any] = {
                "analysis": a.name,
                "inputs": {**all_inputs, "files": all_files},
                "outputs": payload.outputs,
            }
            if payload.artefacts:
                stanza["artefacts"] = payload.artefacts
            if payload.failures:
                stanza["failures"] = payload.failures
            if payload.notes:
                stanza["notes"] = payload.notes
            return stanza
        try:
            outputs = read_all(r.adapter, self.store.path(r.file), r.map, r.options)
        except (DatumError, OSError, KeyError, ValueError) as e:
            raise DatumError(f"{a.name}: reading outputs with the {r.adapter} adapter failed: {e}") from None
        return {"analysis": a.name, "inputs": {**inputs, "files": files}, "outputs": outputs}

    def import_verification(self, kind: str, source: str | list[str], analysis: str, actor: Actor,
                            options: dict[str, Any] | None = None, notes: str = "") -> RunResult:
        """Run a rich verification importer and record a Run with outputs, hashed files, and failures."""
        norm = normalize_importer_kind(kind)
        a = self._analysis(analysis)
        inputs, files = self._snapshot(a)
        mapping = (dict(a.reader.map) if a.reader and normalize_importer_kind(a.reader.adapter) == norm
                   else {pid: pid for pid in a.produces})
        merged_opts = dict(a.reader.options) if a.reader and normalize_importer_kind(a.reader.adapter) == norm else {}
        if options:
            merged_opts.update(options)
        try:
            payload = import_payload(norm, self.store, source, mapping, merged_opts, a)
        except (DatumError, OSError, KeyError, ValueError) as e:
            raise DatumError(f"{a.name}: importing with {kind} failed: {e}") from None
        all_inputs = {**inputs, **payload.inputs}
        all_files = {**files, **payload.files}
        all_arts = {**self._hash_artefacts(a), **payload.artefacts}
        stanza: dict[str, Any] = {
            "analysis": a.name,
            "inputs": {**all_inputs, "files": all_files},
            "outputs": payload.outputs,
            "failures": payload.failures,
            "notes": payload.notes,
        }
        return self.record(stanza, actor, extra_artefacts=all_arts, notes=notes, check_duplicate=False)

    def import_evidence(self, kind: str, source: str | list[str], requirement: str, actor: Actor,
                        options: dict[str, Any] | None = None, notes: str = "") -> Evidence:
        """Run a verification importer and attach the hashed files & failures as Evidence on a requirement."""
        if requirement not in self.store.load_requirements():
            raise DatumError(f"unknown requirement {requirement!r}")
        norm = normalize_importer_kind(kind)
        opts = dict(options or {})
        explicit_result = opts.pop("result", None)
        try:
            payload = import_payload(norm, self.store, source, {}, opts, None)
        except (DatumError, OSError, KeyError, ValueError) as e:
            raise DatumError(f"{requirement}: importing evidence with {kind} failed: {e}") from None
        if explicit_result in ("pass", "fail", "marginal"):
            result = explicit_result
        else:
            has_fail = bool(payload.failures)
            if not has_fail:
                for k, v in payload.outputs.items():
                    if any(tok in k for tok in ("fail", "crit", "reject")) and isinstance(v, (int, float)) and v > 0:
                        has_fail = True
                        break
            result = "fail" if has_fail else "pass"
        primary_file: str | None = None
        primary_sha: str | None = None
        if payload.files:
            primary_file, primary_sha = next(iter(payload.files.items()))
        note = " ".join(x for x in (payload.notes, notes) if x)
        e = Evidence(
            id=self.store.next_evidence_id(),
            requirement=requirement,
            result=result,
            file=primary_file,
            sha256=primary_sha,
            files=dict(payload.files),
            note=note,
            actor=actor,
            failures=[Failure.model_validate(f) for f in payload.failures],
            metrics=dict(payload.outputs),
            source_kind=norm,
        )
        self.store.save_evidence(e)
        return e

    def run(self, analysis: str, actor: Actor, echo: bool = False) -> RunResult:
        """Execute an analysis's declared command under the project's CPU settings and record the run.

        The store lock is held only while the inputs are read and while the run is recorded, never while the
        command executes, so readers (and the web UI) are not frozen behind a long solve.
        """
        with _store_lock(self.store.dir):
            a = self._analysis(analysis)
            project = self.store.load_project()
            if not a.command:
                raise DatumError(f"analysis {analysis!r} has no command; it is recorded manually (datum record)")
            if not actor.is_person and not project.runner.allow_agent_runs:
                raise DatumError("this project does not allow agents to run analyses")
            inputs, files = self._snapshot(a)
        tmp = self.store.dir / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        cwd = self.store.path(a.cwd)
        legacy_run_file = cwd / "datum.run.json"
        if legacy_run_file.exists():
            legacy_run_file.unlink()
        args = shlex.split(a.command, posix=True)
        if args and args[0] in ("python", "python3", "py"):
            args[0] = sys.executable
        kwargs: dict[str, Any] = {}
        prio = project.runner.priority
        if os.name == "nt":
            kwargs["creationflags"] = {"normal": 0, "low": 0x4000, "idle": 0x40}[prio]
        elif prio != "normal":
            inc = 10 if prio == "low" else 19
            kwargs["preexec_fn"] = lambda: os.nice(inc)  # noqa: E731

        inputs_file: Path | None = None
        proc: subprocess.Popen[str] | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=tmp, prefix=f"{a.name}.", suffix=".inputs.json", delete=False
            ) as tf:
                inputs_file = Path(tf.name)
                tf.write(json.dumps({
                    "analysis": a.name,
                    "issue": project.working_issue,
                    "variant": project.active_variant,
                    "inputs": inputs,
                    "files": files,
                    "root": str(self.root),
                }, indent=2))
            with tempfile.TemporaryDirectory(dir=tmp, prefix=f"run-{a.name}-") as run_td:
                run_file = Path(run_td) / "datum.run.json"
                env = _safe_subprocess_env(project, a, actor, self.root, inputs_file, run_file)
                t0 = time.time()
                try:
                    proc = subprocess.Popen(
                        args,
                        cwd=cwd,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        start_new_session=(os.name != "nt"),
                        **kwargs,
                    )
                    stdout, stderr = proc.communicate(timeout=project.runner.timeout_s)
                except FileNotFoundError as e:
                    raise DatumError(f"{a.name}: cannot start {args[0]!r}: {e}") from None
                except subprocess.TimeoutExpired:
                    if proc is not None:
                        if os.name != "nt":
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                        else:
                            proc.kill()
                        try:
                            proc.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            pass
                    raise DatumError(f"{a.name}: timed out after {project.runner.timeout_s} s") from None
                dt = round(time.time() - t0, 3)
                if echo and stdout:
                    sys.stdout.write(stdout)
                allowed_rc = {0, *a.tolerate_exit_codes}
                if proc.returncode not in allowed_rc:
                    tail = "\n".join((stderr or stdout).strip().splitlines()[-8:])
                    raise DatumError(f"{a.name}: command exited {proc.returncode}; no run recorded\n{tail}")
                arts = self._hash_artefacts(a)
                actual_run_file = run_file if run_file.exists() else (legacy_run_file if legacy_run_file.exists() else None)
                if actual_run_file is not None:
                    res = self.record(
                        actual_run_file,
                        actor,
                        command=a.command,
                        exit_code=proc.returncode,
                        duration_s=dt,
                        extra_artefacts=arts,
                        check_duplicate=False,  # a fresh run may legitimately repeat an earlier stanza
                    )
                    actual_run_file.unlink(missing_ok=True)
                elif a.reader is not None:
                    payload = self._read_outputs(a, inputs, files)
                    res = self.record(
                        payload,
                        actor,
                        command=a.command,
                        exit_code=proc.returncode,
                        duration_s=dt,
                        extra_artefacts=arts,
                        notes=f"inputs recorded by the runner at launch; outputs read by the {a.reader.adapter} adapter",
                    )
                else:
                    raise DatumError(f"{a.name}: command finished but wrote no datum.run.json and the analysis has no reader")
                res.stdout, res.stderr = stdout, stderr
                log = "\n".join(x for x in (stdout.strip(), stderr.strip()) if x)
                if log:
                    res.run.log = log[-8000:]
                    with _store_lock(self.store.dir):
                        self.store._write_json(self.store.run_file(res.run), res.run)
                return res
        finally:
            if inputs_file is not None:
                inputs_file.unlink(missing_ok=True)
            legacy_run_file.unlink(missing_ok=True)

    def rerun_plan(self, include_never_run: bool = True, domain: str | None = None) -> list[str]:
        s = self.state()
        eligible = {
            n for n in s.order
            if s.analysis_states[n].is_stale or (include_never_run and s.analysis_states[n].status == "never_run")
        }
        if not domain:
            return [n for n in s.order if n in eligible]
        dom_norm = domain.strip().lower()
        wanted = {n for n in eligible if engine.analysis_domain(s.analyses[n]).lower() == dom_norm}
        # Include stale/never-run upstream prerequisites so downstream runs always consume fresh outputs.
        frontier = list(wanted)
        while frontier:
            cur = frontier.pop()
            for u in engine.upstream(s.analyses[cur], s.params, s.analyses):
                if u in eligible and u not in wanted:
                    wanted.add(u)
                    frontier.append(u)
        return [n for n in s.order if n in wanted]

    def rerun(self, actor: Actor, include_never_run: bool = True, domain: str | None = None) -> list[RunResult]:
        """Re-run stale analyses in dependency order, recomputing after each one.

        Analyses with a declared ``command`` are executed via :meth:`run`. Collector-only analyses
        (no ``command``, but a declared ``reader``) are refreshed via :meth:`collect`. Truly manual
        analyses (neither ``command`` nor ``reader``) are skipped cleanly.
        """
        done: list[RunResult] = []
        attempted: set[str] = set()
        while True:
            todo = [n for n in self.rerun_plan(include_never_run, domain=domain) if n not in attempted]
            if not todo:
                return done
            name = todo[0]
            attempted.add(name)
            a = self._analysis(name)
            if a.command:
                done.append(self.run(name, actor))
            elif a.reader is not None:
                project = self.store.load_project()
                if not actor.is_person and not project.runner.allow_agent_runs:
                    raise DatumError("this project does not allow agents to run analyses")
                done.append(self.collect(name, actor))
            else:
                continue  # manual analyses need a person to record them

    # ----------------------------------------------------------------- decisions
    def propose(self, title: str, actor: Actor, change: str = "", rationale: str = "",
                evidence: list[str] | None = None, affects: list[str] | None = None,
                set_values: dict[str, Any] | None = None) -> Decision:
        params = self.store.load_parameters()
        for pid in (set_values or {}):
            if pid not in params:
                raise DatumError(f"decision sets unknown parameter {pid!r}")
            if params[pid].owner != INPUT_OWNER:
                raise DatumError(f"decision cannot set {pid!r}: it is owned by analysis {params[pid].owner!r}")
        affects = list(affects or [])
        for pid in set_values or {}:
            if pid not in affects:
                affects.append(pid)
        d = Decision(id=self.store.next_decision_id(), title=title, change=change, rationale=rationale,
                     evidence=list(evidence or []), affects=affects, set=dict(set_values or {}), proposed_by=actor)
        self.store.save_decision(d)
        return d

    def _decision(self, did: str) -> Decision:
        for d in self.store.load_decisions():
            if d.id == did:
                return d
        raise NotFound(f"unknown decision {did!r}")

    def approve(self, did: str, actor: Actor, note: str = "") -> Decision:
        _require_person(actor, "Approving a decision")
        d = self._decision(did)
        if d.status != "proposed":
            raise DatumError(f"{did} is already {d.status}")
        # Validate every parameter change up front so approval is atomic (no partial register writes).
        if d.set:
            params = self.store.load_parameters()
            for pid in d.set:
                if pid not in params:
                    raise DatumError(f"decision {did} sets unknown parameter {pid!r}")
                if params[pid].owner != INPUT_OWNER:
                    raise DatumError(
                        f"decision {did} cannot set {pid!r}: it is owned by analysis {params[pid].owner!r}"
                    )
        for pid, v in d.set.items():
            self.set_parameter(pid, v, actor, note=d.title, source=d.id)
        d.status, d.approved_by, d.approved_at, d.resolution_note = "approved", actor, now_iso(), note
        self.store.save_decision(d)
        return d

    def reject(self, did: str, actor: Actor, note: str = "") -> Decision:
        _require_person(actor, "Rejecting a decision")
        d = self._decision(did)
        if d.status != "proposed":
            raise DatumError(f"{did} is already {d.status}")
        d.status, d.approved_by, d.approved_at, d.resolution_note = "rejected", actor, now_iso(), note
        self.store.save_decision(d)
        return d

    # ----------------------------------------------------------------- evidence
    def add_evidence(self, requirement: str, result: str, actor: Actor, file: str | None = None,
                     run: str | None = None, note: str = "") -> Evidence:
        if requirement not in self.store.load_requirements():
            raise DatumError(f"unknown requirement {requirement!r}")
        sha = None
        if file:
            p = self.store.path(file)
            if not p.is_file():
                raise DatumError(f"evidence file not found: {file}")
            sha, file = sha256_file(p), self.store.rel(p)
        e = Evidence(id=self.store.next_evidence_id(), requirement=requirement, result=result, file=file, sha256=sha,
                     run=run, note=note, actor=actor)
        self.store.save_evidence(e)
        return e

    # ----------------------------------------------------------------- requirement thresholds
    def confirm_threshold(self, rid: str, actor: Actor, note: str = "") -> Requirement:
        """A person confirms a provisional threshold as it stands. Human-only."""
        _require_person(actor, "Confirming a requirement threshold")
        reqs = self.store.load_requirements()
        q = reqs.get(rid)
        if q is None:
            raise NotFound(f"unknown requirement {rid!r}")
        line = f"Threshold {q.describe()} confirmed by {actor.name} on {now_iso()[:10]}" + (f": {note}" if note else ".")
        q.provisional = ""
        q.notes = (q.notes + "\n" if q.notes else "") + line
        self.store.save_requirements(reqs)
        return q

    def set_threshold(self, rid: str, threshold: float | str, actor: Actor, note: str = "") -> Requirement:
        """A person changes a threshold (a number or "param:<id>"); this also confirms it. Human-only."""
        _require_person(actor, "Changing a requirement threshold")
        reqs = self.store.load_requirements()
        q = reqs.get(rid)
        if q is None:
            raise NotFound(f"unknown requirement {rid!r}")
        old = q.describe()
        new = Requirement.model_validate({**q.model_dump(), "threshold": threshold, "provisional": ""})
        if new.threshold_ref and new.threshold_ref not in self.store.load_parameters():
            raise DatumError(f"threshold names unknown parameter {new.threshold_ref!r}")
        line = f"Threshold changed from {old} to {new.describe()} by {actor.name} on {now_iso()[:10]}" + (
            f": {note}" if note else ".")
        new.notes = (q.notes + "\n" if q.notes else "") + line
        reqs[rid] = new
        self.store.save_requirements(reqs)
        return new

    # ----------------------------------------------------------------- record a result from a form
    def record_result(self, analysis: str, actor: Actor, outputs: dict[str, Any], used_current_inputs: bool = True,
                      inputs: dict[str, Any] | None = None, notes: str = "", file_name: str | None = None,
                      file_bytes: bytes | None = None) -> RunResult:
        """Record a run someone did by hand (or elsewhere): the outputs they read off, optionally a result file.

        With ``used_current_inputs`` the run is stamped with today's values of everything the analysis consumes
        and today's hashes of its input files, which is what "I ran it on the current design" means. A JSON file
        that is itself a ``datum.run.json`` stanza is recorded as it is. Any other file is kept under
        ``.datum/attachments/`` and hashed as an artefact of the run.
        """
        a = self.store.load_analyses().get(analysis)
        if a is None:
            raise NotFound(f"unknown analysis {analysis!r}")
        artefacts: dict[str, str] = {}
        if file_bytes is not None:
            name = "".join(c if c.isalnum() or c in "._-" else "_" for c in (file_name or "result"))[:120] or "result"
            if name.lower().endswith(".json"):
                try:
                    stanza = json.loads(file_bytes.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    stanza = None
                if isinstance(stanza, dict) and "outputs" in stanza:
                    stanza.setdefault("analysis", analysis)
                    if stanza["analysis"] != analysis:
                        raise DatumError(f"the file is a run of {stanza['analysis']!r}, not {analysis!r}")
                    if notes:
                        stanza["notes"] = " ".join(x for x in (stanza.get("notes", ""), notes) if x)
                    return self.record(stanza, actor)
            folder = self.store.dir / "attachments" / analysis
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{now_iso()[:19].replace(':', '').replace('-', '')}-{name}"
            path.write_bytes(file_bytes)
            artefacts[self.store.rel(path)] = sha256_bytes(file_bytes)
        if not outputs:
            raise DatumError("give at least one output value (or a datum.run.json file)")
        unknown = [k for k in outputs if k not in a.produces]
        if unknown:
            raise DatumError(f"{analysis} does not produce {', '.join(unknown)}")
        used: dict[str, Any] = {}
        if used_current_inputs:
            params = self.store.load_parameters()
            variant = self.store.load_project().active_variant
            used = {pid: params[pid].current(variant) for pid in a.consumes if pid in params}
            files = {}
            for rel in dict.fromkeys([*a.files, *self.store.expand_globs(a.files_glob)]):
                p = self.store.path(rel)
                if p.is_file():
                    files[rel] = sha256_file(p)
            if files:
                used["files"] = files
        used.update(inputs or {})
        return self.record({"analysis": analysis, "inputs": used, "outputs": outputs, "artefacts": artefacts,
                            "notes": notes or "recorded from the web form"}, actor)

    # ----------------------------------------------------------------- issue (freeze)
    @staticmethod
    def _blocks_unverified(req: Requirement, project: Project) -> bool:
        if req.block_unverified is not None:
            return req.block_unverified
        return project.policy.block_unverified_requirements

    @classmethod
    def _collect_blockers(cls, s: State) -> tuple[list[WaivedBlocker], list[str], list[str], list[str], list[str]]:
        """Return ``(blockers, stale_legacy, failing, blocked_unverified, non_waivable)``."""
        blockers: list[WaivedBlocker] = []
        stale_legacy: list[str] = []
        failing: list[str] = []
        blocked_unverified: list[str] = []
        non_waivable: list[str] = []

        for n, st in s.analysis_states.items():
            if st.needs_run:
                stale_legacy.append(n)
                why = "; ".join(c.detail for c in st.stale_checks()[:2]) or st.status
                blockers.append(WaivedBlocker(
                    id=n, kind="analysis", domain=engine.analysis_domain(s.analyses[n]),
                    status=st.status, detail=why,
                ))

        for rid, res in s.results.items():
            q = res.req
            if q.gate != "block":
                continue
            dom = s.req_domain(rid)
            if res.status == "stale":
                stale_legacy.append(f"requirement {rid}")
                blockers.append(WaivedBlocker(
                    id=rid, kind="requirement", domain=dom, status="stale",
                    value=res.value, threshold=res.threshold, detail=res.detail,
                ))
                if not q.waivable:
                    non_waivable.append(rid)
            elif res.status == "fail":
                failing.append(rid)
                blockers.append(WaivedBlocker(
                    id=rid, kind="requirement", domain=dom, status="fail",
                    value=res.value, threshold=res.threshold, detail=res.detail,
                ))
                if not q.waivable:
                    non_waivable.append(rid)
            elif res.status == "unverified" and cls._blocks_unverified(q, s.project):
                blocked_unverified.append(rid)
                blockers.append(WaivedBlocker(
                    id=rid, kind="requirement", domain=dom, status="unverified",
                    value=None, threshold=res.threshold, detail=res.detail,
                ))
                if not q.waivable:
                    non_waivable.append(rid)

        return blockers, stale_legacy, failing, blocked_unverified, non_waivable

    def issue_precheck(self, variant: str | None = None, *, state: State | None = None) -> dict[str, Any]:
        """What would stop an issue right now across every verification domain."""
        s = state if state is not None else self.state_for(variant)
        blockers, _, failing, blocked_unverified, non_waivable = self._collect_blockers(s)
        stale = [n for n, a in s.analysis_states.items() if a.needs_run]
        stale_reqs = [r for r, res in s.results.items() if res.status == "stale" and res.req.gate == "block"]
        specs = engine.domain_specs(s.project, s.analyses, s.requirements, s.params)
        gs = s.gate_summary()
        by_domain: dict[str, dict[str, Any]] = {}
        for d in specs:
            d_stale = [n for n in stale if engine.analysis_domain(s.analyses[n]) == d.id]
            d_stale_reqs = [r for r in stale_reqs if s.req_domain(r) == d.id]
            d_failing = [r for r in failing if s.req_domain(r) == d.id]
            d_unv = [r for r in blocked_unverified if s.req_domain(r) == d.id]
            d_nw = [r for r in non_waivable if s.req_domain(r) == d.id]
            by_domain[d.id] = {
                "id": d.id,
                "label": d.label,
                "order": d.order,
                "ok": not (d_stale or d_stale_reqs or d_failing or d_unv),
                "counts": gs.get(d.id, {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")}),
                "stale": d_stale,
                "stale_requirements": d_stale_reqs,
                "failing": d_failing,
                "blocked_unverified": d_unv,
                "non_waivable": d_nw,
            }
        non_waivable_set = set(non_waivable)
        waivable_blockers = [
            b.model_dump(mode="json") for b in blockers
            if not (b.kind == "requirement" and b.id in non_waivable_set)
        ]
        return {
            "variant": s.project.active_variant,
            "stale": stale,
            "stale_requirements": stale_reqs,
            "failing": failing,
            "marginal": [r for r, res in s.results.items() if res.status == "marginal"],
            "unverified": [r for r, res in s.results.items() if res.status == "unverified"],
            "blocked_unverified": blocked_unverified,
            "unverified_analyses": [n for n, a in s.analysis_states.items() if a.status == "unverified"],
            "baselines": {n: s.analyses[n].baseline for n, a in s.analysis_states.items() if a.status == "baseline"},
            "non_waivable": non_waivable,
            "waivable_blockers": waivable_blockers,
            "blockers": [b.model_dump(mode="json") for b in blockers],
            "by_domain": by_domain,
            "ok": not blockers,
        }

    def issue(self, name: str, actor: Actor, waive: str | None = None, variant: str | None = None, *,
              waive_scope: str = "", waive_mitigation: str = "", waive_expires: str | None = None,
              waive_items: list[str] | None = None) -> Issue:
        _require_person(actor, "Issuing a configuration")
        with _store_lock(self.store.dir):
            s = self._issue_state(name, variant)
            blockers, stale, failing, blocked_unverified, non_waivable = self._collect_blockers(s)
            if non_waivable:
                raise DatumError(f"refusing to issue {name}: non-waivable blocker(s): {', '.join(non_waivable)}")
            waiver_record: Waiver | None = None
            if blockers:
                reason = (waive or "").strip()
                if not reason:
                    bits = []
                    if stale:
                        bits.append("stale or never run: " + ", ".join(stale))
                    if failing:
                        bits.append("failing: " + ", ".join(failing))
                    if blocked_unverified:
                        bits.append("unverified: " + ", ".join(blocked_unverified))
                    raise DatumError(f"refusing to issue {name}: " + "; ".join(bits) + ' (fix, or --waive "reason")')
                min_chars = max(1, s.project.policy.min_waiver_chars)
                if len(reason) < min_chars:
                    raise DatumError(f"refusing to issue {name}: waiver reason must be at least {min_chars} characters")
                if waive_items is not None:
                    ack = {x.strip() for x in waive_items if x and x.strip()}
                    missing = [b.id for b in blockers if b.id not in ack]
                    if missing:
                        raise DatumError(
                            f"refusing to issue {name}: waiver does not acknowledge active blocker(s): {', '.join(missing)}"
                        )
                waiver_record = Waiver(
                    id=self.store.next_waiver_id(),
                    issue=name,
                    blockers=blockers,
                    reason=reason,
                    scope=(waive_scope or "").strip(),
                    mitigation=(waive_mitigation or "").strip(),
                    expires=(waive_expires.strip() if waive_expires and waive_expires.strip() else None),
                    actor=actor,
                )
                w_body = json.dumps(waiver_record.model_dump(mode="json", exclude={"sha256"}), sort_keys=True)
                waiver_record.sha256 = sha256_bytes(w_body.encode("utf-8"))
            issue = self._freeze(
                s, name, actor, stale, failing,
                waiver=waiver_record.reason if waiver_record else None,
                waiver_record=waiver_record,
                blocked_unverified=blocked_unverified,
            )
            if waiver_record is not None:
                self.store.save_waiver(waiver_record)
            return issue

    def import_issue(self, name: str, record: str, actor: Actor, sha256: str | None = None,
                     record_time: str | None = None, note: str = "", variant: str | None = None) -> Issue:
        """Mirror an issue made outside Datum (an ISSUE.txt, a release in another system).

        Nobody signs anything off here, so agents may import. The snapshot is today's state, labelled with the
        external record and its hash; stale and failing items are recorded, not refused, and no waiver is needed.
        """
        with _store_lock(self.store.dir):
            s = self._issue_state(name, variant)
            p = self.store.path(record)
            digest = None
            if p.is_file():
                resolved = p.resolve()
                try:
                    resolved.relative_to(self.root.resolve())
                except ValueError as exc:
                    raise DatumError(f"record {record!r} resolves outside the project root") from exc
                digest, st_mtime = _hash_and_mtime(resolved)
                if sha256 and norm_sha(sha256) != digest:
                    raise DatumError(f"{record}: sha256 is {digest}, not the {norm_sha(sha256)} given")
                record = self.store.rel(resolved)
                if record_time is None:
                    record_time = _dt.datetime.fromtimestamp(st_mtime, tz=_dt.timezone.utc).isoformat(timespec="seconds")
            elif sha256:
                ref = record.strip()
                if ref.startswith(("/", "\\")) or PureWindowsPath(ref).drive                         or ".." in PurePosixPath(ref.replace("\\", "/")).parts:
                    raise DatumError(f"record {record!r} is a path outside the project; "
                                     "give a project-relative path or an opaque reference")
                digest = norm_sha(sha256)
            else:
                raise DatumError(f"record {record} is not a file here; give its sha256 to import it by reference")
            _, stale, failing, blocked_unverified, _ = self._collect_blockers(s)
            return self._freeze(
                s, name, actor, stale, failing,
                blocked_unverified=blocked_unverified,
                imported=ImportedRecord(record=record, sha256=digest, record_time=record_time, note=note),
            )

    def _issue_state(self, name: str, variant: str | None) -> State:
        if self.store.issue_file(name).exists():
            raise DatumError(f"issue {name} already exists; issues are immutable")
        project = self.store.load_project()
        if variant and variant not in project.variants:
            raise DatumError(f"unknown variant {variant!r} (have {', '.join(project.variants)})")
        return self.state_for(variant)

    @staticmethod
    def _blockers(s: State) -> tuple[list[str], list[str], list[str], list[str]]:
        _, stale, failing, blocked_unverified, non_waivable = Datum._collect_blockers(s)
        return stale, failing, blocked_unverified, non_waivable

    def _freeze(self, s: State, name: str, actor: Actor, stale: list[str], failing: list[str],
                waiver: str | None = None, imported: ImportedRecord | None = None,
                waiver_record: Waiver | None = None, blocked_unverified: list[str] | None = None) -> Issue:
        with _store_lock(self.store.dir):
            if self.store.issue_file(name).exists():
                raise DatumError(f"issue {name} already exists; issues are immutable")
            project = s.project  # active_variant reflects the variant being issued
            latest = engine.latest_runs(s.runs, project.active_variant, project.variants[0])
            files: dict[str, str] = {}
            artefacts: list[Artefact] = []
            for a in s.analyses.values():
                all_files = list(dict.fromkeys([*a.files, *self.store.expand_globs(a.files_glob)]))
                run = latest.get(a.name)
                if run:
                    for rel in run.files:
                        if rel not in all_files:
                            all_files.append(rel)
                for rel in all_files:
                    p = self.store.path(rel)
                    if p.is_file():
                        files[rel] = sha256_file(p)
                for rel in a.artefacts:
                    p = self.store.path(rel)
                    if p.is_file():
                        artefacts.append(Artefact(path=rel, sha256=sha256_file(p), produced_by=run.id if run else None))
            draft = Issue(
                name=name, variant=project.active_variant, parent=project.current_issue, actor=actor,
                parameters={pid: p.current(project.active_variant) for pid, p in s.params.items()},
                runs={n: r.id for n, r in latest.items()},
                run_hashes={r.id: sha256_file(self.store.run_file(r)) for r in latest.values()},
                files=files, artefacts=artefacts, requirements={r: res.status for r, res in s.results.items()},
                stale=stale, failing=failing, blocked_unverified=list(blocked_unverified or []),
                waiver=waiver, waiver_id=waiver_record.id if waiver_record else None,
                waiver_record=waiver_record, gate_summary=s.gate_summary(),
                unverified=[n for n, a in s.analysis_states.items() if a.status == "unverified"],
                baselines={n: s.analyses[n].baseline or "" for n, a in s.analysis_states.items() if a.status == "baseline"},
                imported=imported, manifest_sha256="pending",
            )
            body = json.dumps(draft.model_dump(mode="json", exclude={"manifest_sha256"}), sort_keys=True)
            issue = draft.model_copy(update={"manifest_sha256": sha256_bytes(body.encode("utf-8"))})
            self.store.save_issue(issue)
            saved = self.store.load_project()
            saved.current_issue = name
            self.store.save_project(saved)
            return issue

    # ----------------------------------------------------------------- variants
    def set_variant(self, variant: str, actor: Actor | None = None) -> Project:
        project = self.store.load_project()
        if variant not in project.variants:
            raise DatumError(f"unknown variant {variant!r} (have {', '.join(project.variants)})")
        project.active_variant = variant
        self.store.save_project(project)
        return project

    def state_for(self, variant: str | None = None) -> State:
        """State computed as if ``variant`` were active (nothing is saved)."""
        st = self.store
        with _store_lock(st.dir):  # one consistent read of the store files; computation happens unlocked
            project = st.load_project()
            params, analyses, reqs = st.load_parameters(), st.load_analyses(), st.load_requirements()
            runs, evidence = st.load_runs(), st.load_evidence()
            decisions, issues, waivers = st.load_decisions(), st.load_issues(), st.load_waivers()
        if variant is not None:
            if variant not in project.variants:
                raise DatumError(f"unknown variant {variant!r}")
            project.active_variant = variant
        file_cache = engine.FileCache(st)
        states = engine.compute_staleness(project, params, analyses, runs, file_cache)
        results = {
            rid: engine.evaluate_requirement(r, params, states, project, evidence, files=file_cache)
            for rid, r in reqs.items()
        }
        return State(project, params, analyses, reqs, runs, states, results, decisions, evidence,
                     issues, list(states), waivers)

    # ----------------------------------------------------------------- outputs
    def report(self, out: str | os.PathLike | None = None) -> Path:
        from .report import render
        path = Path(out) if out else self.root / "datum-report.html"
        path.write_text(render(self.state()), encoding="utf-8")
        return path

    def pack(self, issue: str, out: str | os.PathLike | None = None) -> Path:
        """Write the issue evidence pack (self-contained HTML, prints to PDF) and return its path."""
        from .pack import render
        html_text = render(self.state(), issue)
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in issue)
        path = Path(out) if out else self.root / f"datum-pack-{safe}.html"
        if path.is_dir():
            path = path / f"datum-pack-{safe}.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html_text, encoding="utf-8")
        return path

    def index(self) -> Path:
        from .index import rebuild
        return rebuild(self.store, self.state())

    # ----------------------------------------------------------------- v1 -> v2 migration
    def _immutable_hashes(self) -> dict[str, str]:
        """SHA-256 of every immutable record JSON under .datum/{runs,decisions,evidence,issues,waivers}."""
        out: dict[str, str] = {}
        for sub in ("runs", "decisions", "evidence", "issues", "waivers"):
            d = self.store.dir / sub
            if not d.exists():
                continue
            for f in sorted(d.rglob("*.json")):
                rel = f.relative_to(self.store.dir).as_posix()
                out[rel] = sha256_file(f)
        return out

    def migrate_v2(
        self,
        *,
        analysis_domains: dict[str, str] | None = None,
        requirement_domains: dict[str, str] | None = None,
        block_unverified_requirements: bool | None = None,
        min_waiver_chars: int | None = None,
        dry_run: bool = False,
        verify_immutable: bool = True,
        rebuild_index: bool = True,
    ) -> dict[str, Any]:
        """Idempotent, zero-loss additive upgrade of a Datum v1 project to schema v2 (4-pillar verification).

        Never deletes ``.datum/`` or modifies any immutable run, decision, evidence, issue, or waiver JSON file.
        """
        before_hashes = self._immutable_hashes() if verify_immutable else {}
        project = self.store.load_project()
        params = self.store.load_parameters()
        analyses = self.store.load_analyses()
        reqs = self.store.load_requirements()

        a_map = {k.strip(): v.strip() for k, v in (analysis_domains or {}).items() if k.strip() and v.strip()}
        r_map = {k.strip(): v.strip() for k, v in (requirement_domains or {}).items() if k.strip() and v.strip()}
        unknown_a = sorted(k for k in a_map if k not in analyses)
        if unknown_a:
            raise DatumError(f"unknown analysis in domain map: {', '.join(unknown_a)}")
        unknown_r = sorted(k for k in r_map if k not in reqs)
        if unknown_r:
            raise DatumError(f"unknown requirement in domain map: {', '.join(unknown_r)}")

        schema_before = project.schema_version
        schema_upgraded = schema_before < 2
        if schema_upgraded:
            project.schema_version = 2

        existing_doms = {d.id for d in project.domains}
        added_domains: list[str] = []
        for d in DEFAULT_DOMAINS:
            if d["id"] not in existing_doms:
                project.domains.append(DomainSpec(**d))
                existing_doms.add(d["id"])
                added_domains.append(d["id"])
        next_order = max((d.order for d in project.domains), default=0)
        for dom in dict.fromkeys([*a_map.values(), *r_map.values()]):
            if dom not in existing_doms:
                next_order += 1
                label = dom.replace("_", " ").replace("-", " ").title()
                project.domains.append(DomainSpec(id=dom, label=label, order=next_order))
                existing_doms.add(dom)
                added_domains.append(dom)

        policy_changed = False
        if block_unverified_requirements is not None:
            if project.policy.block_unverified_requirements != block_unverified_requirements:
                project.policy.block_unverified_requirements = block_unverified_requirements
                policy_changed = True
        if min_waiver_chars is not None:
            if min_waiver_chars < 1:
                raise DatumError("min_waiver_chars must be at least 1")
            if project.policy.min_waiver_chars != min_waiver_chars:
                project.policy.min_waiver_chars = min_waiver_chars
                policy_changed = True

        tagged_analyses: dict[str, str] = {}
        for name, a in analyses.items():
            target = a_map.get(name) or a.domain or "aircraft"
            if a.domain != target:
                a.domain = target
                tagged_analyses[name] = target

        tagged_requirements: dict[str, str] = {}
        for rid, q in reqs.items():
            target = r_map.get(rid) or q.domain or engine.requirement_domain(q, params, analyses)
            if q.domain != target:
                q.domain = target
                tagged_requirements[rid] = target

        waivers_dir = self.store.dir / "waivers"
        created_waivers_dir = not waivers_dir.is_dir()
        project_changed = schema_upgraded or bool(added_domains) or policy_changed
        changed = bool(project_changed or tagged_analyses or tagged_requirements or created_waivers_dir)

        if not dry_run:
            with _store_lock(self.store.dir):
                tracked_files = [
                    self.store.dir / "project.yaml",
                    self.store.dir / "analyses.yaml",
                    self.store.dir / "requirements.yaml",
                    self.store.dir / "index.sqlite",
                ]
                backups = {p: (p.read_bytes() if p.is_file() else None) for p in tracked_files}
                waivers_existed = waivers_dir.exists()
                try:
                    if project_changed:
                        self.store.save_project(project)
                    if tagged_analyses:
                        self.store.save_analyses(analyses)
                    if tagged_requirements:
                        self.store.save_requirements(reqs)
                    if created_waivers_dir:
                        waivers_dir.mkdir(parents=True, exist_ok=True)
                        (waivers_dir / ".gitkeep").touch()
                    if rebuild_index and (changed or not (self.store.dir / "index.sqlite").exists()):
                        self.index()
                    if verify_immutable:
                        after_hashes = self._immutable_hashes()
                        for rel, expected in before_hashes.items():
                            actual = after_hashes.get(rel)
                            if actual is None:
                                raise DatumError(f"migration safety check failed: immutable record missing ({rel})")
                            if actual != expected:
                                raise DatumError(f"migration safety check failed: immutable record altered ({rel})")
                except Exception:
                    for p, raw in backups.items():
                        if raw is None:
                            p.unlink(missing_ok=True)
                        else:
                            p.write_bytes(raw)
                    if created_waivers_dir and not waivers_existed and waivers_dir.exists():
                        shutil.rmtree(waivers_dir, ignore_errors=True)
                    raise

        return {
            "root": str(self.root),
            "dry_run": dry_run,
            "changed": changed,
            "schema_before": schema_before,
            "schema_after": project.schema_version,
            "added_domains": added_domains,
            "tagged_analyses": tagged_analyses,
            "tagged_requirements": tagged_requirements,
            "created_waivers_dir": created_waivers_dir,
            "immutable_files_verified": len(before_hashes) if verify_immutable else 0,
        }
