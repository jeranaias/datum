"""
test_red_dat_w1_mcp.py — Reproducer for REM-DAT-0148

Bug: The stdio loop in ``serve_stdio`` (src/datum/mcp.py, lines 219-233) has no
exception guard around ``server.handle_request(msg)``.  Only ``DatumError`` is
caught inside ``handle_request`` for ``tools/call`` dispatch (line 205).  Any
other exception (``KeyError``, ``ValueError``, ``AttributeError``, etc.) raised
by ``views.*`` helpers or argument coercion escapes unguarded, aborts the
``for``-loop, and kills the entire MCP session with a traceback.

Expected safe behaviour: the stdio loop catches *all* exceptions per message,
emits a JSON-RPC 2.0 error response, and continues processing subsequent
messages.

These tests FAIL on the current buggy code (exit code 1) and PASS after the fix.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from datum.mcp import DatumMCPServer, serve_stdio


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _rpc_request(rid: int, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a minimal JSON-RPC 2.0 request envelope."""
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def _run_stdio(
    messages: list[dict[str, Any]],
    root: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Feed *messages* (as newline-delimited JSON) into ``serve_stdio`` and
    return the parsed JSON responses.

    If the server crashes mid-stream the list will be shorter than expected
    (or empty), which is exactly what we assert against.
    """
    stdin = io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n")
    stdout = io.StringIO()
    serve_stdio(root=root, stdin=stdin, stdout=stdout)
    raw = stdout.getvalue().strip()
    if not raw:
        return []
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestStdioLoopSurvivesNonDatumError:
    """The stdio loop must survive arbitrary exceptions from tool handlers
    and keep processing subsequent messages."""

    def test_keyerror_in_tool_call_does_not_kill_session(self, tmp_path: Path) -> None:
        """A KeyError raised inside ``call_tool`` (e.g. from ``views.*``) must
        produce a JSON-RPC error response, not crash the loop."""
        # First message: a valid ping that should always succeed.
        msg_ping = _rpc_request(1, "ping")
        # Second message: a tools/call that will trigger an unhandled exception.
        # We patch ``call_tool`` to raise a plain KeyError (simulating a
        # KeyError leaking from views.* or argument coercion).
        msg_tool = _rpc_request(2, "tools/call", {
            "name": "what_is_stale",
            "arguments": {},
        })
        # Third message: another ping that should still be processed.
        msg_ping2 = _rpc_request(3, "ping")

        with patch.object(DatumMCPServer, "call_tool", side_effect=KeyError("boom")):
            responses = _run_stdio([msg_ping, msg_tool, msg_ping2])

        # The server must have produced exactly 3 responses (ping, error, ping).
        assert len(responses) == 3, (
            f"Expected 3 responses but got {len(responses)}; "
            "the stdio loop likely crashed on the non-DatumError exception"
        )
        # First response is the ping result.
        assert responses[0].get("id") == 1
        assert "result" in responses[0]
        # Second response is a JSON-RPC error (not a crash).
        assert responses[1].get("id") == 2
        assert "error" in responses[1] or (
            "result" in responses[1] and responses[1]["result"].get("isError") is True
        ), (
            "Expected a JSON-RPC error or isError result for the failing tool call, "
            f"got: {responses[1]}"
        )
        # Third response is the second ping — proves the loop survived.
        assert responses[2].get("id") == 3
        assert "result" in responses[2]

    def test_valueerror_in_tool_call_does_not_kill_session(self, tmp_path: Path) -> None:
        """A ValueError raised inside ``call_tool`` must be caught and reported
        as an error response without terminating the server."""
        msg_tool = _rpc_request(1, "tools/call", {
            "name": "get_parameter",
            "arguments": {"id": "nonexistent"},
        })
        msg_ping = _rpc_request(2, "ping")

        with patch.object(DatumMCPServer, "call_tool", side_effect=ValueError("bad value")):
            responses = _run_stdio([msg_tool, msg_ping])

        assert len(responses) == 2, (
            f"Expected 2 responses but got {len(responses)}; "
            "the stdio loop likely crashed on ValueError"
        )
        # The tool call must yield an error indication.
        resp_tool = responses[0]
        assert resp_tool.get("id") == 1
        assert "error" in resp_tool or (
            "result" in resp_tool and resp_tool["result"].get("isError") is True
        ), f"Expected error for failing tool call, got: {resp_tool}"
        # The ping must still be answered.
        assert responses[1].get("id") == 2
        assert "result" in responses[1]

    def test_attributeerror_in_tool_call_does_not_kill_session(self, tmp_path: Path) -> None:
        """An AttributeError raised inside ``call_tool`` must not crash the loop."""
        msg_tool = _rpc_request(1, "tools/call", {
            "name": "check_requirement",
            "arguments": {},
        })
        msg_ping = _rpc_request(2, "ping")

        with patch.object(DatumMCPServer, "call_tool", side_effect=AttributeError("no attr")):
            responses = _run_stdio([msg_tool, msg_ping])

        assert len(responses) == 2, (
            f"Expected 2 responses but got {len(responses)}; "
            "the stdio loop likely crashed on AttributeError"
        )
        resp_tool = responses[0]
        assert resp_tool.get("id") == 1
        assert "error" in resp_tool or (
            "result" in resp_tool and resp_tool["result"].get("isError") is True
        ), f"Expected error for failing tool call, got: {resp_tool}"
        assert responses[1].get("id") == 2
        assert "result" in responses[1]

    def test_multiple_consecutive_failures_do_not_kill_session(self, tmp_path: Path) -> None:
        """Multiple consecutive non-DatumError exceptions must each produce an
        error response without aborting the loop."""
        messages = [
            _rpc_request(i, "tools/call", {"name": "what_is_stale", "arguments": {}})
            for i in range(1, 6)
        ]
        # Append a final ping to confirm the loop is still alive.
        messages.append(_rpc_request(99, "ping"))

        with patch.object(DatumMCPServer, "call_tool", side_effect=RuntimeError("fail")):
            responses = _run_stdio(messages)

        assert len(responses) == 6, (
            f"Expected 6 responses (5 errors + 1 ping) but got {len(responses)}; "
            "the stdio loop likely crashed on the first non-DatumError"
        )
        # All five tool-call responses should carry an error indication.
        for i, resp in enumerate(responses[:5], start=1):
            assert resp.get("id") == i
            assert "error" in resp or (
                "result" in resp and resp["result"].get("isError") is True
            ), f"Response {i} should be an error, got: {resp}"
        # Final ping succeeds.
        assert responses[5].get("id") == 99
        assert "result" in responses[5]

    def test_non_dict_message_does_not_kill_session(self, tmp_path: Path) -> None:
        """A JSON message that is not a dict (e.g. a bare list) must produce
        an error response without crashing the loop."""
        # We need to feed raw lines, so build stdin manually.
        lines = [
            json.dumps(_rpc_request(1, "ping")),
            json.dumps([1, 2, 3]),  # not a dict — should be handled gracefully
            json.dumps(_rpc_request(2, "ping")),
        ]
        stdin = io.StringIO("\n".join(lines) + "\n")
        stdout = io.StringIO()
        serve_stdio(root=tmp_path, stdin=stdin, stdout=stdout)

        raw = stdout.getvalue().strip()
        responses = [json.loads(line) for line in raw.splitlines() if line.strip()]

        assert len(responses) == 3, (
            f"Expected 3 responses but got {len(responses)}; "
            "the stdio loop likely crashed on the non-dict message"
        )
        # The middle response should be an error.
        assert responses[1].get("id") is None or "error" in responses[1]
        # The final ping must still be answered.
        assert responses[2].get("id") == 2
        assert "result" in responses[2]
