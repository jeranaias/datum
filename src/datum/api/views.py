"""JSON views for the web API, built from a :class:`~datum.service.State`. Pure functions, no I/O
beyond what the service already loaded (and current file hashes for run details)."""
from __future__ import annotations

from typing import Any

from .. import engine
from .. import expr as _expr
from ..engine import compare, fmt, upstream
from ..model import INPUT_OWNER, Actor, Decision, Evidence, Issue, Parameter, Run, Waiver, parse_time
from ..service import State
from ..store import DatumError, NotFound, Store, norm_sha, sha256_file

# --------------------------------------------------------------------------- small helpers


def _safe_sha256(path: Any, cache: dict[str, str | None] | None = None) -> str | None:
    key = str(path)
    if cache is not None and key in cache:
        return cache[key]
    if not path.is_file():
        if cache is not None:
            cache[key] = None
        return None
    try:
        sz = path.stat().st_size
    except OSError:
        return None
    if sz > 128 * 1024 * 1024:
        return None
    val = sha256_file(path)
    if cache is not None:
        cache[key] = val
    return val


def actor(a: Actor | None) -> dict | None:
    if a is None:
        return None
    return {"kind": a.kind, "name": a.name, "model": a.model, "label": a.label()}


def tol(t, unit: str = "") -> dict:
    return {"abs": t.abs, "rel": t.rel, "text": t.describe(unit).replace("+-", "±")}  # CLI keeps ASCII


def _latest(s: State) -> dict[str, Run]:
    return {n: st.run for n, st in s.analysis_states.items() if st.run}


def run_summary(r: Run, s: State) -> dict:
    latest = _latest(s).get(r.analysis)
    is_latest = latest is not None and latest.id == r.id
    st = s.analysis_states.get(r.analysis)
    status = (st.status if st else "ok") if is_latest else "superseded"
    return {"id": r.id, "analysis": r.analysis, "time": r.time, "actor": actor(r.actor), "issue": r.issue,
            "variant": r.variant, "duration_s": r.duration_s, "n_inputs": len(r.inputs) + len(r.files),
            "n_outputs": len(r.outputs), "latest": is_latest, "status": status,
            "outputs": {k: v for k, v in list(r.outputs.items())[:6]}}


def _unit(s: State, pid: str) -> str:
    p = s.params.get(pid)
    return p.unit if p else ""


def project(s: State) -> dict:
    p = s.project
    return {"schema_version": p.schema_version, "name": p.name, "description": p.description,
            "current_issue": p.current_issue, "working_issue": p.working_issue, "active_variant": p.active_variant,
            "variants": p.variants, "issues": [i.name for i in s.issues], "runner": p.runner.model_dump(),
            "domains": [d.model_dump() for d in engine.domain_specs(p, s.analyses, s.requirements, s.params)],
            "policy": p.policy.model_dump()}


def counts(s: State) -> dict:
    a = {k: 0 for k in ("ok", "stale", "upstream", "never_run", "baseline", "unverified")}
    for st in s.analysis_states.values():
        a[st.status] += 1
    a["total"] = len(s.analysis_states)
    return {"analyses": a, "requirements": s.req_counts(), "parameters": len(s.params), "runs": len(s.runs),
            "decisions_pending": sum(1 for d in s.decisions if d.status == "proposed")}


# --------------------------------------------------------------------------- graph


def graph(s: State) -> dict:
    """Parameters -> analyses -> outputs -> requirements, with a layer hint per node."""
    nodes: list[dict] = []
    edges: list[dict] = []
    seen: set[str] = set()

    def node(nid: str, kind: str, label: str, status: str, sub: str = "", ref: str = "") -> None:
        if nid not in seen:
            seen.add(nid)
            nodes.append({"id": nid, "kind": kind, "label": label, "status": status, "sub": sub, "ref": ref or label})

    def edge(a: str, b: str, stale: bool) -> None:
        edges.append({"id": f"{a}->{b}", "source": a, "target": b, "stale": stale})

    from .work import alabel, file_labels, fmt_q, plabel
    fl = file_labels(s)

    def pv(v, p) -> str:
        return fmt_q(v, p.unit if p else "")

    for n in s.order:
        a = s.analyses[n]
        st = s.analysis_states[n]
        is_baseline = st.status == "baseline"
        node(f"a:{n}", "analysis", alabel(a), st.status, n, n)
        stale_inputs = set() if is_baseline else {c.name for c in st.checks if c.status == "stale"}
        for pid in a.consumes:
            p = s.params.get(pid)
            if p is None:
                continue
            if p.owner == INPUT_OWNER or p.owner not in s.analyses:
                node(f"p:{pid}", "input", plabel(p), "input", pv(p.current(s.project.active_variant), p), pid)
            edge(f"p:{pid}", f"a:{n}", (not is_baseline) and (pid in stale_inputs or p.owner in st.causes))
        for f in a.files:
            node(f"f:{f}", "file", fl.get(f, f.split("/")[-1]), "file", f, f)
            edge(f"f:{f}", f"a:{n}", f in stale_inputs)
        for pid in a.produces:
            p = s.params.get(pid)
            v = st.run.outputs.get(pid) if st.run else None
            node(f"p:{pid}", "output", plabel(p, pid), st.status, pv(v, p), pid)
            edge(f"a:{n}", f"p:{pid}", st.is_stale and not is_baseline)
    for rid, res in s.results.items():
        node(f"r:{rid}", "requirement", res.req.title, res.status, res.req.describe(), rid)
        for src in res.sources:
            if f"p:{src.param}" not in seen:
                p = s.params.get(src.param)
                node(f"p:{src.param}", "input", plabel(p, src.param), "input", pv(src.value, p), src.param)
            edge(f"p:{src.param}", f"r:{rid}", res.status == "stale")
    return {"nodes": nodes, "edges": edges}


# --------------------------------------------------------------------------- dashboard


def feed(s: State, limit: int = 30) -> list[dict]:
    items: list[dict] = []
    for p in s.params.values():
        prev = None
        for h in p.history:
            if h.source == "initial":
                prev = h.value
                continue
            if p.owner == INPUT_OWNER:
                items.append({"time": h.time, "kind": "param", "title": f"{p.id} {fmt(prev)} -> {fmt(h.value)}"
                              f"{(' ' + p.unit) if p.unit else ''}", "detail": h.note or f"set via {h.source}",
                              "link": f"/parameters/{p.id}", "actor": h.actor})
            prev = h.value
    for r in s.runs:
        items.append({"time": r.time, "kind": "run", "title": f"{r.analysis} run {r.id}",
                      "detail": ", ".join(f"{k}={fmt(v)}" for k, v in list(r.outputs.items())[:3]),
                      "link": f"/runs/{r.id}", "actor": r.actor.label()})
    for d in s.decisions:
        items.append({"time": d.proposed_at, "kind": "decision", "title": f"{d.id} proposed: {d.title}",
                      "detail": d.rationale, "link": f"/decisions/{d.id}", "actor": d.proposed_by.label()})
        if d.approved_at and d.approved_by:
            items.append({"time": d.approved_at, "kind": "decision", "title": f"{d.id} {d.status}: {d.title}",
                          "detail": d.resolution_note, "link": f"/decisions/{d.id}", "actor": d.approved_by.label()})
    for i in s.issues:
        items.append({"time": i.time, "kind": "issue", "title": f"Issue {i.name} frozen" + (" (waived)" if i.waiver else ""),
                      "detail": i.waiver or f"{len(i.runs)} runs, {len(i.files)} files", "link": f"/issues/{i.name}",
                      "actor": i.actor.label()})
    for e in s.evidence:
        items.append({"time": e.time, "kind": "evidence", "title": f"{e.id} {e.result} for {e.requirement}",
                      "detail": e.note, "link": f"/requirements/{e.requirement}", "actor": e.actor.label()})
    items.sort(key=lambda x: parse_time(x["time"]), reverse=True)
    return items[:limit]


def summary(s: State) -> dict:
    runs = sorted(s.runs, key=lambda r: parse_time(r.time), reverse=True)
    g = graph(s)
    return {"project": project(s), "counts": counts(s), "feed": feed(s),
            "latest_runs": [run_summary(r, s) for r in runs[:8]],
            "pending_decisions": [decision_summary(d) for d in s.decisions if d.status == "proposed"],
            "issues": [issue_summary(i) for i in reversed(s.issues)][:5],
            "stale": [{"name": n, "status": st.status, "causes": st.causes,
                       "why": [c.detail for c in st.stale_checks() if c.kind != "upstream"][:3]}
                      for n, st in s.analysis_states.items() if st.status != "ok"],
            "requirements": [req_row(res, s) for res in s.results.values()],
            "graph": g, "ripple": ripple(s, g), "labels": _labels(s)}


def _labels(s: State) -> dict:
    from . import work
    return work.labels(s)


def _reach(g: dict, start: str) -> dict[str, int]:
    """Breadth-first depth of every graph node reachable downstream of ``start``."""
    out_edges: dict[str, list[str]] = {}
    for e in g["edges"]:
        out_edges.setdefault(e["source"], []).append(e["target"])
    depth = {start: 0}
    frontier = [start]
    while frontier:
        nxt = []
        for n in frontier:
            for m in out_edges.get(n, []):
                if m not in depth:
                    depth[m] = depth[n] + 1
                    nxt.append(m)
        frontier = nxt
    return depth


def ripple(s: State, g: dict) -> dict | None:
    """The 'change one number, watch it ripple' story for the dashboard.

    Live: the stale root (a changed input or file) with the widest reach. Otherwise the most recent
    design-input change, already re-run ("resolved"). Each carries the downstream path in the graph.
    """
    kinds = {n["id"]: n["kind"] for n in g["nodes"]}
    roots: dict[str, dict] = {}
    for n, st in s.analysis_states.items():
        if st.status != "stale":
            continue
        for c in st.checks:
            if c.status != "stale" or c.kind not in ("param", "file"):
                continue
            nid = f"p:{c.name}" if c.kind == "param" else f"f:{c.name}"
            if nid in roots or nid not in kinds:
                continue
            o: dict[str, Any] = {"node": nid, "kind": c.kind, "id": c.name, "from": c.used, "to": c.current,
                                 "unit": "", "time": None, "actor": None, "note": "", "detail": c.detail}
            if c.kind == "param":
                p = s.params.get(c.name)
                o["unit"] = p.unit if p else ""
                if p and p.history:
                    h = p.history[-1]
                    o.update(time=h.time, actor=h.actor, note=h.note or "")
            else:
                o["from"], o["to"] = (str(c.used or "")[:10], str(c.current or "")[:10])
            roots[nid] = o
    state = "live"
    if not roots:
        state = "resolved"
        best = None
        for p in s.params.values():
            if p.owner != INPUT_OWNER:
                continue
            for i, h in enumerate(p.history):
                if h.source == "initial" or i == 0:
                    continue
                if best is None or parse_time(h.time) > parse_time(best[1].time):
                    best = (p, h, p.history[i - 1])
        if best is None:
            return None
        p, h, prev = best
        roots[f"p:{p.id}"] = {"node": f"p:{p.id}", "kind": "param", "id": p.id, "from": prev.value, "to": h.value,
                               "unit": p.unit, "time": h.time, "actor": h.actor, "note": h.note or "", "detail": ""}

    def story(o: dict) -> dict:
        depth = _reach(g, o["node"])
        by = lambda k: [n.split(":", 1)[1] for n in depth if kinds.get(n) == k]  # noqa: E731
        return {**o, "depth": depth, "analyses": by("analysis"), "outputs": by("output"),
                "requirements": by("requirement")}

    stories = [story(o) for o in roots.values()]
    stories.sort(key=lambda x: (len(x["requirements"]), len(x["analyses"]), x["time"] or ""), reverse=True)
    top = stories[0]
    return {"state": state, **top, "others": [x["id"] for x in stories[1:]]}


# --------------------------------------------------------------------------- requirements


def _chain_for(s: State, res: engine.ReqResult) -> list[dict]:
    """Evidence chain from requirement -> value -> analysis run -> input params & files -> frozen issue(s)."""
    from . import work

    fl = work.file_labels(s)
    chain = []
    for src in res.sources:
        run = s.run_by_id(src.run) if src.run else None
        st = s.analysis_states.get(src.owner)
        inputs = []
        if run and st:
            for c in st.checks:
                if c.kind in ("param", "file", "order"):
                    is_file = "/" in c.name or c.kind == "file"
                    label = fl.get(c.name, c.name.split("/")[-1]) if is_file else work.plabel(s.params.get(c.name), c.name)
                    inputs.append({"name": c.name, "label": label, "kind": "file" if is_file else "param",
                                   "used": c.used, "current": c.current, "status": c.status, "detail": c.detail,
                                   "unit": _unit(s, c.name),
                                   "owner": s.params[c.name].owner if c.name in s.params else None})
        issues = [i.name for i in s.issues if run and run.id in i.runs.values()]
        chain.append({"param": src.param, "param_label": work.plabel(s.params.get(src.param), src.param),
                      "owner": src.owner,
                      "owner_label": work.alabel(s.analyses.get(src.owner), src.owner) if src.owner in s.analyses else src.owner,
                      "value": src.value, "unit": _unit(s, src.param),
                      "status": src.status, "run": run_summary(run, s) if run else None, "inputs": inputs,
                      "causes": st.causes if st else [], "issues": issues,
                      "working_issue": s.project.working_issue})
    return chain


def req_row(res: engine.ReqResult, s: State) -> dict:
    from . import work

    q = res.req
    t = res.threshold if res.threshold is not None else (q.threshold if isinstance(q.threshold, (int, float)) else None)
    band = q.margin.band(t) if t is not None else 0.0
    fails = work._failures(s, res)
    return {"id": q.id, "title": q.title, "expression": q.expression, "op": q.op, "threshold": t,
            "threshold_ref": q.threshold_ref, "provisional": q.provisional,
            "domain": s.req_domain(q.id), "gate": q.gate, "waivable": q.waivable,
            "block_unverified": q.block_unverified,
            "unit": q.unit, "verification": q.verification, "margin": {**tol(q.margin, q.unit), "band": band},
            "describe": q.describe(), "status": res.status, "value": res.value, "slack": res.slack,
            "detail": res.detail, "notes": q.notes,
            "what_turns_green": work.what_turns_green(s, res),
            "failures": [{"text": work.failure_text(f), **f.model_dump()} for f in fails],
            "sources": [{"param": x.param, "owner": x.owner, "run": x.run, "value": x.value, "status": x.status,
                         "unit": _unit(s, x.param)} for x in res.sources],
            "evidence": [evidence_j(e) for e in res.evidence],
            "chain": _chain_for(s, res)}


def evidence_j(e: Evidence) -> dict:
    from . import work

    return {"id": e.id, "requirement": e.requirement, "result": e.result, "file": e.file, "sha256": e.sha256,
            "files": e.files, "run": e.run, "note": e.note, "actor": actor(e.actor), "time": e.time,
            "failures": [{"text": work.failure_text(f), **f.model_dump()} for f in e.failures],
            "metrics": e.metrics, "source_kind": e.source_kind}


def _eval_at(expression: str, values: dict) -> float | None:
    try:
        return _expr.evaluate(expression, values)
    except DatumError:
        return None


def requirement_detail(s: State, rid: str) -> dict:
    if rid not in s.results:
        raise NotFound(f"unknown requirement {rid!r}")
    res = s.results[rid]
    out = req_row(res, s)
    from . import work
    out["story"] = work.requirement_story(s, rid)
    # history over issues: re-evaluate the expression from each issue's runs
    hist = []
    if res.req.expression:
        names = _expr.names(res.req.expression)
        for i in s.issues:
            values: dict[str, Any] = {}
            for n in names:
                p = s.params.get(n)
                if p is None:
                    continue
                if p.owner == INPUT_OWNER:
                    values[n] = i.parameters.get(n)
                else:
                    run = s.run_by_id(i.runs.get(p.owner, ""))
                    if run and n in run.outputs:
                        values[n] = run.outputs[n]
            hist.append({"label": i.name, "time": i.time, "status": i.requirements.get(rid, "unverified"),
                         "value": _eval_at(res.req.expression, values) if len(values) == len(names) else None})
    else:
        for i in s.issues:
            hist.append({"label": i.name, "time": i.time, "status": i.requirements.get(rid, "unverified"),
                         "value": None})
    hist.append({"label": "now", "time": None, "status": res.status, "value": res.value})
    out["history"] = hist
    return out


# --------------------------------------------------------------------------- parameters


def param_row(p: Parameter, s: State) -> dict:
    consumers = [n for n, a in s.analyses.items() if p.id in a.consumes]
    stale_consumers = [n for n in consumers for c in s.analysis_states[n].checks
                       if c.name == p.id and c.status == "stale"]
    owner_status = s.analysis_states[p.owner].status if p.owner in s.analysis_states else "input"
    return {"id": p.id, "name": p.name, "unit": p.unit, "value": p.current(s.project.active_variant),
            "base_value": p.value, "variant_values": p.variant_values, "owner": p.owner, "owner_status": owner_status,
            "tolerance": tol(p.tolerance, p.unit), "description": p.description,
            "history": [h.model_dump() for h in p.history], "consumers": consumers,
            "stale_consumers": stale_consumers,
            "requirements": [rid for rid, r in s.results.items() if any(x.param == p.id for x in r.sources)]}


def parameter_detail(s: State, pid: str) -> dict:
    if pid not in s.params:
        raise NotFound(f"unknown parameter {pid!r}")
    p = s.params[pid]
    out = param_row(p, s)
    cons = []
    for n in out["consumers"]:
        st = s.analysis_states[n]
        chk = next((c for c in st.checks if c.name == pid), None)
        used_by_runs = [{"run": r.id, "time": r.time, "used": r.inputs.get(pid), "variant": r.variant} for r in s.runs
                        if r.analysis == n and pid in r.inputs]
        cons.append({"analysis": n, "status": st.status, "run": st.run.id if st.run else None,
                     "used": chk.used if chk else None, "current": out["value"],
                     "check": chk.status if chk else ("never_run" if st.run is None else "unknown"),
                     "detail": chk.detail if chk else "", "runs": used_by_runs})
    out["consumer_detail"] = cons
    out["issues"] = [{"name": i.name, "time": i.time, "value": i.parameters.get(pid)} for i in s.issues]
    out["runs"] = [{"id": r.id, "time": r.time, "value": r.outputs.get(pid), "actor": actor(r.actor), "variant": r.variant}
                   for r in s.runs if r.analysis == p.owner and pid in r.outputs]
    out["decisions"] = [decision_summary(d) for d in s.decisions if pid in d.affects or pid in d.set]
    out["active_variant"] = s.project.active_variant
    return out


# --------------------------------------------------------------------------- analyses and runs


def analysis_row(name: str, s: State) -> dict:
    a = s.analyses[name]
    st = s.analysis_states[name]
    return {"name": name, "title": a.title, "command": a.command, "status": st.status,
            "domain": engine.analysis_domain(a), "kind": a.kind,
            "files_glob": a.files_glob, "tolerate_exit_codes": a.tolerate_exit_codes,
            "run": run_summary(st.run, s) if st.run else None, "consumes": a.consumes, "produces": a.produces,
            "files": a.files, "artefacts": a.artefacts, "causes": st.causes,
            "stale_inputs": [c.name for c in st.checks if c.status == "stale" and c.kind != "upstream"],
            "n_runs": sum(1 for r in s.runs if r.analysis == name), "manual": not a.command,
            "reader": a.reader.model_dump() if a.reader else None}


def analysis_detail(s: State, name: str, store: Store) -> dict:
    if name not in s.analyses:
        raise NotFound(f"unknown analysis {name!r}")
    a = s.analyses[name]
    st = s.analysis_states[name]
    out = analysis_row(name, s)
    out.update(description=a.description, cwd=a.cwd,
               checks=[c.__dict__ for c in st.checks],
               runs=[run_summary(r, s) for r in sorted((r for r in s.runs if r.analysis == name),
                                                        key=lambda r: parse_time(r.time), reverse=True)],
               latest_outputs=[{"name": k, "value": v, "unit": _unit(s, k), "owned": k in a.produces}
                               for k, v in (st.run.outputs.items() if st.run else [])],
               upstream=upstream(a, s.params, s.analyses),
               downstream=engine.downstream(name, s.analyses, s.params),
               requirements=[rid for rid, r in s.results.items() if any(x.owner == name for x in r.sources)])
    hash_cache: dict[str, str | None] = {}
    out["file_status"] = []
    for rel in a.files:
        p = store.path(rel)
        out["file_status"].append({"path": rel, "exists": p.is_file(), "sha256": _safe_sha256(p, hash_cache)})
    return out


def run_detail(s: State, run_id: str, store: Store) -> dict:
    r = s.run_by_id(run_id)
    if r is None:
        raise NotFound(f"unknown run {run_id!r}")
    out = run_summary(r, s)
    variant = s.project.active_variant
    inputs = []
    for k, v in r.inputs.items():
        p = s.params.get(k)
        cur = p.current(variant) if p else None
        status = compare(v, cur, p.tolerance) if p else "unknown"
        inputs.append({"name": k, "used": v, "current": cur, "unit": p.unit if p else "", "status": status,
                       "tolerance": p.tolerance.describe(p.unit) if p else "", "owner": p.owner if p else None})
    from .work import failure_text, file_labels
    fl = file_labels(s)
    hash_cache: dict[str, str | None] = {}
    files = []
    for path, h in r.files.items():
        fp = store.path(path)
        cur = _safe_sha256(fp, hash_cache)
        files.append({"path": path, "label": fl.get(path, path.split("/")[-1]), "used": norm_sha(h), "current": cur,
                      "status": "ok" if cur == norm_sha(h) else ("stale" if cur else "missing")})
    out["failures"] = [{"text": failure_text(f), **f.model_dump()} for f in r.failures]
    r_time = parse_time(r.time)
    prior_runs = sorted(
        (x for x in s.runs if x.analysis == r.analysis and parse_time(x.time) < r_time),
        key=lambda x: parse_time(x.time),
        reverse=True,
    )
    out.update(inputs=inputs, files=files, command=r.command, exit_code=r.exit_code, notes=r.notes, log=r.log,
               outputs=[{"name": k, "value": v, "unit": _unit(s, k),
                         "owned": k in s.analyses[r.analysis].produces if r.analysis in s.analyses else False}
                        for k, v in r.outputs.items()],
               artefacts=[{"path": k, "sha256": v} for k, v in r.artefacts.items()],
               source_sha256=r.source_sha256,
               previous=prior_runs[0].id if prior_runs else None,
               issues=[i.name for i in s.issues if r.id in i.runs.values()])
    return out


# --------------------------------------------------------------------------- stale matrix


def stale_matrix(s: State) -> dict:
    rows, cols, cells = engine.matrix(s.analyses, s.analysis_states)
    return {"rows": [{"name": r, "status": s.analysis_states[r].status, "causes": s.analysis_states[r].causes,
                      "run": s.analysis_states[r].run.id if s.analysis_states[r].run else None} for r in rows],
            "cols": [{"id": c, "kind": "file" if c not in s.params else "param", "unit": _unit(s, c),
                      "owner": s.params[c].owner if c in s.params else None} for c in cols],
            "cells": {f"{r}|{c}": {"status": chk.status, "used": chk.used, "current": chk.current,
                                   "detail": chk.detail, "kind": chk.kind, "tolerance": chk.tolerance}
                      for (r, c), chk in cells.items()},
            "details": [{"analysis": n, **c.__dict__} for n, st in s.analysis_states.items() for c in st.checks
                        if c.status == "stale"],
            "affected_requirements": [rid for rid, r in s.results.items() if r.status == "stale"]}


def rerun_plan(s: State, include_never_run: bool = True, domain: str | None = None) -> list[dict]:
    eligible = {
        n for n in s.order
        if s.analysis_states[n].is_stale or (include_never_run and s.analysis_states[n].status == "never_run")
    }
    if domain:
        dom_norm = domain.strip().lower()
        wanted = {n for n in eligible if engine.analysis_domain(s.analyses[n]).lower() == dom_norm}
        frontier = list(wanted)
        while frontier:
            cur = frontier.pop()
            for u in engine.upstream(s.analyses[cur], s.params, s.analyses):
                if u in eligible and u not in wanted:
                    wanted.add(u)
                    frontier.append(u)
        selected = [n for n in s.order if n in wanted]
    else:
        selected = [n for n in s.order if n in eligible]
    out = []
    for n in selected:
        st = s.analysis_states[n]
        a = s.analyses[n]
        collect = not a.command and a.reader is not None
        out.append({
            "name": n,
            "status": st.status,
            "command": a.command,
            "collect": collect,
            "adapter": a.reader.adapter if collect and a.reader else None,
            "manual": not a.command and a.reader is None,
            "why": [c.detail for c in st.stale_checks()][:3],
        })
    return out


# --------------------------------------------------------------------------- decisions and issues


def decision_summary(d: Decision) -> dict:
    return {"id": d.id, "title": d.title, "status": d.status, "proposed_by": actor(d.proposed_by),
            "proposed_at": d.proposed_at, "approved_by": actor(d.approved_by), "approved_at": d.approved_at,
            "set": d.set, "affects": d.affects, "evidence": d.evidence}


def _ref_link(ref: str, s: State) -> dict:
    if ref in s.results:
        return {"ref": ref, "kind": "requirement", "link": f"/requirements/{ref}", "label": s.results[ref].req.title,
                "status": s.results[ref].status}
    if ref in s.params:
        return {"ref": ref, "kind": "parameter", "link": f"/parameters/{ref}", "label": s.params[ref].name,
                "status": None}
    if ref in s.analyses:
        return {"ref": ref, "kind": "analysis", "link": f"/analyses/{ref}", "label": s.analyses[ref].title,
                "status": s.analysis_states[ref].status}
    run = s.run_by_id(ref)
    if run:
        return {"ref": ref, "kind": "run", "link": f"/runs/{ref}", "label": f"{run.analysis} at {run.time[:16]}",
                "status": None}
    if any(i.name == ref for i in s.issues):
        return {"ref": ref, "kind": "issue", "link": f"/issues/{ref}", "label": f"Issue {ref}", "status": None}
    if any(e.id == ref for e in s.evidence):
        e = next(e for e in s.evidence if e.id == ref)
        return {"ref": ref, "kind": "evidence", "link": f"/requirements/{e.requirement}", "label": e.note or e.id,
                "status": e.result}
    return {"ref": ref, "kind": "text", "link": None, "label": ref, "status": None}


def _value_before(s: State, pid: str, d: Decision) -> Any:
    """The value a decision changed from: the history entry before the one it wrote, else the current value."""
    p = s.params.get(pid)
    if p is None:
        return None
    for i, h in enumerate(p.history):
        if h.source == d.id:
            return p.history[i - 1].value if i > 0 else None
    return p.current(s.project.active_variant)


def decision_detail(s: State, did: str) -> dict:
    d = next((x for x in s.decisions if x.id == did), None)
    if d is None:
        raise NotFound(f"unknown decision {did!r}")
    out = decision_summary(d)
    out.update(change=d.change, rationale=d.rationale, resolution_note=d.resolution_note,
               evidence_links=[_ref_link(e, s) for e in d.evidence],
               affected=[_ref_link(a, s) for a in d.affects],
               changes=[{"param": k, "to": v, "unit": _unit(s, k), "from": _value_before(s, k, d),
                         "current": s.params[k].current(s.project.active_variant) if k in s.params else None,
                         "downstream": [n for n, a in s.analyses.items() if k in a.consumes]}
                        for k, v in d.set.items()])
    impact: list[str] = []
    for k in d.set:
        for n, a in s.analyses.items():
            if k in a.consumes:
                for m in [n, *engine.downstream(n, s.analyses, s.params)]:
                    if m not in impact:
                        impact.append(m)
    impact_set = set(impact)
    set_keys = set(d.set)
    affected_reqs: list[str] = []
    for rid, res in s.results.items():
        if any(src.owner in impact_set or src.param in set_keys for src in res.sources):
            affected_reqs.append(rid)
    out["impact"] = impact
    out["affected_requirements"] = affected_reqs
    return out


def waiver_summary(w: Waiver) -> dict:
    return {
        "id": w.id,
        "issue": w.issue,
        "blockers": [b.model_dump(mode="json") for b in w.blockers],
        "reason": w.reason,
        "scope": w.scope,
        "mitigation": w.mitigation,
        "expires": w.expires,
        "actor": actor(w.actor),
        "time": w.time,
        "sha256": w.sha256,
    }


def waiver_detail(s: State, wid: str) -> dict:
    w = s.waiver_by_id(wid)
    if w is None:
        raise NotFound(f"unknown waiver {wid!r}")
    return waiver_summary(w)


def issue_summary(i: Issue) -> dict:
    c: dict[str, int] = {}
    for st in i.requirements.values():
        c[st] = c.get(st, 0) + 1
    return {"name": i.name, "variant": i.variant, "time": i.time, "actor": actor(i.actor), "parent": i.parent,
            "waiver": i.waiver, "waiver_id": i.waiver_id,
            "waiver_record": waiver_summary(i.waiver_record) if i.waiver_record else None,
            "blocked_unverified": i.blocked_unverified, "gate_summary": i.gate_summary,
            "imported": i.imported.model_dump(mode="json") if i.imported else None,
            "signed_off": i.imported is None,
            "counts": c, "n_runs": len(i.runs), "n_files": len(i.files),
            "manifest": i.manifest_sha256, "stale": i.stale, "failing": i.failing}


def readiness(s: State, precheck: dict[str, Any]) -> dict:
    """Dedicated 4-pillar release-readiness payload for ``GET /api/readiness`` and MCP ``release_readiness``."""
    from . import work

    specs = engine.domain_specs(s.project, s.analyses, s.requirements, s.params)
    by_dom = precheck.get("by_domain", {})
    status_order = {"fail": 0, "stale": 1, "unverified": 2, "marginal": 3, "pass": 4}
    pillars: list[dict[str, Any]] = []
    for d in specs:
        dom_reqs = [req_row(res, s) for rid, res in s.results.items() if s.req_domain(rid) == d.id]
        dom_reqs.sort(key=lambda r: (status_order.get(r["status"], 9), 0 if not r.get("waivable", True) else 1, r["id"]))
        info = by_dom.get(d.id, {})
        c = dict(info.get("counts") or {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")})
        c["total"] = sum(c.values())
        stale_analyses = [
            {
                "name": n,
                "label": work.alabel(s.analyses[n]),
                "status": s.analysis_states[n].status,
                "why": [chk.detail for chk in s.analysis_states[n].stale_checks()][:3],
            }
            for n in info.get("stale", [])
            if n in s.analyses
        ]
        ok = bool(info.get("ok", True))
        blocking_fail = len(info.get("failing", []))
        non_blocking_fail = max(0, c.get("fail", 0) - blocking_fail)
        n_blockers = (
            len(stale_analyses)
            + blocking_fail
            + len(info.get("stale_requirements", []))
            + len(info.get("blocked_unverified", []))
        )
        if blocking_fail > 0:
            p_status = "fail"
        elif not ok or stale_analyses or info.get("stale_requirements") or info.get("blocked_unverified"):
            p_status = "stale"
        elif c.get("marginal", 0) > 0 or non_blocking_fail > 0:
            p_status = "marginal"
        else:
            p_status = "pass"
        pillars.append({
            "id": d.id,
            "label": d.label,
            "order": d.order,
            "description": d.description,
            "status": p_status,
            "ok": ok,
            "counts": c,
            "blocking_fail": blocking_fail,
            "blockers": n_blockers,
            "stale_analyses": stale_analyses,
            "non_waivable": info.get("non_waivable", []),
            "requirements": dom_reqs,
        })

    ready = bool(precheck.get("ok", False))
    n_total = len(pillars)
    n_green = sum(1 for p in pillars if p["ok"])
    n_red = n_total - n_green
    last = s.issues[-1] if s.issues else None
    if last is not None and last.imported:
        target = last.name
    elif s.project.working_issue and s.project.working_issue != "draft":
        target = s.project.working_issue
    else:
        target = s.project.name
    if ready:
        headline = f"{target} is ready to issue: all {n_total} verification pillars are green"
    else:
        headline = f"{target} is blocked from issuing: {n_red} of {n_total} verification pillars have red checks"

    return {
        "project": project(s),
        "ready": ready,
        "headline": headline,
        "counts": {
            "pillars_green": n_green,
            "pillars_total": n_total,
            "blockers": len(precheck.get("blockers", [])),
            "non_waivable": len(precheck.get("non_waivable", [])),
            "requirements": s.req_counts(),
        },
        "pillars": pillars,
        "waivers": [waiver_summary(w) for w in reversed(s.waivers)],
        "precheck": precheck,
    }


def issue_detail(s: State, name: str) -> dict:
    i = next((x for x in s.issues if x.name == name), None)
    if i is None:
        raise NotFound(f"unknown issue {name!r}")
    parent = next((x for x in s.issues if x.name == i.parent), None)
    out = issue_summary(i)
    out.update(
        requirements=[{"id": rid, "status": st, "title": s.requirements[rid].title if rid in s.requirements else rid,
                       "describe": s.requirements[rid].describe() if rid in s.requirements else ""}
                      for rid, st in i.requirements.items()],
        parameters=[{"id": k, "value": v, "unit": _unit(s, k),
                     "parent": parent.parameters.get(k) if parent else None,
                     "changed": bool(parent) and parent.parameters.get(k) != v,
                     "owner": s.params[k].owner if k in s.params else None} for k, v in i.parameters.items()],
        runs=[{"analysis": a, "run": r, "sha256": i.run_hashes.get(r)} for a, r in i.runs.items()],
        files=[{"path": k, "sha256": v} for k, v in i.files.items()],
        artefacts=[x.model_dump() for x in i.artefacts])
    return out


# --------------------------------------------------------------------------- trade view


def side(s_all: State, spec: str, datum_svc) -> dict:
    """Requirement values for ``issue:NAME`` or ``variant:NAME``."""
    kind, _, name = spec.partition(":")
    if kind == "issue":
        i = next((x for x in s_all.issues if x.name == name), None)
        if i is None:
            raise NotFound(f"unknown issue {name!r}")
        runs_by_owner = {owner: s_all.run_by_id(rid) for owner, rid in i.runs.items()}
        reqs = {}
        for rid, q in s_all.requirements.items():
            val: float | None = None
            if q.expression:
                p_names = _expr.names(q.expression)
                values: dict[str, Any] = {}
                for n in p_names:
                    p = s_all.params.get(n)
                    if p is None:
                        continue
                    if p.owner == INPUT_OWNER:
                        if n in i.parameters:
                            values[n] = i.parameters[n]
                    else:
                        run = runs_by_owner.get(p.owner)
                        if run and n in run.outputs:
                            values[n] = run.outputs[n]
                if len(values) == len(p_names):
                    val = _eval_at(q.expression, values)
            reqs[rid] = {"value": val, "status": i.requirements.get(rid, "unverified")}
        return {"label": f"Issue {name}", "kind": "issue", "name": name, "reqs": reqs, "params": dict(i.parameters),
                "variant": i.variant, "time": i.time}
    if kind == "variant":
        st = datum_svc.state_for(name)
        return {"label": f"Variant {name}", "kind": "variant", "name": name,
                "reqs": {rid: {"value": r.value, "status": r.status} for rid, r in st.results.items()},
                "params": {pid: p.current(name) for pid, p in st.params.items()}, "variant": name, "time": None}
    raise DatumError(f"compare spec must be issue:NAME or variant:NAME, got {spec!r}")


def trade(s: State, a_spec: str, b_spec: str, svc) -> dict:
    a, b = side(s, a_spec, svc), side(s, b_spec, svc)
    rows = []
    missing_entry = {"value": None, "status": "unverified"}
    for rid, q in s.requirements.items():
        va = a["reqs"].get(rid, missing_entry)
        vb = b["reqs"].get(rid, missing_entry)
        delta = (vb["value"] - va["value"]) if isinstance(va["value"], (int, float)) and isinstance(
            vb["value"], (int, float)) else None
        better = None
        if delta is not None and q.op in ("<=", "<"):
            better = "b" if delta < 0 else ("a" if delta > 0 else None)
        elif delta is not None and q.op in (">=", ">"):
            better = "b" if delta > 0 else ("a" if delta < 0 else None)
        rows.append({"id": rid, "title": q.title, "describe": q.describe(), "unit": q.unit, "op": q.op,
                     "threshold": q.threshold if isinstance(q.threshold, (int, float)) else None, "a": va, "b": vb, "delta": delta, "better": better})
    params = []
    for pid, p in s.params.items():
        x, y = a["params"].get(pid), b["params"].get(pid)
        if x != y:
            d = (y - x) if isinstance(x, (int, float)) and isinstance(y, (int, float)) else None
            params.append({"id": pid, "unit": p.unit, "a": x, "b": y, "delta": d, "owner": p.owner})
    strip = lambda d: {k: v for k, v in d.items() if k not in ("reqs", "params")}  # noqa: E731
    return {"a": strip(a), "b": strip(b), "rows": rows, "params": params}
