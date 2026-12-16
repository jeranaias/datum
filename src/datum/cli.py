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
contract_app = typer.Typer(no_args_is_help=True, help="Verify Apache-2.0 open-core wire contracts.")
app.add_typer(decide_app, name="decide")
app.add_typer(evidence_app, name="evidence")
app.add_typer(contract_app, name="contract")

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
    n = len(headers)
    cells = [[str(c) for c in (r + [""] * (n - len(r)))[:n]] for r in rows]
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
    import re as _re
    s = text.strip()
    if _re.fullmatch(r"[+-]?\d+", s):
        return int(s)
    if _re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", s):
        return float(s)
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    return text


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
    from .api import work as _work

    p = s.project
    rc = s.req_counts()
    n_ok = sum(1 for a in s.analysis_states.values() if a.status == "ok")
    pillars = _work.pillar_summaries(s)
    p_bits = []
    for pl in pillars:
        tag = "OK" if pl["ok"] else f"BLOCKED({pl['blockers']})"
        p_bits.append(f"{pl['label']}: {tag}")
    lines = [
        f"{p.name}  |  issue {p.current_issue or 'none'}  |  working {p.working_issue}  |  variant {p.active_variant}",
        "pillars    " + "  |  ".join(p_bits),
        f"analyses   {n_ok}/{len(s.analysis_states)} current, {len(s.stale)} stale, {len(s.never_run)} never run",
        "requirements " + ", ".join(f"{v} {k}" for k, v in rc.items()),
    ]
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
        _seen: dict[str, int] = {}
        short: dict[str, str] = {}
        for _i, _c in enumerate(cols):
            _n = _seen.get(_c, 0) + 1
            _seen[_c] = _n
            short[_c] = f"c{_i + 1}" if _n == 1 else f"c{_i + 1}b"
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
    if collect and file is not None:
        _fail("give a run file OR --collect ANALYSIS, not both")
    if collect:
        res = d.collect(collect, _actor())
    elif file is not None:
        res = d.record(file, _actor())
    else:
        _fail("give a run file or --collect ANALYSIS")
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
          skip_never_run: bool = typer.Option(False, "--skip-never-run", help="Only analyses with a stale run."),
          domain: Optional[str] = typer.Option(None, "--domain", "-d", help="Limit to a verification pillar/domain (plus stale upstreams).")):
    """Re-run stale analyses in dependency order. Dry run unless --yes."""
    if not stale_only:
        _fail("say what to re-run: --stale")
    d = _d()
    plan = d.rerun_plan(include_never_run=not skip_never_run, domain=domain)
    if not plan:
        typer.echo("nothing is stale")
        return
    s = d.state()
    collect = [n for n in plan if not s.analyses[n].command and s.analyses[n].reader is not None]
    manual = [n for n in plan if not s.analyses[n].command and s.analyses[n].reader is None]
    typer.echo("plan (dependency order): " + " -> ".join(plan))
    if collect:
        typer.echo("collect (via adapter): " + ", ".join(collect))
    if manual:
        typer.echo("manual (record by hand): " + ", ".join(manual))
    if not yes:
        typer.echo("dry run: add --yes to execute")
        return
    for res in d.rerun(_actor(), include_never_run=not skip_never_run, domain=domain):
        typer.echo(f"  {res.run.id:<22} " + ", ".join(f"{k}={fmt(v)}" for k, v in res.run.outputs.items()))
        for w in res.warnings:
            typer.echo(f"    warning: {w}")
    after = d.state()
    typer.echo("now: " + ("; ".join(_summary(after)[1:])))


@app.command("import")
@_guard
def import_cmd(
    kind: str = typer.Argument(..., help="Importer kind: model-physics, drawing-review, ot-gates, ot-findings."),
    paths: list[str] = typer.Argument(..., help="Source file path(s), directory, or glob pattern(s)."),
    analysis: str = typer.Option(..., "--analysis", "-a", help="Target analysis name in analyses.yaml."),
    option: list[str] = typer.Option([], "--option", "-o", help="Adapter option as key=value (repeatable)."),
    note: str = typer.Option("", "--note", "-m", help="Optional run note."),
):
    """Import verification evidence (model physics, drawing QA/review, OpenTraveler gates/findings) as a Run."""
    src: str | list[str] = paths[0] if len(paths) == 1 else list(paths)
    res = _d().import_verification(kind, src, analysis, _actor(), options=_kv(option, "--option"), notes=note)
    typer.echo(f"imported {res.run.id} ({res.run.actor.label()}): "
               + ", ".join(f"{k}={fmt(v)}" for k, v in res.run.outputs.items()))
    if res.run.failures:
        typer.echo(f"  {len(res.run.failures)} failure(s) recorded (worst: {res.run.failures[0].label})")
    for w in res.warnings:
        typer.echo(f"warning: {w}")


@app.command()
@_guard
def req(domain: Optional[str] = typer.Option(None, "--domain", "-d", help="Filter by verification pillar/domain.")):
    """Requirements table: value, threshold, slack, status and the run behind each."""
    s = _d().state()
    dom_filter = domain.strip().lower() if domain else None
    rows = []
    shown: list[tuple[str, Any]] = []
    for rid, r in s.results.items():
        dom = s.req_domain(rid)
        if dom_filter and dom.lower() != dom_filter:
            continue
        shown.append((rid, r))
        runs = ", ".join(sorted({x.run for x in r.sources if x.run} | {e.id for e in r.evidence})) or "-"
        rows.append([rid, dom, r.req.title, r.req.describe(), fmt(r.value), fmt(r.slack), r.status.upper(), runs])
    typer.echo(table(["id", "pillar", "title", "requirement", "value", "slack", "status", "evidence"], rows))
    notes = [(rid, r.detail) for rid, r in shown if r.detail and r.status in ("stale", "unverified")]
    for rid, det in notes:
        typer.echo(f"  {rid}: {det}")
    if any(r.status == "fail" for _, r in shown):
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
    d = _d()
    p = d.set_parameter(param, _parse_value(value), _actor(), note=reason, force=force)
    typer.echo(f"{param} = {fmt(p.current(d.store.load_project().active_variant))} {p.unit}")


@app.command()
@_guard
def issue(name: str = typer.Argument(..., help="Issue name to freeze, or 'precheck', 'pack', or 'import'."),
          target: Optional[str] = typer.Argument(None, help="With 'pack' or 'import': the issue name."),
          waive: Optional[str] = typer.Option(None, "--waive", help="Issue anyway, recording this reason."),
          waive_scope: str = typer.Option("", "--waive-scope", help="Operational boundary of the waiver."),
          waive_mitigation: str = typer.Option("", "--waive-mitigation", help="Compensating control / follow-up."),
          waive_expires: Optional[str] = typer.Option(None, "--waive-expires", help="Waiver expiry date or milestone."),
          waive_items: Optional[str] = typer.Option(None, "--waive-items", help="Comma-separated active blocker IDs acknowledged."),
          variant: Optional[str] = typer.Option(None, "--variant"),
          as_json: bool = typer.Option(False, "--json", help="With 'precheck': machine-readable JSON output."),
          out: Optional[Path] = typer.Option(None, "--out", "-o", help="With 'pack': output file or folder."),
          record: Optional[str] = typer.Option(None, "--record", help="With 'import': the external issue record."),
          sha256: Optional[str] = typer.Option(None, "--sha256", help="With 'import': expected hash of the record."),
          note: Optional[str] = typer.Option(None, "--note", help="With 'import': a note kept with the issue.")):
    """Freeze a configuration: hash everything; refuse if blocked unless --waive. Human-only.

    `datum issue precheck [--variant V] [--json]` checks 4-pillar release readiness (exit 0 ready, 3 blocked).

    `datum issue pack A.2 [-o FILE]` writes the issue's evidence pack instead: a self-contained HTML
    document (cover, requirements, evidence chains, decisions, staleness, appendices) that prints to PDF.

    `datum issue import A.2 --record ISSUE.txt [--sha256 HASH]` mirrors an issue made outside Datum: the
    snapshot is labelled with the record and its hash, shown as "imported", and needs no person or waiver.
    """
    if name == "precheck":
        from .api import views as _views
        from .api import work as _work

        d = _d()
        s = d.state_for(variant)
        pre = d.issue_precheck(variant, state=s)
        rd = _views.readiness(s, pre)
        if as_json:
            typer.echo(json.dumps({**rd, "ok": pre["ok"]}, indent=2, default=str))
        else:
            typer.echo(rd["headline"])
            typer.echo("")
            p_rows = []
            for pl in rd["pillars"]:
                c = pl["counts"]
                n_blk = pl.get("blockers", 0)
                p_rows.append([
                    pl["label"], "READY" if pl["ok"] else "BLOCKED",
                    c["pass"], c["marginal"], c["fail"], c["stale"], c["unverified"], n_blk,
                ])
            typer.echo(table(["pillar", "gate", "pass", "marg", "fail", "stale", "unv", "blockers"], p_rows))
            if pre["blockers"]:
                typer.echo("")
                nw_set = set(pre["non_waivable"])
                b_rows = []
                for b in pre["blockers"]:
                    waivable_s = "NO (hard gate)" if (b["kind"] == "requirement" and b["id"] in nw_set) else "yes"
                    if b["kind"] == "requirement" and b["id"] in s.results:
                        green = _work.what_turns_green(s, s.results[b["id"]])
                    else:
                        green = f"Re-run {b['id']}"
                    b_rows.append([b["id"], b["kind"], b["domain"], b["status"].upper(), waivable_s, green])
                typer.echo(table(["blocker", "kind", "pillar", "status", "waivable", "what turns green"], b_rows))
                n_nw = len(pre["non_waivable"])
                n_w = len(pre["waivable_blockers"])
                typer.echo("")
                if n_nw:
                    typer.echo(
                        f"summary: {len(pre['blockers'])} blocker(s) ({n_w} waivable, {n_nw} non-waivable hard gate(s)); "
                        f"close {', '.join(pre['non_waivable'])} before issuing"
                    )
                else:
                    typer.echo(
                        f"summary: {len(pre['blockers'])} waivable blocker(s), 0 non-waivable hard gates; "
                        f"fix blockers or freeze with a human audited waiver (datum issue <NAME> --waive ...)"
                    )
        if not pre["ok"]:
            raise typer.Exit(3)
        return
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
    items_list = [x.strip() for x in waive_items.split(",") if x.strip()] if waive_items is not None else None
    i = _d().issue(
        name, _actor(), waive=waive, variant=variant,
        waive_scope=waive_scope, waive_mitigation=waive_mitigation,
        waive_expires=waive_expires, waive_items=items_list,
    )
    typer.echo(f"issued {i.name} ({i.variant}) by {i.actor.label()}: {len(i.runs)} runs, {len(i.files)} files, "
               f"manifest {i.manifest_sha256[:16]}")
    if i.waiver_record:
        w = i.waiver_record
        typer.echo(f"WAIVED ({w.id}, sha256 {w.sha256[:12]}): {w.reason}")
        if w.scope:
            typer.echo(f"  scope: {w.scope}")
        if w.mitigation:
            typer.echo(f"  mitigation: {w.mitigation}")
        if w.expires:
            typer.echo(f"  expires: {w.expires}")
        typer.echo(f"  blockers covered ({len(w.blockers)}): {', '.join(b.id for b in w.blockers) or '-'}")
    elif i.waiver:
        typer.echo(f"WAIVED: {i.waiver} (stale: {', '.join(i.stale) or '-'}; failing: {', '.join(i.failing) or '-'})")


@app.command()
@_guard
def waivers(as_json: bool = typer.Option(False, "--json", help="Machine-readable JSON output.")):
    """List all audited human waivers recorded in .datum/waivers/."""
    from .api import views as _views

    s = _d().state()
    if as_json:
        typer.echo(json.dumps([_views.waiver_summary(w) for w in s.waivers], indent=2, default=str))
        return
    if not s.waivers:
        typer.echo("no waivers recorded")
        return
    rows = [
        [
            w.id, w.issue, w.actor.label(), w.time[:10], w.scope or "-", w.expires or "-",
            ", ".join(b.id for b in w.blockers) or "-", w.reason, w.sha256[:12],
        ]
        for w in s.waivers
    ]
    typer.echo(table(["id", "issue", "actor", "date", "scope", "expires", "blockers", "reason", "sha256"], rows))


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
def migrate(
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview migration changes without writing files."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable JSON summary."),
    analysis_domain: list[str] = typer.Option(
        [], "--analysis-domain", "-a", help="Assign an analysis to a verification pillar as NAME=PILLAR (repeatable).",
    ),
    req_domain: list[str] = typer.Option(
        [], "--req-domain", "-r", help="Assign a requirement to a verification pillar as REQ_ID=PILLAR (repeatable).",
    ),
    block_unverified: Optional[bool] = typer.Option(
        None, "--block-unverified/--no-block-unverified", help="Set project.policy.block_unverified_requirements.",
    ),
    min_waiver_chars: Optional[int] = typer.Option(
        None, "--min-waiver-chars", help="Set project.policy.min_waiver_chars (>= 1).",
    ),
    verify_immutable: bool = typer.Option(
        True, "--verify-immutable/--no-verify-immutable",
        help="Verify pre-existing immutable run/decision/evidence/issue/waiver JSON hashes remain byte-identical.",
    ),
):
    """Idempotently upgrade a Datum v1 project to schema v2 (4-pillar verification) without modifying immutable records."""
    a_map = {k: str(v) for k, v in _kv(analysis_domain, "--analysis-domain").items()}
    r_map = {k: str(v) for k, v in _kv(req_domain, "--req-domain").items()}
    res = _d().migrate_v2(
        analysis_domains=a_map,
        requirement_domains=r_map,
        block_unverified_requirements=block_unverified,
        min_waiver_chars=min_waiver_chars,
        dry_run=dry_run,
        verify_immutable=verify_immutable,
    )
    if as_json:
        typer.echo(json.dumps(res, indent=2, default=str))
        return
    prefix = "[dry run] " if dry_run else ""
    if not res["changed"]:
        typer.echo(f"{prefix}already up to date (schema v{res['schema_after']}); "
                   f"{res['immutable_files_verified']} immutable record(s) verified")
        return
    typer.echo(
        f"{prefix}migrated schema v{res['schema_before']} -> v{res['schema_after']}: "
        f"+{len(res['added_domains'])} domain(s), "
        f"{len(res['tagged_analyses'])} analysis(es) tagged, "
        f"{len(res['tagged_requirements'])} requirement(s) tagged"
        + (", created .datum/waivers/" if res["created_waivers_dir"] else "")
    )
    if verify_immutable:
        verb = "checked" if dry_run else "verified byte-identical"
        typer.echo(f"  {res['immutable_files_verified']} pre-existing immutable JSON record(s) {verb}")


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


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


@app.command()
@_guard
def serve(port: int = typer.Option(8851, "--port", "-p"), host: str = typer.Option("127.0.0.1", "--host"),
          web_dist: Optional[Path] = typer.Option(None, "--web-dist", help="Built web UI folder (default: web/dist)."),
          allow_remote: bool = typer.Option(False, "--allow-remote",
                                            help="Allow binding to a non-loopback address (unsafe without an authenticating reverse proxy).")):
    """Serve the web UI and JSON API (needs the web extra: pip install "datum[web]")."""
    norm_host = host.strip().lower().strip("[]")
    if norm_host not in _LOOPBACK_HOSTS:
        if not allow_remote:
            _fail(
                f"refusing to bind non-loopback host {host!r} without --allow-remote "
                "(X-Datum-Actor is unauthenticated; place Datum behind an authenticating reverse proxy)"
            )
        typer.echo(
            f"WARNING: serving non-loopback host {host} without built-in authentication; "
            "X-Datum-Actor is self-asserted and requires an authenticating reverse proxy.",
            err=True,
        )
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
    if a.is_person:
        a = Actor(kind="agent", name=a.name or "mcp-agent", model="mcp")
    serve_stdio(root=_d().root, actor=a)


# --------------------------------------------------------------------------- decisions
def _kv(items: list[str], flag: str = "--set") -> dict[str, Any]:
    out = {}
    for it in items:
        if "=" not in it:
            _fail(f"{flag} expects key=value, got {it!r}")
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
    d = _d()
    dec = d.approve(decision, _actor(), note)
    typer.echo(f"approved {dec.id} by {dec.approved_by.label() if dec.approved_by else '?'}"
               + (": set " + ", ".join(f"{k}={fmt(v)}" for k, v in dec.set.items()) if dec.set else ""))
    if dec.set:
        stale_now = d.rerun_plan(include_never_run=False)
        if stale_now:
            typer.echo(f"stale now: {', '.join(stale_now)} (run 'datum rerun --stale' to preview)")


@decide_app.command("show")
@_guard
def decide_show(decision: str, as_json: bool = typer.Option(False, "--json", help="Machine-readable JSON output.")):
    """Inspect a decision's rationale, evidence, parameter changes, and predicted staleness impact."""
    from .api import views as _views

    det = _views.decision_detail(_d().state(), decision)
    if as_json:
        typer.echo(json.dumps(det, indent=2, default=str))
        return
    typer.echo(f"{det['id']} [{det['status'].upper()}] {det['title']}")
    typer.echo(f"proposed by: {det['proposed_by']['label']}  ({det['proposed_at'][:16]})")
    if det["approved_by"]:
        typer.echo(f"{det['status']} by: {det['approved_by']['label']}  ({(det['approved_at'] or '')[:16]})")
    if det["change"]:
        typer.echo(f"change:      {det['change']}")
    if det["rationale"]:
        typer.echo(f"rationale:   {det['rationale']}")
    if det["resolution_note"]:
        typer.echo(f"resolution:  {det['resolution_note']}")
    if det["changes"]:
        typer.echo("sets:")
        for c in det["changes"]:
            u = f" {c['unit']}" if c["unit"] else ""
            typer.echo(f"  {c['param']}: {fmt(c['from'])} -> {fmt(c['to'])}{u}")
    if det["evidence"]:
        typer.echo("evidence:    " + ", ".join(det["evidence"]))
    if det["impact"]:
        verb = "made stale" if det["status"] == "approved" else "will become stale"
        typer.echo(f"impact ({verb}): " + " -> ".join(det["impact"]))
    if det.get("affected_requirements"):
        typer.echo("requirements affected: " + ", ".join(det["affected_requirements"]))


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


@evidence_app.command("import")
@_guard
def evidence_import(
    kind: str = typer.Argument(..., help="Importer kind: model-physics, drawing-review, ot-gates, ot-findings."),
    paths: list[str] = typer.Argument(..., help="Source file path(s), directory, or glob pattern(s)."),
    req_id: str = typer.Option(..., "--req", "-r", help="Requirement ID to attach evidence to."),
    option: list[str] = typer.Option([], "--option", "-o", help="Adapter option as key=value (repeatable)."),
    note: str = typer.Option("", "--note", "-m", help="Optional note."),
):
    """Run a verification importer and attach hashed files and failures directly as Evidence."""
    src: str | list[str] = paths[0] if len(paths) == 1 else list(paths)
    ev = _d().import_evidence(kind, src, req_id, _actor(), options=_kv(option, "--option"), notes=note)
    typer.echo(f"recorded {ev.id} for {req_id}: {ev.result} ({len(ev.files)} file(s), {len(ev.failures)} failure(s))")


@app.command()
@_guard
def plugins(as_json: bool = typer.Option(False, "--json", help="Machine-readable JSON output.")):
    """List discovered ``datum.adapters`` and ``datum.plugins`` entry points."""
    from .adapters import ADAPTERS, IMPORTERS
    from .plugins import discover_plugins

    report = discover_plugins(builtin_adapters=ADAPTERS, builtin_importers=IMPORTERS)
    if as_json:
        payload = {
            "builtin_adapters": sorted(ADAPTERS),
            "builtin_importers": sorted(IMPORTERS),
            "plugin_adapters": sorted(report.adapters),
            "plugin_importers": sorted(report.importers),
            "entry_points": [
                {
                    "group": e.group,
                    "name": e.name,
                    "value": e.value,
                    "dist": e.dist,
                    "status": e.status,
                    "provides_adapters": e.provides_adapters,
                    "provides_importers": e.provides_importers,
                    "error": e.error,
                }
                for e in report.entries
            ],
        }
        typer.echo(json.dumps(payload, indent=2))
        return
    if not report.entries:
        typer.echo("no external plugin entry points discovered (groups: datum.adapters, datum.plugins)")
        typer.echo("built-in adapters: " + ", ".join(sorted(ADAPTERS)))
        return
    rows = [
        [
            e.group,
            e.name,
            e.status.upper(),
            ", ".join(e.provides_adapters) or "-",
            ", ".join(e.provides_importers) or "-",
            e.dist,
            e.value,
            e.error or "-",
        ]
        for e in report.entries
    ]
    typer.echo(table(["group", "name", "status", "adapters", "importers", "dist", "target", "detail"], rows))


@contract_app.command("verify-envelope")
@_guard
def contract_verify_envelope(
    path: Path = typer.Argument(..., help="Path to an EvidenceEnvelopeV1 JSON file."),
    repo_root: Optional[Path] = typer.Option(
        None, "--repo-root", "-R", help="Verify artifact SHA-256 digests against this root folder.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable JSON output."),
):
    """Verify an EvidenceEnvelopeV1 JSON file (blocks PREDICTION_ONLY and surrogate_pre_screen)."""
    from .envelope_io import verify_evidence_envelope_file

    env = verify_evidence_envelope_file(path, repo_root=repo_root)
    if as_json:
        typer.echo(env.model_dump_json(indent=2))
        return
    typer.echo(
        f"verified envelope {env.envelope_id} ({env.producer_system} {env.producer_version}): "
        f"{env.result} [{env.measurement_basis}/{env.evidence_grade}, {len(env.artifacts)} artifact(s)]"
    )


@contract_app.command("verify-handoff")
@_guard
def contract_verify_handoff(
    path: Path = typer.Argument(..., help="Path to a ManufacturingHandoffV1 JSON file."),
    at_utc: Optional[str] = typer.Option(
        None, "--at", "--at-utc", help="ISO-8601 UTC timestamp to check authorization against.",
    ),
    repo_root: Optional[Path] = typer.Option(
        None, "--repo-root", "-R", help="Verify artifact SHA-256 digests against this root folder.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable JSON output."),
):
    """Verify a ManufacturingHandoffV1 JSON file (canonical payload_sha256, expiry, and revocation)."""
    from .envelope_io import verify_handoff_file

    hf = verify_handoff_file(path, at_utc=at_utc, repo_root=repo_root)
    if as_json:
        typer.echo(hf.model_dump_json(indent=2))
        return
    typer.echo(
        f"verified handoff {hf.handoff_id} ({hf.part_number} rev {hf.revision}, {hf.process_family}): "
        f"issue {hf.datum_issue_name}, signed by {hf.signoff.signer.name}, "
        f"sha256 {hf.signoff.payload_sha256[:12]}..."
    )


def main():  # pragma: no cover
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
