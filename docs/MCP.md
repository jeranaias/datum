# MCP Server (`datum mcp`)

Datum ships a zero-dependency stdio JSON-RPC 2.0 [Model Context Protocol](https://modelcontextprotocol.io/) server (`src/datum/mcp.py`, protocol version `2024-11-05`) built directly over `datum.service.Datum`.

## Starting the server

```sh
datum -C /path/to/project --actor agent:design-bot:model-name mcp
```

If `--actor` is omitted, `datum mcp` defaults to `agent:mcp-agent:mcp`. Every run or decision proposal written through MCP is tagged with that agent actor so the audit trail stays explicit.

### Client configuration example

```json
{
  "mcpServers": {
    "datum": {
      "command": "datum",
      "args": ["-C", "/path/to/your-project", "--actor", "agent:design-bot:v1", "mcp"]
    }
  }
}
```

## Available tools

| Tool | Read / Write | What it does |
|---|---|---|
| `what_is_stale` | Read | Returns the stale matrix, exact changed inputs/files, affected requirements, topological re-run plan, and dashboard status sentence |
| `claim_rerun` | Read / Write | Returns the dependency-ordered re-run plan. Dry run by default (`execute: false`); executes stale analyses when `execute: true` and `runner.allow_agent_runs` is enabled |
| `record_run` | Write | Records an analysis run stanza (`analysis`, `outputs`, optional `inputs`, `files`, `failures`, `notes`) under the agent actor |
| `propose_decision` | Write | Proposes a design change (`title`, optional `change`, `rationale`, `evidence`, `affects`, `set_values`) for a person to review |
| `check_requirement` | Read | Returns one requirement (`id`) or all requirements with value, slack, what turns each green, failing checks, and 4-stage evidence chain |
| `get_parameter` | Read | Returns one parameter (`id`) or the full register with unit, owner, tolerance, history, and consumers |
| `release_readiness` | Read | Returns the 4-pillar release readiness payload (`aircraft`, `model`, `drawings`, `build`), blockers, what turns each requirement green, and audited waivers (`variant` optional) |

## Intentionally excluded (human-only)

Approving or rejecting decisions, freezing issues, signing audited waivers, and confirming or editing requirement thresholds are **not exposed as MCP tools**. Calling any unknown or disallowed tool name (such as `issue`, `waive`, `freeze_issue`, `approve_decision`, or `reject_decision`) returns an MCP tool error (`isError: true`). The same human-only boundary is enforced in `datum.service.Datum`, the CLI, and the HTTP API.
