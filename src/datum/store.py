"""Plain-file storage under ``.datum/``.

Layout (all git-friendly; YAML for things people edit, one JSON file per run, decision, evidence and issue)::

    .datum/
      project.yaml        project settings, variants, current issue
      parameters.yaml     the register: every parameter with owner, tolerance and history
      analyses.yaml       declared analyses: command, consumes, files, produces, reader
      requirements.yaml   requirements with expression, threshold, margin and verification method
      runs/<analysis>/<run id>.json
      decisions/<id>.json
      evidence/<id>.json
      issues/<name>.json
      index.sqlite        optional cache, rebuilt by ``datum index`` (not committed)
"""
from __future__ import annotations

import glob as _glob
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Iterable, TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from .model import Analysis, Decision, Evidence, Issue, Parameter, Project, Requirement, Run, Waiver

DIR = ".datum"
T = TypeVar("T", bound=BaseModel)


class DatumError(Exception):
    """A user-facing error (bad input, refused operation)."""


class HumanOnly(DatumError):
    """An agent tried an action reserved for people (approving decisions, issuing configurations)."""


class NotFound(DatumError):
    """Something asked for by id does not exist."""


def sha256_file(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def norm_sha(value: str) -> str:
    v = str(value).strip().lower()
    return v[7:] if v.startswith("sha256:") else v


def find_root(start: str | os.PathLike | None = None) -> Path:
    """Walk up from ``start`` (default: cwd, or ``$DATUM_ROOT``) to the folder holding ``.datum/``."""
    env = os.environ.get("DATUM_ROOT")
    if start is None and env:
        return Path(env).resolve()
    p = Path(start or os.getcwd()).resolve()
    for cand in (p, *p.parents):
        if (cand / DIR / "project.yaml").exists():
            return cand
    raise DatumError(f"no {DIR}/ project found at or above {p} (run 'datum init')")


def _dump_yaml(data) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def _safe_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name or "") or name in (".", ".."):
        raise DatumError(f"invalid name {name!r}: use letters, digits, '_', '-' and '.'")
    return name


def _compact(model: BaseModel, key: str) -> dict:
    """Dump a model for hand-edited YAML: drop empty and default-valued top-level fields, keep ``key`` first.

    (Nested objects such as history entries are dumped in full so timestamps are never lost.)
    """
    data = model.model_dump(mode="json", exclude_none=True)
    fields = type(model).model_fields
    out = {key: data.pop(key)}
    for k, v in data.items():
        f = fields.get(k)
        default = None if f is None or f.default_factory is not None else f.default
        if v in ({}, [], "") or (default is not None and v == default):
            continue
        out[k] = v
    return out


class Store:
    def __init__(self, root: str | os.PathLike):
        self.root = Path(root).resolve()
        self.dir = self.root / DIR
        self._runs_cache: dict[str, tuple[float, Run]] | None = None

    # ----------------------------------------------------------------- generic helpers
    def path(self, rel: str) -> Path:
        """Project-relative (forward slashes) or absolute path -> absolute path."""
        p = Path(rel)
        return p if p.is_absolute() else self.root / Path(*rel.replace("\\", "/").split("/"))

    def rel(self, p: str | os.PathLike) -> str:
        p = Path(p)
        if not p.is_absolute():
            return p.as_posix()
        try:
            return p.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return p.as_posix()

    def expand_globs(self, patterns: Iterable[str]) -> list[str]:
        """Expand project-relative (including ``../``) or absolute glob patterns to sorted POSIX paths."""
        found: set[str] = set()
        for raw in patterns:
            pat = str(raw).replace("\\", "/").strip()
            if not pat:
                continue
            is_abs = Path(pat).is_absolute()
            search = pat if is_abs else str(self.root / Path(*pat.split("/")))
            for match in _glob.glob(search, recursive=True):
                mp = Path(match)
                if not mp.is_file():
                    continue
                if is_abs:
                    found.add(self.rel(mp.resolve()))
                else:
                    try:
                        found.add(os.path.relpath(mp.resolve(), self.root).replace("\\", "/"))
                    except ValueError:
                        found.add(mp.resolve().as_posix())
        return sorted(found)

    def _read_yaml(self, name: str, default):
        f = self.dir / name
        if not f.exists():
            return default
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        return default if data is None else data

    def _write_text(self, f: Path, text: str) -> None:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f"{f.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text(text, encoding="utf-8", newline="\n")
            # On Windows, os.replace onto a file another writer is replacing or reading at the same
            # moment fails with a sharing violation (PermissionError). It clears within milliseconds,
            # so retry briefly instead of failing the write.
            for attempt in range(50):
                try:
                    os.replace(tmp, f)
                    break
                except PermissionError:
                    if os.name != "nt" or attempt == 49:
                        raise
                    time.sleep(0.01)
        finally:
            tmp.unlink(missing_ok=True)

    def _write_json(self, f: Path, model: BaseModel) -> None:
        self._write_text(f, json.dumps(model.model_dump(mode="json", exclude_none=True), indent=2) + "\n")

    def _read_dir(self, sub: str, cls: type[T]) -> list[T]:
        d = self.dir / sub
        if not d.exists():
            return []
        out = []
        for f in sorted(d.rglob("*.json")):
            try:
                out.append(cls.model_validate_json(f.read_text(encoding="utf-8")))
            except Exception:
                rel = f.relative_to(self.dir)
                raise DatumError(f"corrupt {sub} file {rel}: invalid or unreadable") from None
        return out

    # ----------------------------------------------------------------- project
    def exists(self) -> bool:
        return (self.dir / "project.yaml").exists()

    def init(self, name: str, description: str = "") -> Project:
        if self.exists():
            raise DatumError(f"{self.dir} already holds a project")
        project = Project(name=name, description=description)
        self.save_project(project)
        for fname in ("parameters.yaml", "analyses.yaml", "requirements.yaml"):
            self._write_text(self.dir / fname, "[]\n")
        for sub in ("runs", "decisions", "evidence", "issues", "waivers"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
            (self.dir / sub / ".gitkeep").touch()
        return project

    def load_project(self) -> Project:
        try:
            return Project.model_validate(self._read_yaml("project.yaml", {}))
        except ValidationError as e:
            raise DatumError(f"invalid project.yaml: {e}") from e

    def save_project(self, project: Project) -> None:
        self._write_text(self.dir / "project.yaml", _dump_yaml(project.model_dump(mode="json", exclude_none=True)))

    # ----------------------------------------------------------------- register, analyses, requirements
    def load_parameters(self) -> dict[str, Parameter]:
        items = [Parameter.model_validate(x) for x in self._read_yaml("parameters.yaml", [])]
        return {p.id: p for p in items}

    def save_parameters(self, params: dict[str, Parameter] | Iterable[Parameter]) -> None:
        items = params.values() if isinstance(params, dict) else params
        self._write_text(self.dir / "parameters.yaml", _dump_yaml([_compact(p, "id") for p in items]))

    def load_analyses(self) -> dict[str, Analysis]:
        items = [Analysis.model_validate(x) for x in self._read_yaml("analyses.yaml", [])]
        return {a.name: a for a in items}

    def save_analyses(self, analyses: dict[str, Analysis]) -> None:
        self._write_text(self.dir / "analyses.yaml", _dump_yaml([_compact(a, "name") for a in analyses.values()]))

    def load_requirements(self) -> dict[str, Requirement]:
        items = [Requirement.model_validate(x) for x in self._read_yaml("requirements.yaml", [])]
        return {r.id: r for r in items}

    def save_requirements(self, reqs: dict[str, Requirement]) -> None:
        self._write_text(self.dir / "requirements.yaml", _dump_yaml([_compact(r, "id") for r in reqs.values()]))

    # ----------------------------------------------------------------- runs
    def run_file(self, run: Run) -> Path:
        return self.dir / "runs" / _safe_name(run.analysis) / f"{_safe_name(run.id)}.json"

    def save_run(self, run: Run) -> Path:
        f = self.run_file(run)
        if f.exists():
            raise DatumError(f"run {run.id} already exists")
        self._write_json(f, run)
        self._runs_cache = None
        return f

    def load_runs(self) -> list[Run]:
        d = self.dir / "runs"
        if not d.exists():
            self._runs_cache = {}
            return []
        current: dict[str, tuple[float, Run]] = {}
        for f in sorted(d.rglob("*.json")):
            rel_key = f.relative_to(d).as_posix()
            try:
                mtime = f.stat().st_mtime
            except OSError:
                continue
            if self._runs_cache is not None and rel_key in self._runs_cache:
                cached_mtime, cached_run = self._runs_cache[rel_key]
                if cached_mtime == mtime:
                    current[rel_key] = (mtime, cached_run)
                    continue
            try:
                run = Run.model_validate_json(f.read_text(encoding="utf-8"))
            except Exception:
                rel = f.relative_to(self.dir)
                raise DatumError(f"corrupt runs file {rel}: invalid or unreadable") from None
            current[rel_key] = (mtime, run)
        self._runs_cache = current
        runs = [r for _, r in current.values()]
        runs.sort(key=lambda r: (r.time, r.id))
        return runs

    def next_run_id(self, analysis: str) -> str:
        d = self.dir / "runs" / _safe_name(analysis)
        n = 0
        if d.exists():
            for f in d.glob("*.json"):
                m = re.search(r"-(\d+)$", f.stem)
                if m:
                    n = max(n, int(m.group(1)))
        return f"{analysis}-{n + 1:04d}"

    # ----------------------------------------------------------------- decisions, evidence, issues
    def _next_id(self, sub: str, prefix: str) -> str:
        d = self.dir / sub
        n = 0
        if d.exists():
            for f in d.glob(f"{prefix}-*.json"):
                m = re.search(r"-(\d+)$", f.stem)
                if m:
                    n = max(n, int(m.group(1)))
        return f"{prefix}-{n + 1:04d}"

    def next_decision_id(self) -> str:
        return self._next_id("decisions", "D")

    def save_decision(self, d: Decision) -> None:
        self._write_json(self.dir / "decisions" / f"{_safe_name(d.id)}.json", d)

    def load_decisions(self) -> list[Decision]:
        return self._read_dir("decisions", Decision)

    def next_evidence_id(self) -> str:
        return self._next_id("evidence", "E")

    def save_evidence(self, e: Evidence) -> None:
        self._write_json(self.dir / "evidence" / f"{_safe_name(e.id)}.json", e)

    def load_evidence(self) -> list[Evidence]:
        return self._read_dir("evidence", Evidence)

    def issue_file(self, name: str) -> Path:
        return self.dir / "issues" / f"{_safe_name(name)}.json"

    def save_issue(self, issue: Issue) -> Path:
        f = self.issue_file(issue.name)
        if f.exists():
            raise DatumError(f"issue {issue.name} already exists; issues are immutable")
        self._write_json(f, issue)
        return f

    def load_issues(self) -> list[Issue]:
        issues = self._read_dir("issues", Issue)
        issues.sort(key=lambda i: i.time)
        return issues

    def next_waiver_id(self) -> str:
        return self._next_id("waivers", "W")

    def waiver_file(self, wid: str) -> Path:
        return self.dir / "waivers" / f"{_safe_name(wid)}.json"

    def save_waiver(self, w: Waiver) -> Path:
        f = self.waiver_file(w.id)
        if f.exists():
            raise DatumError(f"waiver {w.id} already exists; waivers are immutable")
        self._write_json(f, w)
        return f

    def load_waivers(self) -> list[Waiver]:
        waivers = self._read_dir("waivers", Waiver)
        waivers.sort(key=lambda w: (w.time, w.id))
        return waivers
