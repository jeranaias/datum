# Datum v0.1.0 Release Notes (Draft)

> **Status:** Draft ready for GitHub Releases once the `polish/graphics-ci` branch is merged to `main`.

Datum tracks a hardware design's key parameters, analysis runs, verification evidence, and engineering decisions in plain YAML and JSON files committed beside your code. Change one input and Datum flags every stale result and requirement across every verification pillar—and refuses to freeze an issue until a person verifies or explicitly waives the blockers.

## Highlights

- **4-pillar release readiness & audited waivers:** group requirements into verification pillars (`Aircraft`, `Software & model`, `Drawings`, `Build & manufacturing`, or custom domains), enforce non-waivable hard gates (`waivable: false`), and require structured, human-signed immutable waivers (`.datum/waivers/W-xxxx.json`) for any waivable blocker.
- **Pure-function staleness engine & topological runner:** detects scalar/vector/text parameter drift, SHA-256 input-file and `files_glob` changes, artefact timestamp inversion, and upstream DAG cascades; `datum rerun --stale [--domain PILLAR]` refreshes commands and collector-only adapters in dependency order.
- **Zero-loss v1 -> v2 migration (`datum migrate`):** idempotent upgrade with `--dry-run`, `--json`, and automatic pre/post SHA-256 integrity checks across all immutable JSON records.
- **11-page local web UI + read-only browser demo:** 4-pillar Release Readiness wall with focus-trapped Evidence Drawer, live ripple preview, React Flow dependency graph, Requirements register, Run Provenance, Decisions, Freeze & Audited Waiver flow, Trade Compare, and deterministic offline A4 Issue Evidence Pack (`datum issue pack`). Explore the read-only demo at [https://jeranaias.github.io/datum/demo/](https://jeranaias.github.io/datum/demo/).
- **5 output adapters + 4 verification importers + zero-dependency MCP server:** built-in `json`, `csv`, `excel`, `openfoam`, `keyvalue`, `model_physics`, `drawing_review`, `ot_gates` (read-only `mode=ro`), and `ot_findings`, plus `datum mcp` exposing 7 agent-safe tools while keeping approvals, freezes, waivers, and threshold edits strictly human-only.

## Measured Verification Baselines

- **Python test suite:** `201 / 201` passed with built `web/dist` (`198` passed + `3` UI-smoke skips in pure clone without `web/dist`), `0` failed.
- **Web UI checks:** `0` TypeScript errors (`tsc --noEmit`), production `vite build` and static read-only `build:demo` clean.
- **Lint:** `ruff check src tests examples` -> `0` errors.
- **CI matrix:** `.github/workflows/ci.yml` configured for `ubuntu-latest` + `windows-latest` × Python `3.11` / `3.12` / `3.13` + Node 22 web build & smoke tests; `.github/workflows/pages.yml` builds and deploys the matched project site + read-only demo.

## 60-Second Quickstart

```sh
git clone https://github.com/jeranaias/datum && cd datum
uv venv .venv && uv pip install -e ".[dev]"
.venv/bin/python examples/delta_uav/demo.py
```

Or explore in your browser with zero install at [https://jeranaias.github.io/datum/demo/](https://jeranaias.github.io/datum/demo/). Full walkthrough: [docs/QUICKSTART.md](QUICKSTART.md).

## Companion Tool: OpenTraveler

Datum pairs with **[OpenTraveler](https://github.com/jeranaias/opentraveler)** ([site & live demo](https://jeranaias.github.io/opentraveler/)): **Datum is design to issue; OpenTraveler is issue to shop floor.** Datum freezes hashed design configurations (`datum issue`) and ingests OpenTraveler `ASM-01..12` assembly release gates (`ot_gates`, opened strictly read-only `mode=ro`) and shop-floor review findings (`ot_findings`) into the `Build & manufacturing` verification pillar.

## Known Limitations

- Local single-host server (`datum serve` binds to `127.0.0.1` with header actor identity; place behind an authenticating reverse proxy for shared network access).
- The bundled `examples/delta_uav/` dataset is fictional; real teams should pilot on one subsystem before migrating a full programme ([docs/STATUS.md](STATUS.md)).

## Full Changelog

See [CHANGELOG.md](../CHANGELOG.md) for the complete revision history.
