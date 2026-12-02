"""The service layer: every Datum operation, independent of any user interface.

The CLI is a thin shell over :class:`Datum`. A later MCP server or web UI calls the same methods.
Methods that change state take an :class:`~datum.model.Actor`; human-only operations (approving a
decision, issuing a configuration) refuse agents.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import engine
from .adapters import read_all
from .model import (INPUT_OWNER, Actor, Analysis, Artefact, Decision, Evidence, Failure, HistoryEntry, ImportedRecord, Issue,
                    Parameter, Project, Requirement, Run, RunContract, now_iso)
from .store import DatumError, HumanOnly, NotFound, Store, find_root, norm_sha, sha256_bytes, sha256_file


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

    def run_by_id(self, run_id: str) -> Run | None:
        return next((r for r in self.runs if r.id == run_id), None)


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
                    p = params[pid] = Parameter(id=pid, owner=a.name)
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
        files = {rel: sha256_file(self.store.path(rel)) for rel in a.files if self.store.path(rel).is_file()}
        return inputs, files

    def _hash_artefacts(self, a: Analysis) -> dict[str, str]:
        return {rel: sha256_file(self.store.path(rel)) for rel in a.artefacts if self.store.path(rel).is_file()}

    def _read_outputs(self, a: Analysis, inputs: dict, files: dict) -> dict:
        r = a.reader
        assert r is not None
        try:
            outputs = read_all(r.adapter, self.store.path(r.file), r.map, r.options)
        except (OSError, KeyError, ValueError) as e:
            raise DatumError(f"{a.name}: reading outputs with the {r.adapter} adapter failed: {e}") from None
        return {"analysis": a.name, "inputs": {**inputs, "files": files}, "outputs": outputs}

    def run(self, analysis: str, actor: Actor, echo: bool = False) -> RunResult:
        """Execute an analysis's declared command under the project's CPU settings and record the run."""
        a = self._analysis(analysis)
        project = self.store.load_project()
        if not a.command:
            raise DatumError(f"analysis {analysis!r} has no command; it is recorded manually (datum record)")
        if not actor.is_person and not project.runner.allow_agent_runs:
            raise DatumError("this project does not allow agents to run analyses")
        inputs, files = self._snapshot(a)
        tmp = self.store.dir / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        inputs_file = tmp / f"{a.name}.inputs.json"
        inputs_file.write_text(json.dumps({"analysis": a.name, "issue": project.working_issue,
                                           "variant": project.active_variant, "inputs": inputs, "files": files,
                                           "root": str(self.root)}, indent=2), encoding="utf-8")
        cwd = self.store.path(a.cwd)
        run_file = cwd / "datum.run.json"
        if run_file.exists():
            run_file.unlink()
        env = dict(os.environ)
        threads = str(max(1, project.runner.threads))
        env.update(DATUM_ROOT=str(self.root), DATUM_ANALYSIS=a.name, DATUM_INPUTS_FILE=str(inputs_file),
                   DATUM_RUN_FILE=str(run_file), DATUM_ISSUE=project.working_issue, DATUM_ACTOR=actor.label(),
                   OMP_NUM_THREADS=threads, OPENBLAS_NUM_THREADS=threads, MKL_NUM_THREADS=threads,
                   NUMEXPR_NUM_THREADS=threads, PYTHONIOENCODING="utf-8")
        src = str(Path(__file__).resolve().parent.parent)  # make `import datum` work in analysis scripts
        env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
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
        t0 = time.time()
        try:
            proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=project.runner.timeout_s, **kwargs)
        except FileNotFoundError as e:
            raise DatumError(f"{a.name}: cannot start {args[0]!r}: {e}") from None
        except subprocess.TimeoutExpired:
            raise DatumError(f"{a.name}: timed out after {project.runner.timeout_s} s") from None
        dt = round(time.time() - t0, 3)
        if echo:
            sys.stdout.write(proc.stdout)
        if proc.returncode != 0:
            tail = "\n".join((proc.stderr or proc.stdout).strip().splitlines()[-8:])
            raise DatumError(f"{a.name}: command exited {proc.returncode}; no run recorded\n{tail}")
        arts = self._hash_artefacts(a)
        if run_file.exists():
            res = self.record(run_file, actor, command=a.command, exit_code=0, duration_s=dt, extra_artefacts=arts,
                              check_duplicate=False)  # a fresh run may legitimately repeat an earlier stanza
            run_file.unlink()
        elif a.reader is not None:
            payload = self._read_outputs(a, inputs, files)
            res = self.record(payload, actor, command=a.command, exit_code=0, duration_s=dt, extra_artefacts=arts,
                              notes=f"inputs recorded by the runner at launch; outputs read by the "
                                    f"{a.reader.adapter} adapter")
        else:
            raise DatumError(f"{a.name}: command finished but wrote no datum.run.json and the analysis has "
                             f"no reader")
        res.stdout, res.stderr = proc.stdout, proc.stderr
        log = "\n".join(x for x in (proc.stdout.strip(), proc.stderr.strip()) if x)
        if log:
            res.run.log = log[-8000:]
            self.store._write_json(self.store.run_file(res.run), res.run)
        return res

    def rerun_plan(self, include_never_run: bool = True) -> list[str]:
        s = self.state()
        return [n for n in s.order if s.analysis_states[n].is_stale
                or (include_never_run and s.analysis_states[n].status == "never_run")]

    def rerun(self, actor: Actor, include_never_run: bool = True) -> list[RunResult]:
        """Re-run stale analyses in dependency order, recomputing after each one."""
        done: list[RunResult] = []
        attempted: set[str] = set()
        while True:
            todo = [n for n in self.rerun_plan(include_never_run) if n not in attempted]
            if not todo:
                return done
            name = todo[0]
            attempted.add(name)
            a = self._analysis(name)
            if not a.command:
                continue  # manual analyses need a person to record them
            done.append(self.run(name, actor))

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
            for rel in a.files:
                p = self.store.path(rel)
                if p.is_file():
                    files[rel] = sha256_file(p)
            if files:
                used["files"] = files
        used.update(inputs or {})
        return self.record({"analysis": analysis, "inputs": used, "outputs": outputs, "artefacts": artefacts,
                            "notes": notes or "recorded from the web form"}, actor)

    # ----------------------------------------------------------------- issue (freeze)
    def issue_precheck(self, variant: str | None = None) -> dict[str, Any]:
        """What would stop an issue right now: stale or never-run analyses, stale or failing requirements."""
        s = self.state_for(variant)
        stale = [n for n, a in s.analysis_states.items() if a.needs_run]
        stale_reqs = [r for r, res in s.results.items() if res.status == "stale"]
        failing = [r for r, res in s.results.items() if res.status == "fail"]
        return {"variant": s.project.active_variant, "stale": stale, "stale_requirements": stale_reqs,
                "failing": failing,
                "marginal": [r for r, res in s.results.items() if res.status == "marginal"],
                "unverified": [r for r, res in s.results.items() if res.status == "unverified"],
                "unverified_analyses": [n for n, a in s.analysis_states.items() if a.status == "unverified"],
                "baselines": {n: s.analyses[n].baseline for n, a in s.analysis_states.items()
                              if a.status == "baseline"},
                "ok": not (stale or stale_reqs or failing)}

    def issue(self, name: str, actor: Actor, waive: str | None = None, variant: str | None = None) -> Issue:
        _require_person(actor, "Issuing a configuration")
        s = self._issue_state(name, variant)
        stale, failing = self._blockers(s)
        if (stale or failing) and not (waive and waive.strip()):
            bits = []
            if stale:
                bits.append("stale or never run: " + ", ".join(stale))
            if failing:
                bits.append("failing: " + ", ".join(failing))
            raise DatumError(f"refusing to issue {name}: " + "; ".join(bits) + ' (fix, or --waive "reason")')
        return self._freeze(s, name, actor, stale, failing,
                            waiver=waive.strip() if (stale or failing) and waive else None)

    def import_issue(self, name: str, record: str, actor: Actor, sha256: str | None = None,
                     record_time: str | None = None, note: str = "", variant: str | None = None) -> Issue:
        """Mirror an issue made outside Datum (an ISSUE.txt, a release in another system).

        Nobody signs anything off here, so agents may import. The snapshot is today's state, labelled with the
        external record and its hash; stale and failing items are recorded, not refused, and no waiver is needed.
        """
        s = self._issue_state(name, variant)
        p = self.store.path(record)
        digest = None
        if p.is_file():
            digest = sha256_file(p)
            if sha256 and norm_sha(sha256) != digest:
                raise DatumError(f"{record}: sha256 is {digest}, not the {norm_sha(sha256)} given")
            record = self.store.rel(p)
            if record_time is None:
                record_time = _dt.datetime.fromtimestamp(p.stat().st_mtime).astimezone().isoformat(timespec="seconds")
        elif sha256:
            digest = norm_sha(sha256)
        else:
            raise DatumError(f"record {record} is not a file here; give its sha256 to import it by reference")
        stale, failing = self._blockers(s)
        return self._freeze(s, name, actor, stale, failing, imported=ImportedRecord(
            record=record, sha256=digest, record_time=record_time, note=note))

    def _issue_state(self, name: str, variant: str | None) -> State:
        if self.store.issue_file(name).exists():
            raise DatumError(f"issue {name} already exists; issues are immutable")
        project = self.store.load_project()
        if variant and variant not in project.variants:
            raise DatumError(f"unknown variant {variant!r} (have {', '.join(project.variants)})")
        return self.state_for(variant)

    @staticmethod
    def _blockers(s: State) -> tuple[list[str], list[str]]:
        stale = [n for n, a in s.analysis_states.items() if a.needs_run]
        stale += [f"requirement {r}" for r, res in s.results.items() if res.status == "stale"]
        failing = [r for r, res in s.results.items() if res.status == "fail"]
        return stale, failing

    def _freeze(self, s: State, name: str, actor: Actor, stale: list[str], failing: list[str],
                waiver: str | None = None, imported: ImportedRecord | None = None) -> Issue:
        project = s.project  # active_variant reflects the variant being issued
        latest = engine.latest_runs(s.runs, project.active_variant, project.variants[0])
        files: dict[str, str] = {}
        artefacts: list[Artefact] = []
        for a in s.analyses.values():
            for rel in a.files:
                p = self.store.path(rel)
                if p.is_file():
                    files[rel] = sha256_file(p)
            for rel in a.artefacts:
                p = self.store.path(rel)
                if p.is_file():
                    run = latest.get(a.name)
                    artefacts.append(Artefact(path=rel, sha256=sha256_file(p), produced_by=run.id if run else None))
        issue = Issue(
            name=name, variant=project.active_variant, parent=project.current_issue, actor=actor,
            parameters={pid: p.current(project.active_variant) for pid, p in s.params.items()},
            runs={n: r.id for n, r in latest.items()},
            run_hashes={r.id: sha256_file(self.store.run_file(r)) for r in latest.values()},
            files=files, artefacts=artefacts, requirements={r: res.status for r, res in s.results.items()},
            stale=stale, failing=failing, waiver=waiver,
            unverified=[n for n, a in s.analysis_states.items() if a.status == "unverified"],
            baselines={n: s.analyses[n].baseline or "" for n, a in s.analysis_states.items() if a.status == "baseline"},
            imported=imported)
        body = json.dumps(issue.model_dump(mode="json", exclude={"manifest_sha256"}), sort_keys=True)
        issue.manifest_sha256 = sha256_bytes(body.encode("utf-8"))
        self.store.save_issue(issue)
        saved = self.store.load_project()
        saved.current_issue = name
        saved.active_variant = project.active_variant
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
        project = self.store.load_project()
        if variant is not None:
            if variant not in project.variants:
                raise DatumError(f"unknown variant {variant!r}")
            project.active_variant = variant
        st = self.store
        params, analyses, reqs = st.load_parameters(), st.load_analyses(), st.load_requirements()
        runs, evidence = st.load_runs(), st.load_evidence()
        states = engine.compute_staleness(project, params, analyses, runs, engine.FileCache(st))
        results = {rid: engine.evaluate_requirement(r, params, states, project, evidence) for rid, r in reqs.items()}
        return State(project, params, analyses, reqs, runs, states, results, st.load_decisions(), evidence,
                     st.load_issues(), list(states))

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
