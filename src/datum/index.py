"""Optional SQLite index, rebuilt from the plain files (never the source of truth).

Useful for ad-hoc queries (``sqlite3 .datum/index.sqlite``) and, later, for the web UI.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING

from . import engine
from .store import Store

if TYPE_CHECKING:  # pragma: no cover
    from .service import State

SCHEMA = """
CREATE TABLE parameters (id TEXT PRIMARY KEY, name TEXT, unit TEXT, value TEXT, owner TEXT, tol_abs REAL,
                         tol_rel REAL);
CREATE TABLE history (param TEXT, time TEXT, value TEXT, source TEXT, actor TEXT, note TEXT);
CREATE TABLE analyses (name TEXT PRIMARY KEY, title TEXT, command TEXT, status TEXT, latest_run TEXT,
                       domain TEXT, kind TEXT);
CREATE TABLE runs (id TEXT PRIMARY KEY, analysis TEXT, issue TEXT, variant TEXT, time TEXT, actor_kind TEXT,
                   actor_name TEXT, actor_model TEXT, command TEXT, duration_s REAL);
CREATE TABLE run_inputs (run TEXT, name TEXT, kind TEXT, value TEXT);
CREATE TABLE run_outputs (run TEXT, name TEXT, value TEXT);
CREATE TABLE checks (analysis TEXT, kind TEXT, name TEXT, status TEXT, used TEXT, current TEXT, detail TEXT);
CREATE TABLE requirements (id TEXT PRIMARY KEY, title TEXT, expression TEXT, op TEXT, threshold REAL,
                           verification TEXT, status TEXT, value REAL, slack REAL,
                           domain TEXT, gate TEXT, waivable INTEGER);
CREATE TABLE evidence (id TEXT PRIMARY KEY, requirement TEXT, result TEXT, file TEXT, sha256 TEXT,
                       source_kind TEXT, actor TEXT, time TEXT, n_failures INTEGER);
CREATE TABLE decisions (id TEXT PRIMARY KEY, title TEXT, status TEXT, proposed_by TEXT, approved_by TEXT,
                        proposed_at TEXT, approved_at TEXT);
CREATE TABLE waivers (id TEXT PRIMARY KEY, issue TEXT, actor TEXT, time TEXT, reason TEXT, scope TEXT,
                      mitigation TEXT, expires TEXT, n_blockers INTEGER, sha256 TEXT);
CREATE TABLE issues (name TEXT PRIMARY KEY, variant TEXT, time TEXT, actor TEXT, waiver TEXT, manifest TEXT,
                     waiver_id TEXT, imported INTEGER);
"""


def _j(v) -> str:
    return json.dumps(v)


def rebuild(store: Store, s: "State") -> Path:
    path = store.dir / "index.sqlite"
    tmp = path.with_suffix(".sqlite.tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        for p in s.params.values():
            con.execute("INSERT INTO parameters VALUES (?,?,?,?,?,?,?)",
                        (p.id, p.name, p.unit, _j(p.current(s.project.active_variant)), p.owner, p.tolerance.abs,
                         p.tolerance.rel))
            con.executemany("INSERT INTO history VALUES (?,?,?,?,?,?)",
                            [(p.id, h.time, _j(h.value), h.source, h.actor, h.note) for h in p.history])
        for n, a in s.analyses.items():
            st = s.analysis_states.get(n)
            con.execute("INSERT INTO analyses VALUES (?,?,?,?,?,?,?)",
                        (n, a.title, a.command, st.status if st else None, st.run.id if st and st.run else None,
                         engine.analysis_domain(a), a.kind))
            for c in st.checks if st else []:
                con.execute("INSERT INTO checks VALUES (?,?,?,?,?,?,?)",
                            (n, c.kind, c.name, c.status, _j(c.used), _j(c.current), c.detail))
        for r in s.runs:
            con.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (r.id, r.analysis, r.issue, r.variant, r.time, r.actor.kind, r.actor.name, r.actor.model,
                         r.command, r.duration_s))
            con.executemany("INSERT INTO run_inputs VALUES (?,?,?,?)",
                            [(r.id, k, "param", _j(v)) for k, v in r.inputs.items()]
                            + [(r.id, k, "file", v) for k, v in r.files.items()])
            con.executemany("INSERT INTO run_outputs VALUES (?,?,?)", [(r.id, k, _j(v)) for k, v in r.outputs.items()])
        for rid, res in s.results.items():
            q = res.req
            con.execute("INSERT INTO requirements VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (rid, q.title, q.expression, q.op, res.threshold, q.verification, res.status, res.value,
                         res.slack, s.req_domain(rid), q.gate, 1 if q.waivable else 0))
        for ev in s.evidence:
            con.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?)",
                        (ev.id, ev.requirement, ev.result, ev.file, ev.sha256, ev.source_kind, ev.actor.label(),
                         ev.time, len(ev.failures)))
        for d in s.decisions:
            con.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?,?)",
                        (d.id, d.title, d.status, d.proposed_by.label(),
                         d.approved_by.label() if d.approved_by else None, d.proposed_at, d.approved_at))
        for w in s.waivers:
            con.execute("INSERT INTO waivers VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (w.id, w.issue, w.actor.label(), w.time, w.reason, w.scope, w.mitigation, w.expires,
                         len(w.blockers), w.sha256))
        for i in s.issues:
            con.execute("INSERT INTO issues VALUES (?,?,?,?,?,?,?,?)",
                        (i.name, i.variant, i.time, i.actor.label(), i.waiver, i.manifest_sha256,
                         i.waiver_id, 1 if i.imported else 0))
        con.commit()
    finally:
        con.close()
    tmp.replace(path)
    return path
