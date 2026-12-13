"""The staleness engine and requirement evaluation. Pure functions over loaded model objects.

Staleness rules
---------------
For the latest run of each analysis:

* **param**: a consumed parameter whose used value differs from the current value by more than the
  parameter's tolerance is STALE (lists are compared element by element with the same tolerance; text can
  be compared ignoring case, spaces and punctuation). A consumed parameter the run did not record is
  UNKNOWN, unless the register shows it changed after the run: STALE if the value it held at the time of
  the run differs from the current one, UNVERIFIED if the value was first recorded after the run (there is
  no evidence it changed, only no evidence it did not).
* **file**: a declared input file whose sha256 differs from the hash the run used is STALE; a missing
  file is STALE; a file the run did not hash is UNKNOWN unless it was modified after the run (order).
* **order**: a declared artefact (output file) older than any of the analysis's input files is STALE.
* **upstream**: an analysis consuming a parameter owned by a stale, upstream-stale or never-run
  analysis is itself stale (propagated), even if the numbers it used still match.

Analysis status: ``stale`` (a direct check is stale), ``upstream`` (only propagated), ``never_run``,
``baseline`` (would be stale, but the analysis is declared a baseline kept on purpose; not counted and not
propagated), ``unverified`` (no stale check, but some input could only be marked unverified) or ``ok``.

Requirements evaluate against the latest run of each owning analysis (and of the parameter a threshold
names, if any): stale if that run is stale or upstream-stale,
unverified if there is no run or no value, otherwise pass, marginal (inside the margin band) or fail.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable

from . import expr as _expr
from .model import (INPUT_OWNER, Analysis, DomainSpec, Evidence, Parameter, Project, Requirement, Run, Tolerance,
                    parse_time)
from .store import DatumError, Store, norm_sha, sha256_file

# --------------------------------------------------------------------------- comparison


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def compare(used: Any, current: Any, tol: Tolerance) -> str:
    """Return ``ok``, ``stale`` or ``unknown`` for a used value against the current one."""
    if current is None:
        return "ok" if used is None else "unknown"
    if used is None:
        return "unknown"
    if _is_num(used) and _is_num(current):
        used_nan = isinstance(used, float) and math.isnan(used)
        cur_nan = isinstance(current, float) and math.isnan(current)
        if used_nan or cur_nan:
            return "ok" if (used_nan and cur_nan) else "stale"
        try:
            f_used = float(used)
            f_cur = float(current)
            diff = abs(f_used - f_cur)
            band = tol.band(f_cur)
            if tol.abs is None and tol.rel is None:
                band = 1e-12 * max(1.0, abs(f_cur))  # exact, allowing float round-off only
            return "ok" if diff <= band * (1 + 1e-12) + 1e-15 else "stale"
        except OverflowError:
            d_used = Decimal(str(used))
            d_cur = Decimal(str(current))
            d_diff = abs(d_used - d_cur)
            d_abs = Decimal(str(tol.abs or 0.0))
            d_rel = Decimal(str(tol.rel or 0.0)) * abs(d_cur)
            d_band = max(d_abs, d_rel)
            if tol.abs is None and tol.rel is None:
                d_band = Decimal("1e-12") * max(Decimal(1), abs(d_cur))
            return "ok" if d_diff <= d_band * Decimal("1.000000000001") + Decimal("1e-15") else "stale"
    if isinstance(used, (list, tuple)) and isinstance(current, (list, tuple)):
        # vectors (a polar, a point x/y/z): same length, each element within the tolerance of its own value
        if len(used) != len(current):
            return "stale"
        results = [compare(u, c, tol) for u, c in zip(used, current)]
        return "stale" if "stale" in results else ("unknown" if "unknown" in results else "ok")
    if tol.text == "normalized" and isinstance(used, str) and isinstance(current, str):
        return "ok" if _norm_text(used) == _norm_text(current) else "stale"
    same_kind = isinstance(used, bool) == isinstance(current, bool)  # True == 1 in Python; not here
    return "ok" if same_kind and used == current else "stale"


def _norm_text(v: str) -> str:
    """Lower case with every space and punctuation mark removed: 'EME 120' == 'eme-120' == 'eme120'."""
    return "".join(ch for ch in v.casefold() if ch.isalnum())


def value_at(p: Parameter, t: float, variant: str | None = None) -> tuple[bool, Any]:
    """The value the register held at time ``t``: (known, value). Unknown if first recorded after ``t``."""
    known, val = False, None
    dated: list[tuple[float, int, Any]] = []
    for idx, h in enumerate(p.history):
        if h.note.startswith("[") and not (variant and h.note.startswith(f"[{variant}]")):
            continue
        if h.source == "initial":  # baseline value held from start; never overrides timestamped changes
            if not dated and not known:
                known, val = True, h.value
            elif known is False:
                known, val = True, h.value
            continue
        ts = parse_time(h.time).timestamp()
        if ts <= t:
            dated.append((ts, idx, h.value))
    if dated:
        dated.sort(key=lambda item: (item[0], item[1]))
        return True, dated[-1][2]
    return known, val


def fmt(v: Any) -> str:
    if v is None:
        return "-"
    if _is_num(v):
        if isinstance(v, int):
            return str(v)
        if v == 0:
            return "0"
        a = abs(v)
        if a >= 1e5 or a < 1e-3:
            return f"{v:.4g}"
        return f"{v:.4g}" if a < 100 else f"{v:.1f}"
    s = str(v)
    return s if len(s) <= 24 else s[:10] + "..." + s[-8:]


# --------------------------------------------------------------------------- graph


def owners(params: dict[str, Parameter]) -> dict[str, str]:
    return {pid: p.owner for pid, p in params.items()}


def analysis_domain(a: Analysis | None) -> str:
    """Verification pillar ID for an analysis (defaults to ``aircraft``)."""
    return (a.domain.strip() if a and a.domain else "") or "aircraft"


def requirement_domain(req: Requirement, params: dict[str, Parameter], analyses: dict[str, Analysis]) -> str:
    """Verification pillar ID for a requirement: explicit, else owning analysis domain, else ``aircraft``."""
    if req.domain and req.domain.strip():
        return req.domain.strip()
    if req.expression:
        try:
            names = _expr.names(req.expression)
        except DatumError:
            names = []
        if req.threshold_ref and req.threshold_ref not in names:
            names = [*names, req.threshold_ref]
        for n in names:
            p = params.get(n)
            if p and p.owner in analyses and analyses[p.owner].domain:
                return analyses[p.owner].domain.strip()
    return "aircraft"


def domain_specs(project: Project, analyses: dict[str, Analysis], reqs: dict[str, Requirement],
                 params: dict[str, Parameter]) -> list[DomainSpec]:
    """Ordered verification pillar definitions, including any custom domains referenced by items."""
    specs = sorted(project.domains, key=lambda d: (d.order, d.id))
    seen = {d.id for d in specs}
    extra: list[str] = []
    for a in analyses.values():
        dom = analysis_domain(a)
        if dom not in seen and dom not in extra:
            extra.append(dom)
    for r in reqs.values():
        dom = requirement_domain(r, params, analyses)
        if dom not in seen and dom not in extra:
            extra.append(dom)
    order = max((d.order for d in specs), default=0)
    for dom in extra:
        order += 1
        specs.append(DomainSpec(id=dom, label=dom.replace("_", " ").replace("-", " ").title(), order=order))
    return specs


def upstream(analysis: Analysis, params: dict[str, Parameter], analyses: dict[str, Analysis]) -> list[str]:
    ups = []
    for pid in analysis.consumes:
        p = params.get(pid)
        if p and p.owner != INPUT_OWNER and p.owner != analysis.name and p.owner in analyses and p.owner not in ups:
            ups.append(p.owner)
    return ups


def topo_order(analyses: dict[str, Analysis], params: dict[str, Parameter]) -> list[str]:
    """Analyses in dependency order (owners before consumers), ties broken by name."""
    deps = {n: set(upstream(a, params, analyses)) for n, a in analyses.items()}
    order: list[str] = []
    ready = sorted(n for n, d in deps.items() if not d)
    remaining = {n: set(d) for n, d in deps.items() if d}
    while ready:
        n = ready.pop(0)
        order.append(n)
        newly = []
        for m, d in remaining.items():
            d.discard(n)
            if not d:
                newly.append(m)
        for m in newly:
            del remaining[m]
        ready = sorted(ready + newly)
    if remaining:
        raise DatumError(f"dependency cycle between analyses: {', '.join(sorted(remaining))}")
    return order


def downstream(name: str, analyses: dict[str, Analysis], params: dict[str, Parameter]) -> list[str]:
    """Every analysis that depends (directly or not) on ``name``."""
    out: list[str] = []
    frontier = [name]
    while frontier:
        cur = frontier.pop()
        for n, a in analyses.items():
            if cur in upstream(a, params, analyses) and n not in out:
                out.append(n)
                frontier.append(n)
    return out


# --------------------------------------------------------------------------- staleness


@dataclass
class Check:
    analysis: str
    kind: str  # param | file | order | upstream
    name: str
    status: str  # ok | stale | unknown
    used: Any = None
    current: Any = None
    tolerance: str = ""
    detail: str = ""


@dataclass
class AnalysisState:
    name: str
    status: str  # ok | stale | upstream | never_run
    run: Run | None = None
    checks: list[Check] = field(default_factory=list)
    causes: list[str] = field(default_factory=list)  # upstream analyses that make this one stale

    @property
    def is_stale(self) -> bool:
        return self.status in ("stale", "upstream")

    @property
    def needs_run(self) -> bool:
        return self.status in ("stale", "upstream", "never_run")

    def stale_checks(self) -> list[Check]:
        return [c for c in self.checks if c.status == "stale"]


@dataclass
class FileInfo:
    exists: bool
    sha256: str | None = None
    mtime: float | None = None


class FileCache:
    def __init__(self, store: Store):
        self.store = store
        self._c: dict[str, FileInfo] = {}

    def get(self, rel: str) -> FileInfo:
        if rel not in self._c:
            p = self.store.path(rel)
            if p.is_file():
                self._c[rel] = FileInfo(True, sha256_file(p), os.stat(p).st_mtime)
            else:
                self._c[rel] = FileInfo(False)
        return self._c[rel]


def latest_runs(runs: Iterable[Run], variant: str | None = None, default_variant: str | None = None) -> dict[str, Run]:
    """Latest run per analysis; with ``variant``, only runs made for that variant (runs without a variant
    count as the default variant)."""
    out: dict[str, Run] = {}
    for r in sorted(runs, key=lambda r: (parse_time(r.time), r.id)):
        if variant is not None and (r.variant or default_variant) != variant:
            continue
        out[r.analysis] = r
    return out


def compute_staleness(project: Project, params: dict[str, Parameter], analyses: dict[str, Analysis],
                      runs: Iterable[Run], files: FileCache) -> dict[str, AnalysisState]:
    variant = project.active_variant
    latest = latest_runs(runs, variant, project.variants[0] if project.variants else None)
    states: dict[str, AnalysisState] = {}
    for name in topo_order(analyses, params):
        a = analyses[name]
        run = latest.get(name)
        if run is None:
            states[name] = AnalysisState(name, "never_run")
            continue
        t_run = parse_time(run.time).timestamp()
        checks: list[Check] = []
        # parameters
        for pid in a.consumes:
            p = params.get(pid)
            if p is None:
                checks.append(Check(name, "param", pid, "unknown", detail="not in the register"))
                continue
            cur = p.current(variant)
            tol = p.tolerance.describe(p.unit)
            if pid in run.inputs:
                used = run.inputs[pid]
                st = compare(used, cur, p.tolerance)
                detail = f"used {fmt(used)}, now {fmt(cur)}" + (f" {p.unit}" if p.unit else "")
                checks.append(Check(name, "param", pid, st, used, cur, tol, detail))
            else:
                changed = p.last_changed()
                if changed and parse_time(changed).timestamp() > t_run:
                    known, before = value_at(p, t_run, variant)
                    if not known:
                        checks.append(Check(name, "order", pid, "unverified", None, cur, tol,
                                            f"not recorded by the run; first recorded {changed}, after the run, "
                                            "so there is no evidence it changed (nor that it did not)"))
                    elif compare(before, cur, p.tolerance) == "stale":
                        checks.append(Check(name, "order", pid, "stale", before, cur, tol,
                                            f"not recorded by the run; was {fmt(before)} at the time of the run, "
                                            f"changed to {fmt(cur)} on {changed}"))
                    else:
                        checks.append(Check(name, "param", pid, "unknown", None, cur, tol,
                                            "not recorded by the run (the register value is the same as at the run)"))
                else:
                    checks.append(Check(name, "param", pid, "unknown", None, cur, tol, "not recorded by the run"))
        # input files (declared files + files_glob + any extra hashed files recorded by the run)
        newest_input = None
        declared_files = list(dict.fromkeys(a.files))
        glob_files = files.store.expand_globs(a.files_glob) if a.files_glob else []
        glob_only = [rel for rel in glob_files if rel not in declared_files]
        for rel in declared_files:
            info = files.get(rel)
            if info.exists:
                newest_input = max(newest_input or 0.0, info.mtime or 0.0)
            if not info.exists:
                checks.append(Check(name, "file", rel, "stale", run.files.get(rel), None, "sha256", "file missing"))
            elif rel in run.files:
                used = norm_sha(run.files[rel])
                st = "ok" if used == info.sha256 else "stale"
                checks.append(Check(name, "file", rel, st, used, info.sha256, "sha256",
                                    "hash matches" if st == "ok" else "file changed since the run"))
            elif (info.mtime or 0) > t_run:
                checks.append(Check(name, "order", rel, "stale", None, info.sha256, "sha256",
                                    "not hashed by the run; modified after the run"))
            else:
                checks.append(Check(name, "file", rel, "unknown", None, info.sha256, "sha256", "not hashed by the run"))
        for rel in glob_only:
            info = files.get(rel)
            if info.exists:
                newest_input = max(newest_input or 0.0, info.mtime or 0.0)
            if rel in run.files:
                used = norm_sha(run.files[rel])
                st = "ok" if used == info.sha256 else "stale"
                checks.append(Check(name, "file", rel, st, used, info.sha256, "sha256",
                                    "hash matches" if st == "ok" else "file changed since the run"))
            else:
                checks.append(Check(name, "file", rel, "stale", None, info.sha256, "sha256",
                                    "new file added since the run"))
        seen_files = set(declared_files) | set(glob_only)
        for rel in sorted(run.files):
            if rel in seen_files:
                continue
            used = norm_sha(run.files[rel])
            info = files.get(rel)
            if not info.exists:
                checks.append(Check(name, "file", rel, "stale", used, None, "sha256", "file missing"))
            else:
                newest_input = max(newest_input or 0.0, info.mtime or 0.0)
                st = "ok" if used == info.sha256 else "stale"
                checks.append(Check(name, "file", rel, st, used, info.sha256, "sha256",
                                    "hash matches" if st == "ok" else "file changed since the run"))
        # order: missing artefacts or produced artefacts older than the inputs
        for rel in a.artefacts:
            info = files.get(rel)
            if not info.exists:
                checks.append(Check(name, "order", rel, "stale", detail="declared artefact missing"))
            elif newest_input is not None and (info.mtime or 0) + 1e-6 < newest_input:
                checks.append(Check(name, "order", rel, "stale", detail="artefact is older than its input files"))
        direct = any(c.status == "stale" for c in checks)
        causes = [u for u in upstream(a, params, analyses) if states[u].status in ("stale", "upstream", "never_run")]
        for u in causes:
            checks.append(Check(name, "upstream", u, "stale", detail=f"upstream analysis {u} is {states[u].status}"))
        if a.baseline and (direct or causes):
            status = "baseline"
        elif direct:
            status = "stale"
        elif causes:
            status = "upstream"
        elif any(c.status == "unverified" for c in checks):
            status = "unverified"
        else:
            status = "ok"
        states[name] = AnalysisState(name, status, run, checks, causes)
    return states


def matrix(analyses: dict[str, Analysis], states: dict[str, AnalysisState]) -> tuple[list[str], list[str], dict]:
    """Rows (analyses), columns (inputs: parameters then files) and ``cells[(row, col)] = Check``."""
    rows = list(states)
    cols: list[str] = []
    cells: dict[tuple[str, str], Check] = {}
    for name in rows:
        a = analyses[name]
        extra_files = [chk.name for chk in states[name].checks if chk.kind == "file" and chk.name not in a.files]
        all_inputs = [*a.consumes, *a.files, *extra_files]
        for c in all_inputs:
            if c not in cols:
                cols.append(c)
        for chk in states[name].checks:
            if chk.kind in ("param", "file", "order") and chk.name in all_inputs:
                cells[(name, chk.name)] = chk
    return rows, cols, cells


# --------------------------------------------------------------------------- requirements


@dataclass
class Source:
    param: str
    owner: str
    run: str | None
    value: Any
    status: str  # analysis status or "input"


@dataclass
class ReqResult:
    req: Requirement
    status: str  # pass | marginal | fail | stale | unverified
    value: float | None = None
    slack: float | None = None  # distance to the threshold on the good side (negative = failing)
    sources: list[Source] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    detail: str = ""
    threshold: float | None = None  # the threshold used (resolved when it names a parameter)


def _judge(value: float, req: Requirement, threshold: float | None = None) -> tuple[str, float]:
    t = float(threshold if threshold is not None else req.threshold)  # type: ignore[arg-type]
    band = req.margin.band(t)
    if req.op in ("<=", "<"):
        slack = t - value
        ok = value <= t if req.op == "<=" else value < t
    elif req.op in (">=", ">"):
        slack = value - t
        ok = value >= t if req.op == ">=" else value > t
    elif req.op == "==":
        slack = band - abs(value - t)
        return ("pass" if slack >= -1e-12 else "fail"), slack
    else:  # !=
        slack = abs(value - t)
        return ("pass" if slack > 0 else "fail"), slack
    if not ok:
        return "fail", slack
    if band > 0 and slack < band - 1e-12 * max(1.0, abs(t)):
        return "marginal", slack
    return "pass", slack


def evaluate_requirement(req: Requirement, params: dict[str, Parameter], states: dict[str, AnalysisState],
                         project: Project, evidence: Iterable[Evidence] = (),
                         files: FileCache | None = None) -> ReqResult:
    evid = [e for e in evidence if e.requirement == req.id]
    if req.expression is None or req.threshold is None:
        if not evid:
            return ReqResult(req, "unverified", detail=f"no {req.verification} evidence recorded", evidence=evid)
        last = sorted(evid, key=lambda e: (parse_time(e.time), e.id))[-1]
        referenced: list[str] = []
        hashed: dict[str, str] = {}
        if last.file:
            referenced.append(last.file)
            if last.sha256:
                hashed[last.file] = last.sha256
        for rel, digest in last.files.items():
            if rel not in referenced:
                referenced.append(rel)
            if digest:
                hashed[rel] = digest
        if referenced:
            if files is None:
                return ReqResult(
                    req, "unverified", evidence=evid,
                    detail=f"cannot verify evidence file integrity without FileCache for {last.id}",
                )
            ev_time = parse_time(last.time).timestamp()
            for rel in referenced:
                info = files.get(rel)
                expected = hashed.get(rel)
                if not info.exists:
                    return ReqResult(
                        req, "stale", evidence=evid,
                        detail=f"would be {last.result}; evidence file {rel} missing since {last.id}",
                    )
                if not expected:
                    if (info.mtime or 0) > ev_time:
                        return ReqResult(
                            req, "stale", evidence=evid,
                            detail=f"would be {last.result}; unhashed evidence file {rel} modified after {last.id}",
                        )
                    return ReqResult(
                        req, "unverified", evidence=evid,
                        detail=f"evidence file {rel} on {last.id} has no recorded sha256",
                    )
                if info.sha256 != norm_sha(expected):
                    return ReqResult(
                        req, "stale", evidence=evid,
                        detail=f"would be {last.result}; evidence file {rel} changed or missing since {last.id}",
                    )
        return ReqResult(req, last.result, evidence=evid, detail=f"{req.verification} evidence {last.id}")
    try:
        names = _expr.names(req.expression)
    except DatumError as e:
        return ReqResult(req, "unverified", detail=str(e), evidence=evid)
    ref = req.threshold_ref
    if ref and ref not in names:
        names = [*names, ref]
    values: dict[str, Any] = {}
    sources: list[Source] = []
    missing: list[str] = []
    stale: list[str] = []
    soft: list[str] = []  # sources that are baselines or unverified: reported, not stale
    for n in names:
        p = params.get(n)
        if p is None:
            missing.append(f"{n} is not in the register")
            continue
        if p.owner == INPUT_OWNER or p.owner not in states:
            v = p.current(project.active_variant)
            sources.append(Source(n, p.owner, None, v, "input"))
            if v is None:
                missing.append(f"{n} has no value")
            values[n] = v
            continue
        st = states[p.owner]
        if st.run is None:
            sources.append(Source(n, p.owner, None, None, st.status))
            if st.is_stale:
                stale.append(f"{p.owner} is {st.status}")
            missing.append(f"{p.owner} has never run")
            continue
        if st.is_stale:
            stale.append(f"{p.owner} ({st.run.id}) is {st.status}")
        elif st.status in ("baseline", "unverified"):
            soft.append(f"{p.owner} ({st.run.id}) is {st.status}")
        v = st.run.outputs.get(n)
        sources.append(Source(n, p.owner, st.run.id, v, st.status))
        if v is None:
            missing.append(f"run {st.run.id} has no output {n}")
            continue
        values[n] = v
    if stale and missing:
        return ReqResult(req, "stale", sources=sources, evidence=evid, detail="; ".join([*stale, *missing]))
    if missing:
        return ReqResult(req, "unverified", sources=sources, evidence=evid, detail="; ".join(missing))
    try:
        value = _expr.evaluate(req.expression, values)
        t = float(values[ref]) if ref else float(req.threshold)  # type: ignore[arg-type]
    except (DatumError, TypeError, ValueError, OverflowError) as e:
        if stale:
            return ReqResult(req, "stale", sources=sources, evidence=evid, detail="; ".join([*stale, str(e)]))
        return ReqResult(req, "unverified", sources=sources, evidence=evid, detail=str(e))
    verdict, slack = _judge(value, req, t)
    if stale:
        return ReqResult(req, "stale", value, slack, sources, evid, f"would be {verdict}; " + "; ".join(stale), t)
    return ReqResult(req, verdict, value, slack, sources, evid, "; ".join(soft), t)
