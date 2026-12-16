"""The human layer: display labels, formatted values, the work queue, and "what changed" in sentences.

Everything here is derived from the same state the rest of the API uses. Nothing here changes data.
"""
from __future__ import annotations

import os
import re
from typing import Any

from ..engine import AnalysisState, ReqResult
from ..model import INPUT_OWNER, Actor, Analysis, Parameter, Requirement, parse_time
from ..service import State

# --------------------------------------------------------------------------- labels and values
_UNIT_TOKENS = {"kg", "g", "m", "mm", "cm", "km", "m2", "cm2", "mps", "ms", "kmh", "kn", "h", "s", "min", "l", "pct",
                "usd", "aud", "deg", "rad", "n", "pa", "w", "wh", "per"}


def humanise(ident: str) -> str:
    """'battery_mass_kg' -> 'Battery mass'; 'cfd_polar' -> 'CFD polar'."""
    words = [w for w in re.split(r"[_\-.\s]+", ident) if w]
    while len(words) > 1 and words[-1].lower() in _UNIT_TOKENS:
        words.pop()
    out = []
    for w in words:
        if w.isupper() or (len(w) <= 3 and w.lower() in {"cfd", "cg", "bom", "fea", "mac", "np", "sm", "ms", "uav"}):
            out.append(w.upper())
        else:
            out.append(w.lower())
    s = " ".join(out) or ident
    return s[:1].upper() + s[1:]


def _short(text: str) -> str:
    """Drop a trailing parenthetical: 'Take-off mass (full fuel)' -> 'Take-off mass'."""
    t = re.sub(r"\s*\([^()]*\)\s*$", "", text or "").strip()
    return t or (text or "").strip()


def plabel(p: Parameter | None, pid: str = "") -> str:
    if p is None:
        return humanise(pid)
    return p.label or _short(p.name) or humanise(p.id)


def alabel(a: Analysis | None, name: str = "") -> str:
    if a is None:
        return humanise(name)
    return a.label or _short(a.title) or humanise(a.name)


def lower_first(s: str) -> str:
    """'Flight simulation' -> 'flight simulation' but keep 'CFD polar'."""
    if len(s) > 1 and s[1].isupper():
        return s
    return s[:1].lower() + s[1:]


_CURRENCY = {"a$": "A$", "aud": "A$", "$": "$", "usd": "US$", "us$": "US$", "eur": "€", "€": "€", "gbp": "£", "£": "£",
             "nzd": "NZ$", "cad": "C$"}


def num(v: float, digits: int = 4) -> str:
    if v == 0:
        return "0"
    a = abs(v)
    if a >= 1e6 or a < 1e-3:
        return f"{v:.3g}"
    if float(v).is_integer():
        return f"{int(v):,}"
    s = f"{v:.{digits}g}"
    if "e" in s:
        return f"{v:,.0f}"
    if a >= 1000:
        return f"{v:,.0f}"
    return s


def fmt_q(v: Any, unit: str = "") -> str:
    """A value with its unit, written the way a person reads it: 4.1 %, A$12,346, 14.3 kg, 13.03 m/s."""
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(fmt_q(x) for x in v) + "]" + (f" {unit}" if unit else "")
    if not isinstance(v, (int, float)):
        s = str(v)
        return s if len(s) <= 28 else s[:12] + "…" + s[-8:]
    u = (unit or "").strip()
    ul = u.lower()
    if ul in ("fraction", "ratio") and abs(v) < 10:
        return f"{v * 100:.1f} %"
    if ul in ("%", "percent", "pct"):
        return f"{v:.1f} %"
    if ul in _CURRENCY:
        sym = _CURRENCY[ul]
        sign = "−" if v < 0 else ""
        body = f"{abs(v):,.0f}" if abs(v) >= 100 else f"{abs(v):,.2f}"
        return f"{sign}{sym}{body}"
    if ul in ("", "-", "text", "bool", "sha256"):
        return num(float(v))
    return f"{num(float(v))} {u}"


OP_WORDS = {"<=": "at most", "<": "below", ">=": "at least", ">": "above", "==": "equal to", "!=": "not"}
OP_SYM = {"<=": "≤", "<": "<", ">=": "≥", ">": ">", "==": "=", "!=": "≠"}

REQ_WORDS = {"pass": "Met", "marginal": "Met, little margin", "fail": "Not met", "stale": "Evidence out of date",
             "unverified": "Unknown"}
ANALYSIS_WORDS = {"ok": "Up to date", "stale": "Needs re-run", "upstream": "Waiting on an earlier re-run",
                  "never_run": "Never run", "baseline": "Kept as a baseline", "unverified": "Inputs unconfirmed"}


def threshold_text(q: Requirement, res: ReqResult | None, s: State) -> str:
    t = res.threshold if res is not None else None
    if q.threshold_ref:
        p = s.params.get(q.threshold_ref)
        name = lower_first(plabel(p, q.threshold_ref))
        return f"{OP_SYM.get(q.op, q.op)} {name}" + (f" ({fmt_q(t, q.unit)})" if t is not None else "")
    if q.threshold is None:
        return ""
    return f"{OP_SYM.get(q.op, q.op)} {fmt_q(float(q.threshold), q.unit)}"


def labels(s: State) -> dict:
    return {
        "params": {pid: {"label": plabel(p), "unit": p.unit, "owner": p.owner} for pid, p in s.params.items()},
        "analyses": {n: {"label": alabel(a), "owner": a.owner, "baseline": a.baseline}
                     for n, a in s.analyses.items()},
        "requirements": {rid: {"label": q.title, "provisional": q.provisional} for rid, q in s.requirements.items()},
        "files": file_labels(s),
    }


def who(a: Actor | str | None) -> str:
    if a is None:
        return "someone"
    if isinstance(a, str):
        try:
            a = Actor.parse(a.split(" (")[0])
        except ValueError:
            return a
    return a.name + (" (agent)" if a.kind == "agent" else "")


# --------------------------------------------------------------------------- graph helpers
def _roots(name: str, states: dict[str, AnalysisState], seen: set[str] | None = None) -> list[str]:
    """The analyses that are directly stale and make ``name`` stale (itself, or the causes upstream)."""
    seen = seen or set()
    if name in seen or name not in states:
        return []
    seen.add(name)
    st = states[name]
    if st.status in ("stale", "never_run"):
        return [name]
    if st.status == "upstream":
        out: list[str] = []
        for c in st.causes:
            for r in _roots(c, states, seen):
                if r not in out:
                    out.append(r)
        return out
    return []


def _req_roots(res: ReqResult, states: dict[str, AnalysisState]) -> list[str]:
    out: list[str] = []
    for src in res.sources:
        if src.owner in states:
            for r in _roots(src.owner, states):
                if r not in out:
                    out.append(r)
    return out


def _would_fail(res: ReqResult) -> bool:
    return res.status == "fail" or (res.status == "stale" and res.slack is not None and res.slack < 0)


def file_labels(s: State) -> dict[str, str]:
    """Every declared file label in the project (a file read by several analyses keeps one description)."""
    out: dict[str, str] = {}
    for a in s.analyses.values():
        for k, v in a.file_labels.items():
            out.setdefault(k, v)
    return out


def _file_words(paths: list[str], fl: dict[str, str]) -> str:
    """Labelled files by description; unlabelled ones counted, never named (names go in the detail)."""
    named = list(dict.fromkeys(fl[p] for p in paths if p in fl))
    rest = len([p for p in paths if p not in fl])
    if rest:
        named.append(("1 other input file" if rest == 1 else f"{rest} other input files") if named
                     else ("an input file" if rest == 1 else f"{rest} input files"))
    return _list(named, 4)


def _changes(s: State, name: str, detail: bool = False, fl: dict[str, str] | None = None) -> list[str]:
    """Why an analysis needs a re-run, as sentences. ``detail`` adds the file names and times."""
    st = s.analysis_states[name]
    fl = fl if fl is not None else file_labels(s)
    out: list[str] = []
    changed, missing, newer, extra = [], [], [], []

    def named(path: str) -> str:
        base = os.path.basename(path)
        return f"{fl[path]} ({base})" if path in fl else base

    for c in st.checks:
        if c.status != "stale":
            continue
        p = s.params.get(c.name)
        if c.kind == "param":
            out.append(f"{plabel(p, c.name)} went {fmt_q(c.used, p.unit if p else '')} → "
                       f"{fmt_q(c.current, p.unit if p else '')}")
        elif c.kind == "order" and p is not None:
            out.append(f"{plabel(p, c.name)} changed to {fmt_q(c.current, p.unit)} after the run"
                       + (f" (it was {fmt_q(c.used, p.unit)})" if c.used is not None else ""))
        elif c.kind == "file":
            (missing if c.detail == "file missing" else changed).append(c.name)
            extra.append(f"{named(c.name)}: {c.detail}")
        elif c.kind == "order" and "artefact" not in c.detail:
            newer.append(c.name)
            extra.append(f"{named(c.name)}: {c.detail}")
        elif c.kind == "order":
            extra.append(f"result file {os.path.basename(c.name)}: {c.detail}")
    for ps, verb in ((changed, ("changed", "changed")), (missing, ("is missing", "are missing")),
                     (newer, ("was updated after the run", "were updated after the run"))):
        if not ps:
            continue
        labelled = any(p in fl for p in ps)
        many = len({fl.get(p, p) for p in ps}) > 1
        out.append(("the " if labelled else "") + _file_words(ps, fl) + " " + verb[1 if many else 0])
    if not out and st.status == "never_run":
        out.append("it has never been run")
    if not out and any(c.status == "stale" and "artefact" in c.detail for c in st.checks):
        out.append("its result files are older than its inputs")
    return out + extra if detail else out


def _list(words: list[str], n: int = 4) -> str:
    if not words:
        return ""
    if len(words) <= n:
        return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
    return ", ".join(words[:n]) + f" and {len(words) - n} more"


def _decisions_touching(s: State, rid: str, names: list[str]) -> list:
    return [d for d in s.decisions if d.status == "proposed"
            and (rid in d.evidence or rid in d.affects or any(n in d.affects for n in names))]


def _failures(s: State, res: ReqResult) -> list:
    """Failure items recorded by the runs or evidence behind a requirement (only those for its own value, if marked)."""
    out = []
    for src in res.sources:
        run = s.run_by_id(src.run) if src.run else None
        if run is None:
            continue
        out += [f for f in run.failures if f.output in (None, src.param)]
    if res.evidence:
        last_ev = sorted(res.evidence, key=lambda e: (parse_time(e.time), e.id))[-1]
        if last_ev.failures:
            out += list(last_ev.failures)
    return out


def failure_text(f) -> str:
    """'Pitch damping at 4 deg: model 0.42 vs reference 0.35, +20 %'"""
    def q(v):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            t = fmt_q(v, f.unit)
            return "−" + t[1:] if t.startswith("-") else t
        return str(v)
    parts = []
    if f.value is not None:
        parts.append(f"{f.value_label or 'found'} {q(f.value)}")
    if f.expected is not None:
        parts.append(f"{f.expected_label or 'expected'} {q(f.expected)}")
    body = " vs ".join(parts)
    if f.error:
        body = f"{body}, {f.error}" if body else f.error
    return f"{f.label}: {body}" if body else f.label


def what_turns_green(s: State, res: ReqResult) -> str:
    """One plain sentence explaining what turns this requirement green (or confirming its margin)."""
    q = res.req
    thr = threshold_text(q, res, s)
    if res.status == "pass":
        if res.slack is not None and q.expression:
            return f"Met with {fmt_q(abs(res.slack), q.unit)} to spare"
        return "Met on up-to-date evidence"
    if res.status == "marginal":
        if res.slack is not None and q.expression:
            return f"Met, inside margin band ({fmt_q(abs(res.slack), q.unit)} from threshold)"
        return "Met, inside the margin band"
    if res.status == "fail":
        fails = _failures(s, res)
        if fails:
            n = len(fails)
            return f"Fix {n} failing check{'s' if n != 1 else ''} (worst: {fails[0].label}) or revise threshold"
        if res.slack is not None and q.expression:
            gap = fmt_q(abs(res.slack), q.unit)
            if q.op in ("<=", "<"):
                return f"Reduce by {gap} ({thr}) or revise threshold"
            if q.op in (">=", ">"):
                return f"Increase by {gap} ({thr}) or revise threshold"
        return "Change the design or revise the requirement threshold"
    if res.status == "stale":
        if q.expression is None:
            return f"Evidence file changed or missing; re-verify and attach fresh {q.verification} evidence"
        roots = [lower_first(alabel(s.analyses.get(r), r)) for r in _req_roots(res, s.analysis_states)]
        base = f"Re-run {_list(roots, 3)} to refresh evidence" if roots else "Re-run the backing analysis"
        return base + (" (not met on previous value)" if _would_fail(res) else "")
    if q.expression is None:
        return f"Attach {q.verification} evidence to verify"
    return "Record a run for the backing analysis to verify"


def _rerun_priority_groups(s: State) -> tuple[dict[str, list[str]], dict[str, list[str]], list[tuple[str, list[str]]]]:
    """Compute root-cause stale/never-run analyses sorted widest-reach first."""
    states, results = s.analysis_states, s.results
    roots_of_req = {rid: _req_roots(res, states) for rid, res in results.items() if res.status == "stale"}
    waiting: dict[str, list[str]] = {}
    for n, st in states.items():
        if st.status == "upstream":
            for r in _roots(n, states):
                waiting.setdefault(r, []).append(n)
    rerun: list[tuple[str, list[str]]] = []
    for n, st in states.items():
        if st.status not in ("stale", "never_run"):
            continue
        reqs = [rid for rid, roots in roots_of_req.items() if n in roots]
        rerun.append((n, reqs))
    rerun.sort(key=lambda x: (-len(x[1]), -len(waiting.get(x[0], [])), x[0]))
    return roots_of_req, waiting, rerun


def _req_action_item(card: dict) -> dict:
    return {"title": card["title"], "primary": card["primary"], "card": card["id"], "person_only": card["person_only"]}


def _fail_card_title(q, res, thr: str, fails: list) -> str:
    if fails:
        return f"{q.title}: not met. {_list([f.label for f in fails], 2)} {'is' if len(fails) == 1 else 'are'} outside tolerance"
    if thr:
        return f"{q.title}: not met. {fmt_q(res.value, q.unit)} shown, {thr.split(' ', 1)[-1]} required"
    return f"{q.title}: not met"


# --------------------------------------------------------------------------- the work queue
def actions(s: State, *, fl: dict[str, str] | None = None) -> list[dict]:
    states, results = s.analysis_states, s.results
    fl = fl if fl is not None else file_labels(s)
    cards: list[dict] = []

    # 1. requirements not met (or failing on their latest, out-of-date value)
    for rid, res in results.items():
        if not _would_fail(res):
            continue
        q = res.req
        names = list(dict.fromkeys(src.param for src in res.sources))
        owners = [src.owner for src in res.sources if src.owner in states]
        owner_txt = _list([lower_first(alabel(s.analyses.get(o), o)) for o in dict.fromkeys(owners)])
        thr = threshold_text(q, res, s)
        fails = _failures(s, res)
        if fails:  # name what failed instead of "1 shown, 0 required"
            why = ["What failed: " + failure_text(f) + "." for f in fails[:3]]
            if len(fails) > 3:
                why.append(f"And {len(fails) - 3} more (listed on the run).")
        else:
            why = [f"Shown: {fmt_q(res.value, q.unit)}. Required: {OP_WORDS.get(q.op, q.op)} "
                   f"{thr.split(' ', 1)[1] if ' ' in thr else thr}."]
        if res.status == "stale":
            roots = [lower_first(alabel(s.analyses.get(r), r)) for r in _req_roots(res, states)]
            why.append("This is on evidence that is out of date" + (f" ({_list(roots)} needs a re-run)" if roots else "")
                       + ", so the re-run may change it.")
        touching = _decisions_touching(s, rid, names)
        if touching:
            why.append("In progress: " + "; ".join(f"{d.title} (waiting on a person)" for d in touching) + ".")
        else:
            why.append("Needs a decision: change the design, or change the requirement.")
        cards.append({
            "id": f"req-{rid}", "group": "fail", "tone": "err",
            "title": _fail_card_title(q, res, thr, fails),
            "why": why, "owner": owner_txt or "not assigned", "person_only": False,
            "affects": [{"id": rid, "label": q.title, "link": f"/requirements/{rid}"}],
            "primary": {"label": "Open requirement", "href": f"/requirements/{rid}"},
            "secondary": [{"label": "Propose a decision",
                           "href": f"/decisions/new?evidence={rid}&affects={','.join(names)}"}],
        })

    # 2. analyses that need a re-run, root causes first, widest reach first
    _, waiting, rerun = _rerun_priority_groups(s)
    for n, reqs in rerun:
        a = s.analyses[n]
        st = states[n]
        lab = alabel(a)
        chg = _changes(s, n, fl=fl)
        when = st.run.time if st.run else None
        why = []
        if st.status == "never_run":
            why.append("It has never been run, so nothing that depends on it has evidence yet.")
        elif chg:
            why.append(("Since its last run" + (f" ({_date(when)})" if when else "") + ": " + _list(chg, 3) + "."))
        if reqs:
            words = [results[r].req.title + (" (not met on the old value)" if _would_fail(results[r]) else "")
                     for r in reqs]
            why.append("It is the evidence for " + _list(words, 5) + ".")
        w = waiting.get(n, [])
        if w:
            why.append("Also waiting on it: " + _list([lower_first(alabel(s.analyses.get(x), x)) for x in w], 4) + ".")
        if not a.command:
            why.append("This analysis is run outside Datum: record the result when it is done.")
        cards.append({
            "id": f"run-{n}", "group": "rerun", "tone": "warn",
            "title": f"Run {lower_first(lab)} for the first time" if st.status == "never_run"
                     else f"Re-run {lower_first(lab)}",
            "why": why, "owner": a.owner or "not assigned", "person_only": False, "analysis": n,
            "changes": _changes(s, n, detail=True, fl=fl),
            "affects": [{"id": r, "label": results[r].req.title, "link": f"/requirements/{r}"} for r in reqs],
            "primary": {"label": "Plan re-run", "action": "plan"},
            "secondary": [{"label": "Record new result", "action": "record", "analysis": n},
                          {"label": "What changed", "action": "changes"}],
        })

    # 3. waiting on a person: decisions, then thresholds to confirm
    for d in s.decisions:
        if d.status != "proposed":
            continue
        cards.append({
            "id": f"dec-{d.id}", "group": "person", "tone": "accent",
            "title": f"Decision waiting on a person: {d.title}",
            "why": [x for x in (d.change and f"Change: {d.change}.", d.rationale) if x][:2]
                   + [f"Proposed by {who(d.proposed_by)} on {_date(d.proposed_at)}. Only a person can approve or reject it."],
            "owner": "any person on the project", "person_only": True,
            "affects": [{"id": x, "label": results[x].req.title, "link": f"/requirements/{x}"}
                        for x in d.evidence if x in results],
            "primary": {"label": "Review decision", "href": f"/decisions/{d.id}"},
            "secondary": [],
        })
    prov = [(rid, res) for rid, res in results.items() if res.req.provisional]
    if prov:
        words = [f"{lower_first(res.req.title)} {threshold_text(res.req, res, s)}" for _, res in prov]
        cards.append({
            "id": "confirm-thresholds", "group": "person", "tone": "accent",
            "title": f"Confirm {len(prov)} assumed threshold{'s' if len(prov) > 1 else ''}: {_list(words, 4)}",
            "why": [f"{prov[0][1].req.provisional[:1].upper()}{prov[0][1].req.provisional[1:]}."
                    if len({r.req.provisional for _, r in prov}) == 1 else "Each one is marked as assumed.",
                    "Until they are confirmed, a requirement can show as met against a number nobody has agreed."],
            "owner": "the requirement owner (a person)", "person_only": True,
            "requirements": [rid for rid, _ in prov],
            "affects": [{"id": rid, "label": res.req.title, "link": f"/requirements/{rid}"} for rid, res in prov],
            "primary": {"label": "Confirm", "action": "confirm"},
            "secondary": [{"label": "Change", "action": "change"}],
        })

    # 4. housekeeping: inputs nobody can confirm, requirements with no evidence
    for n, st in states.items():
        if st.status != "unverified":
            continue
        un = [plabel(s.params.get(c.name), c.name) for c in st.checks if c.status == "unverified"]
        cards.append({
            "id": f"confirm-{n}", "group": "housekeeping", "tone": "neutral",
            "title": f"Confirm what {lower_first(alabel(s.analyses[n]))} used",
            "why": [f"Its run did not record {_list([lower_first(x) for x in un])}, and those values were first entered "
                    "after it ran. There is no sign they changed, but nothing proves they did not.",
                    "Recording the next result with its inputs clears this."],
            "owner": s.analyses[n].owner or "not assigned", "person_only": False, "analysis": n,
            "affects": [], "primary": {"label": "Record new result", "action": "record", "analysis": n},
            "secondary": [],
        })
    for rid, res in results.items():
        if res.status != "unverified":
            continue
        cards.append({
            "id": f"evid-{rid}", "group": "housekeeping", "tone": "neutral",
            "title": f"No evidence yet for {lower_first(res.req.title)}",
            "why": [res.detail[:1].upper() + res.detail[1:] + "." if res.detail else "Nothing has been recorded."],
            "owner": "not assigned", "person_only": False,
            "affects": [{"id": rid, "label": res.req.title, "link": f"/requirements/{rid}"}],
            "primary": {"label": "Open requirement", "href": f"/requirements/{rid}"}, "secondary": [],
        })
    return cards


def _date(iso: str | None) -> str:
    if not iso:
        return ""
    t = parse_time(iso)
    return f"{t.day} {t.strftime('%b')} {t.strftime('%H:%M')}"


def status_sentence(s: State, cards: list[dict], *, req_counts: dict[str, int] | None = None,
                    n_runs: int | None = None) -> dict:
    res = s.results
    counts = req_counts if req_counts is not None else s.req_counts()
    n_fail = sum(1 for c in cards if c.get("group") == "fail")
    n_dec = sum(1 for c in cards if str(c.get("id", "")).startswith("dec-"))
    n_prov = sum(len(c.get("requirements", [])) for c in cards if c.get("id") == "confirm-thresholds")
    n_unknown = sum(1 for c in cards if str(c.get("id", "")).startswith("evid-"))
    stale_fail = max(0, n_fail - counts.get("fail", 0))
    n_stale = max(0, counts.get("stale", 0) - stale_fail)
    if n_runs is None:
        rerun_cards = sum(1 for c in cards if c.get("group") == "rerun")
        upstream_runs = sum(1 for a in s.analysis_states.values() if a.status == "upstream")
        n_runs = rerun_cards + upstream_runs if cards else sum(1 for a in s.analysis_states.values() if a.needs_run)
    last = s.issues[-1] if s.issues else None
    if last is not None and last.imported:
        target = last.name
    elif s.project.working_issue and s.project.working_issue != "draft" and not any(
            i.name == s.project.working_issue for i in s.issues):
        target = s.project.working_issue
    else:
        target = "The next issue"
    parts = []

    def add(n: int, one: str, many: str, anchor: str, tone: str):
        if n:
            parts.append({"text": (one if n == 1 else many).format(n=n), "link": f"#{anchor}", "tone": tone})

    add(n_fail, "{n} requirement is not met", "{n} requirements are not met", "group-fail", "err")
    add(n_stale, "{n} requirement needs fresh evidence" if not n_fail else "{n} more needs fresh evidence",
        "{n} requirements need fresh evidence" if not n_fail else "{n} more need fresh evidence", "group-rerun", "warn")
    add(n_dec, "{n} decision is waiting on a person", "{n} decisions are waiting on a person", "group-person", "accent")
    add(n_prov, "{n} threshold needs confirming", "{n} thresholds need confirming", "group-person", "accent")
    add(n_unknown, "{n} requirement has no evidence yet", "{n} requirements have no evidence yet", "group-housekeeping",
        "neutral")
    ready = not (n_fail or n_stale or n_unknown or n_runs)
    total = len(res)
    if ready:
        head = f"{target} is ready to sign off" if target != "The next issue" else "Ready to sign off"
        tail = f"all {total} requirements are met on up-to-date evidence" + (
            f"; {n_dec} decision{'s' if n_dec != 1 else ''} still open" if n_dec else "")
        parts = [{"text": tail, "link": "/issues/freeze", "tone": "ok"}]
    else:
        head = f"{target} is not ready to sign off"
    met = sum(1 for r in res.values() if r.status in ("pass", "marginal"))
    return {"ready": ready, "head": head, "parts": parts, "target": target,
            "counts": {"met": met, "not_met": n_fail, "out_of_date": n_stale, "unknown": n_unknown,
                       "total": total, "decisions": n_dec, "thresholds": n_prov, "reruns": n_runs}}


# --------------------------------------------------------------------------- what changed, in sentences
def _events(s: State) -> list[dict]:
    ev: list[dict] = []
    for p in s.params.values():
        prev, first = None, True
        for h in p.history:
            if h.source == "initial":
                prev, first = h.value, False
                continue
            if p.owner == INPUT_OWNER:
                if prev is None and first:
                    text = f"{who(h.actor)} set {lower_first(plabel(p))} to {fmt_q(h.value, p.unit)}"
                else:
                    text = (f"{who(h.actor)} changed {lower_first(plabel(p))} from {fmt_q(prev, p.unit)} "
                            f"to {fmt_q(h.value, p.unit)}")
                ev.append({"time": h.time, "kind": "param", "actor": who(h.actor), "text": text,
                           "note": h.note, "link": f"/parameters/{p.id}", "ref": p.id})
            prev, first = h.value, False
    for r in s.runs:
        a = s.analyses.get(r.analysis)
        outs = [f"{lower_first(plabel(s.params.get(k), k))} {fmt_q(v, s.params[k].unit if k in s.params else '')}"
                for k, v in list(r.outputs.items())[:3]]
        ev.append({"time": r.time, "kind": "run", "actor": who(r.actor),
                   "text": f"{alabel(a, r.analysis)} result" + (f": {_list(outs, 3)}" if outs else ""),
                   "note": "", "link": f"/runs/{r.id}", "ref": r.id, "analysis": r.analysis})
    for d in s.decisions:
        ev.append({"time": d.proposed_at, "kind": "decision", "actor": who(d.proposed_by),
                   "text": f"{who(d.proposed_by)} proposed: {d.title}", "note": "", "link": f"/decisions/{d.id}",
                   "ref": d.id})
        if d.approved_at and d.approved_by:
            ev.append({"time": d.approved_at, "kind": "decision", "actor": who(d.approved_by),
                       "text": f"{who(d.approved_by)} {d.status} “{d.title}”", "note": d.resolution_note,
                       "link": f"/decisions/{d.id}", "ref": d.id})
    for i in s.issues:
        if i.imported:
            text = f"{who(i.actor)} imported issue {i.name} from {os.path.basename(i.imported.record)}"
        elif i.waiver_id:
            text = f"{who(i.actor)} froze issue {i.name} with audited waiver {i.waiver_id}"
        else:
            text = f"{who(i.actor)} froze issue {i.name}" + (", accepting a known gap" if i.waiver else "")
        ev.append({"time": i.time, "kind": "issue", "actor": who(i.actor), "text": text,
                   "note": i.waiver or (i.imported.note if i.imported else ""), "link": f"/issues/{i.name}",
                   "ref": i.name})
    for w in s.waivers:
        if not any(i.waiver_id == w.id for i in s.issues):
            ev.append({"time": w.time, "kind": "waiver", "actor": who(w.actor),
                       "text": f"{who(w.actor)} signed waiver {w.id} for issue {w.issue}",
                       "note": w.reason, "link": f"/issues/{w.issue}", "ref": w.id})
    for e in s.evidence:
        q = s.requirements.get(e.requirement)
        ev.append({"time": e.time, "kind": "evidence", "actor": who(e.actor),
                   "text": f"{who(e.actor)} recorded {REQ_WORDS.get(e.result, e.result).lower()} evidence for "
                           f"{lower_first(q.title) if q else e.requirement}",
                   "note": e.note, "link": f"/requirements/{e.requirement}", "ref": e.id})
    ev.sort(key=lambda x: parse_time(x["time"]), reverse=True)
    return ev


def _group(events: list[dict], window_s: float = 3 * 3600) -> list[dict]:
    """Fold runs by the same person close together into one sentence; everything else stands alone."""
    groups: list[dict] = []
    for e in events:
        g = groups[-1] if groups else None
        if (g and e["kind"] == "run" and g["kind"] == "runs" and g["actor"] == e["actor"]
                and abs(parse_time(g["items"][-1]["time"]).timestamp() - parse_time(e["time"]).timestamp()) <= window_s):
            g["items"].append(e)
            continue
        if e["kind"] == "run":
            groups.append({"kind": "runs", "actor": e["actor"], "time": e["time"], "items": [e]})
        else:
            groups.append({"kind": e["kind"], "actor": e["actor"], "time": e["time"], "items": [e],
                           "text": e["text"], "note": e["note"], "link": e["link"]})
    for g in groups:
        if g["kind"] != "runs":
            continue
        items = g["items"]
        if len(items) == 1:
            g["text"] = f"{g['actor']} recorded a new {items[0]['text'][:1].lower()}{items[0]['text'][1:]}"
        else:
            names = list(dict.fromkeys(x["text"].split(" result")[0] for x in items))
            g["text"] = (f"{g['actor']} recorded {len(items)} results ("
                         + _list([lower_first(n) for n in names], 3) + ")")
        g["note"], g["link"] = "", items[0]["link"]
    return groups


def changes(s: State, limit: int = 40) -> dict:
    ev = _events(s)
    last = s.issues[-1] if s.issues else None
    if last is None:
        return {"since_issue": None, "since": _group(ev)[:limit], "earlier": []}
    # an imported issue counts from when its external record was written, not when it was imported
    when = last.imported.record_time if last.imported and last.imported.record_time else last.time
    t = parse_time(when)
    since = [e for e in ev if parse_time(e["time"]) > t and not (e.get("kind") == "issue" and e.get("ref") == last.name)]
    earlier = [e for e in ev if parse_time(e["time"]) <= t]
    return {"since_issue": last.name, "since_issue_time": when, "since": _group(since)[:limit],
            "earlier": _group(earlier)[:limit]}


def pillar_summaries(s: State, *, req_doms: dict[str, str] | None = None) -> list[dict]:
    """Compact per-pillar readiness summaries for the Home strip and Readiness banner."""
    from .. import engine as _eng
    from ..service import Datum

    specs = _eng.domain_specs(s.project, s.analyses, s.requirements, s.params)
    gs = s.gate_summary()
    if req_doms is None:
        req_doms = {rid: s.req_domain(rid) for rid in s.results}
    out: list[dict] = []
    for d in specs:
        c = dict(gs.get(d.id, {k: 0 for k in ("pass", "marginal", "fail", "stale", "unverified")}))
        c["total"] = sum(c.values())
        stale_an = [n for n, st in s.analysis_states.items() if st.needs_run and _eng.analysis_domain(s.analyses[n]) == d.id]
        block_fail = [rid for rid, res in s.results.items() if req_doms[rid] == d.id and res.req.gate == "block" and res.status == "fail"]
        block_stale = [rid for rid, res in s.results.items() if req_doms[rid] == d.id and res.req.gate == "block" and res.status == "stale"]
        block_unv = [rid for rid, res in s.results.items()
                     if req_doms[rid] == d.id and res.req.gate == "block" and res.status == "unverified"
                     and Datum._blocks_unverified(res.req, s.project)]
        ok = not (stale_an or block_fail or block_stale or block_unv)
        non_block_fail = max(0, c["fail"] - len(block_fail))
        if block_fail:
            status = "fail"
        elif stale_an or block_stale or block_unv:
            status = "stale"
        elif c["marginal"] > 0 or non_block_fail > 0:
            status = "marginal"
        else:
            status = "pass"
        out.append({
            "id": d.id,
            "label": d.label,
            "order": d.order,
            "status": status,
            "ok": ok,
            "counts": c,
            "blockers": len(stale_an) + len(block_fail) + len(block_stale) + len(block_unv),
        })
    return out


def home(s: State) -> dict:
    fl = file_labels(s)
    cards = actions(s, fl=fl)
    req_doms = {rid: s.req_domain(rid) for rid in s.results}
    counts = s.req_counts()
    n_runs = sum(1 for a in s.analysis_states.values() if a.needs_run)
    return {
        "sentence": status_sentence(s, cards, req_counts=counts, n_runs=n_runs),
        "actions": cards,
        "changes": changes(s),
        "pillars": pillar_summaries(s, req_doms=req_doms),
        "words": {"requirement": REQ_WORDS, "analysis": ANALYSIS_WORDS},
    }


def _next_action_for_requirement(s: State, rid: str, res: ReqResult, thr: str, fails: list) -> dict | None:
    """Resolve the highest-priority next action for a single requirement without full-queue construction."""
    q = res.req
    if res.status == "stale":
        my_roots = set(_req_roots(res, s.analysis_states))
        if my_roots:
            _, _, rerun = _rerun_priority_groups(s)
            for n, _ in rerun:
                if n in my_roots:
                    a = s.analyses[n]
                    st = s.analysis_states[n]
                    lab = alabel(a)
                    return {
                        "title": f"Run {lower_first(lab)} for the first time" if st.status == "never_run"
                                 else f"Re-run {lower_first(lab)}",
                        "primary": {"label": "Plan re-run", "action": "plan"},
                        "card": f"run-{n}",
                        "person_only": False,
                    }
    for d in s.decisions:
        if d.status == "proposed" and rid in d.evidence:
            return {
                "title": f"Decision waiting on a person: {d.title}",
                "primary": {"label": "Review decision", "href": f"/decisions/{d.id}"},
                "card": f"dec-{d.id}",
                "person_only": True,
            }
    if q.provisional:
        return {
            "title": "Confirm the threshold",
            "primary": {"label": "Confirm", "action": "confirm"},
            "card": "confirm-thresholds",
            "person_only": True,
        }
    if res.status == "unverified":
        return {
            "title": f"No evidence yet for {lower_first(q.title)}",
            "primary": {"label": "Open requirement", "href": f"/requirements/{rid}"},
            "card": f"evid-{rid}",
            "person_only": False,
        }
    if _would_fail(res):
        return {
            "title": _fail_card_title(q, res, thr, fails),
            "primary": {"label": "Open requirement", "href": f"/requirements/{rid}"},
            "card": f"req-{rid}",
            "person_only": False,
        }
    return None


# --------------------------------------------------------------------------- one requirement, in words
def requirement_story(s: State, rid: str) -> dict:
    res = s.results[rid]
    q = res.req
    word = REQ_WORDS.get(res.status, res.status)
    thr = threshold_text(q, res, s)
    fails: list = []
    if res.status == "unverified":
        why = res.detail[:1].upper() + res.detail[1:] + "." if res.detail else "No value or evidence yet."
    elif q.expression is None:
        why = f"Verified by {q.verification}: " + (res.detail or "no evidence recorded") + "."
    else:
        fails = _failures(s, res)
        why = (("; ".join(failure_text(f) for f in fails[:3]) + (f"; and {len(fails) - 3} more" if len(fails) > 3 else "")
                + f" ({fmt_q(res.value, q.unit)} against {thr}).") if fails
               else f"{fmt_q(res.value, q.unit)} against {thr}.")
        if res.status == "stale":
            roots = [lower_first(alabel(s.analyses.get(r), r)) for r in _req_roots(res, s.analysis_states)]
            verdict = "would not be met" if _would_fail(res) else "would be met"
            why += (f" On that value it {verdict}, but the evidence is out of date"
                    + (f": {_list(roots)} needs a re-run." if roots else "."))
        elif res.status == "marginal":
            why += " Met, but inside the margin band, so a small change could tip it."
        elif res.status == "fail":
            why += " Not met."
        if res.detail and res.status != "stale":
            why += f" Note: {res.detail}."
    nxt = _next_action_for_requirement(s, rid, res, thr, fails)
    return {"word": word, "met": res.status in ("pass", "marginal"), "why": why, "next": nxt,
            "threshold_text": thr, "provisional": q.provisional}
