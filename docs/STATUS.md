# Status

What works today, what has been measured and how, and what has not been proven yet.

## Not proven yet

Read this first if you are evaluating Datum for a real hardware programme.

- **No large multi-team production programme has run on Datum yet.** The repository example (`examples/delta_uav/`) is a fictional 4-pillar delta UAV with 9 scripted analyses, 12 requirements, and 31 runs. Real hardware teams with hundreds of parameters, CAD assemblies, and external solvers should pilot on one subsystem first.
- **Local single-host mode only.** `datum serve` binds to `127.0.0.1` with actor identity taken from `X-Datum-Actor` (no built-in SSO, RBAC, or multi-writer distributed locking). Running Datum for a shared team requires placing it behind an authenticating reverse proxy and synchronizing `.datum/` through git.
- **Importers target documented schemas.** The built-in verification importers (`model_physics`, `drawing_review`, `ot_gates`, `ot_findings`) cover the formats verified in `tests/`; custom test-rig, FEA, or PLM exports require writing a small adapter or emitting `datum.run.json`.

## Measured baselines

| What | Result | Source |
|---|---|---|
| Python test suite (`pytest -v tests`, with built `web/dist`) | **201 / 201** passed, `0` failed, `0` skipped | `tests/` |
| Python test suite (clean offline venv, pure clone without `web/dist`) | **198** passed, **3** skipped (`test_ui_smoke.py` when `web/dist` absent), `0` failed | `tests/` |
| Python lint (`ruff check src tests examples`) | `0` errors | `pyproject.toml` |
| Frontend static checks (`npm run typecheck` + `npm run build` + `npm run build:demo`) | `0` TypeScript errors; production and static read-only demo bundles clean | `web/` |
| Clean-venv quickstart & CLI smoke (`demo.py`, `seed.py`, `status`, `stale`, `issue precheck`, `decide show`, `migrate --dry-run`, `init`, `mcp`) | All exit codes verified (`0`, expected `2` on `stale`, expected `3` on blocked `issue precheck`; `7` MCP tools returned) | `examples/delta_uav/` |
| Fictional 4-pillar demo dataset (`examples/delta_uav/seed.py`) | `4` pillars, `9` analyses (`5` current, `4` stale), `12` requirements, `31` runs, `3` decisions, `2` frozen issues (`A.1`, `A.2`), `2` variants | `examples/delta_uav/seed.py` |
| Human-only governance boundary (`agent:*` blocked from approve/reject/issue/waive/threshold) | Enforced in `datum.service.Datum`, HTTP `403`, and excluded from MCP tool list | `tests/test_api.py`, `tests/test_v2_gating.py`, `tests/test_mcp.py` |

## By area

| Area | State |
|---|---|
| Plain-file store & schema (`datum.store`, `datum.model`) | YAML & JSON under `.datum/`, schema v1/v2 compatible, zero-loss `datum migrate` with SHA-256 record checks, rebuildable `.datum/index.sqlite` |
| Staleness engine (`datum.engine`, `datum.expr`) | Pure-function scalar/vector/text tolerance checks, SHA-256 input file & `files_glob` hashing, millisecond timestamp order, topological upstream propagation, baselines, unverified history, safe AST arithmetic evaluator |
| Runner & workflow (`datum.service`, `datum.cli`) | Dependency-ordered `datum rerun --stale [--domain PILLAR]`, reader-only collector refresh, `tolerate_exit_codes`, atomic `datum decide approve`, `datum decide show`, `datum issue precheck` with hard-gate summary |
| Verification pillars & waivers (`datum.service`, `datum.model`) | 4 default pillars (or custom domains), non-waivable hard gates (`waivable: false`), evidence-file staleness, immutable SHA-256 audited waivers (`.datum/waivers/W-xxxx.json`) |
| Adapters & importers (`datum.adapters`) | 5 basic adapters (`json`, `csv`, `excel`, `openfoam`, `keyvalue`) + 4 rich verification importers (`model_physics`, `drawing_review`, `ot_gates` strictly read-only `mode=ro`, `ot_findings`) |
| Web UI & read-only demo (`datum.api`, `web/`) | 11-page local React/TypeScript SPA (zero external CDNs, light/dark themes), focus-trapped Evidence Drawer, React Flow dependency graph, live ripple simulator, and static read-only browser demo (`npm run build:demo`) |
| Evidence Pack & Reports (`datum.pack`, `datum.report`) | Deterministic offline A4 Issue Evidence Pack HTML/PDF (`datum issue pack`) and single-file static report (`datum report`) |
| MCP server (`datum.mcp`) | Zero-dependency stdio JSON-RPC 2.0 server (`datum mcp`) exposing 7 agent-safe tools; approval, freezing, waivers, and threshold edits deliberately excluded |

## Planned

| What | Notes |
|---|---|
| Direct issue-to-manufacturing hand-off package for OpenTraveler | Export parts, materials, revisions, and make/buy metadata straight from a frozen Datum issue |
| Additional domain packs & adapters | FEA margin summaries, CAD mass-property exports, and test-rig telemetry logs |
| Sensitivity sweeps & trade-space explorers | Multi-run parameter sweeps and Pareto exploration over recorded runs |
| Team auth guide & multi-reviewer sign-off rules | Reverse-proxy auth templates and optional multi-approver release policies |
