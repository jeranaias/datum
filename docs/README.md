# Datum Documentation

All documentation for Datum lives here. Every guide describes implemented behaviour on the current tree and uses the fictional [`examples/delta_uav`](../examples/delta_uav/README.md) project.

## Guides

| Document | What it covers |
|---|---|
| [Quickstart](QUICKSTART.md) | Clean virtual-environment install, running the scripted demo, starting a new `.datum/` project, launching the local web UI, and the complete CLI & HTTP API reference |
| [Core concepts](CONCEPTS.md) | How Datum models parameters, runs, provenance, staleness propagation, requirements, verification evidence, decisions, 4-pillar release gating, and audited waivers |
| [Architecture](ARCHITECTURE.md) | Repository layout, plain-file storage, pure-function staleness engine, service layer, adapters and verification importers, web UI, and test suite |
| [MCP server](MCP.md) | Running `datum mcp` for AI agents over stdio JSON-RPC 2.0, the seven agent-safe tools, and what stays human-only |
| [Media & screenshots](images/README.md) | How the screenshots and walkthrough GIF under `docs/images/` are captured from the synthetic demo project with zero mock-ups |

## Examples & Governance

| File | Purpose |
|---|---|
| [Example delta UAV](../examples/delta_uav/README.md) | Runnable fictional project exercising all 4 verification pillars, 9 analyses, 12 requirements, `demo.py`, and `seed.py` |
| [Contributing](../CONTRIBUTING.md) | Development setup, rules of the road, test/lint/build checks, clean-room licensing, and pull request conventions |
| [Security](../SECURITY.md) | Private vulnerability reporting and local-execution security model |
| [License](../LICENSE) & [Notice](../NOTICE) | Apache License 2.0 terms and attribution notice |
| [Third-party notices](../THIRD_PARTY_NOTICES.md) | Complete list of direct Python and JavaScript dependencies and their permissive licenses |
