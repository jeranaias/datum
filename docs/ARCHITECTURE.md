# Architecture

Datum is designed around one invariant: **the plain files under `.datum/` are the source of truth.** Every interface — CLI, HTTP API, web UI, static report, Evidence Pack, and MCP server — is a thin shell over the same UI-independent service layer (`datum.service.Datum`) and pure-function evaluation engine (`datum.engine`).

## Repository layout

| Path | Responsibility |
|---|---|
| `src/datum/__init__.py` | Minimal top-level export (`inputs`, `record`, `__version__`) so analysis scripts can `import datum` cheaply |
| `src/datum/model.py` | Strict Pydantic v2 models (`Project`, `DomainSpec`, `IssuePolicy`, `Parameter`, `Analysis`, `Run`, `Failure`, `Requirement`, `Evidence`, `Decision`, `Waiver`, `Issue`) |
| `src/datum/store.py` | Plain-file YAML/JSON persistence under `.datum/`, atomic writes, SHA-256 hashing, glob expansion, domain exceptions (`DatumError`, `HumanOnly`, `NotFound`) |
| `src/datum/expr.py` | Safe AST arithmetic parser (`+ - * / ** abs min max`) for requirement expressions — never `eval` |
| `src/datum/engine.py` | Pure functions: topological ordering, staleness checks (`param`, `file`, `order`, `upstream`, `baseline`, `unverified`), requirement evaluation, and evidence-file hash checks |
| `src/datum/service.py` | UI-independent `Datum` service: parameter edits, low-priority subprocess runner, `record`/`collect`/`import_verification`, decisions, 4-pillar `issue_precheck`, `issue` freeze + audited `Waiver` creation, `import_issue`, `pack`, `report` |
| `src/datum/helper.py` | `datum.inputs()` and `datum.record()` helpers for Python analysis scripts |
| `src/datum/adapters/` | Output readers and rich verification importers (see table below) |
| `src/datum/cli.py` | Typer CLI shell over `Datum` |
| `src/datum/api/app.py` | FastAPI app serving `/api/*` and built SPA assets from `web/dist/` |
| `src/datum/api/views.py` | JSON serializers for readiness, graph, requirements, runs, waivers, issues, and trade views |
| `src/datum/api/work.py` | Human-language work queue, pillar summaries, "what turns it green" guidance, and ripple story |
| `src/datum/mcp.py` | Zero-dependency stdio JSON-RPC 2.0 MCP server (`datum mcp`) |
| `src/datum/pack.py` | Deterministic, offline A4 HTML/PDF Issue Evidence Pack generator |
| `src/datum/report.py` | Static single-file HTML project report generator |
| `src/datum/index.py` | Optional rebuildable SQLite index (`.datum/index.sqlite`) covering parameters, runs, requirements, evidence, decisions, waivers, and issues |
| `web/src/` | React 18 + Vite + TypeScript SPA (`pages/`, `components/`, `api.ts`, `router.tsx`, `human.tsx`, `styles.css`); shares theme tokens with OpenTraveler; zero external CDN assets |
| `examples/delta_uav/` | Fictional 4-pillar UAV project, `demo.py` walkthrough, and deterministic `seed.py` generator |

## Adapters and verification importers

All adapters live under `src/datum/adapters/`. Basic adapters implement `read(path, selector, **options)`. Rich verification importers additionally implement `import_data(store, source, mapping, options, analysis) -> ImportedPayload` returning structured `outputs`, hashed `files`, and worst-first `failures`.

| Name | Module | Kind | Formats & key behaviour |
|---|---|---|---|
| `json` | `jsonpath.py` | Adapter | Dotted path with list indexes (`results.cases[0].cd`) |
| `csv` | `csvcol.py` | Adapter | Column extraction with `row`, `where: "col=val"`, and `agg: mean/min/max/sum/first/last` |
| `excel` | `excel.py` | Adapter | Defined names via `openpyxl` (reads cached values) |
| `openfoam` | `openfoam.py` | Adapter | `forceCoeffs` columns averaged over `last_n` iterations (default `100`) |
| `keyvalue` | `keyvalue.py` | Adapter | `key = value` or `key: value` log lines (`occurrence: first/last`) |
| `model_physics` | `model_physics.py` | Importer + Adapter | Auto-detects `physics_check_v1`, `openloop_verify`, `model_check`, and `doublet` JSON suites |
| `drawing_review` | `drawing_review.py` | Importer + Adapter | Automated drawing QA JSON (`records[]`, cross-checking `PASS` notes against top-level issue lists) and 8-column Markdown review tables |
| `ot_gates` | `ot_gates.py` | Importer + Adapter | OpenTraveler `ASM-01..12` assembly gates from read-only SQLite (`mode=ro`, never creating WAL/SHM sidecars) or JSON exports |
| `ot_findings` | `ot_findings.py` | Importer + Adapter | Heterogeneous shop-floor review CSVs across files, folders, or globs; handles BOM filtering and `SYSTEMIC` findings |

## On-disk `.datum/` layout

```text
.datum/
  project.yaml         schema_version (1 or 2), variants, runner policy, domains, issue policy
  parameters.yaml      register with unit, owner, tolerance, variant overrides, history
  analyses.yaml        domain, kind, command, consumes, files, files_glob, produces, reader
  requirements.yaml    domain, expression, op, threshold, margin, verification, gate, waivable
  runs/<name>/<name>-0001.json
  decisions/D-0001.json
  evidence/E-0001.json
  waivers/W-0001.json
  issues/<name>.json
  index.sqlite         optional rebuildable cache (gitignored)
  tmp/                 transient runner input/output stanzas (gitignored)
```

## Test suite map (`tests/`)

| File | Coverage |
|---|---|
| `test_model.py` | Model validation, actors, tolerances, schema compatibility |
| `test_staleness.py` | Parameter tolerances, list/text comparison, file hashes, timestamp order, upstream propagation, baselines, unverified history |
| `test_requirements.py` | Safe expressions, `param:` thresholds, margin bands, provisional thresholds, evidence |
| `test_decisions_issue.py` | Decision propose/approve/reject, human-only boundary, clean & waived issue freeze, manifest hashes |
| `test_adapters.py` | `json`, `csv`, `excel`, `openfoam`, `keyvalue` readers |
| `test_helper_runner.py` | `datum.inputs()`, `datum.record()`, runner env vars, priority/thread capping, `datum.run.json` |
| `test_cli_e2e.py`, `test_status_features.py` | End-to-end CLI workflows, exit codes, variants, imported issues, static report |
| `test_pack.py` | Deterministic Evidence Pack HTML output, offline integrity, staleness statements |
| `test_api.py`, `test_work_api.py`, `test_ui_smoke.py` | FastAPI endpoints, 403 human-only enforcement, work queue, SPA routing smoke test |
| `test_mcp.py` | MCP JSON-RPC initialization, tool calls, dry-run rerun, human-only exclusions |
| `test_v2_gating_waivers.py` | 4-pillar release gating, unverified blocking, non-waivable hard gates, immutable SHA-256 waivers, SQLite index |
| `test_v2_evidence_staleness.py` | Evidence file-hash staleness, `files_glob` add/modify/delete staleness, `tolerate_exit_codes` |
| `test_v2_adapters.py` | All four verification importers (`model_physics`, `drawing_review`, `ot_gates` read-only SQLite, `ot_findings`) |
| `test_v2_cli_mcp.py` | `datum import`, `datum evidence import`, `datum issue precheck`, `datum waivers`, `datum req --domain`, MCP `release_readiness` |
| `test_v2_api_readiness.py` | `/api/readiness`, `/api/waivers`, extended `POST /api/issues`, v2 Evidence Pack 4-pillar matrix & waiver table |
| `test_v2_e2e_example.py` | Full `examples/delta_uav` regression -> waiver -> fix -> clean issue loop, `seed.py`, and public-repo hygiene scan |
| `test_v2_migration.py` | Idempotent zero-loss v1 -> v2 migration (`Datum.migrate_v2`, `datum migrate`) and SHA-256 immutable-record verification |
| `test_v2_workflows.py` | Collector-only `rerun --stale`, `--domain` filtering, `decide show`, atomic `approve`, non-blocking `warn`/`info` pillar readiness |
