"""Tests for the zero-dependency JSON-RPC stdio MCP server (`datum mcp`)."""
import io
import json

from datum.mcp import TOOLS, DatumMCPServer, serve_stdio
from datum.model import Actor

from conftest import PERSON, record_all


def test_mcp_initialize_and_tool_list(chain):
    record_all(chain)
    srv = DatumMCPServer(chain.root, actor=Actor(kind="agent", name="bot", model="m1"))
    init = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "datum"
    listed = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in listed["result"]["tools"]}
    assert names == {t["name"] for t in TOOLS}
    # Human-only actions are never exposed as MCP tools
    assert not (names & {"approve_decision", "reject_decision", "freeze_issue", "issue"})
    assert srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_mcp_tools_end_to_end(chain):
    record_all(chain)
    chain.issue("A.1", PERSON)
    srv = DatumMCPServer(chain.root, actor=Actor(kind="agent", name="bot", model="m1"))

    def call(name, args=None):
        resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": args or {}}})
        assert resp["result"]["isError"] is False, resp
        return json.loads(resp["result"]["content"][0]["text"])

    p = call("get_parameter", {"id": "a"})
    assert p["id"] == "a" and p["value"] == 1.0
    r1 = call("check_requirement", {"id": "R1"})
    assert r1["status"] == "pass" and r1["what_turns_green"] and r1["chain"][0]["issues"] == ["A.1"]

    # Propose a decision as agent; it stays proposed (cannot approve via MCP)
    dec = call("propose_decision", {"title": "Increase a", "set_values": {"a": 2.0}, "evidence": ["R1"]})
    assert dec["status"] == "proposed" and dec["proposed_by"]["kind"] == "agent"

    # Change input via service, then verify what_is_stale + claim_rerun + record_run
    chain.set_parameter("a", 2.0, PERSON, note="test")
    st = call("what_is_stale")
    assert st["affected_requirements"] == ["R1", "R2"] and [x["name"] for x in st["plan"]] == ["A", "B", "C"]
    plan = call("claim_rerun", {"execute": False})
    assert plan["dry_run"] is True and [x["name"] for x in plan["plan"]] == ["A", "B", "C"]

    rec = call("record_run", {"analysis": "A", "inputs": {"a": 2.0, "b": 2.0}, "outputs": {"x": 4.0},
                              "files": {"data/in.txt": chain.state().analysis_states["A"].checks[2].current}})
    assert rec["status"] == "ok" and rec["run"]["actor"]["kind"] == "agent"

    # Disallowed/unknown tool returns clean MCP tool error
    bad = srv.handle_request({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                              "params": {"name": "approve_decision", "arguments": {"id": "D-0001"}}})
    assert bad["result"]["isError"] is True


def test_mcp_stdio_roundtrip(chain):
    record_all(chain)
    inp = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                      "params": {"name": "check_requirement", "arguments": {}}}) + "\n"
        + "not json\n"
    )
    out = io.StringIO()
    assert serve_stdio(chain.root, stdin=inp, stdout=out) == 0
    lines = [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]
    assert len(lines) == 3
    assert lines[0]["result"] == {}
    assert json.loads(lines[1]["result"]["content"][0]["text"])["counts"]["pass"] == 2
    assert lines[2]["error"]["code"] == -32700
