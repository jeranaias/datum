# Datum Documentation

All documentation for Datum lives here. Every guide describes implemented behaviour on the current tree and uses the fictional [`examples/delta_uav`](../examples/delta_uav/README.md) project.

## Guides

| Document | What it covers |
|---|---|
| [Quickstart](QUICKSTART.md) | Clean virtual-environment install, running the scripted demo, starting a new `.datum/` project, launching the local web UI, and the complete CLI & HTTP API reference |
| [Core concepts](CONCEPTS.md) | How Datum models parameters, runs, provenance, staleness propagation, requirements, verification evidence, decisions, 4-pillar release gating, and audited waivers |
| [Architecture](ARCHITECTURE.md) | Repository layout, plain-file storage, pure-function staleness engine, service layer, adapters and verification importers, web UI, and test suite |
| [Measured status](STATUS.md) | Verified test counts, CLI/API/UI baselines, implemented scope by area, and honest limitations |
| [MCP server](MCP.md) | Running `datum mcp` for AI agents over stdio JSON-RPC 2.0, the seven agent-safe tools, and what stays human-only |
| [Release notes (draft v0.1.0)](RELEASE_NOTES.md) | Summary of capabilities, verified metrics, quickstart, and known limitations for the upcoming `v0.1.0` release |
| [Media & screenshots](images/README.md) | Inventory of `1440x900` light/dark WebP captures and the `1024x640` walkthrough GIF generated from the synthetic demo dataset |

## Examples & Governance

| File | Purpose |
|---|---|
| [Example delta UAV](../examples/delta_uav/README.md) | Runnable fictional project exercising all 4 verification pillars, 9 analyses, 12 requirements, `demo.py`, and `seed.py` |
| [Changelog](../CHANGELOG.md) | Release and milestone history |
| [Contributing](../CONTRIBUTING.md) | Development setup, rules of the road, test/lint/build checks, clean-room licensing, and pull request conventions |
| [Code of Conduct](../CODE_OF_CONDUCT.md) | Contributor Covenant v2.1 community standards |
| [Security](../SECURITY.md) | Private vulnerability reporting and local-execution security model |
| [License](../LICENSE), [Notice](../NOTICE) & [Third-party notices](../THIRD_PARTY_NOTICES.md) | Apache License 2.0 terms, attribution notice, and permissive dependency register |
| [Companion: OpenTraveler](https://github.com/jeranaias/opentraveler) | Downstream issue-to-shop-floor routing, 2D drawings, collision-checked 3D assemblies, and ERP release tool that pairs with Datum |
