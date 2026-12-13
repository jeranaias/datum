"""Issue evidence pack: one self-contained HTML document describing a frozen configuration.

Everything comes from the issue record and the runs it froze, not from the current state, so a pack
regenerated next year reads the same as the day the issue was made. No scripts, fonts or images are
fetched: the gauges and charts are inline SVG. The document is laid out for A4 printing (print it to
PDF from any browser): a cover, a summary, one page per requirement, decisions and waivers, a
staleness statement and appendices of parameters, runs and files.
"""
from __future__ import annotations

import html
import math
from typing import TYPE_CHECKING, Any

from . import __version__
from . import engine as _engine
from . import expr as _expr
from .engine import _judge
from .model import INPUT_OWNER, Decision, Issue, Requirement, Run, now_iso, parse_time
from .store import NotFound

if TYPE_CHECKING:  # pragma: no cover
    from .service import State


# --------------------------------------------------------------------------- small helpers
def e(x: Any) -> str:
    return html.escape("" if x is None else str(x))


def num(v: Any) -> str:
    """Numbers as an engineer writes them: 4 significant figures, thousands separated, no float noise."""
    if isinstance(v, bool) or v is None:
        return "–" if v is None else str(v).lower()
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return str(v)
        if v == 0:
            return "0"
        mag = math.floor(math.log10(abs(v)))
        if abs(v) >= 1000:
            return f"{v:,.0f}" if abs(v - round(v)) < 1e-9 or abs(v) >= 1e4 else f"{v:,.1f}"
        digits = max(0, 3 - mag)
        s = f"{v:.{digits}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s
    return str(v)


def signed(v: float | None) -> str:
    if v is None:
        return "–"
    return ("+" if v >= 0 else "−") + num(abs(v))


def date(t: str | None, with_time: bool = True) -> str:
    if not t:
        return "–"
    d = parse_time(t)
    return d.strftime("%d %b %Y %H:%M UTC" if with_time else "%d %b %Y").lstrip("0")


def short(h: str | None, n: int = 12) -> str:
    return (h or "")[:n] or "–"


STATUS_LABEL = {"pass": "Pass", "marginal": "Marginal", "fail": "Fail", "stale": "Stale", "unverified": "Unverified",
                "proposed": "Proposed", "approved": "Approved", "rejected": "Rejected", "ok": "Current"}
TONE = {"pass": "ok", "approved": "ok", "ok": "ok", "marginal": "warn", "stale": "warn", "proposed": "warn",
        "fail": "err", "rejected": "err"}


def chip(status: str, label: str | None = None) -> str:
    return (f'<span class="chip {TONE.get(status, "neutral")}"><i></i>'
            f'{e(label or STATUS_LABEL.get(status, status.replace("_", " ").title()))}</span>')


def who(a) -> str:
    if a is None:
        return "–"
    if a.kind == "agent":
        model = f' <span class="model">{e(a.model)}</span>' if a.model else ""
        return f'<span class="actor agent">{e(a.name)}{model}</span>'
    return f'<span class="actor">{e(a.name)}</span>'


# --------------------------------------------------------------------------- what the issue froze
class Frozen:
    """Values, statuses and evidence as they stood when the issue was frozen."""

    def __init__(self, s: "State", issue: Issue):
        self.s, self.i = s, issue
        self.t = parse_time(issue.time)
        self.parent = next((x for x in s.issues if x.name == issue.parent), None)
        # REM-DAT-0673: an evidence pack is a frozen record. Only issues frozen at or before this one
        # may appear in it; a later issue (A.2) must never rewrite the history of an earlier one (A.1).
        self.history: list[Issue] = sorted((x for x in s.issues if parse_time(x.time) <= self.t),
                                           key=lambda x: (parse_time(x.time), x.name))
        self.runs: dict[str, Run] = {}
        for analysis, rid in issue.runs.items():
            r = s.run_by_id(rid)
            if r:
                self.runs[analysis] = r
        self._req_val_cache: dict[tuple[str, str], float | None] = {}
        self._thr_cache: dict[tuple[str, str], float | None] = {}
        self._slack_cache: dict[tuple[str, str, float], float | None] = {}

    def value(self, pid: str, issue: Issue | None = None) -> Any:
        i = issue or self.i
        p = self.s.params.get(pid)
        if p is None:
            return None
        if p.owner == INPUT_OWNER or p.owner not in self.s.analyses:
            return i.parameters.get(pid)
        run = self.s.run_by_id(i.runs.get(p.owner, ""))
        if run and pid in run.outputs:
            return run.outputs[pid]
        return i.parameters.get(pid)

    def req_value(self, q: Requirement, issue: Issue | None = None) -> float | None:
        i = issue or self.i
        key = (q.id, i.name)
        if key in self._req_val_cache:
            return self._req_val_cache[key]
        val: float | None
        if not q.expression:
            val = None
        else:
            try:
                names = _expr.names(q.expression)
                values = {n: self.value(n, i) for n in names}
                val = None if any(v is None for v in values.values()) else float(_expr.evaluate(q.expression, values))
            except Exception:  # an expression that cannot be evaluated at that issue
                val = None
        self._req_val_cache[key] = val
        return val

    def thr(self, q: Requirement, issue: Issue | None = None) -> float | None:
        """The threshold at freeze: the fixed number, or the frozen value of the parameter it names."""
        i = issue or self.i
        key = (q.id, i.name)
        if key in self._thr_cache:
            return self._thr_cache[key]
        if q.threshold_ref:
            v = self.value(q.threshold_ref, i)
            res = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        else:
            res = float(q.threshold) if q.threshold is not None else None
        self._thr_cache[key] = res
        return res

    def slack(self, q: Requirement, value: float | None) -> float | None:
        if value is None or q.op in ("==", "!="):
            return None
        key = (q.id, self.i.name, float(value))
        if key in self._slack_cache:
            return self._slack_cache[key]
        t = self.thr(q)
        res = None if t is None else _judge(value, q, t)[1]
        self._slack_cache[key] = res
        return res

    def evidence(self, rid: str):
        return [ev for ev in self.s.evidence if ev.requirement == rid and parse_time(ev.time) <= self.t]

    def decisions(self) -> tuple[list[Decision], list[Decision]]:
        """(open at freeze, resolved since the parent issue)."""
        t0 = parse_time(self.parent.time) if self.parent else None
        open_, resolved = [], []
        for d in self.s.decisions:
            if parse_time(d.proposed_at) > self.t:
                continue
            done = d.approved_at and parse_time(d.approved_at) <= self.t
            if not done:
                open_.append(d)
            elif t0 is None or parse_time(d.approved_at) > t0:
                resolved.append(d)
        return open_, resolved


# --------------------------------------------------------------------------- SVG
def gauge(value: float | None, q: Requirement, status: str, threshold: float | None = None) -> str:
    W, H, cx, cy, R = 300, 214, 150, 142, 108
    a0, a1 = -210.0, 30.0

    def polar(deg: float, r: float = R) -> tuple[float, float]:
        return cx + r * math.cos(math.radians(deg)), cy + r * math.sin(math.radians(deg))

    def arc(f: float, t: float, cls: str) -> str:
        if t - f < 0.01:
            return ""
        (x0, y0), (x1, y1) = polar(f), polar(t)
        return (f'<path class="{cls}" d="M{x0:.2f},{y0:.2f} A{R},{R} 0 {1 if t - f > 180 else 0} 1 '
                f'{x1:.2f},{y1:.2f}"/>')

    if threshold is None or q.op in ("==", "!="):
        return (f'<svg class="gauge" viewBox="0 0 {W} {H}" role="img">{arc(a0, a1, "g-track")}'
                f'<text x="{cx}" y="{cy - 18}" class="g-val" text-anchor="middle">–</text>'
                f'<text x="{cx}" y="{cy + 4}" class="g-sub" text-anchor="middle">{e(q.verification)} evidence</text></svg>')
    t = float(threshold)
    band = q.margin.band(t)
    if value is None:
        (tx1, ty1), (tx2, ty2), (tlx, tly) = polar(0.5 * (a0 + a1), R + 12), polar(0.5 * (a0 + a1), R - 12), polar(0.5 * (a0 + a1), R + 24)
        unit = e(q.unit)
        return (
            f'<svg class="gauge g-eval-err s-{e(status)}" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="Evaluation unavailable against {e(q.op)} {num(t)} {unit}">'
            f'{arc(a0, a1, "g-track")}'
            f'<line class="g-thr" x1="{tx1:.1f}" y1="{ty1:.1f}" x2="{tx2:.1f}" y2="{ty2:.1f}"/>'
            f'<text class="g-thr-l" x="{tlx:.1f}" y="{tly + 4:.1f}" text-anchor="middle">{num(t)}</text>'
            f'<text x="{cx}" y="{cy - 18}" class="g-val" text-anchor="middle">N/A</text>'
            f'<text x="{cx}" y="{cy + 4}" class="g-sub" text-anchor="middle">no value (eval unavailable; target {e(q.op)} {num(t)} {unit})</text></svg>'
        )
    k = max(abs(value - t) * 1.4, band * 2.6, abs(t) * 0.06, 1e-9)
    lo, hi = t - k, t + k
    good_low = q.op in ("<=", "<")

    def ang(v: float) -> float:
        return a0 + (min(hi, max(lo, v)) - lo) / (hi - lo) * (a1 - a0)

    ta, va = ang(t), ang(value)
    ba = ang(t - band if good_low else t + band)
    parts = [arc(a0, a1, "g-track")]
    if good_low:
        parts += [arc(a0, ba, "g-good"), arc(ba, ta, "g-band"), arc(ta, a1, "g-bad")]
    else:
        parts += [arc(a0, ta, "g-bad"), arc(ta, ba, "g-band"), arc(ba, a1, "g-good")]
    (tx1, ty1), (tx2, ty2), (tlx, tly) = polar(ta, R + 12), polar(ta, R - 12), polar(ta, R + 24)
    (nx, ny), (nx0, ny0) = polar(va, R + 9), polar(va, R - 30)
    (lx, ly), (hx, hy) = polar(a0), polar(a1)
    unit = e(q.unit)
    parts.append(
        f'<line class="g-thr" x1="{tx1:.1f}" y1="{ty1:.1f}" x2="{tx2:.1f}" y2="{ty2:.1f}"/>'
        f'<text class="g-thr-l" x="{tlx:.1f}" y="{tly + 4:.1f}" text-anchor="middle">{num(t)}</text>'
        f'<line class="g-needle" x1="{nx0:.1f}" y1="{ny0:.1f}" x2="{nx:.1f}" y2="{ny:.1f}"/>'
        f'<circle class="g-hub" cx="{nx0:.1f}" cy="{ny0:.1f}" r="4.5"/>'
        f'<text class="g-val" x="{cx}" y="{cy - 22}" text-anchor="middle">{num(value)}</text>'
        f'<text class="g-sub" x="{cx}" y="{cy}" text-anchor="middle">{unit}</text>'
        f'<text class="g-end" x="{lx:.1f}" y="{ly + 15:.1f}" text-anchor="middle">{num(lo)}</text>'
        f'<text class="g-end" x="{hx:.1f}" y="{hy + 15:.1f}" text-anchor="middle">{num(hi)}</text>')
    return (f'<svg class="gauge s-{e(status)}" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="{num(value)} {unit} against {e(q.op)} {num(t)}">{"".join(parts)}</svg>')


def history_chart(points: list[tuple[str, float | None, str, bool]], q: Requirement,
                  threshold: float | None = None) -> str:
    """Value at each issue, with the threshold and margin band. points: (label, value, status, is_this)."""
    vals = [v for _, v, _, _ in points if v is not None]
    if threshold is None or not points:
        return ""
    W, H = 520, 150
    ml, mr, mt, mb = 52, 16, 14, 26
    t = float(threshold)
    band = q.margin.band(t)
    bv = t - band if q.op in ("<=", "<") else t + band
    ys = (vals or [t, bv]) + [t, bv]
    y0, y1 = min(ys), max(ys)
    pad = (y1 - y0) * 0.2 or abs(y1) * 0.05 or 1
    y0, y1 = y0 - pad, y1 + pad
    n = len(points)

    def X(i: int) -> float:
        return ml + (i + 0.5) * (W - ml - mr) / n

    def Y(v: float) -> float:
        return mt + (1 - (v - y0) / (y1 - y0)) * (H - mt - mb)

    out = [f'<svg class="hist" viewBox="0 0 {W} {H}" role="img">']
    for k in range(4):
        v = y0 + (y1 - y0) * k / 3
        out.append(f'<line class="h-grid" x1="{ml}" x2="{W - mr}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                   f'<text class="h-ax" x="{ml - 6}" y="{Y(v) + 3:.1f}" text-anchor="end">{num(v)}</text>')
    if band:
        out.append(f'<line class="h-band" x1="{ml}" x2="{W - mr}" y1="{Y(bv):.1f}" y2="{Y(bv):.1f}"/>')
    out.append(f'<line class="h-thr" x1="{ml}" x2="{W - mr}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>'
               f'<text class="h-thr-l" x="{W - mr}" y="{Y(t) - 4:.1f}" text-anchor="end">{e(q.op)} {num(t)}</text>')
    if not vals:
        out.append(f'<text class="h-ax" x="{(ml + W - mr) / 2:.1f}" y="{(mt + H - mb) / 2:.1f}" text-anchor="middle">No measured values yet</text>')
    path = [f"{X(i):.1f},{Y(v):.1f}" for i, (_, v, _, _) in enumerate(points) if v is not None]
    if len(path) > 1:
        out.append(f'<polyline class="h-line" points="{" ".join(path)}"/>')
    for i, (label, v, st, this) in enumerate(points):
        out.append(f'<text class="h-x{" this" if this else ""}" x="{X(i):.1f}" y="{H - 8}" '
                   f'text-anchor="middle">{e(label)}</text>')
        if v is not None:
            out.append(f'<circle class="h-pt s-{e(st)}{" this" if this else ""}" cx="{X(i):.1f}" cy="{Y(v):.1f}" '
                       f'r="{6 if this else 4.5}"/>')
    out.append("</svg>")
    return "".join(out)


# --------------------------------------------------------------------------- sections
def _cover(f: Frozen, counts: dict[str, int]) -> str:
    s, i = f.s, f.i
    order = ["pass", "marginal", "fail", "stale", "unverified"]
    tiles = "".join(f'<div class="tile t-{TONE.get(k, "neutral")}"><b>{counts.get(k, 0)}</b><span>{k}</span></div>'
                    for k in order)
    clean = not i.stale and not i.failing and not i.waiver
    imp = i.imported
    if imp:
        imp_rec = imp.record or "not recorded"
        verdict = (f'<div class="verdict info"><b>Imported issue.</b> This mirrors an issue made outside Datum '
                   f'(<span class="mono">{e(imp_rec)}</span>). Nobody signed it off in Datum; what was out of date '
                   f'or not met when it was imported is listed in the staleness statement.'
                   + (f' {e(imp.note)}' if imp.note else "") + '</div>')
    elif clean:
        verdict = ('<div class="verdict ok"><b>Clean issue.</b> Every analysis was current and no requirement failed '
                   'when this configuration was frozen.</div>')
    elif i.waiver:
        wid = f" ({e(i.waiver_id)})" if i.waiver_id else ""
        verdict = f'<div class="verdict warn"><b>Accepted with a known gap{wid}.</b> {e(i.waiver)}</div>'
    else:
        verdict = '<div class="verdict warn"><b>Issued with open findings.</b> See the staleness statement.</div>'
    who_rows = (f'<div><dt>Imported</dt><dd>{date(i.time)}</dd></div>'
                f'<div><dt>Imported by</dt><dd>{who(i.actor)}</dd></div>'
                f'<div><dt>External record</dt><dd class="mono">{e(imp.record or "not recorded")}'
                + (f'<br><span class="hash">sha256 {e(imp.sha256)}</span>' if imp.sha256
                   else '<br><span class="hash faint">sha256 not recorded</span>')
                + (f'<br><span class="faint">record dated {date(imp.record_time)}</span>' if imp.record_time
                   else '<br><span class="faint">record date unknown</span>')
                + '</dd></div>') if imp else (f'<div><dt>Frozen</dt><dd>{date(i.time)}</dd></div>'
                                             f'<div><dt>Frozen by</dt><dd>{who(i.actor)}</dd></div>')
    return f"""
<section class="cover">
  <div class="cover-band">
    <div class="brandline"><span class="mark"></span>Datum<span class="faint">· issue evidence pack</span></div>
    <div class="eyebrow">{e(s.project.name)}</div>
    <h1>Issue <span class="mono">{e(i.name)}</span></h1>
    <p class="lead">{e(s.project.description)}</p>
  </div>
  <div class="cover-main">
    <dl class="cover-kv">
      {who_rows}
      <div><dt>Variant</dt><dd>{e(i.variant)}</dd></div>
      <div><dt>Previous issue</dt><dd class="mono">{e(i.parent or "none")}</dd></div>
      <div><dt>Contents</dt><dd>{len(i.parameters)} parameters · {len(i.runs)} runs · {len(i.files)} files ·
        {len(i.requirements)} requirements</dd></div>
      <div><dt>Manifest sha256</dt><dd class="mono hash">{e(i.manifest_sha256)}</dd></div>
    </dl>
    <div class="tiles">{tiles}</div>
    {verdict}
  </div>
  <div class="cover-foot">Generated {date(now_iso())} by Datum {e(__version__)} from the files under
  <span class="mono">.datum/</span>. Values are as frozen in the issue record; later changes do not alter this
  document.</div>
</section>"""


def _toc(f: Frozen, reqs: list[Requirement]) -> str:
    items = "".join(f'<li><a href="#req-{e(q.id)}"><span class="mono">{e(q.id)}</span> {e(q.title)}</a>'
                    f'{chip(f.i.requirements.get(q.id, "unverified"))}</li>' for q in reqs)
    return f"""
<nav class="toc">
  <h2>Contents</h2>
  <ol class="toc-main">
    <li><a href="#summary">Summary and staleness statement</a></li>
    <li><a href="#req-{e(reqs[0].id) if reqs else ""}">Requirements</a><ol>{items}</ol></li>
    <li><a href="#decisions">Decisions and waivers</a></li>
    <li><a href="#appendix-params">Appendix A · Parameters</a></li>
    <li><a href="#appendix-runs">Appendix B · Runs, files and artefacts</a></li>
  </ol>
</nav>"""


def _soft_notes(i: Issue) -> str:
    out = ""
    if i.baselines:
        items = "".join(f'<li><b class="mono">{e(n)}</b>: {e(r)}</li>' for n, r in i.baselines.items())
        out += (f"<p><b>{len(i.baselines)} kept as a baseline on purpose</b> (out of date by design, "
                f"not counted as stale):</p><ul>{items}</ul>")
    if i.unverified:
        items = "".join(f'<li><b class="mono">{e(n)}</b></li>' for n in i.unverified)
        out += (f"<p><b>{len(i.unverified)} with unconfirmed inputs</b>: an input they did not record was first "
                f"entered after they ran, so there is no evidence either way. Not counted as stale.</p>"
                f'<ul class="cols">{items}</ul>')
    return out


def _staleness(f: Frozen) -> str:
    i = f.i
    if not i.stale and not i.failing:
        return ('<div class="statement ok"><div class="st-big">0</div><div><b>0 stale at freeze.</b> '
                f'Every one of the {len(i.runs)} analyses had a run built from the frozen values and file hashes, '
                f'and no requirement failed.{_soft_notes(i)}</div></div>')
    analyses = [x for x in i.stale if not x.startswith("requirement ")]
    reqs = [x.split(" ", 1)[1] for x in i.stale if x.startswith("requirement ")]
    would_fail = []
    deleted_reqs = []
    for rid in reqs:
        q = f.s.requirements.get(rid)
        if q is None:
            deleted_reqs.append(rid)
        else:
            sl = f.slack(q, f.req_value(q))
            if sl is not None and sl < 0:
                would_fail.append(rid)
    parts = []
    if analyses:
        items = "".join(f'<li><b class="mono">{e(x)}</b></li>' for x in analyses)
        parts.append(f"<p><b>{len(analyses)} analyses were not current</b> (their latest run no longer matched "
                     f"its inputs, an upstream analysis was stale, or they had never run):</p>"
                     f'<ul class="cols">{items}</ul>')
    if reqs:
        items = "".join(
            f'<li><b class="mono">{e(x)}</b>'
            + (' <span class="bad">fails on its frozen value</span>' if x in would_fail else "")
            + (' <span class="faint">(removed from current requirements)</span>' if x in deleted_reqs else "")
            + "</li>"
            for x in reqs
        )
        parts.append(f"<p><b>{len(reqs)} requirements rested on those analyses</b>, so their status is stale "
                     f"rather than pass or fail:</p><ul class=\"cols\">{items}</ul>")
    if i.failing:
        items = "".join(f'<li><b class="mono">{e(x)}</b></li>' for x in i.failing)
        parts.append(f"<p><b>{len(i.failing)} requirements failed:</b></p><ul class=\"cols\">{items}</ul>")
    head = f"{len(analyses)} stale analyses, {len(reqs)} stale requirements and {len(i.failing)} failing at freeze."
    if would_fail:
        head += f" {len(would_fail)} of the stale requirements fail on their frozen values."
    if deleted_reqs:
        head += f" {len(deleted_reqs)} stale requirement(s) removed after freeze."
    return (f'<div class="statement warn"><div class="st-big">{len(analyses)}</div><div><b>{head}</b> '
            + ("Recorded as found when the issue was imported." if i.imported else "Accepted with the known gap below.")
            + "".join(parts) + _soft_notes(i)
            + ("" if i.imported else f'<p class="waiver"><b>Known gap accepted:</b> {e(i.waiver or "none recorded")}</p>')
            + "</div></div>")


def _pillar_matrix(f: Frozen) -> str:
    specs = _engine.domain_specs(f.s.project, f.s.analyses, f.s.requirements, f.s.params)
    gs = f.i.gate_summary
    if not gs:
        gs = {d.id: {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")} for d in specs}
        for rid, st in f.i.requirements.items():
            dom = f.s.req_domain(rid)
            gs.setdefault(dom, {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")})
            if st in gs[dom]:
                gs[dom][st] += 1
    rows = []
    for d in specs:
        c = gs.get(d.id, {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")})
        tot = sum(c.values())
        st = "fail" if c.get("fail", 0) else ("stale" if c.get("stale", 0) or c.get("unverified", 0) else ("marginal" if c.get("marginal", 0) else "pass"))
        rows.append(
            f'<tr><td><b>{e(d.label)}</b> <span class="mono faint">{e(d.id)}</span></td>'
            f'<td class="r mono">{c.get("pass", 0)}</td><td class="r mono">{c.get("marginal", 0)}</td>'
            f'<td class="r mono">{c.get("fail", 0)}</td><td class="r mono">{c.get("stale", 0)}</td>'
            f'<td class="r mono">{c.get("unverified", 0)}</td><td class="r mono">{tot}</td>'
            f'<td>{chip(st)}</td></tr>'
        )
    return (
        '<h3>4-Pillar readiness matrix</h3>'
        '<table class="grid tight"><thead><tr><th>Pillar</th><th class="r">Pass</th><th class="r">Marginal</th>'
        '<th class="r">Fail</th><th class="r">Stale</th><th class="r">Unverified</th><th class="r">Total</th>'
        f'<th>Verdict</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'
    )


def _summary(f: Frozen, reqs: list[Requirement]) -> str:
    rows = []
    for q in reqs:
        st = f.i.requirements.get(q.id, "unverified")
        v = f.req_value(q)
        sl = f.slack(q, v)
        rows.append(f'<tr><td class="mono strong"><a href="#req-{e(q.id)}">{e(q.id)}</a></td><td>{e(q.title)}</td>'
                    f'<td class="mono faint">{e(q.describe())}</td>'
                    f'<td class="r mono">{num(v)} <span class="unit">{e(q.unit) if v is not None else ""}</span></td>'
                    f'<td class="r mono">{signed(sl)}</td><td>{e(q.verification)}</td><td>{chip(st)}'
                    + ('<div class="bad small">fails on this value</div>' if st == "stale" and sl is not None and sl < 0
                       else "") + '</td></tr>')
    return f"""
<section id="summary" class="page-break">
  <h2>1 · Summary</h2>
  {_pillar_matrix(f)}
  <h3>Requirements</h3>
  <table class="grid">
    <thead><tr><th>Id</th><th>Requirement</th><th>Criterion</th><th class="r">Value at freeze</th>
    <th class="r">Slack</th><th>Method</th><th>Status</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
  <h3>Staleness statement</h3>
  {_staleness(f)}
</section>"""


def _chain(f: Frozen, q: Requirement) -> str:
    s = f.s
    blocks = []
    names = _expr.names(q.expression) if q.expression else []
    for pid in names:
        p = s.params.get(pid)
        if p is None:
            continue
        v = f.value(pid)
        if p.owner == INPUT_OWNER or p.owner not in s.analyses:
            blocks.append(f'<div class="link"><div class="node param"><span class="k">design input</span>'
                          f'<b class="mono">{e(pid)}</b><span class="mono">{num(v)} {e(p.unit)}</span></div>'
                          f'<p class="faint small">Set directly in the register; frozen at {num(v)} {e(p.unit)}.</p></div>')
            continue
        run = f.runs.get(p.owner)
        if run is None:
            blocks.append(f'<div class="link"><div class="node param"><span class="k">output</span><b class="mono">'
                          f'{e(pid)}</b></div><p class="warn-text">No run of {e(p.owner)} was frozen.</p></div>')
            continue
        ins = "".join(f'<tr><td class="mono">{e(k)}</td><td class="r mono">{num(val)}</td>'
                      f'<td class="unit">{e(s.params[k].unit if k in s.params else "")}</td>'
                      f'<td class="faint">{e(s.params[k].owner if k in s.params else "")}</td></tr>'
                      for k, val in run.inputs.items())
        files = "".join(f'<tr><td class="mono">{e(path)}</td><td class="mono hash" colspan="3">{e(h)}</td></tr>'
                        for path, h in run.files.items())
        arts = "".join(f'<tr><td class="mono">{e(path)}</td><td class="mono hash" colspan="3">{e(h)}</td></tr>'
                       for path, h in run.artefacts.items())
        blocks.append(f"""
<div class="link">
  <div class="flow">
    <div class="node param"><span class="k">value</span><b class="mono">{e(pid)}</b><span class="mono">{num(v)} {e(p.unit)}</span></div>
    <span class="arrow"></span>
    <div class="node run"><span class="k">run of {e(run.analysis)}</span><b class="mono">{e(run.id)}</b>
      <span>{who(run.actor)} · {date(run.time)}</span>
      <span class="mono faint small">run file {short(f.i.run_hashes.get(run.id), 16)}</span></div>
    <span class="arrow"></span>
    <div class="node inputs"><span class="k">built from</span><b>{len(run.inputs)} values · {len(run.files)} files</b>
      <span class="faint small">{e(run.command or "recorded by hand")}</span></div>
  </div>
  <table class="grid tight"><thead><tr><th>Input used</th><th class="r">Value</th><th>Unit</th><th>Owner</th></tr></thead>
  <tbody>{ins or '<tr><td colspan="4" class="faint">No inputs recorded.</td></tr>'}</tbody></table>
  {f'<table class="grid tight"><thead><tr><th>Input file</th><th colspan="3">sha256</th></tr></thead><tbody>{files}</tbody></table>' if files else ""}
  {f'<table class="grid tight"><thead><tr><th>Artefact produced</th><th colspan="3">sha256</th></tr></thead><tbody>{arts}</tbody></table>' if arts else ""}
</div>""")
    for ev in f.evidence(q.id):
        blocks.append(f'<div class="link"><div class="node evid"><span class="k">evidence {e(ev.id)}</span>'
                      f'<b>{chip(ev.result)}</b><span>{who(ev.actor)} · {date(ev.time)}</span></div>'
                      f'<p>{e(ev.note)}</p>'
                      + (f'<p class="mono small">{e(ev.file)} · sha256 <span class="hash">{e(ev.sha256)}</span></p>'
                         if ev.file else "") + "</div>")
    return "".join(blocks) or '<p class="faint">No evidence recorded at freeze.</p>'


def _requirement(f: Frozen, q: Requirement, k: int = 1, n: int = 1) -> str:
    st = f.i.requirements.get(q.id, "unverified")
    v = f.req_value(q)
    sl = f.slack(q, v)
    t = f.thr(q)
    band = q.margin.band(t) if t is not None else None
    # REM-DAT-0673: history is scoped to issues frozen at or before this issue, so neither the chart
    # nor the table can show a later issue's value, status or label.
    points = []
    for iss in f.history:
        points.append((iss.name, f.req_value(q, iss), iss.requirements.get(q.id, "unverified"), iss.name == f.i.name))
    hist_rows = "".join(f'<tr class="{"this" if this else ""}"><td class="mono">{e(lab)}</td>'
                        f'<td class="r mono">{num(val)} <span class="unit">{e(q.unit) if val is not None else ""}</span></td>'
                        f'<td>{chip(sst)}</td></tr>' for lab, val, sst, this in points)
    margin_txt = q.margin.describe(q.unit).replace("+-", "±") if t is not None else "–"
    return f"""
<section id="req-{e(q.id)}" class="req page-break">
  {'<h2>2 · Requirements</h2>' if k == 1 else ""}
  <div class="part-eyebrow">Requirement {k} of {n}</div>
  <div class="req-head"><span class="req-id mono">{e(q.id)}</span><h3>{e(q.title)}</h3>{chip(st)}</div>
  <div class="req-top">
    <div class="gauge-box">{gauge(v, q, st, t)}</div>
    <dl class="kv">
      <div><dt>Criterion</dt><dd class="mono">{e(q.describe())}{f" ({num(t)} {e(q.unit)} at freeze)" if q.threshold_ref and t is not None else ""}</dd></div>
      {f'<div><dt>Threshold status</dt><dd><b>{e(q.provisional)}</b></dd></div>' if q.provisional else ""}
      <div><dt>Value at freeze</dt><dd class="mono strong">{num(v)} {e(q.unit) if v is not None else ""}</dd></div>
      <div><dt>Slack</dt><dd class="mono">{signed(sl)} {e(q.unit) if sl is not None else ""}</dd></div>
      <div><dt>Margin band</dt><dd class="mono">{margin_txt}{f" ({num(band)} {e(q.unit)})" if band else ""}</dd></div>
      <div><dt>Verification</dt><dd>{e(q.verification)}</dd></div>
      <div><dt>Status at freeze</dt><dd>{chip(st)}</dd></div>
      {f'<div><dt>Notes</dt><dd>{e(q.notes)}</dd></div>' if q.notes else ""}
    </dl>
  </div>
  <h4>Evidence chain</h4>
  {_chain(f, q)}
  <h4>History across issues</h4>
  <div class="hist-row">
    <div class="hist-chart">{history_chart(points, q, t) or '<p class="faint">No numeric history.</p>'}</div>
    <table class="grid tight hist-table"><thead><tr><th>Issue</th><th class="r">Value</th><th>Status</th></tr></thead>
    <tbody>{hist_rows}</tbody></table>
  </div>
</section>"""


def _decision(d: Decision, f: Frozen) -> str:
    at_freeze = d.status if d.approved_at and parse_time(d.approved_at) <= f.t else "proposed"
    sets = "".join(f'<span class="setpill mono">{e(k)} → {num(v)}</span>' for k, v in d.set.items())
    ev = "".join(f'<span class="ref mono">{e(x)}</span>' for x in d.evidence)
    resolved = (f'<div><dt>{e(d.status.title())}</dt><dd>{who(d.approved_by)} · {date(d.approved_at)}</dd></div>'
                if at_freeze != "proposed" else "")
    return f"""
<div class="decision d-{e(at_freeze)}">
  <div class="d-head"><span class="mono faint">{e(d.id)}</span><b>{e(d.title)}</b>{chip(at_freeze)}</div>
  {f'<p>{e(d.change)}</p>' if d.change else ""}
  {f'<p class="faint">{e(d.rationale)}</p>' if d.rationale else ""}
  {f'<div class="sets">{sets}</div>' if sets else ""}
  <dl class="kv small">
    <div><dt>Proposed</dt><dd>{who(d.proposed_by)} · {date(d.proposed_at)}</dd></div>
    {resolved}
    <div><dt>Evidence</dt><dd>{ev or '<span class="faint">none linked</span>'}</dd></div>
    {f'<div><dt>Note</dt><dd>{e(d.resolution_note)}</dd></div>' if d.resolution_note and at_freeze != "proposed" else ""}
  </dl>
</div>"""


def _decisions(f: Frozen) -> str:
    open_, resolved = f.decisions()
    wr = f.i.waiver_record
    if wr is not None:
        b_rows = "".join(
            f'<tr><td class="mono strong">{e(b.id)}</td><td>{e(b.kind)}</td><td>{e(b.domain)}</td>'
            f'<td>{chip(b.status)}</td><td class="r mono">{num(b.value)}</td><td class="r mono">{num(b.threshold)}</td>'
            f'<td>{e(b.detail)}</td></tr>'
            for b in wr.blockers
        )
        waiver = (
            f'<div class="statement warn"><div class="st-big">!</div><div>'
            f'<b>Audited waiver <span class="mono">{e(wr.id)}</span>.</b> {e(wr.reason)}'
            f'<dl class="kv small" style="margin-top:8px">'
            f'<div><dt>Signed by</dt><dd>{who(wr.actor)} · {date(wr.time)}</dd></div>'
            + (f'<div><dt>Scope</dt><dd>{e(wr.scope)}</dd></div>' if wr.scope else "")
            + (f'<div><dt>Mitigation</dt><dd>{e(wr.mitigation)}</dd></div>' if wr.mitigation else "")
            + (f'<div><dt>Expires</dt><dd class="mono">{e(wr.expires)}</dd></div>' if wr.expires else "")
            + f'<div><dt>Waiver sha256</dt><dd class="mono hash">{e(wr.sha256)}</dd></div>'
            f'</dl></div></div>'
            f'<table class="grid tight"><thead><tr><th>Blocker</th><th>Kind</th><th>Pillar</th><th>Status</th>'
            f'<th class="r">Value</th><th class="r">Threshold</th><th>Detail</th></tr></thead>'
            f'<tbody>{b_rows or "<tr><td colspan=7 class=faint>No blockers captured.</td></tr>"}</tbody></table>'
        )
    elif f.i.waiver:
        waiver = (f'<div class="statement warn"><div class="st-big">!</div><div><b>Open waiver.</b> {e(f.i.waiver)}'
                  f'<p class="faint small">Recorded by {who(f.i.actor)} at freeze.</p></div></div>')
    else:
        waiver = '<p class="faint">No waiver: the issue passed its pre-checks.</p>'
    since = f"since issue {e(f.parent.name)}" if f.parent else "before this issue"
    return f"""
<section id="decisions" class="page-break">
  <h2>3 · Decisions and waivers</h2>
  <h3>Waivers</h3>
  {waiver}
  <h3>Open at freeze ({len(open_)})</h3>
  {"".join(_decision(d, f) for d in open_) or '<p class="faint">None: every proposal had been decided.</p>'}
  <h3>Decided {since} ({len(resolved)})</h3>
  {"".join(_decision(d, f) for d in resolved) or '<p class="faint">None.</p>'}
</section>"""


def _appendix(f: Frozen) -> str:
    s, i = f.s, f.i
    prow = []
    for pid, v in sorted(i.parameters.items()):
        p = s.params.get(pid)
        pv = f.parent.parameters.get(pid) if f.parent else None
        changed = f.parent is not None and pv != v
        prow.append(f'<tr class="{"changed" if changed else ""}"><td class="mono strong">{e(pid)}</td>'
                    f'<td>{e(p.name if p else "")}</td><td class="faint">{e(p.owner if p else "")}</td>'
                    + (f'<td class="r mono faint">{num(pv)}</td>' if f.parent else "")
                    + f'<td class="r mono">{num(v)}</td><td class="unit">{e(p.unit if p else "")}</td>'
                    f'<td class="mono faint">{e(p.tolerance.describe(p.unit).replace("+-", "±") if p else "")}</td></tr>')
    rrow = []
    for analysis, rid in i.runs.items():
        r = s.run_by_id(rid)
        rrow.append(f'<tr><td>{e(analysis)}</td><td class="mono strong">{e(rid)}</td>'
                    f'<td>{who(r.actor) if r else "–"}</td><td class="faint">{date(r.time) if r else "–"}</td>'
                    f'<td class="r mono">{num(round(r.duration_s, 2)) + " s" if r and r.duration_s else "–"}</td>'
                    f'<td class="mono hash">{e(i.run_hashes.get(rid, ""))}</td></tr>')
    frow = "".join(f'<tr><td class="mono">{e(p)}</td><td>input</td><td class="mono hash">{e(h)}</td></tr>'
                   for p, h in sorted(i.files.items()))
    frow += "".join(f'<tr><td class="mono">{e(a.path)}</td><td>artefact of <span class="mono">{e(a.produced_by)}</span>'
                    f'</td><td class="mono hash">{e(a.sha256)}</td></tr>' for a in i.artefacts)
    head_parent = f'<th class="r">{e(f.parent.name)}</th>' if f.parent else ""
    return f"""
<section id="appendix-params" class="page-break">
  <h2>Appendix A · Parameters</h2>
  <p class="faint small">Every value frozen in issue {e(i.name)}{f"; highlighted rows changed since {e(f.parent.name)}" if f.parent else ""}.</p>
  <table class="grid tight">
    <thead><tr><th>Parameter</th><th>Name</th><th>Owner</th>{head_parent}<th class="r">{e(i.name)}</th><th>Unit</th><th>Tolerance</th></tr></thead>
    <tbody>{"".join(prow)}</tbody>
  </table>
</section>
<section id="appendix-runs" class="page-break">
  <h2>Appendix B · Runs, files and artefacts</h2>
  <table class="grid tight">
    <thead><tr><th>Analysis</th><th>Run</th><th>By</th><th>When</th><th class="r">Duration</th><th>Run-file sha256</th></tr></thead>
    <tbody>{"".join(rrow)}</tbody>
  </table>
  <h3>Files</h3>
  <table class="grid tight">
    <thead><tr><th>Path</th><th>Role</th><th>sha256</th></tr></thead>
    <tbody>{frow or '<tr><td colspan="3" class="faint">No files.</td></tr>'}</tbody>
  </table>
  <p class="faint small end">The manifest hash <span class="mono hash">{e(i.manifest_sha256)}</span> covers every value,
  run id, run-file hash, file hash and requirement status in this document.</p>
</section>"""


def render(s: "State", name: str) -> str:
    issue = next((x for x in s.issues if x.name == name), None)
    if issue is None:
        raise NotFound(f"unknown issue {name!r}; issues: {', '.join(x.name for x in s.issues) or 'none'}")
    f = Frozen(s, issue)
    reqs = [s.requirements[rid] for rid in issue.requirements if rid in s.requirements]
    reqs += [q for rid, q in s.requirements.items() if rid not in issue.requirements]
    counts: dict[str, int] = {}
    for q in reqs:
        st = issue.requirements.get(q.id, "unverified")
        counts[st] = counts.get(st, 0) + 1
    body = (_cover(f, counts) + _toc(f, reqs) + _summary(f, reqs)
            + "".join(_requirement(f, q, k, len(reqs)) for k, q in enumerate(reqs, 1))
            + _decisions(f) + _appendix(f))
    title = f"{s.project.name} · Issue {issue.name} · evidence pack"
    footer = f"{s.project.name} · Issue {issue.name} · manifest {issue.manifest_sha256[:12]}"
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{e(title)}</title><style>{CSS.replace("__FOOTER__", e(footer).replace(chr(34), ""))}</style>'
            f'</head><body><main class="doc">{body}</main></body></html>\n')


CSS = r"""
:root{--bg:#eef1f5;--paper:#fff;--panel-2:#f6f8fa;--panel-3:#eef1f5;--line:#e1e6ec;--line-strong:#c9d1da;
--text:#121821;--text-2:#4d5a68;--text-3:#8591a0;--accent:#2563c9;--accent-bg:#e8f0fc;--ok:#1d8a4e;--ok-bg:#e2f4e9;
--warn:#a85f00;--warn-bg:#fff3dd;--warn-line:#f0c27a;--err:#b4362c;--err-bg:#fbe4e1;--err-line:#efb3ab;--ink:#0c1118;
--violet:#8b5cd6;--mono:ui-monospace,"SF Mono","Cascadia Mono","Segoe UI Mono",Menlo,Consolas,monospace;
--sans:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
@media screen and (prefers-color-scheme:dark){:root{--bg:#0b0f14;--paper:#121820;--panel-2:#18202a;--panel-3:#1e2732;--line:#26303c;--line-strong:#364250;--text:#e6ebf0;--text-2:#a9b4c0;--text-3:#76828f;--accent:#6aa3ff;--accent-bg:#14243d;--ok:#4cc38a;--ok-bg:#11291e;--warn:#e5a64a;--warn-bg:#2a2010;--warn-line:#6b4d1e;--err:#ff7b6e;--err-bg:#2e1614;--err-line:#6e2c26;--ink:#05080c}}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0;color:var(--text);font:13px/1.5 var(--sans);-webkit-font-smoothing:antialiased;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
a{color:var(--accent);text-decoration:none}
.doc{max-width:210mm;margin:24px auto;display:flex;flex-direction:column;gap:18px}
.doc>section,.doc>nav{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:16mm 15mm;
box-shadow:0 4px 14px rgba(16,24,40,.06)}
.mono{font-family:var(--mono);font-variant-numeric:tabular-nums;font-size:.94em}.strong{font-weight:650}
.faint{color:var(--text-3)}.small{font-size:11.5px}.unit{color:var(--text-3)}.r{text-align:right}
.warn-text{color:var(--warn)}.hash{word-break:break-all;color:var(--text-2)}
h2{font-size:19px;margin:0 0 14px;letter-spacing:-.01em}h3{font-size:12px;text-transform:uppercase;
letter-spacing:.07em;color:var(--text-3);margin:20px 0 8px}h4{font-size:13px;margin:18px 0 8px;
padding-bottom:5px;border-bottom:1px solid var(--line)}
/* cover */
.cover{min-height:265mm;display:flex;flex-direction:column;position:relative;overflow:hidden;padding:0 !important}
.cover-band{background:radial-gradient(120% 140% at 10% 0%,#1c2a3b 0%,#0c1118 60%);padding:14mm 15mm 16mm;
border-bottom:3px solid #4aa3ff}
.brandline{display:flex;align-items:center;gap:9px;color:#e7ecf2;font-weight:650;font-size:14px;margin-bottom:34mm}
.brandline .faint{color:#8fa0b3;font-weight:400}
.mark{width:18px;height:18px;border-radius:5px;border:1.5px solid #4aa3ff;position:relative}
.mark::before,.mark::after{content:"";position:absolute;background:#4aa3ff;border-radius:1px}
.mark::before{left:3px;right:3px;top:7.25px;height:1.5px}.mark::after{top:3px;bottom:3px;left:7.25px;width:1.5px}
.cover-main{padding:12mm 15mm 0;flex:1}.eyebrow{color:#8bbcff;font-size:13px;font-weight:650;letter-spacing:.05em;
text-transform:uppercase}
.cover h1{color:#fff;font-size:44px;margin:6px 0 4px;letter-spacing:-.02em}
.cover .lead{color:#b9c4cf;max-width:150mm;margin:0;font-size:14px}
.cover-kv{display:grid;grid-template-columns:1fr 1fr;gap:0 18px;margin:0 0 18px}
.cover-kv>div{padding:9px 0;border-bottom:1px solid var(--line)}.cover-kv dt{font-size:11px;color:var(--text-3);
text-transform:uppercase;letter-spacing:.06em}.cover-kv dd{margin:2px 0 0;font-weight:550}
.tiles{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin:14px 0}
.tile{border:1px solid var(--line);border-radius:9px;padding:9px 12px;display:flex;flex-direction:column}
.tile b{font:700 24px/1.1 var(--mono)}.tile span{font-size:11px;color:var(--text-3);text-transform:uppercase;
letter-spacing:.05em}.tile.t-ok b{color:var(--ok)}.tile.t-warn b{color:var(--warn)}.tile.t-err b{color:var(--err)}
.tile.t-neutral b{color:var(--text-2)}
.verdict.info{background:var(--accent-bg);border-color:var(--accent)}
.verdict{padding:11px 14px;border-radius:9px;border:1px solid}.verdict.ok{background:var(--ok-bg);
border-color:color-mix(in srgb,var(--ok) 35%,transparent);color:#0f5a32}.verdict.warn{background:var(--warn-bg);
border-color:var(--warn-line);color:#6b3d00}
.cover-foot{padding:0 15mm 12mm;color:var(--text-3);font-size:11px}
/* toc */
.toc ol{padding-left:18px;margin:0}.toc-main>li{margin:8px 0;font-weight:600}.toc-main ol li{font-weight:400;
display:flex;align-items:center;gap:8px;margin:4px 0}.toc-main ol li a{flex:1;color:var(--text);
border-bottom:1px dotted var(--line-strong)}
/* chips, actors */
.chip{display:inline-flex;align-items:center;gap:5px;height:19px;padding:0 8px;border-radius:10px;font-size:11px;
font-weight:650;white-space:nowrap;border:1px solid var(--line);color:var(--text-2);background:var(--panel-2)}
.chip i{width:6px;height:6px;border-radius:50%;background:currentColor}
.chip.ok{color:var(--ok);background:var(--ok-bg);border-color:transparent}
.chip.warn{color:var(--warn);background:var(--warn-bg);border-color:var(--warn-line)}
.chip.err{color:var(--err);background:var(--err-bg);border-color:var(--err-line)}
.actor{font-weight:550}.actor.agent{color:#5b3fb0}.model{font:10.5px var(--mono);border:1px solid #d5c8f2;
border-radius:4px;padding:0 4px;color:var(--violet)}
/* tables */
.grid{width:100%;border-collapse:collapse;font-size:12px;margin:6px 0 10px}
.grid th{text-align:left;font-size:10.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--text-3);
background:var(--panel-2);padding:6px 8px;border-bottom:1px solid var(--line)}
.grid td{padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
.grid.tight td{padding:4px 8px}.grid tr.changed td{background:var(--warn-bg)}
.grid tr.changed td:first-child{box-shadow:inset 3px 0 0 var(--warn)}.grid tr.this td{background:var(--accent-bg)}
.grid tr{break-inside:avoid}
/* statement */
.statement{display:flex;gap:14px;align-items:flex-start;padding:12px 14px;border-radius:10px;border:1px solid}
.statement.ok{background:var(--ok-bg);border-color:color-mix(in srgb,var(--ok) 30%,transparent)}
.statement.warn{background:var(--warn-bg);border-color:var(--warn-line)}
.st-big{font:800 30px/1 var(--mono);min-width:34px;text-align:center}.statement.ok .st-big{color:var(--ok)}
.statement.warn .st-big{color:var(--warn)}.statement ul{margin:6px 0;padding-left:18px}.statement ul.cols{columns:2;column-gap:24px}.bad{color:var(--err);font-weight:600}.small{font-size:10.5px}.statement p{margin:6px 0 0}
/* requirement */
.part-eyebrow{font-size:10.5px;text-transform:uppercase;letter-spacing:.08em;color:var(--text-3);font-weight:650;
margin-bottom:6px}
.req-head{display:flex;align-items:center;gap:10px;margin-bottom:12px}.req-head h3{all:unset;font-size:19px;
font-weight:700;flex:1;letter-spacing:-.01em}
.req-id{font-size:13px;font-weight:700;color:var(--accent);background:var(--accent-bg);padding:3px 8px;border-radius:6px}
.req-top{display:grid;grid-template-columns:78mm 1fr;gap:16px;align-items:center}
.gauge-box{border:1px solid var(--line);border-radius:10px;padding:8px;background:radial-gradient(circle at 50% 60%,
#fbfcfd,#f1f4f7)}
.kv{margin:0}.kv>div{display:grid;grid-template-columns:34mm 1fr;gap:10px;padding:5px 0;border-bottom:1px dashed var(--line)}
.kv>div:last-child{border-bottom:0}.kv dt{color:var(--text-3);font-size:11.5px}.kv dd{margin:0}
.gauge{width:100%;display:block}.gauge path{fill:none;stroke-width:15}.g-track{stroke:var(--panel-3)}
.g-good{stroke:color-mix(in srgb,var(--ok) 55%,transparent)}.g-band{stroke:color-mix(in srgb,var(--warn) 60%,transparent)}
.g-bad{stroke:color-mix(in srgb,var(--err) 40%,transparent)}.g-thr{stroke:var(--text);stroke-width:2.5}
.g-thr-l{fill:var(--text-2);font:600 11px var(--mono)}.g-needle{stroke:var(--text);stroke-width:3;stroke-linecap:round}
.g-hub{fill:var(--text)}.gauge.s-pass .g-needle,.gauge.s-pass .g-hub{stroke:var(--ok);fill:var(--ok)}
.gauge.s-marginal .g-needle,.gauge.s-marginal .g-hub{stroke:var(--warn);fill:var(--warn)}
.gauge.s-fail .g-needle,.gauge.s-fail .g-hub{stroke:var(--err);fill:var(--err)}
.g-val{fill:var(--text);font:700 28px var(--mono)}.g-sub{fill:var(--text-3);font:12px var(--sans)}
.g-end{fill:var(--text-3);font:10px var(--mono)}
.link{border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:8px 0;break-inside:avoid}
.flow{display:flex;align-items:stretch;gap:0;margin-bottom:6px}
.node{display:flex;flex-direction:column;gap:2px;padding:8px 10px;border-radius:8px;border:1px solid var(--line-strong);
background:var(--panel-2);min-width:0;flex:1}.node.param{border-color:color-mix(in srgb,var(--accent) 40%,transparent)}
.node.run{border-color:color-mix(in srgb,var(--ok) 45%,transparent)}.node.evid{flex:none;display:inline-flex}
.node .k{font-size:10px;text-transform:uppercase;letter-spacing:.07em;color:var(--text-3);font-weight:650}
.arrow{flex:0 0 22px;align-self:center;height:2px;background:var(--line-strong);position:relative}
.arrow::after{content:"";position:absolute;right:-1px;top:-4px;border:5px solid transparent;
border-left:6px solid var(--line-strong);border-right:0}
.hist-row{display:grid;grid-template-columns:1fr 62mm;gap:12px;align-items:start;break-inside:avoid}
.hist{width:100%;display:block}.h-grid{stroke:var(--line)}.h-ax{fill:var(--text-3);font:9.5px var(--mono)}
.h-thr{stroke:var(--err);stroke-dasharray:5 4;stroke-width:1.3}.h-band{stroke:var(--warn);stroke-dasharray:2 3}
.h-thr-l{fill:var(--err);font:600 10px var(--sans)}.h-line{fill:none;stroke:var(--accent);stroke-width:2}
.h-pt{fill:var(--paper);stroke:var(--accent);stroke-width:2}.h-pt.s-pass{stroke:var(--ok)}.h-pt.s-marginal{stroke:var(--warn)}
.h-pt.s-fail{stroke:var(--err)}.h-pt.this{fill:var(--accent)}.h-x{fill:var(--text-3);font:10px var(--mono)}
.h-x.this{fill:var(--accent);font-weight:700}
/* decisions */
.decision{border:1px solid var(--line);border-left:3px solid var(--text-3);border-radius:8px;padding:10px 12px;
margin:8px 0;break-inside:avoid}.decision.d-proposed{border-left-color:var(--warn)}
.decision.d-approved{border-left-color:var(--ok)}.decision.d-rejected{border-left-color:var(--err)}
.decision p{margin:4px 0}.d-head{display:flex;align-items:center;gap:8px}.d-head b{flex:1}
.sets{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0}.setpill,.ref{background:var(--accent-bg);color:var(--accent);
border-radius:4px;padding:1px 6px;font-size:11px;margin-right:4px}.ref{background:var(--panel-3);color:var(--text-2)}
.end{margin-top:14px}
/* print */
@page{size:A4;margin:12mm 12mm 14mm;@bottom-center{content:"__FOOTER__  ·  page " counter(page) " of " counter(pages);
font:9px ui-monospace,Menlo,Consolas,monospace;color:#8591a0}}
@page:first{@bottom-center{content:none}}
@media print{html,body{background:#fff}.doc{max-width:none;margin:0;gap:0;display:block}
.doc>section,.doc>nav{border:0;border-radius:0;box-shadow:none;padding:0}
.page-break,.toc{break-before:page}.cover{min-height:271mm;break-after:page;margin:-12mm -12mm 0;
padding:0 !important}h4,.req-head{break-after:avoid}}
"""
