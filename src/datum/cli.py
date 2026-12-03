"""The ``datum`` command line: a thin shell over :class:`datum.service.Datum`."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import typer
import yaml
from pydantic import ValidationError

from .engine import fmt, matrix
from .model import Actor
from .service import Datum, State, default_actor
from .store import DatumError

app = typer.Typer(add_completion=False, no_args_is_help=True, pretty_exceptions_enable=False,
                  help="Datum: keep a hardware design honest while it changes.")
decide_app = typer.Typer(no_args_is_help=True, help="Propose, approve, reject and list decisions.")
evidence_app = typer.Typer(no_args_is_help=True, help="Attach manual evidence (tests, inspections) to requirements.")
app.add_typer(decide_app, name="decide")
app.add_typer(evidence_app, name="evidence")

_opts: dict[str, Any] = {"root": None, "actor": None}


@app.callback()
def _main(root: Optional[Path] = typer.Option(None, "--root", "-C", help="Project folder (default: search upwards)."),
          actor: Optional[str] = typer.Option(None, "--actor", envvar="DATUM_ACTOR",
                                              help="Who is acting: person:NAME or agent:NAME[:MODEL].")):
    _opts["root"], _opts["actor"] = root, actor


def _d() -> Datum:
    return Datum(_opts["root"])


def _actor() -> Actor:
    return Actor.parse(_opts["actor"]) if _opts["actor"] else default_actor()


def _fail(msg: str, code: int = 1):
    typer.echo(f"error: {msg}", err=True)
    raise typer.Exit(code)


def table(headers: list[str], rows: list[list[Any]]) -> str:
    cells = [[str(c) for c in r] for r in rows]
    widths = [max(len(h), *(len(r[i]) for r in cells)) if cells else len(h) for i, h in enumerate(headers)]
    line = "  ".join(h.ljust(w) for h, w in zip(headers, widths))
    sep = "  ".join("-" * w for w in widths)
    body = ["  ".join(c.ljust(w) for c, w in zip(r, widths)) for r in cells]
    return "\n".join([line, sep, *body])


def _guard(fn):
    """Turn DatumError into a clean error message and exit code 1."""
    import functools

    @functools.wraps(fn)
    def wrapper(*a, **k):
        try:
            return fn(*a, **k)
        except DatumError as e:
            _fail(str(e))
        except ValidationError as e:
            _fail(f"invalid project file: {e}")
        except yaml.YAMLError as e:
            _fail(f"invalid YAML: {e}")
    return wrapper


def _parse_value(text: str) -> Any:
    try:
        v = yaml.safe_load(text)
    except yaml.YAMLError:
        return text
    return text if isinstance(v, (dict, list)) and not text.strip().startswith(("[", "{")) else v


# --------------------------------------------------------------------------- commands
@app.command()
@_guard
def init(name: str = typer.Option(..., "--name", "-n", help="Project name."),
         description: str = typer.Option("", "--description", "-d"),
         path: Path = typer.Argument(Path("."), help="Folder to create the project in.")):
    """Create a new .datum/ project."""
    d = Datum.init(path, name, description)
    typer.echo(f"created {d.store.dir}")
    typer.echo("next: declare parameters.yaml, analyses.yaml and requirements.yaml, then 'datum rerun --stale --yes'")


def _summary(s: State) -> list[str]:
    p = s.project
    rc = s.req_counts()
    n_ok = sum(1 for a in s.analysis_states.values() if a.status == "ok")
    lines = [f"{p.name}  |  issue {p.current_issue or 'none'}  |  working {p.working_issue}  |  variant {p.active_variant}",
             f"analyses   {n_ok}/{len(s.analysis_states)} current, {len(s.stale)} stale, {len(s.never_run)} never run",
             "requirements " + ", ".join(f"{v} {k}" for k, v in rc.items())]
    return lines


@app.command()
@_guard
def status():
    """Dashboard summary: analyses, requirements, latest decisions."""
    s = _d().state()
    typer.echo("\n".join(_summary(s)))
    typer.echo("")
    rows = []
    for n, st in s.analysis_states.items():
        why = ", ".join(c.name for c in st.stale_checks() if c.kind != "upstream")
        if st.causes:
            why = (why + "; " if why else "") + "upstream " + ", ".join(st.causes)
        rows.append([n, st.status.upper() if st.status != "ok" else "ok", st.run.id if st.run else "-",
                     st.run.actor.label() if st.run else "-", why])
    typer.echo(table(["analysis", "status", "latest run", "by", "why"], rows))
    open_d = [d for d in s.decisions if d.status == "proposed"]
    if open_d:
        typer.echo("")
        typer.echo(f"{len(open_d)} decision(s) awaiting approval: " + ", ".join(f"{d.id} {d.title}" for d in open_d))


@app.command()
@_guard
def stale(as_json: bool = typer.Option(False, "--json", help="Machine-readable output.")):
    """Stale matrix: what each analysis used vs the current values. Exit 2 if anything is stale."""
    s = _d().state()
    rows, cols, cells = matrix(s.analyses, s.analysis_states)
    if as_json:
        out = {n: {"status": st.status, "run": st.run.id if st.run else None, "causes": st.causes,
                   "checks": [c.__dict__ for c in st.checks]} for n, st in s.analysis_states.items()}
        typer.echo(json.dumps(out, indent=2, default=str))
    else:
        short = {c: f"c{i + 1}" for i, c in enumerate(cols)}
        sym = {"ok": "ok", "stale": "STALE", "unknown": "?", "unverified": "new"}
        body = []
        for r in rows:
            body.append([r] + [sym.get(cells[(r, c)].status, cells[(r, c)].status) if (r, c) in cells else "." for c in cols]
                        + [s.analysis_states[r].status])
        typer.echo(table(["analysis", *short.values(), "status"], body))
        typer.echo("")
        typer.echo("columns: " + "  ".join(f"{v}={k}" for k, v in short.items()))
        details = [[n, c.kind, c.name, c.detail] for n, st in s.analysis_states.items() for c in st.checks
                   if c.status == "stale"]
        if details:
            typer.echo("")
            typer.echo(table(["stale analysis", "kind", "input", "detail"], details))
        affected = [rid for rid, r in s.results.items() if r.status == "stale"]
        if affected:
            typer.echo("")
            typer.echo("requirements with stale evidence: " + ", ".join(affected))
    if s.stale:
        raise typer.Exit(2)


@app.command()
@_guard
def record(file: Optional[Path] = typer.Argument(None, help="A datum.run.json file."),
           collect: Optional[str] = typer.Option(None, "--collect",
                                                 help="Instead, read outputs of ANALYSIS with its reader.")):
    """Record a run from a datum.run.json stanza (or --collect outputs via an adapter)."""
    d = _d()
    if collect:
        res = d.collect(collect, _actor())
    elif file is not None:
        res = d.record(file, _actor())
    else:
        _fail("give a run file or --collect ANALYSIS")
        return
    typer.echo(f"recorded {res.run.id} ({res.run.actor.label()}): "
               + ", ".join(f"{k}={fmt(v)}" for k, v in res.run.outputs.items()))
    for w in res.warnings:
        typer.echo(f"warning: {w}")


@app.command()
@_guard
def run(analysis: str, echo: bool = typer.Option(False, "--echo", help="Show the command's output.")):
    """Execute an analysis's declared command (low CPU priority, capped threads) and record the run."""
    res = _d().run(analysis, _actor(), echo=echo)
    typer.echo(f"recorded {res.run.id} in {res.run.duration_s:.2f} s: "
               + ", ".join(f"{k}={fmt(v)}" for k, v in res.run.outputs.items()))
    for w in res.warnings:
        typer.echo(f"warning: {w}")


@app.command()
@_guard
def rerun(stale_only: bool = typer.Option(False, "--stale", help="Re-run stale and never-run analyses."),
          yes: bool = typer.Option(False, "--yes", "-y", help="Execute (default is a dry run)."),
          skip_never_run: bool = typer.Option(False, "--skip-never-run", help="Only analyses with a stale run.")):
    """Re-run stale analyses in dependency order. Dry run unless --yes."""
    if not stale_only:
        _fail("say what to re-run: --stale")
    d = _d()
    plan = d.rerun_plan(include_never_run=not skip_never_run)
    if not plan:
        typer.echo("nothing is stale")
        return
    s = d.state()
    manual = [n for n in plan if not s.analyses[n].command]
    typer.echo("plan (dependency order): " + " -> ".join(plan))
    if manual:
        typer.echo("manual (record by hand): " + ", ".join(manual))
    if not yes:
        typer.echo("dry run: add --yes to execute")
        return
    for res in d.rerun(_actor(), include_never_run=not skip_never_run):
        typer.echo(f"  {res.run.id:<22} " + ", ".join(f"{k}={fmt(v)}" for k, v in res.run.outputs.items()))
        for w in res.warnings:
            typer.echo(f"    warning: {w}")
    after = d.state()
    typer.echo("now: " + ("; ".join(_summary(after)[1:])))


@app.command()
@_guard
def req():
    """Requirements table: value, threshold, slack, status and the run behind each."""
    s = _d().state()
    rows = []
    for rid, r in s.results.items():
        runs = ", ".join(sorted({x.run for x in r.sources if x.run}) + [e.id for e in r.evidence]) or "-"
        rows.append([rid, r.req.title, r.req.describe(), fmt(r.value), fmt(r.slack), r.status.upper(), runs])
    typer.echo(table(["id", "title", "requirement", "value", "slack", "status", "evidence"], rows))
    notes = [(rid, r.detail) for rid, r in s.results.items() if r.detail and r.status in ("stale", "unverified")]
    for rid, det in notes:
        typer.echo(f"  {rid}: {det}")
    if any(r.status == "fail" for r in s.results.values()):
        raise typer.Exit(3)


@app.command()
@_guard
def params():
    """The register: every parameter, its value, owner, tolerance and last change."""
    s = _d().state()
    rows = []
    for pid, p in s.params.items():
        last = p.history[-1] if p.history else None
        rows.append([pid, fmt(p.current(s.project.active_variant)), p.unit, p.owner, p.tolerance.describe(p.unit),
                     len(p.history), f"{last.source}" if last else "-"])
    typer.echo(table(["parameter", "value", "unit", "owner", "tolerance", "hist", "last source"], rows))


@app.command("set")
@_guard
def set_(param: str, value: str, reason: str = typer.Option("", "--reason", "-m"),
         force: bool = typer.Option(False, "--force", help="Override an analysis-owned value.")):
    """Set a design-input parameter (recorded in its history)."""
    p = _d().set_parameter(param, _parse_value(value), _actor(), note=reason, force=force)
    typer.echo(f"{param} = {fmt(p.value)} {p.unit}")


@app.command()
@_guard
def issue(name: str = typer.Argument(..., help="Issue name to freeze, or 'pack' to write an evidence pack."),
          target: Optional[str] = typer.Argument(None, help="With 'pack': the issue to pack."),
          waive: Optional[str] = typer.Option(None, "--waive", help="Issue anyway, recording this reason."),
          variant: Optional[str] = typer.Option(None, "--variant"),
          out: Optional[Path] = typer.Option(None, "--out", "-o", help="With 'pack': output file or folder."),
          record: Optional[str] = typer.Option(None, "--record", help="With 'import': the external issue record."),
          sha256: Optional[str] = typer.Option(None, "--sha256", help="With 'import': expected hash of the record."),
          note: Optional[str] = typer.Option(None, "--note", help="With 'import': a note kept with the issue.")):
    """Freeze a configuration: hash everything; refuse if stale or failing unless --waive. Human-only.

    `datum issue pack A.2 [-o FILE]` writes the issue's evidence pack instead: a self-contained HTML
    document (cover, requirements, evidence chains, decisions, staleness, appendices) that prints to PDF.

    `datum issue import A.2 --record ISSUE.txt [--sha256 HASH]` mirrors an issue made outside Datum: the
    snapshot is labelled with the record and its hash, shown as "imported", and needs no person or waiver.
    """
    if name == "pack":
        if not target:
            raise DatumError("usage: datum issue pack ISSUE [-o FILE]")
        typer.echo(f"wrote {_d().pack(target, out)}")
        return
    if name == "import":
        if not target or not record:
            raise DatumError("usage: datum issue import ISSUE --record FILE [--sha256 HASH] [--note TEXT]")
        i = _d().import_issue(target, record, _actor(), sha256=sha256, note=note or "", variant=variant)
        typer.echo(f"imported issue {i.name} from {i.imported.record} (sha256 {i.imported.sha256[:12]}...)")
        typer.echo(f"  manifest {i.manifest_sha256[:16]}...  {len(i.runs)} runs, {len(i.stale)} stale, "
                   f"{len(i.failing)} failing (recorded as found; an import needs no waiver)")
        return
    if target:
        raise DatumError(f"unexpected argument {target!r}; did you mean `datum issue pack {target}`?")
    i = _d().issue(name, _actor(), waive=waive, variant=variant)
    typer.echo(f"issued {i.name} ({i.variant}) by {i.actor.label()}: {len(i.runs)} runs, {len(i.files)} files, "
               f"manifest {i.manifest_sha256[:16]}")
    if i.waiver:
        typer.echo(f"WAIVED: {i.waiver} (stale: {', '.join(i.stale) or '-'}; failing: {', '.join(i.failing) or '-'})")


@app.command()
@_guard
def report(out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output HTML file.")):
    """Write the static single-file HTML report."""
    typer.echo(f"wrote {_d().report(out)}")


@app.command()
@_guard
def index():
    """Rebuild the optional SQLite index from the files."""
    typer.echo(f"wrote {_d().index()}")


@app.command()
@_guard
def variant(name: Optional[str] = typer.Argument(None, help="Variant to make active (omit to list).")):
    """List variants or switch the active one. Runs are recorded per variant."""
    d = _d()
    if name:
        p = d.set_variant(name)
        typer.echo(f"active variant: {p.active_variant}")
    else:
        p = d.store.load_project()
        for v in p.variants:
            typer.echo(("* " if v == p.active_variant else "  ") + v)


@app.command()
@_guard
def serve(port: int = typer.Option(8851, "--port", "-p"), host: str = typer.Option("127.0.0.1", "--host"),
          web_dist: Optional[Path] = typer.Option(None, "--web-dist", help="Built web UI folder (default: web/dist).")):
    """Serve the web UI and JSON API (needs the web extra: pip install "datum[web]")."""
    try:
        import uvicorn

        from .api import create_app
    except ImportError:
        _fail('the web UI needs FastAPI and uvicorn: pip install "datum[web]"')
        return
    d = _d()
    application = create_app(d.root, web_dist=web_dist)
    has_ui = any(getattr(rt, "name", "") == "web" for rt in application.routes)
    typer.echo(f"Datum serving {d.root} on http://{host}:{port}/" + ("" if has_ui else
               "  (API only: build the UI with 'npm run build' in web/)"))
    uvicorn.run(application, host=host, port=port, log_level="warning")


@app.command()
@_guard
def mcp():
    """Run the local MCP stdio server for AI agents (read, rerun, record, propose; approve/issue stay human-only)."""
    from .mcp import serve_stdio

    a = _actor()
    if a.is_person and not _opts["actor"]:
        a = Actor(kind="agent", name="mcp-agent", model="mcp")
    serve_stdio(root=_d().root, actor=a)


# --------------------------------------------------------------------------- decisions
def _kv(items: list[str]) -> dict[str, Any]:
    out = {}
    for it in items:
        if "=" not in it:
            _fail(f"--set expects param=value, got {it!r}")
        k, v = it.split("=", 1)
        out[k.strip()] = _parse_value(v.strip())
    return out


@decide_app.command("propose")
@_guard
def decide_propose(title: str = typer.Option(..., "--title", "-t"), change: str = typer.Option("", "--change"),
                   rationale: str = typer.Option("", "--why"),
                   evidence: list[str] = typer.Option([], "--evidence", "-e", help="Run, requirement or file id."),
                   affects: list[str] = typer.Option([], "--affects", "-a"),
                   set_values: list[str] = typer.Option([], "--set", help="param=value applied on approval.")):
    """Propose a decision (people and agents)."""
    dec = _d().propose(title, _actor(), change=change, rationale=rationale, evidence=evidence, affects=affects,
                       set_values=_kv(set_values))
    typer.echo(f"proposed {dec.id} by {dec.proposed_by.label()}: {dec.title}")


@decide_app.command("approve")
@_guard
def decide_approve(decision: str, note: str = typer.Option("", "--note")):
    """Approve a decision and apply its parameter changes (human-only)."""
    dec = _d().approve(decision, _actor(), note)
    typer.echo(f"approved {dec.id} by {dec.approved_by.label() if dec.approved_by else '?'}"
               + (": set " + ", ".join(f"{k}={fmt(v)}" for k, v in dec.set.items()) if dec.set else ""))


@decide_app.command("reject")
@_guard
def decide_reject(decision: str, note: str = typer.Option("", "--note")):
    """Reject a proposed decision (human-only)."""
    dec = _d().reject(decision, _actor(), note)
    typer.echo(f"rejected {dec.id}")


@decide_app.command("list")
@_guard
def decide_list():
    """List decisions."""
    s = _d().state()
    rows = [[d.id, d.status, d.title, ", ".join(f"{k}={fmt(v)}" for k, v in d.set.items()), d.proposed_by.label(),
             d.approved_by.label() if d.approved_by else "-"] for d in s.decisions]
    typer.echo(table(["id", "status", "title", "sets", "proposed by", "approved by"], rows))


@evidence_app.command("add")
@_guard
def evidence_add(requirement: str, result: str = typer.Option(..., "--result", help="pass, fail or marginal"),
                 file: Optional[str] = typer.Option(None, "--file"), run_id: Optional[str] = typer.Option(None, "--run"),
                 note: str = typer.Option("", "--note")):
    """Attach manual evidence (a test report, an inspection) to a requirement."""
    if result not in ("pass", "fail", "marginal"):
        _fail("--result must be pass, fail or marginal")
    ev = _d().add_evidence(requirement, result, _actor(), file=file, run=run_id, note=note)
    typer.echo(f"recorded {ev.id} for {requirement}: {ev.result}")


def main():  # pragma: no cover
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
