"""Zero-dependency MCP (Model Context Protocol) stdio server over :class:`datum.service.Datum`.

Exposes read and agent-safe design operations over JSON-RPC 2.0 on stdin/stdout:
``what_is_stale``, ``claim_rerun``, ``record_run``, ``propose_decision``, ``check_requirement``,
and ``get_parameter``. Human-only operations (approving/rejecting decisions, freezing issues,
confirming or editing thresholds) are intentionally not exposed as MCP tools.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from . import __version__
from .api import views, work
from .model import Actor
from .service import Datum
from .store import DatumError

PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "what_is_stale",
        "description": "List stale analyses, the exact inputs/files that changed, and affected requirements.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "claim_rerun",
        "description": "Return the dependency-ordered re-run plan. Dry run unless execute=true (and allowed).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "execute": {"type": "boolean", "default": False},
                "include_never_run": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "record_run",
        "description": "Record an analysis run stanza (inputs actually used, outputs, optional files/failures/notes).",
        "inputSchema": {
            "type": "object",
            "required": ["analysis", "outputs"],
            "properties": {
                "analysis": {"type": "string"},
                "inputs": {"type": "object"},
                "outputs": {"type": "object"},
                "files": {"type": "object"},
                "failures": {"type": "array"},
                "notes": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_decision",
        "description": "Propose a design change with its evidence and rationale. Only a person can approve it.",
        "inputSchema": {
            "type": "object",
            "required": ["title"],
            "properties": {
                "title": {"type": "string"},
                "change": {"type": "string", "default": ""},
                "rationale": {"type": "string", "default": ""},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "affects": {"type": "array", "items": {"type": "string"}},
                "set_values": {"type": "object"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "check_requirement",
        "description": "Check one requirement (by id) or all requirements, with value, margin, what turns it green, and evidence chain.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "Requirement id (omit for all requirements)."}},
            "additionalProperties": False,
        },
    },
    {
        "name": "get_parameter",
        "description": "Read a parameter's current value, unit, owner, tolerance, history, and consumers (omit id to list all).",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "Parameter id (omit to list all parameters)."}},
            "additionalProperties": False,
        },
    },
    {
        "name": "release_readiness",
        "description": "Return the 4-pillar release readiness view (aircraft, model, drawings, build), blockers, what turns each requirement green, and audited waivers. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {"variant": {"type": "string", "description": "Optional variant name."}},
            "additionalProperties": False,
        },
    },
]


class DatumMCPServer:
    """In-process JSON-RPC 2.0 handler for Datum MCP requests."""

    def __init__(self, root: Path | str | None = None, actor: Actor | None = None,
                 allow_execute: bool = False):
        self._root: Path | None = Path(root) if root is not None else None
        self._svc: Datum | None = None
        self._allow_execute = allow_execute
        self._cancelled: set[Any] = set()
        if actor is None:
            self.actor = Actor(kind="agent", name="mcp-agent", model="mcp")
        elif actor.kind == "person":
            self.actor = Actor(kind="agent", name=actor.name, model=actor.model or "mcp")
        else:
            self.actor = actor

    @property
    def svc(self) -> Datum:
        """Lazily bind the :class:`datum.service.Datum` facade.

        Building the facade walks up from ``root`` looking for ``.datum/`` and
        raises ``DatumError`` when no project exists.  Deferring that until the
        first tool call keeps ``initialize``/``ping``/notifications (and every
        other message) servable from a bare directory instead of killing the
        stdio session before the request loop ever starts.
        """
        if self._svc is None:
            self._svc = Datum(self._root)
        return self._svc

    @svc.setter
    def svc(self, value: Datum) -> None:
        self._svc = value

    def call_tool(self, name: str, args: dict[str, Any] | None = None) -> Any:
        a = args or {}
        if name == "what_is_stale":
            s = self.svc.state()
            return {**views.stale_matrix(s), "plan": views.rerun_plan(s), "sentence": work.home(s)["sentence"]}
        if name == "claim_rerun":
            execute = bool(a.get("execute", False))
            include_never_run = bool(a.get("include_never_run", True))
            s = self.svc.state()
            plan = views.rerun_plan(s, include_never_run=include_never_run)
            if not execute:
                return {"dry_run": True, "plan": plan}
            if not self._allow_execute:
                raise DatumError(
                    "claim_rerun execute=true requires the server to be started "
                    "with allow_execute=True"
                )
            done = self.svc.rerun(self.actor, include_never_run=include_never_run)
            after = self.svc.state()
            return {"dry_run": False, "runs": [views.run_summary(r.run, after) for r in done],
                    "counts": views.counts(after)}
        if name == "record_run":
            analysis = a.get("analysis")
            outputs = a.get("outputs")
            if not isinstance(analysis, str) or not isinstance(outputs, dict):
                raise DatumError("record_run requires string 'analysis' and object 'outputs'")
            stanza: dict[str, Any] = {"analysis": analysis, "outputs": outputs}
            if isinstance(a.get("inputs"), dict):
                stanza["inputs"] = dict(a["inputs"])
            if isinstance(a.get("files"), dict):
                stanza["files"] = dict(a["files"])
            if isinstance(a.get("failures"), list):
                stanza["failures"] = list(a["failures"])
            if isinstance(a.get("notes"), str):
                stanza["notes"] = a["notes"]
            res = self.svc.record(stanza, self.actor)
            s = self.svc.state()
            return {"run": views.run_summary(res.run, s), "warnings": res.warnings,
                    "status": s.analysis_states[analysis].status}
        if name == "propose_decision":
            title = a.get("title")
            if not isinstance(title, str) or not title.strip():
                raise DatumError("propose_decision requires a non-empty 'title'")
            dec = self.svc.propose(
                title=title,
                actor=self.actor,
                change=str(a.get("change") or ""),
                rationale=str(a.get("rationale") or ""),
                evidence=list(a.get("evidence") or []),
                affects=list(a.get("affects") or []),
                set_values=dict(a.get("set_values") or {}),
            )
            return views.decision_detail(self.svc.state(), dec.id)
        if name == "check_requirement":
            s = self.svc.state()
            rid = a.get("id")
            if rid:
                return views.requirement_detail(s, str(rid))
            return {"counts": s.req_counts(), "requirements": [views.req_row(res, s) for res in s.results.values()]}
        if name == "get_parameter":
            s = self.svc.state()
            pid = a.get("id")
            if pid:
                return views.parameter_detail(s, str(pid))
            return [views.param_row(p, s) for p in s.params.values()]
        if name == "release_readiness":
            variant = a.get("variant")
            v = str(variant) if variant else None
            s = self.svc.state_for(v)
            pre = self.svc.issue_precheck(v, state=s)
            return views.readiness(s, pre)
        raise DatumError(f"unknown or disallowed tool {name!r}")

    def _validate_tool_args(self, name: str, args: dict[str, Any]) -> None:
        """Validate *args* against the declared inputSchema for tool *name*."""
        tool = next((t for t in TOOLS if t["name"] == name), None)
        if tool is None:
            return
        schema = tool.get("inputSchema", {})
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in args:
                if key not in props:
                    raise DatumError(f"unknown argument {key!r} for tool {name!r}")
        for key, value in args.items():
            if key not in props:
                continue
            expected = props[key].get("type")
            if expected == "boolean" and not isinstance(value, bool):
                raise DatumError(f"argument {key!r} must be a boolean, got {type(value).__name__}")
            elif expected == "string" and not isinstance(value, str):
                raise DatumError(f"argument {key!r} must be a string, got {type(value).__name__}")
            elif expected == "object" and not isinstance(value, dict):
                raise DatumError(f"argument {key!r} must be an object, got {type(value).__name__}")
            elif expected == "array" and not isinstance(value, list):
                raise DatumError(f"argument {key!r} must be an array, got {type(value).__name__}")

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        method = req.get("method")
        rid = req.get("id")
        params = req.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        if method == "notifications/cancelled":
            cancel_id = params.get("requestId")
            if cancel_id is not None:
                self._cancelled.add(cancel_id)
            return None
        if method == "notifications/initialized" or (rid is None and isinstance(method, str) and method.startswith("notifications/")):
            return None
        if method == "initialize":
            return {"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "datum", "version": __version__},
            }}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": rid, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
        if method == "tools/call":
            tname = params.get("name", "")
            targs = params.get("arguments") or {}
            try:
                self._validate_tool_args(tname, targs)
            except DatumError as e:
                return {"jsonrpc": "2.0", "id": rid, "result": {
                    "content": [{"type": "text", "text": str(e)}],
                    "isError": True,
                }}
            try:
                payload = self.call_tool(tname, targs)
                return {"jsonrpc": "2.0", "id": rid, "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, default=str)}],
                    "isError": False,
                }}
            except DatumError as e:
                return {"jsonrpc": "2.0", "id": rid, "result": {
                    "content": [{"type": "text", "text": str(e)}],
                    "isError": True,
                }}
            except Exception as e:  # noqa: BLE001 - REM-DAT-0148: never let a tool blow up the session
                return {"jsonrpc": "2.0", "id": rid, "result": {
                    "content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}],
                    "isError": True,
                }}
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve_stdio(root: Path | str | None = None, actor: Actor | None = None,
                stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    """Run the newline-delimited JSON-RPC stdio MCP server loop."""
    inp = stdin or sys.stdin
    out = stdout or sys.stdout
    server = DatumMCPServer(root=root, actor=actor)
    for raw in inp:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            resp: dict[str, Any] | None = {"jsonrpc": "2.0", "id": None,
                                            "error": {"code": -32700, "message": f"Parse error: {e}"}}
        else:
            if not isinstance(msg, dict):
                resp = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32600, "message": "Invalid Request"}}
            else:
                try:
                    resp = server.handle_request(msg)
                except Exception as e:  # noqa: BLE001 - REM-DAT-0148: one bad message must not kill the session
                    resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                            "error": {"code": -32603,
                                      "message": f"Internal error: {type(e).__name__}: {e}"}}
        if resp is not None:
            try:
                out.write(json.dumps(resp, default=str) + "\n")
                out.flush()
            except (BrokenPipeError, KeyboardInterrupt):
                return 0
    return 0
