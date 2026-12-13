"""Adversarial reproducer tests for MCP server security and correctness issues.

Each test class targets a specific finding in src/datum/mcp.py and asserts
the expected safe behavior.  Tests FAIL on the current buggy code and PASS
after the fix is applied.
"""
from __future__ import annotations

import io
import json
import os
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import yaml

from datum.mcp import DatumMCPServer, TOOLS, serve_stdio
from datum.model import Actor
from datum.service import Datum
from datum.store import DatumError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_project(root: Path, name: str = "test-proj") -> Path:
    """Create a minimal valid Datum project under *root*."""
    d = root / ".datum"
    d.mkdir(parents=True, exist_ok=True)
    project = {"schema_version": 2, "name": name, "description": "", "variants": ["baseline"],
               "active_variant": "baseline"}
    (d / "project.yaml").write_text(yaml.safe_dump(project, sort_keys=False), encoding="utf-8")
    for fname in ("parameters.yaml", "analyses.yaml", "requirements.yaml"):
        (d / fname).write_text("[]\n", encoding="utf-8")
    for sub in ("runs", "decisions", "evidence", "issues", "waivers"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return root


def _make_server(root: Path, actor: Actor | None = None) -> DatumMCPServer:
    return DatumMCPServer(root=root, actor=actor)


def _rpc(server: DatumMCPServer, method: str, params: dict[str, Any] | None = None,
         rid: Any = 1) -> dict[str, Any] | None:
    req: dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        req["params"] = params
    return server.handle_request(req)


def _tool_call(server: DatumMCPServer, name: str, arguments: dict[str, Any] | None = None,
               rid: Any = 1) -> dict[str, Any]:
    resp = _rpc(server, "tools/call", {"name": name, "arguments": arguments or {}}, rid=rid)
    assert resp is not None
    return resp


def _tool_result(resp: dict[str, Any]) -> dict[str, Any]:
    """Extract the parsed JSON payload from a successful tools/call response."""
    content = resp["result"]["content"]
    assert len(content) > 0
    return json.loads(content[0]["text"])


# =========================================================================
# REM-DAT-0153: MCP channel must not allow person-attributed provenance
# =========================================================================

class TestMCPRejectsPersonActor:
    """The MCP server must refuse or override actors whose kind is 'person'.

    A remote MCP client should never be able to stamp runs or decisions with
    person provenance; the governance boundary requires agent-only actors on
    the MCP channel.
    """

    def test_person_actor_is_rejected_or_overridden(self, tmp_path: Path) -> None:
        """Constructing the server with a person actor must raise or coerce to agent."""
        _minimal_project(tmp_path)
        person = Actor(kind="person", name="alice")

        # The server must either refuse the person actor outright or silently
        # coerce it to an agent actor.
        try:
            server = DatumMCPServer(root=tmp_path, actor=person)
        except (DatumError, ValueError, TypeError):
            return  # acceptable: server refused the person actor

        # If construction succeeded, the actor must have been coerced to agent.
        assert server.actor.kind == "agent", (
            f"MCP server accepted a person actor (kind={server.actor.kind!r}); "
            "expected rejection or coercion to 'agent'"
        )

    def test_record_run_via_mcp_cannot_stamp_person(self, tmp_path: Path) -> None:
        """Even if a person actor sneaks in, record_run must not produce person provenance."""
        _minimal_project(tmp_path)
        # Add an analysis so record_run has something to target.
        analyses = [{"name": "noop", "command": None, "consumes": [], "produces": [],
                      "files": [], "artefacts": []}]
        (tmp_path / ".datum" / "analyses.yaml").write_text(
            yaml.safe_dump(analyses, sort_keys=False), encoding="utf-8"
        )

        person = Actor(kind="person", name="alice")
        server = DatumMCPServer(root=tmp_path, actor=person)

        # If the server didn't reject the person actor at init, it must
        # still refuse to stamp person provenance on a run.
        if server.actor.kind == "person":
            pytest.fail(
                "MCP server accepted a person actor; record_run would stamp "
                "person provenance, violating the governance boundary"
            )

        # Verify the actor is agent after any coercion.
        assert server.actor.kind == "agent"


# =========================================================================
# REM-DAT-0150: claim_rerun execute=true needs a gate beyond client boolean
# =========================================================================

class TestClaimRerunRequiresGate:
    """claim_rerun with execute=true must require an explicit opt-in gate.

    A client-supplied boolean alone must not grant unattended shell execution.
    """

    def test_execute_true_requires_explicit_opt_in(self, tmp_path: Path) -> None:
        """execute=true without a server-side gate must be refused."""
        _minimal_project(tmp_path)
        server = _make_server(tmp_path)

        # Attempt a dry run first — should succeed.
        resp = _tool_call(server, "claim_rerun", {"execute": False})
        assert resp["result"]["isError"] is False

        # Now attempt execute=true.  Without a gate (CLI flag, token, etc.)
        # the server must refuse rather than blindly running shell commands.
        resp = _tool_call(server, "claim_rerun", {"execute": True})
        if resp["result"]["isError"]:
            # Acceptable: the server refused the unguarded execute request.
            return

        # If it didn't error, verify that some gate was checked (e.g. the
        # server has an allowlist or the actor was verified).  On the buggy
        # code, execute=true simply runs without any gate.
        payload = _tool_result(resp)
        # The buggy code returns {"dry_run": False, "runs": [...]} with no
        # gate check.  After the fix, either an error is raised or a gate
        # token/flag is required.
        assert False, (
            "claim_rerun execute=true succeeded without any server-side gate; "
            "expected refusal or gate enforcement"
        )


# =========================================================================
# REM-DAT-0152: record_run files handling — top-level vs inputs nesting
# =========================================================================

class TestRecordRunFilesHandling:
    """record_run must place 'files' at the stanza top level, not nest in inputs.

    The declared schema has top-level 'files', but the buggy code re-nests
    them into inputs['files'], causing staleness checks to miss them.
    """

    def test_files_are_not_nested_under_inputs(self, tmp_path: Path) -> None:
        """Top-level 'files' in record_run arguments must stay at stanza top level."""
        _minimal_project(tmp_path)
        analyses = [{"name": "noop", "command": None, "consumes": [], "produces": ["x"],
                      "files": [], "artefacts": []}]
        (tmp_path / ".datum" / "analyses.yaml").write_text(
            yaml.safe_dump(analyses, sort_keys=False), encoding="utf-8"
        )
        params = [{"id": "x", "owner": "noop", "value": None}]
        (tmp_path / ".datum" / "parameters.yaml").write_text(
            yaml.safe_dump(params, sort_keys=False), encoding="utf-8"
        )

        server = _make_server(tmp_path)
        resp = _tool_call(server, "record_run", {
            "analysis": "noop",
            "outputs": {"x": 42},
            "files": {"data/input.csv": "abc123def456"},
        })
        assert resp["result"]["isError"] is False

        # Inspect the recorded run to see where files ended up.
        svc = Datum(tmp_path)
        runs = svc.store.load_runs()
        assert len(runs) >= 1
        run = runs[-1]

        # The run's top-level files dict should contain the declared file.
        # In the buggy code, files are nested inside inputs['files'] and the
        # top-level run.files is empty.
        assert "data/input.csv" in run.files, (
            f"Declared top-level 'files' were not preserved in run.files; "
            f"run.files={run.files}, run.inputs={run.inputs}"
        )


# =========================================================================
# REM-DAT-0154: release_readiness computes state twice
# =========================================================================

class TestReleaseReadinessSingleSnapshot:
    """release_readiness must compute project state once, not twice.

    Calling state_for(v) and issue_precheck(v) separately doubles I/O and
    can produce inconsistent snapshots if files change between calls.
    """

    def test_state_computed_once(self, tmp_path: Path) -> None:
        """The readiness call must use a single state snapshot."""
        _minimal_project(tmp_path)
        server = _make_server(tmp_path)

        call_count = 0
        original_state_for = server.svc.state_for

        def counting_state_for(variant: str | None = None) -> Any:
            nonlocal call_count
            call_count += 1
            return original_state_for(variant)

        with patch.object(server.svc, "state_for", side_effect=counting_state_for):
            resp = _tool_call(server, "release_readiness", {})
            assert resp["result"]["isError"] is False

        # The buggy code calls state_for once (line 175) and issue_precheck
        # (line 176) which internally calls state_for again — total 2 calls.
        # After the fix, state_for should be called exactly once.
        assert call_count == 1, (
            f"release_readiness computed state {call_count} times; "
            "expected exactly 1 (single snapshot)"
        )


# =========================================================================
# REM-DAT-0151: inputSchema not enforced on arguments
# =========================================================================

class TestInputSchemaEnforcement:
    """Declared inputSchema types and additionalProperties must be enforced.

    The buggy code passes arguments raw to call_tool without validation,
    allowing type confusion and unknown keys.
    """

    def test_unknown_keys_rejected(self, tmp_path: Path) -> None:
        """additionalProperties:false must reject unknown argument keys."""
        _minimal_project(tmp_path)
        server = _make_server(tmp_path)

        # get_parameter has additionalProperties:false and only allows 'id'.
        resp = _tool_call(server, "get_parameter", {"id": "x", "bogus_key": "injected"})

        # After the fix, unknown keys should be rejected.
        assert resp["result"]["isError"] is True, (
            "Unknown argument key 'bogus_key' was silently accepted despite "
            "additionalProperties:false in the declared inputSchema"
        )

    def test_wrong_type_for_boolean_rejected(self, tmp_path: Path) -> None:
        """A string where a boolean is expected must be rejected."""
        _minimal_project(tmp_path)
        server = _make_server(tmp_path)

        # claim_rerun declares execute as boolean; pass a string instead.
        resp = _tool_call(server, "claim_rerun", {"execute": "not-a-boolean"})

        # After the fix, type mismatches should be caught.
        # The buggy code does bool("not-a-boolean") which is True (truthy string).
        if not resp["result"]["isError"]:
            payload = _tool_result(resp)
            # If it didn't error, check that the boolean wasn't silently coerced.
            # bool("false") == True in Python — a classic type-confusion bug.
            assert False, (
                "String 'not-a-boolean' was accepted where boolean was declared; "
                "type coercion from string to bool is unsafe"
            )

    def test_wrong_type_for_object_rejected(self, tmp_path: Path) -> None:
        """A string where an object is expected must be rejected."""
        _minimal_project(tmp_path)
        analyses = [{"name": "noop", "command": None, "consumes": [], "produces": ["x"],
                      "files": [], "artefacts": []}]
        (tmp_path / ".datum" / "analyses.yaml").write_text(
            yaml.safe_dump(analyses, sort_keys=False), encoding="utf-8"
        )
        params = [{"id": "x", "owner": "noop", "value": None}]
        (tmp_path / ".datum" / "parameters.yaml").write_text(
            yaml.safe_dump(params, sort_keys=False), encoding="utf-8"
        )

        server = _make_server(tmp_path)

        # record_run declares outputs as object; pass a string.
        resp = _tool_call(server, "record_run", {
            "analysis": "noop",
            "outputs": "this-should-be-an-object",
        })

        assert resp["result"]["isError"] is True, (
            "String passed where object was declared for 'outputs'; "
            "type validation is missing"
        )


# =========================================================================
# REM-DAT-0155: No BrokenPipe handling; notifications/cancelled dropped
# =========================================================================

class TestServeStdioResilience:
    """serve_stdio must handle BrokenPipeError and KeyboardInterrupt gracefully.

    The buggy code lets BrokenPipeError propagate and silently drops
    notifications/cancelled, preventing cooperative cancellation.
    """

    def test_broken_pipe_exits_cleanly(self, tmp_path: Path) -> None:
        """A BrokenPipeError on output must not crash the server."""
        _minimal_project(tmp_path)

        # Create a stdout mock that raises BrokenPipeError on write.
        broken_stdout = MagicMock(spec=io.TextIOBase)
        broken_stdout.write.side_effect = BrokenPipeError("client disconnected")
        broken_stdout.flush.side_effect = BrokenPipeError("client disconnected")

        # Provide one valid request so the loop runs at least once.
        init_req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {}}) + "\n"
        broken_stdin = io.StringIO(init_req)

        # The server must catch BrokenPipeError and return cleanly (exit 0).
        rc = serve_stdio(root=tmp_path, stdin=broken_stdin, stdout=broken_stdout)
        assert rc == 0, f"serve_stdio returned {rc} after BrokenPipeError; expected 0"

    def test_notifications_cancelled_is_not_silently_dropped(self, tmp_path: Path) -> None:
        """notifications/cancelled must be recognized, not blanket-dropped.

        The buggy code drops ALL notifications/* including cancelled, so a
        long-running execute=true rerun cannot be interrupted.
        """
        _minimal_project(tmp_path)
        server = DatumMCPServer(root=tmp_path)

        # Send a notifications/cancelled message.
        req = {"jsonrpc": "2.0", "method": "notifications/cancelled",
               "params": {"requestId": 42, "reason": "timeout"}}

        # The server should acknowledge or handle this notification rather
        # than silently dropping it.  After the fix, the server should either
        # return a response or set a cancellation flag.
        resp = server.handle_request(req)

        # Check that the server has some mechanism to track cancellation.
        # On the buggy code, handle_request returns None for all notifications.
        # After the fix, it should either:
        #   (a) return a response acknowledging the cancellation, or
        #   (b) set an internal cancellation flag that can be queried.
        has_cancellation_support = (
            resp is not None  # server responded to the notification
            or hasattr(server, "cancelled_requests")  # server tracks cancelled request ids
            or hasattr(server, "_cancelled")  # server has a cancellation flag
            or hasattr(server, "cancel")  # server has a cancel method
        )
        assert has_cancellation_support, (
            "notifications/cancelled was silently dropped; the server has no "
            "mechanism to support cooperative cancellation of in-flight requests"
        )
