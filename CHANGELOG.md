# Changelog

All notable changes to Datum are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Zero-loss v1 -> v2 migration (`Datum.migrate_v2`, `datum migrate`):** idempotent upgrade adding verification domains, `IssuePolicy`, domain tagging on untagged analyses/requirements, `.datum/waivers/`, SQLite index rebuild, `--dry-run`, `--json`, and automatic pre/post SHA-256 verification of every immutable record.
- **Workflow improvements (`rerun --stale`, `decide show/approve`):** collector-only analysis refresh (`command=None, reader!=None`) in `Datum.rerun()`, `--domain` pillar filtering in topological dependency order, `datum decide show [--json]`, atomic pre-validation in `Datum.approve()`, and `affected_requirements` chips in the Decisions UI.
- **GitHub Actions CI & Pages workflows (`.github/workflows/ci.yml`, `.github/workflows/pages.yml`):** automated `ruff`, multi-OS Python `3.11`/`3.12`/`3.13` `pytest` + quickstart smoke matrix, Node 22 `web` build + `build:demo` + UI smoke tests, and reproducible static site deployment.
- **Project site & read-only interactive browser demo (`site/`, `web/`):** matched drafting-sheet GitHub Pages site paired with [OpenTraveler](https://github.com/jeranaias/opentraveler), plus a static read-only demo bundle generated directly from `examples/delta_uav/seed.py` via FastAPI `TestClient`.
- **Community & release governance:** `CODE_OF_CONDUCT.md`, `.github/ISSUE_TEMPLATE/*`, `.github/PULL_REQUEST_TEMPLATE.md`, `docs/STATUS.md`, and `docs/RELEASE_NOTES.md`.

### Changed
- Fixed readiness board and `datum issue precheck` accuracy so non-blocking `warn`/`info` checks never mark a `READY` pillar red, added a waivable vs non-waivable hard-gate summary footer, snapped initial React Flow `fitView` immediately, and compacted the Freeze & Audited Waiver form layout.
- Upgraded all README UI captures to `1440x900` light/dark WebP pairs (`docs/images/*-{light,dark}.webp`, `< 400 KB`, zero metadata) plus a `1024x640` 10-screen walkthrough GIF matching the OpenTraveler + Datum visual standard.

## [0.1.0-alpha] - 2026-12-03

### Added
- Plain-file `.datum/` store (YAML & JSON), strict Pydantic v2 models (`Project`, `Parameter`, `Analysis`, `Run`, `Failure`, `Requirement`, `Evidence`, `Decision`, `Waiver`, `Issue`), safe AST arithmetic expression evaluator (`src/datum/expr.py`), and rebuildable SQLite index (`datum index`).
- Pure-function staleness engine (`src/datum/engine.py`): scalar, vector, and normalized-text parameter tolerances, input-file and `files_glob` SHA-256 hashing, millisecond artefact timestamp order, topological upstream propagation, reference baselines, and unverified history handling.
- 4-pillar release gating (`Aircraft`, `Software & model`, `Drawings`, `Build & manufacturing`, or custom domains), non-waivable hard gates (`waivable: false`), immutable SHA-256 audited waivers (`.datum/waivers/W-xxxx.json`), and human-only approval/freeze boundaries enforced across CLI, HTTP API (`403`), and MCP.
- Five basic output adapters (`json`, `csv`, `excel`, `openfoam`, `keyvalue`) and four rich verification importers (`model_physics`, `drawing_review`, `ot_gates` strictly read-only `mode=ro`, `ot_findings`).
- 11-page local React/TypeScript web UI (`datum serve`, zero external CDNs), deterministic offline A4 Issue Evidence Pack (`datum issue pack`), single-file HTML report (`datum report`), zero-dependency stdio JSON-RPC 2.0 MCP server (`datum mcp`, 7 agent-safe tools), and fictional 4-pillar `examples/delta_uav/` demo (`demo.py` and `seed.py`).
