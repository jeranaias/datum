"""Static single-file HTML report: dashboard, requirements with evidence chains, register with history,
stale matrix, decisions, issues and an SVG dependency graph. No scripts from a CDN, no external fonts."""
from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any

from . import __version__
from .engine import fmt
from .model import INPUT_OWNER, now_iso

if TYPE_CHECKING:  # pragma: no cover
    from .service import State

CSS = """
:root{--bg:#0a0e13;--panel:#111821;--panel-2:#151d28;--edge:#26303b;--text:#dfe5ec;--muted:#8a96a3;
--accent:#5ea2ff;--ok:#3fbf8f;--warn:#f0b44c;--fail:#f06a5a;--na:#6f7b88;
--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;
--sans:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0;color:var(--text);font:14px/1.5 var(--sans);-webkit-font-smoothing:antialiased}
header{position:sticky;top:0;z-index:5;background:#06090dee;backdrop-filter:blur(6px);border-bottom:1px solid var(--edge)}
.bar{max-width:1240px;margin:0 auto;padding:12px 24px;display:flex;align-items:center;gap:20px;flex-wrap:wrap}
.brand{font-weight:700;letter-spacing:.02em}.brand b{color:var(--accent)}
nav a{color:var(--muted);text-decoration:none;margin-right:14px;font-size:13px}nav a:hover{color:var(--text)}
main{max-width:1240px;margin:0 auto;padding:24px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:36px 0 12px;letter-spacing:.01em}
.sub{color:var(--muted);font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(128px,1fr));gap:12px;margin-top:18px}
.card{background:var(--panel);border:1px solid var(--edge);border-radius:10px;padding:14px 16px}
.card .k{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
.card .v{font:600 26px/1.2 var(--mono);margin-top:4px}
.panel{background:var(--panel);border:1px solid var(--edge);border-radius:10px;overflow:auto}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:7px 10px;border-bottom:1px solid var(--edge);text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;background:var(--panel-2);position:sticky;top:0}
tr:last-child td{border-bottom:0}
td.n,th.n{text-align:right;font-family:var(--mono)}code,.mono{font-family:var(--mono);font-size:12px}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;font:600 11px/18px var(--sans);text-transform:uppercase;
letter-spacing:.04em;border:1px solid currentColor}
.s-pass,.s-ok,.s-approved{color:var(--ok)}.s-marginal,.s-stale,.s-upstream,.s-proposed{color:var(--warn)}
.s-fail,.s-rejected{color:var(--fail)}.s-unverified,.s-never_run,.s-unknown{color:var(--na)}
details{border-top:1px solid var(--edge)}details:first-child{border-top:0}
summary{cursor:pointer;padding:10px 14px;display:flex;gap:12px;align-items:center;list-style:none}
summary::-webkit-details-marker{display:none}summary:hover{background:var(--panel-2)}
.chain{padding:4px 16px 14px 34px;color:var(--muted);font-size:13px}.chain li{margin:3px 0}
.chain b{color:var(--text);font-weight:600}
.mx td{text-align:center;font-family:var(--mono);font-size:12px;white-space:nowrap}.mx td:first-child{text-align:left}
.mx th{writing-mode:vertical-rl;transform:rotate(180deg);white-space:nowrap;text-align:left;padding:8px 4px}
.mx th:first-child{writing-mode:horizontal-tb;transform:none}
.c-ok{color:var(--ok)}.c-stale{background:#3a2a10;color:var(--warn);font-weight:700}.c-unknown{color:var(--na)}
.c-none{color:#3a4450}
.spark{vertical-align:middle}
.graph{padding:12px}.graph svg{width:100%;height:auto;display:block}
.muted{color:var(--muted)}footer{max-width:1240px;margin:40px auto;padding:0 24px 40px;color:var(--muted);font-size:12px}
@media print{header{position:static}body{background:#fff;color:#000}}
"""


def e(x: Any) -> str:
    return html.escape("" if x is None else str(x))


def pill(status: str) -> str:
    return f'<span class="pill s-{e(status)}">{e(status.replace("_", " "))}</span>'


def spark(values: list[Any], w: int = 90, h: int = 20) -> str:
    nums = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if len(nums) < 2:
        return ""
    lo, hi = min(nums), max(nums)
    span = (hi - lo) or 1.0
    pts = " ".join(f"{2 + i * (w - 4) / (len(nums) - 1):.1f},{h - 2 - (v - lo) / span * (h - 4):.1f}"
                   for i, v in enumerate(nums))
    last = pts.split()[-1].split(",")
    return (f'<svg class="spark" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><polyline points="{pts}" '
            f'fill="none" stroke="#5ea2ff" stroke-width="1.5"/><circle cx="{last[0]}" cy="{last[1]}" r="2.2" '
            f'fill="#5ea2ff"/></svg>')


def _graph(s: "State") -> str:
    """Layered SVG: inputs -> analyses (by depth) -> requirements."""
    from .engine import upstream
    depth: dict[str, int] = {}
    for n in s.order:
        if n not in s.analyses:
            continue
        ups = upstream(s.analyses[n], s.params, s.analyses)
        depth[n] = 1 + max((depth.get(u, 0) for u in ups), default=0)
    inputs = sorted({pid for a in s.analyses.values() for pid in a.consumes
                     if pid in s.params and s.params[pid].owner == INPUT_OWNER})
    files = sorted({f for a in s.analyses.values() for f in a.files})
    if not depth:
        depth = {n: 0 for n in s.order if n in s.analyses}
    ncols = max(depth.values(), default=0) + 2
    cols: dict[int, list[tuple[str, str, str]]] = {0: [("p:" + p, p, "input") for p in inputs]
                                                   + [("f:" + f, f.split("/")[-1], "file") for f in files]}
    for n in s.order:
        if n in depth:
            st_n = s.analysis_states.get(n)
            cols.setdefault(depth[n], []).append(("a:" + n, n, st_n.status if st_n is not None else "never_run"))
    cols[ncols - 1] = [("r:" + r, r, res.status) for r, res in s.results.items()]
    colw, rowh, nodew, nodeh = 210, 34, 170, 24
    height = max(len(v) for v in cols.values()) * rowh + 30 if cols else 60
    pos: dict[str, tuple[float, float]] = {}
    for c in range(ncols):
        items = cols.get(c, [])
        off = (height - len(items) * rowh) / 2
        for i, (key, _, _) in enumerate(items):
            pos[key] = (20 + c * colw, off + i * rowh)
    colour = {"ok": "#3fbf8f", "pass": "#3fbf8f", "stale": "#f0b44c", "upstream": "#f0b44c", "marginal": "#f0b44c",
              "fail": "#f06a5a", "never_run": "#6f7b88", "unverified": "#6f7b88", "input": "#5ea2ff",
              "file": "#8a96a3"}
    edges = []

    def edge(a: str, b: str, stale: bool) -> None:
        if a in pos and b in pos:
            x1, y1 = pos[a][0] + nodew, pos[a][1] + nodeh / 2
            x2, y2 = pos[b][0], pos[b][1] + nodeh / 2
            mx = (x1 + x2) / 2
            col = "#f0b44c" if stale else "#33404e"
            edges.append(f'<path d="M{x1:.0f},{y1:.0f} C{mx:.0f},{y1:.0f} {mx:.0f},{y2:.0f} {x2:.0f},{y2:.0f}" '
                         f'fill="none" stroke="{col}" stroke-width="{1.6 if stale else 1.1}"/>')

    for n, a in s.analyses.items():
        st = s.analysis_states.get(n)
        if st is None:
            continue
        stale_inputs = {c.name for c in st.checks if c.status == "stale"}
        for pid in a.consumes:
            p = s.params.get(pid)
            if p is None:
                continue
            src = "p:" + pid if p.owner == INPUT_OWNER else "a:" + p.owner
            edge(src, "a:" + n, pid in stale_inputs or (p.owner in st.causes))
        for f in a.files:
            edge("f:" + f, "a:" + n, f in stale_inputs)
    for r, res in s.results.items():
        for src in {x.owner for x in res.sources}:
            if src != INPUT_OWNER:
                edge("a:" + src, "r:" + r, res.status == "stale")
            else:
                for x in res.sources:
                    if x.owner == INPUT_OWNER:
                        edge("p:" + x.param, "r:" + r, False)
    nodes = []
    for c in range(ncols):
        for key, label, status in cols.get(c, []):
            x, y = pos[key]
            col = colour.get(status, "#6f7b88")
            lab = label if len(label) <= 24 else label[:22] + ".."
            nodes.append(f'<g><title>{e(label)} ({e(status)})</title><rect x="{x}" y="{y}" width="{nodew}" '
                         f'height="{nodeh}" rx="6" fill="#111821" stroke="{col}" stroke-width="1.4"/>'
                         f'<circle cx="{x + 11}" cy="{y + nodeh / 2}" r="3.5" fill="{col}"/>'
                         f'<text x="{x + 21}" y="{y + 16}" fill="#dfe5ec" font-size="11.5" '
                         f'font-family="ui-monospace,Consolas,monospace">{e(lab)}</text></g>')
    heads = ["inputs"] + [f"analyses ({i})" for i in range(1, ncols - 1)] + ["requirements"]
    hs = "".join(f'<text x="{20 + i * colw}" y="14" fill="#8a96a3" font-size="11" font-family="system-ui,sans-serif">'
                 f'{e(h)}</text>' for i, h in enumerate(heads))
    width = 20 + ncols * colw
    return (f'<svg viewBox="0 0 {width} {height + 20}" xmlns="http://www.w3.org/2000/svg" role="img" '
            f'aria-label="dependency graph">{hs}<g transform="translate(0,20)">{"".join(edges)}{"".join(nodes)}</g>'
            f'</svg>')


def render(s: "State") -> str:
    p = s.project
    rc = s.req_counts()
    n_ok = sum(1 for a in s.analysis_states.values() if a.status == "ok")
    out: list[str] = []
    w = out.append
    w(f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
      f'content="width=device-width,initial-scale=1"><title>{e(p.name)} - Datum report</title>'
      f'<style>{CSS}</style></head><body>')
    w('<header><div class="bar"><div class="brand"><b>&#9670;</b> Datum</div><nav>'
      + "".join(f'<a href="#{k}">{v}</a>' for k, v in [("dashboard", "Dashboard"), ("requirements", "Requirements"),
                                                       ("graph", "Graph"), ("stale", "Stale matrix"),
                                                       ("register", "Register"), ("decisions", "Decisions"),
                                                       ("issues", "Issues")])
      + "</nav></div></header><main>")
    # dashboard
    w(f'<section id="dashboard"><h1>{e(p.name)}</h1><div class="sub">{e(p.description)}</div>'
      f'<div class="sub">Current issue <b>{e(p.current_issue or "none")}</b> &middot; working label '
      f'<code>{e(p.working_issue)}</code> &middot; variant <code>{e(p.active_variant)}</code> &middot; '
      f'generated {e(now_iso())}</div><div class="cards">')
    cards = [("Analyses current", f"{n_ok}/{len(s.analysis_states)}", "ok" if n_ok == len(s.analysis_states) else "stale"),
             ("Stale", len(s.stale), "stale" if s.stale else "ok"),
             ("Never run", len(s.never_run), "never_run" if s.never_run else "ok"),
             ("Req pass", rc["pass"], "pass"), ("Marginal", rc["marginal"], "marginal" if rc["marginal"] else "ok"),
             ("Fail", rc["fail"], "fail" if rc["fail"] else "ok"),
             ("Req stale", rc["stale"], "stale" if rc["stale"] else "ok"),
             ("Unverified", rc["unverified"], "unverified" if rc["unverified"] else "ok")]
    for k, v, st in cards:
        w(f'<div class="card"><div class="k">{e(k)}</div><div class="v s-{st}">{e(v)}</div></div>')
    w("</div>")
    # 4-pillar readiness band
    from . import engine as _eng
    specs = _eng.domain_specs(s.project, s.analyses, s.requirements, s.params)
    gs = s.gate_summary()
    hard_gate_domains: set[str] = set()
    for rid, q in s.requirements.items():
        if not q.waivable and q.gate == "block":
            hard_gate_domains.add(s.req_domain(rid))
    waiver_domains: dict[str, list[str]] = {}
    for wv in s.waivers:
        for b in wv.blockers:
            waiver_domains.setdefault(b.domain, []).append(wv.id)
    w('<h2>Verification pillars</h2><div class="cards">')
    for d in specs:
        dc = gs.get(d.id, {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")})
        tot = sum(dc.values())
        p_st = "fail" if dc["fail"] else ("stale" if dc["stale"] or dc["unverified"] else ("marginal" if dc["marginal"] else "pass"))
        badges = ""
        if d.id in hard_gate_domains:
            badges += ' <span class="pill" style="color:var(--fail)">HARD GATE</span>'
        for wid in sorted(set(waiver_domains.get(d.id, []))):
            badges += f' <span class="pill s-proposed">waiver {e(wid)}</span>'
        w(f'<div class="card"><div class="k">{e(d.label)}</div><div class="v s-{p_st}">{dc["pass"] + dc["marginal"]}/{tot}</div>'
          f'<div class="sub">{pill(p_st)} {dc["fail"]} fail &middot; {dc["stale"]} stale &middot; {dc["unverified"]} unv{badges}</div></div>')
    w("</div>")
    recent = sorted(s.decisions, key=lambda d: d.approved_at or d.proposed_at, reverse=True)[:3]
    if recent:
        w('<h2>Latest decisions</h2><div class="panel"><table>')
        for d in recent:
            w(f"<tr><td class='mono'>{e(d.id)}</td><td>{e(d.title)}</td><td>{pill(d.status)}</td></tr>")
        w("</table></div>")
    w("</section>")
    # requirements
    w('<section id="requirements"><h2>Requirements and evidence</h2><div class="panel">')
    for rid, res in s.results.items():
        q = res.req
        val = f"{fmt(res.value)} {e(q.unit)}" if res.value is not None else "-"
        slack = f"slack {fmt(res.slack)}" if res.slack is not None else ""
        w(f'<details><summary>{pill(res.status)}<b class="mono">{e(rid)}</b><span>{e(q.title)}</span>'
          f'<span class="muted mono">{e(q.describe())}</span><span class="mono" style="margin-left:auto">{val}</span>'
          f'<span class="muted mono">{e(slack)}</span></summary><ul class="chain">')
        w(f"<li>Verification: <b>{e(q.verification)}</b>; margin band {e(q.margin.describe(q.unit))}</li>")
        if res.detail:
            w(f"<li>{e(res.detail)}</li>")
        for src in res.sources:
            if src.run:
                run = s.run_by_id(src.run)
                w(f"<li><b class='mono'>{e(src.param)}</b> = {e(fmt(src.value))} from run <b class='mono'>"
                  f"{e(src.run)}</b> of <b>{e(src.owner)}</b> {pill(src.status)}"
                  + (f" by {e(run.actor.label())} at {e(run.time)}" if run else "") + "<ul>")
                if run:
                    for k, v in run.inputs.items():
                        w(f"<li>used <span class='mono'>{e(k)} = {e(fmt(v))}</span></li>")
                    for k, v in run.files.items():
                        w(f"<li>file <span class='mono'>{e(k)}</span> <span class='muted mono'>{e(v[:12])}</span></li>")
                w("</ul></li>")
            else:
                w(f"<li><b class='mono'>{e(src.param)}</b> = {e(fmt(src.value))} ({e(src.status)})</li>")
        for ev in res.evidence:
            w(f"<li>evidence <b class='mono'>{e(ev.id)}</b> {pill(ev.result)} {e(ev.note)} "
              f"{e(ev.file or '')} by {e(ev.actor.label())}</li>")
        w("</ul></details>")
    if not s.results:
        w('<div class="chain">No requirements defined.</div>')
    w("</div></section>")
    # graph
    w(f'<section id="graph"><h2>Dependency graph</h2><div class="panel graph">{_graph(s)}</div>'
      f'<div class="sub">Amber edges and nodes are stale, red failing, grey never run or unverified.</div></section>')
    # stale matrix
    from .engine import matrix
    rows, cols, cells = matrix(s.analyses, s.analysis_states)
    w('<section id="stale"><h2>Stale matrix (used vs current)</h2><div class="panel"><table class="mx"><tr><th>analysis</th>'
      + "".join(f"<th>{e(c)}</th>" for c in cols) + "<th>status</th></tr>")
    for r in rows:
        w(f"<tr><td class='mono'>{e(r)}</td>")
        for c in cols:
            chk = cells.get((r, c))
            if chk is None:
                w("<td class='c-none'>.</td>")
            else:
                sym = {"ok": "ok", "stale": "STALE", "unknown": "?"}.get(chk.status, "?")
                w(f"<td class='c-{e(chk.status)}' title='{e(chk.detail)}'>{sym}</td>")
        w(f"<td>{pill(s.analysis_states[r].status)}</td></tr>")
    w("</table></div>")
    stale_rows = [(n, c) for n, st in s.analysis_states.items() for c in st.checks if c.status == "stale"]
    if stale_rows:
        w('<div class="panel" style="margin-top:12px"><table><tr><th>analysis</th><th>kind</th><th>input</th>'
          '<th>detail</th><th>tolerance</th></tr>')
        for n, c in stale_rows:
            w(f"<tr><td class='mono'>{e(n)}</td><td>{e(c.kind)}</td><td class='mono'>{e(c.name)}</td>"
              f"<td>{e(c.detail)}</td><td class='mono'>{e(c.tolerance)}</td></tr>")
        w("</table></div>")
    w("</section>")
    # register
    w('<section id="register"><h2>Register</h2><div class="panel"><table><tr><th>parameter</th><th>name</th>'
      '<th class="n">value</th><th>unit</th><th>owner</th><th>tolerance</th><th>history</th><th>last change</th></tr>')
    for pid, prm in s.params.items():
        last = prm.history[-1] if prm.history else None
        w(f"<tr><td class='mono'>{e(pid)}</td><td>{e(prm.name)}</td>"
          f"<td class='n'>{e(fmt(prm.current(p.active_variant)))}</td><td>{e(prm.unit)}</td>"
          f"<td class='mono'>{e(prm.owner)}</td><td class='mono'>{e(prm.tolerance.describe(prm.unit))}</td>"
          f"<td>{spark([h.value for h in prm.history])} <span class='muted'>{len(prm.history)}</span></td>"
          f"<td class='muted'>{e(last.source + ' ' + (last.actor or '')) if last else ''}</td></tr>")
    w("</table></div></section>")
    # decisions
    w('<section id="decisions"><h2>Decisions</h2><div class="panel"><table><tr><th>id</th><th>title</th><th>change</th>'
      '<th>evidence</th><th>affects</th><th>proposed</th><th>approved</th><th>status</th></tr>')
    for d in s.decisions:
        w(f"<tr><td class='mono'>{e(d.id)}</td><td>{e(d.title)}<div class='muted'>{e(d.rationale)}</div></td>"
          f"<td>{e(d.change)}" + "".join(f"<div class='mono'>{e(k)} &rarr; {e(fmt(v))}</div>" for k, v in d.set.items())
          + f"</td><td class='mono'>{e(', '.join(d.evidence))}</td><td class='mono'>{e(', '.join(d.affects))}</td>"
          f"<td>{e(d.proposed_by.label())}<div class='muted'>{e(d.proposed_at)}</div></td>"
          f"<td>{e(d.approved_by.label() if d.approved_by else '')}<div class='muted'>{e(d.approved_at or '')}</div></td>"
          f"<td>{pill(d.status)}</td></tr>")
    if not s.decisions:
        w("<tr><td colspan='8' class='muted'>No decisions logged.</td></tr>")
    w("</table></div></section>")
    # issues
    w('<section id="issues"><h2>Issues</h2><div class="panel"><table><tr><th>issue</th><th>variant</th><th>time</th>'
      '<th>by</th><th>requirements</th><th>waiver</th><th>manifest sha256</th></tr>')
    for i in s.issues:
        counts = {}
        for st in i.requirements.values():
            counts[st] = counts.get(st, 0) + 1
        w(f"<tr><td class='mono'>{e(i.name)}</td><td>{e(i.variant)}</td><td>{e(i.time)}</td><td>{e(i.actor.label())}</td>"
          f"<td>{e(', '.join(f'{k} {v}' for k, v in counts.items()))}</td><td>{e(i.waiver or '')}</td>"
          f"<td class='mono'>{e(i.manifest_sha256[:16])}</td></tr>")
    if not s.issues:
        w("<tr><td colspan='7' class='muted'>No issues frozen yet.</td></tr>")
    w("</table></div></section></main>")
    w(f"<footer>Datum {e(__version__)} &middot; static report, no network access needed &middot; "
      f"{len(s.runs)} runs recorded</footer></body></html>")
    return "".join(out)
