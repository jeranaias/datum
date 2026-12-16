"""FastAPI app: JSON endpoints over the service layer, plus the built web UI.

Who is acting comes from the ``X-Datum-Actor`` header (``person:NAME`` or ``agent:NAME[:MODEL]``); the web
UI sends the name typed in its Name box as a person. Human-only actions (approving and rejecting
decisions, issuing configurations) are enforced by the service, so they are refused for agents here too.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__
from ..model import Actor
from ..service import Datum, store_lock as _store_lock
from ..store import DatumError, HumanOnly, NotFound
from . import views, work

NAME_RE = re.compile(r"^[^\W_][\w .,'@()\-]*$", re.UNICODE)


def name_problem(name: str) -> str | None:
    n = (name or "").strip()
    if not n:
        return "a name is required"
    if len(n) > 80:
        return "a name is at most 80 characters"
    if not NAME_RE.match(n):
        return "a name may hold letters, digits, spaces and . , ' - _ @ ( ), and starts with a letter or digit"
    if not re.search(r"[^\W\d_]", n):
        return "a name needs at least one letter"
    return None


def parse_actor(header: str | None) -> Actor:
    text = (header or "").strip() or "person:engineer"
    try:
        a = Actor.parse(text)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    prob = name_problem(a.name)
    if prob:
        raise HTTPException(400, f"actor name refused: {prob}")
    return a


def find_web_dist() -> Path | None:
    env = os.environ.get("DATUM_WEB_DIST")
    cands = [Path(env)] if env else []
    cands += [Path(__file__).resolve().parents[3] / "web" / "dist", Path.cwd() / "web" / "dist"]
    return next((p for p in cands if (p / "index.html").is_file()), None)


_ASSET_SUFFIXES = {".js", ".css", ".map", ".png", ".svg", ".ico", ".jpg", ".webp", ".woff", ".woff2", ".json", ".txt"}


_NUMERIC_EXT_RE = re.compile(r"^\.\d+$")


class SPAStatic(StaticFiles):
    """Static files with an index.html fallback so client-side routes deep-link."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            clean = path.lstrip("/")
            if clean == "api" or clean.startswith("api/"):
                raise
            suffix = Path(clean).suffix.lower()
            # Route names may contain dots (issue "A.2"); reject real asset paths & non-SPA extensions.
            is_asset_or_disallowed = clean.startswith("assets/") or (bool(suffix) and not _NUMERIC_EXT_RE.match(suffix))
            if e.status_code == 404 and not is_asset_or_disallowed:
                return await super().get_response("index.html", scope)
            raise


# --------------------------------------------------------------------------- request bodies
class ProposeBody(BaseModel):
    title: str
    change: str = ""
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)
    affects: list[str] = Field(default_factory=list)
    set: dict[str, Any] = Field(default_factory=dict)


class NoteBody(BaseModel):
    note: str = ""


class IssueBody(BaseModel):
    name: str
    variant: str | None = None
    waive: str | None = None
    waive_scope: str = ""
    waive_mitigation: str = ""
    waive_expires: str | None = None
    waive_items: list[str] | None = None


class RerunBody(BaseModel):
    yes: bool = False
    include_never_run: bool = True
    domain: str | None = None
    # Ordered names of the non-manual analyses the caller reviewed in a dry run. With ``yes``,
    # the server refuses (409) if the plan it would run now differs, so drift fails closed.
    reviewed_plan: list[str] | None = None


def _refuse_if_plan_drifted(state: Any, body: RerunBody) -> None:
    """409 when the plan the server would run now is not the plan the caller reviewed."""
    now = [p["name"] for p in views.rerun_plan(state, body.include_never_run, domain=body.domain) if not p["manual"]]
    if now != body.reviewed_plan:
        raise HTTPException(409, f"re-run plan changed since review: reviewed {body.reviewed_plan}, "
                                 f"now {now}; dry-run again and review the new plan")


class SetBody(BaseModel):
    value: Any
    reason: str = ""


class VariantBody(BaseModel):
    variant: str


class EvidenceBody(BaseModel):
    result: str
    file: str | None = None
    run: str | None = None
    note: str = ""


class RecordBody(BaseModel):
    outputs: dict[str, Any] = Field(default_factory=dict)
    used_current_inputs: bool = True
    inputs: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    file_name: str | None = None
    file_b64: str | None = None  # the result file, base64 (kept as an artefact, or read as a datum.run.json)


class ThresholdBody(BaseModel):
    threshold: float | str
    note: str = ""


MAX_UPLOAD = 25 * 1024 * 1024  # decoded bytes; read at request time so tests can lower it


def _upload_limit_text(limit: int) -> str:
    return f"{limit // (1024 * 1024)} MiB" if limit % (1024 * 1024) == 0 else f"{limit} bytes"
_LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


def create_app(root: str | os.PathLike | None = None, web_dist: Path | str | None | bool = None,
               strict_auth: bool | None = None) -> FastAPI:
    """``web_dist=False`` disables the UI; ``None`` looks for ``web/dist``."""
    svc = Datum(root)
    app = FastAPI(title="Datum", version=__version__)
    r = APIRouter(prefix="/api")

    if strict_auth is None:
        strict_auth = os.environ.get("DATUM_STRICT_AUTH") == "1"

    def who(request: Request, x_datum_actor: str | None = Header(None)) -> Actor:
        text = (x_datum_actor or "").strip()
        if not text:
            client_host = request.client.host if request.client else None
            is_loopback = client_host is None or client_host in _LOOPBACK
            if strict_auth or not is_loopback:
                raise HTTPException(401, "X-Datum-Actor header is required")
        return parse_actor(x_datum_actor)

    def _state():
        with _store_lock(svc.store.dir):
            return svc.state()

    @app.exception_handler(HumanOnly)
    async def _human(_: Request, e: HumanOnly):
        return JSONResponse({"detail": str(e), "human_only": True}, status_code=403)

    @app.exception_handler(NotFound)
    async def _nf(_: Request, e: NotFound):
        return JSONResponse({"detail": str(e)}, status_code=404)

    @app.exception_handler(DatumError)
    async def _de(_: Request, e: DatumError):
        return JSONResponse({"detail": str(e)}, status_code=409)

    # ----------------------------------------------------------------- reads
    @r.get("/me")
    def me(a: Actor = Depends(who)):
        return {"mode": "local", "actor": views.actor(a), "human": a.is_person, "version": __version__}

    @r.get("/summary")
    def summary():
        return views.summary(_state())

    @r.get("/project")
    def project():
        s = _state()
        return {"project": views.project(s), "counts": views.counts(s)}

    @r.get("/graph")
    def graph():
        return views.graph(_state())

    @r.get("/home")
    def home():
        return work.home(_state())

    @r.get("/readiness")
    def readiness(variant: str | None = None):
        with _store_lock(svc.store.dir):
            s = svc.state_for(variant)
            pre = svc.issue_precheck(variant, state=s)
        return views.readiness(s, pre)

    @r.get("/waivers")
    def waivers():
        return [views.waiver_summary(w) for w in reversed(_state().waivers)]

    @r.get("/waivers/{wid}")
    def waiver(wid: str):
        return views.waiver_detail(_state(), wid)

    @r.get("/labels")
    def labels():
        return work.labels(_state())

    @r.get("/requirements")
    def requirements():
        s = _state()
        return [views.req_row(res, s) for res in s.results.values()]

    @r.get("/requirements/{rid}")
    def requirement(rid: str):
        return views.requirement_detail(_state(), rid)

    @r.get("/parameters")
    def parameters():
        s = _state()
        return [views.param_row(p, s) for p in s.params.values()]

    @r.get("/parameters/{pid}")
    def parameter(pid: str):
        return views.parameter_detail(_state(), pid)

    @r.get("/analyses")
    def analyses():
        s = _state()
        return [views.analysis_row(n, s) for n in s.order]

    @r.get("/analyses/{name}")
    def analysis(name: str):
        with _store_lock(svc.store.dir):
            return views.analysis_detail(svc.state(), name, svc.store)

    @r.get("/runs")
    def runs():
        s = _state()
        return [views.run_summary(x, s) for x in reversed(s.runs)]

    @r.get("/runs/{run_id}")
    def run(run_id: str):
        with _store_lock(svc.store.dir):
            return views.run_detail(svc.state(), run_id, svc.store)

    @r.get("/stale")
    def stale():
        s = _state()
        return {**views.stale_matrix(s), "plan": views.rerun_plan(s)}

    @r.get("/rerun/plan")
    def plan(include_never_run: bool = True, domain: str | None = None):
        return {"plan": views.rerun_plan(_state(), include_never_run, domain=domain)}

    @r.get("/decisions")
    def decisions():
        return [views.decision_summary(d) for d in reversed(_state().decisions)]

    @r.get("/decisions/{did}")
    def decision(did: str):
        return views.decision_detail(_state(), did)

    @r.get("/issues")
    def issues():
        return [views.issue_summary(i) for i in reversed(_state().issues)]

    @r.get("/issues/precheck")
    def precheck(variant: str | None = None):
        with _store_lock(svc.store.dir):
            return svc.issue_precheck(variant)

    @r.get("/issues/{name}")
    def issue(name: str):
        return views.issue_detail(_state(), name)

    @r.get("/issues/{name}/pack", response_class=HTMLResponse)
    def issue_pack(name: str, download: bool = False):
        from ..pack import render
        body = render(_state(), name)
        headers = {}
        if download:
            safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
            headers["Content-Disposition"] = f'attachment; filename="datum-pack-{safe}.html"'
        return HTMLResponse(body, headers=headers)

    @r.get("/trade")
    def trade(a: str, b: str):
        with _store_lock(svc.store.dir):
            return views.trade(svc.state(), a, b, svc)

    # ----------------------------------------------------------------- writes
    @r.post("/rerun")
    def rerun(body: RerunBody, a: Actor = Depends(who)):
        if body.yes and body.reviewed_plan is not None:
            _refuse_if_plan_drifted(svc.state(), body)
        if not body.yes:
            return {"dry_run": True, "plan": views.rerun_plan(_state(), body.include_never_run, domain=body.domain)}
        # svc.rerun takes the store lock itself, only around reads and writes, never across a solver.
        done = svc.rerun(a, include_never_run=body.include_never_run, domain=body.domain)
        s = _state()
        return {"dry_run": False, "runs": [views.run_summary(x.run, s) for x in done], "counts": views.counts(s)}

    @r.post("/analyses/{name}/run")
    def run_one(name: str, a: Actor = Depends(who)):
        res = svc.run(name, a)  # locks only around its reads and the record, not the solver
        s = _state()
        return {"run": views.run_summary(res.run, s), "warnings": res.warnings}

    @r.post("/parameters/{pid}")
    def set_param(pid: str, body: SetBody, a: Actor = Depends(who)):
        with _store_lock(svc.store.dir):
            svc.set_parameter(pid, body.value, a, note=body.reason)
            s = svc.state()
        return views.parameter_detail(s, pid)

    @r.post("/decisions")
    def propose(body: ProposeBody, a: Actor = Depends(who)):
        with _store_lock(svc.store.dir):
            d = svc.propose(body.title, a, change=body.change, rationale=body.rationale, evidence=body.evidence,
                            affects=body.affects, set_values=body.set)
            s = svc.state()
        return views.decision_detail(s, d.id)

    @r.post("/decisions/{did}/approve")
    def approve(did: str, body: NoteBody, a: Actor = Depends(who)):
        with _store_lock(svc.store.dir):
            svc.approve(did, a, body.note)
            s = svc.state()
        return views.decision_detail(s, did)

    @r.post("/decisions/{did}/reject")
    def reject(did: str, body: NoteBody, a: Actor = Depends(who)):
        with _store_lock(svc.store.dir):
            svc.reject(did, a, body.note)
            s = svc.state()
        return views.decision_detail(s, did)

    @r.post("/issues")
    def freeze(body: IssueBody, a: Actor = Depends(who)):
        with _store_lock(svc.store.dir):
            i = svc.issue(
                body.name, a,
                waive=body.waive,
                variant=body.variant,
                waive_scope=body.waive_scope,
                waive_mitigation=body.waive_mitigation,
                waive_expires=body.waive_expires,
                waive_items=body.waive_items,
            )
            s = svc.state()
        return views.issue_detail(s, i.name)

    @r.post("/variant")
    def variant(body: VariantBody, a: Actor = Depends(who)):
        if not a.is_person:
            raise HumanOnly("switching active variant requires a human engineer")
        with _store_lock(svc.store.dir):
            svc.set_variant(body.variant)
            s = svc.state()
        return views.project(s)

    @r.post("/analyses/{name}/record")
    def record_result(name: str, body: RecordBody, a: Actor = Depends(who)):
        data = None
        if body.file_b64:
            limit = MAX_UPLOAD
            too_big = (f"result file is larger than {_upload_limit_text(limit)}; "
                       "record it with `datum record` instead")
            # validate=True rejects whitespace, so a file of `limit` bytes encodes to at most this many chars;
            # anything longer is refused before decoding, and the decoded check below makes the cap exact.
            if len(body.file_b64) > -(-limit // 3) * 4:
                raise HTTPException(413, too_big)
            import base64
            import binascii
            try:
                data = base64.b64decode(body.file_b64, validate=True)
            except (binascii.Error, ValueError):
                raise HTTPException(422, "file_b64 is not valid base64") from None
            if len(data) > limit:
                raise HTTPException(413, too_big)
        with _store_lock(svc.store.dir):
            res = svc.record_result(name, a, body.outputs, used_current_inputs=body.used_current_inputs,
                                    inputs=body.inputs, notes=body.notes, file_name=body.file_name, file_bytes=data)
            s = svc.state()
        return {"run": views.run_summary(res.run, s), "warnings": res.warnings,
                "status": s.analysis_states[name].status}

    @r.post("/requirements/{rid}/confirm")
    def confirm_threshold(rid: str, body: NoteBody, a: Actor = Depends(who)):
        with _store_lock(svc.store.dir):
            svc.confirm_threshold(rid, a, body.note)
            s = svc.state()
        return views.requirement_detail(s, rid)

    @r.post("/requirements/{rid}/threshold")
    def set_threshold(rid: str, body: ThresholdBody, a: Actor = Depends(who)):
        with _store_lock(svc.store.dir):
            svc.set_threshold(rid, body.threshold, a, body.note)
            s = svc.state()
        return views.requirement_detail(s, rid)

    @r.post("/requirements/{rid}/evidence")
    def add_evidence(rid: str, body: EvidenceBody, a: Actor = Depends(who)):
        if body.result not in ("pass", "fail", "marginal"):
            raise HTTPException(422, "result must be pass, fail or marginal")
        with _store_lock(svc.store.dir):
            svc.add_evidence(rid, body.result, a, file=body.file, run=body.run, note=body.note)
            s = svc.state()
        return views.requirement_detail(s, rid)

    app.include_router(r)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"], include_in_schema=False)
    def api_404(rest: str):
        raise HTTPException(404, f"no API route /api/{rest}")

    if web_dist is not False:
        dist = Path(web_dist) if web_dist else find_web_dist()
        if dist and (dist / "index.html").is_file():
            app.mount("/", SPAStatic(directory=str(dist), html=True), name="web")
    return app
