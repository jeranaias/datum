# Datum

Datum tracks a hardware design's key parameters, analysis runs, verification evidence, and decisions in plain files beside your code. Change one input and it flags every stale result and requirement across every verification pillar—and refuses to freeze an issue until a person verifies or waives the blockers.

[![CI](https://github.com/jeranaias/datum/actions/workflows/ci.yml/badge.svg)](https://github.com/jeranaias/datum/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Local-first: plain files](https://img.shields.io/badge/storage-plain%20YAML%20%26%20JSON-2d6a4f)

<img alt="Datum 4-pillar Release Readiness wall on the fictional Example delta UAV demo project: Aircraft (5 stale), Software & model (1 red), Drawings (1 red), and Build & manufacturing (2 red) with progress rails, margin bars, hard-gate badge, and release-gate verdict" src="docs/images/hero-readiness.png" width="900">

<sub>Release Readiness wall captured live from the fictional <a href="examples/delta_uav/README.md">Example delta UAV</a> demo dataset (<code>examples/delta_uav/seed.py</code>).</sub>

## Who it's for

Teams designing physical hardware—aircraft, vessels, vehicles, robotics, tooling, and structures—where spreadsheets, scripts, solvers, CAD drawings, and shop-floor reviews feed into one another. Instead of guessing whether last week's performance run still matches today's mass roll-up, Datum stores every input, hash, run, requirement verdict, and sign-off in readable files committed right next to your engineering code.

**Agents can run analyses and propose changes; only a person can approve decisions, freeze issues, or sign waivers.** That boundary is enforced in the service layer across the CLI, web API, and MCP server.

## Quickstart

Requires Python 3.11+ (tested on a clean virtual environment with zero network calls beyond initial package install):

```sh
git clone https://github.com/jeranaias/datum && cd datum
uv venv .venv && uv pip install -e ".[dev]"
# or with stdlib venv + pip:
# python -m venv .venv && .venv/bin/pip install -e ".[dev]"   # Windows: .venv\Scripts\pip
.venv/bin/python examples/delta_uav/demo.py                   # Windows: .venv\Scripts\python
```

`examples/delta_uav/demo.py` runs in a clean temporary copy of the fictional delta UAV (leaving the repo untouched): an agent runs all 9 analyses across 4 pillars, a person attaches proof-load test evidence and freezes Issue `A.1`, the agent proposes a heavier payload (blocked from approving it itself), the person approves, `datum stale` lights up the downstream cascade and blocks `A.2`, the agent re-runs the 4 stale analyses in topological order, and the person freezes `A.2` and writes `datum-report.html`.

### Launch the local web app (demo dataset)

Requires Node 18+ once to build `web/dist/`:

```sh
uv pip install -e ".[web]"
(cd web && npm install && npm run build)
.venv/bin/python examples/delta_uav/seed.py            # populates .demo/delta_uav (gitignored)
.venv/bin/datum -C .demo/delta_uav serve --port 8851   # open http://127.0.0.1:8851/readiness
```

### Start your own project

```sh
datum init --name "My vehicle" my_vehicle && cd my_vehicle
# declare .datum/parameters.yaml, analyses.yaml, and requirements.yaml (see examples/delta_uav/.datum/)
datum rerun --stale --yes      # run commands & collect adapters in dependency order
datum status                   # 4-pillar summary + analysis table
datum issue precheck           # exit 0 ready, exit 3 blocked
datum issue A.1                # freeze configuration A.1 (human-only)
datum migrate --dry-run        # upgrade an existing v1 project to v2 without touching history
```

<details>
<summary>Real CLI output from the seeded Example delta UAV (<code>datum stale</code> &amp; <code>datum issue precheck</code>)</summary>

```text
$ datum -C .demo/delta_uav stale
stale analysis  kind      input               detail
--------------  --------  ------------------  --------------------------------------
mass_rollup     param     propulsion_mass_kg  used 2, now 2.14 kg
cost            file      data/bom.csv        file changed since the run
cost            order     out/cost.csv        artefact is older than its input files
cost            upstream  mass_rollup         upstream analysis mass_rollup is stale
performance     upstream  mass_rollup         upstream analysis mass_rollup is stale
stability       upstream  mass_rollup         upstream analysis mass_rollup is stale

requirements with stale evidence: R1, R2, R3, R4, R5

$ datum -C .demo/delta_uav issue precheck
Example delta UAV is blocked from issuing: 4 of 4 verification pillars have red checks

pillar                 gate     pass  marg  fail  stale  unv  blockers
---------------------  -------  ----  ----  ----  -----  ---  --------
Aircraft               BLOCKED  1     0     0     5      0    9
Software & model       BLOCKED  1     0     1     0      0    1
Drawings               BLOCKED  0     0     1     0      0    1
Build & manufacturing  BLOCKED  1     0     2     0      0    2
```

</details>

Full install options, every CLI flag, and the HTTP API route table live in [docs/QUICKSTART.md](docs/QUICKSTART.md).

## Core concepts

Everything lives under `.datum/` in plain YAML and JSON files meant for git. The optional `.datum/index.sqlite` cache is rebuilt from the files on demand (`datum index`).

```mermaid
flowchart LR
  P["Parameters &<br/>Input files"] --> A["Analyses &<br/>Checks"]
  A --> R["Runs<br/>inputs + SHA-256 + outputs"]
  R --> S{"Staleness<br/>engine"}
  E["Manual / Imported<br/>Evidence"] --> Q["Requirements<br/>4 verification pillars"]
  S --> Q
  D["Decisions<br/>propose -> human approve"] --> P
  Q --> G{"Release gate<br/>& audited waivers"}
  G -- human freeze --> I["Issue +<br/>Evidence Pack"]
```

- **Requirements** (`.datum/requirements.yaml`): evaluate safe AST arithmetic expressions (`+ - * / ** abs min max`, never `eval`) against numeric limits or another parameter (`threshold: "param:max_takeoff_mass_kg"`), or verify via attached test/inspection/review evidence. Status is `pass`, `marginal` (inside the margin band), `fail`, `stale`, or `unverified`. Requirements group into verification pillars (`Aircraft`, `Software & model`, `Drawings`, `Build & manufacturing`, or custom domains) and can be marked non-waivable **hard gates** (`waivable: false`).
- **Runs** (`.datum/runs/<analysis>/<analysis>-0001.json`): immutable provenance records storing the exact input values used, input-file SHA-256 hashes, produced outputs and artefacts, actor (`person:NAME` or `agent:NAME:MODEL`), exit code, duration, captured log tail, and optional worst-first `failures[]` so red requirements name *what* failed.
- **Evidence** (`.datum/evidence/E-0001.json`): proof attached directly to test, inspection, demonstration, or review requirements (`datum evidence add` or `datum evidence import`). Backing files are SHA-256 hashed; editing or deleting a proof file immediately flips its requirement to `stale`.
- **Staleness** (`src/datum/engine.py`): pure-function checks over every analysis's latest run: parameter drift beyond `abs`/`rel` tolerance (including element-wise vectors and normalized text), input-file and `files_glob` SHA-256 changes, artefact-older-than-input timestamp order, and topological **upstream** propagation. Analyses intentionally held as a reference can be marked `baseline`; parameters first recorded after an older run show honestly as `unverified` rather than falsely stale.
- **Decisions, Issues & Audited Waivers**: agents and people can propose decisions (`D-0001.json`), but only a person can approve them or freeze a configuration (`datum issue A.2`). Freezing hashes every parameter, run, file, and verdict into a canonical `manifest_sha256` and refuses while any pillar is blocked. Hard gates cannot be bypassed; waivable blockers require an explicit human-signed immutable waiver (`.datum/waivers/W-0001.json` with reason, scope, mitigation, expiry, frozen blocker snapshot, and SHA-256).

Full formal semantics and file schemas are in [docs/CONCEPTS.md](docs/CONCEPTS.md).

## Feature tour

<img alt="Animated 10-screen walkthrough of the Datum web UI on the fictional Example delta UAV: Next Actions live ripple, 4-pillar Release Readiness, Evidence Drawer, Needs Re-run, Dependency Graph, Requirements register with thresholds, Run Provenance, Decision awaiting human approval, Release Gate and Audited Waiver form, and frozen Issue Evidence Pack" src="docs/images/demo-walkthrough.gif" width="900">

<sub>Ten-screen tour recorded directly from <code>datum serve</code> on the fictional <code>Example delta UAV</code> demo dataset (consistent 1440×900 dark-mode UI, zero mock-ups).</sub>

### 1. Four-pillar Release Readiness & Evidence Drawer

`/readiness` gathers every verification pillar onto one screen with segmented progress rails, inline margin bars, non-waivable `HARD GATE` badges, and always-visible "Turns green" guidance. Clicking any requirement opens a focus-trapped slide-over **Evidence Drawer** (`/readiness?req=M2`) showing failing checks and the vertical 4-stage Evidence Chain (`requirement -> analysis run -> input files -> issue`).

<img alt="Slide-over Evidence Drawer on requirement M2 showing failing ground-effect checks and the vertical 4-stage Evidence Chain" src="docs/images/evidence-drawer.png" width="900">

<sub>Clicking any requirement opens its Evidence Drawer with exact failing checks and hash-verified provenance back to input files.</sub>

### 2. Next actions, live ripple & dependency graph

The home dashboard (`/`), Needs re-run (`/stale`), and Graph (`/graph`) explain what changed in plain sentences and show how one edited parameter or file propagates through the DAG before you run anything.

<img alt="Next actions dashboard with 4-pillar readiness strip, live ripple hero showing Motor ESC and propeller mass changing from 2 kg to 2.14 kg, and prioritized work queue" src="docs/images/next-actions.png" width="900">

<sub>Next actions: one readiness sentence, compact 4-pillar strip, live change ripple with interactive "Try changing" preview, and prioritized work queue.</sub>

| | |
|---|---|
| ![Needs re-run: plain-language staleness causes and Plan re-run controls](docs/images/needs-rerun.png) | ![Dependency graph with Mass and CG selected, crisp node badges, and amber stale edges](docs/images/dependency-graph.png) |
| **Needs re-run (`/stale`):** plain-language causes, dry-run re-run plan, and Advanced input matrix | **Dependency graph (`/graph`):** interactive layered DAG with amber stale edges and node inspector |
| ![Requirements register showing all 12 requirements with thresholds, margin bars, and slack](docs/images/requirements-list.png) | ![Requirement detail with radial margin gauge and 4-stage evidence chain](docs/images/requirement-detail.png) |
| **Requirements (`/requirements`):** every requirement with threshold, inline margin bar, slack, and status | **Requirement detail (`/requirements/R2`):** Met? / Why / Next summary, radial gauge, and evidence chain |
| ![Run provenance detail for mass_rollup-0003 showing inputs used vs current, SHA-256 file hashes, actor, command, outputs, and log](docs/images/run-provenance.png) | ![Trade compare: Issue A.2 side by side with Variant long_range](docs/images/trade-compare.png) |
| **Run provenance (`/runs/mass_rollup-0003`):** exact inputs used vs current, file SHA-256 hashes, actor, command, outputs, and log | **Compare (`/trade`):** two frozen issues or variants side by side against all requirements with deltas |

### 3. Human-only decisions, release gating & audited waivers

Agents can propose changes and execute declared analyses, while people hold approval and release authority. Freezing an issue runs 4-pillar pre-checks and requires a structured, human-signed waiver (`W-xxxx.json`) acknowledging every active waivable blocker before permitting a waived release.

| | |
|---|---|
| ![Decision D-0003 proposed by design-agent awaiting human approval](docs/images/decisions.png) | ![Freeze an issue showing 4-pillar pre-checks blocked and Audited Waiver form](docs/images/freeze-waiver.png) |
| **Decisions (`/decisions/D-0003`):** agent proposal with driving evidence, predicted ripple, and human-only approval | **Freeze & waiver (`/issues/freeze`):** 4-pillar pre-checks and structured Audited Waiver form (`W-xxxx.json`) |

### 4. Self-contained Issue Evidence Pack

`datum issue pack A.2` (or **Evidence pack** on an issue page) renders one deterministic, offline HTML document laid out for A4 print/PDF—containing the cover and manifest SHA-256, 4-pillar readiness matrix, audited waiver table, per-requirement gauges and evidence chains, decision log, and hashed appendices.

<img alt="Offline A4 Issue Evidence Pack cover for Example delta UAV Issue A.2 with manifest SHA-256 and pass/marginal/fail counters" src="docs/images/evidence-pack.png" width="760">

<sub>Deterministic Issue Evidence Pack for frozen Issue <code>A.2</code> (zero external network assets; prints cleanly to PDF from any browser).</sub>

### 5. Language-agnostic run contract, adapters & verification importers

Any tool in any language can write `datum.run.json` (with `DATUM_INPUTS_FILE` and `DATUM_RUN_FILE` injected under `datum run`), use the tiny Python helper (`datum.inputs()` / `datum.record()`), or connect through Datum's built-in adapters and rich verification importers:

```python
import datum

x = datum.inputs()
vs = (2 * x["mtow_kg"] * 9.81 / (1.225 * x["wing_area_m2"] * x["cl_max"])) ** 0.5
datum.record({"stall_speed_ms": vs})
```

| Adapter / Importer | Kind | What it reads |
|---|---|---|
| `json` | Adapter | Dotted paths with list indexes (`results.cases[0].cd`) |
| `csv` | Adapter | Columns with `row`, `where: "col=val"`, and `agg: mean/min/max/sum/first/last` |
| `excel` | Adapter | Defined names via `openpyxl` (cached values) |
| `openfoam` | Adapter | `forceCoeffs` columns averaged over `last_n` iterations (default 100) |
| `keyvalue` | Adapter | `key = value` or `key: value` log lines (`occurrence: first/last`) |
| `model_physics` | Importer + Adapter | `physics_check_v1`, `openloop_verify`, `model_check`, and `doublet` JSON check suites |
| `drawing_review` | Importer + Adapter | Automated drawing QA JSON (`records[]`, cross-checking `PASS` notes) and 8-column Markdown review tables |
| `ot_gates` | Importer + Adapter | OpenTraveler `ASM-01..12` assembly gates from read-only SQLite (`mode=ro`) or JSON exports |
| `ot_findings` | Importer + Adapter | Heterogeneous shop-floor review CSVs across files, directories, or globs (`issued_bom` & `SYSTEMIC` support) |

### 6. Zero-dependency MCP server for AI agents

`datum --actor agent:design-bot:v1 mcp` starts a local stdio JSON-RPC 2.0 MCP server exposing seven agent-safe tools over `datum.service.Datum`: `what_is_stale`, `claim_rerun` (dry run by default), `record_run`, `propose_decision`, `check_requirement`, `get_parameter`, and `release_readiness`. Approval, issue freezing, waiver signing, and threshold edits are deliberately absent. See [docs/MCP.md](docs/MCP.md).

## How it pairs with OpenTraveler

[OpenTraveler](https://github.com/jeranaias/opentraveler) drafts routings, inspection plans, and 2D drawings from CAD and releases approved builds to the shop floor. **Datum is design to issue; OpenTraveler is issue to shop floor.**

- Datum freezes the hashed design configuration (`datum issue`) and ingests OpenTraveler assembly release gates (`ot_gates`, opened strictly read-only `mode=ro`) and shop-floor review findings (`ot_findings`) directly into the `Build & manufacturing` verification pillar.
- Both web apps share dark/light theme tokens so they read as one engineering tool family.

## Documentation

| Guide | Contents |
|---|---|
| [docs/README.md](docs/README.md) | Complete documentation index |
| [docs/QUICKSTART.md](docs/QUICKSTART.md) | Clean-venv install, CLI reference, HTTP API reference, web UI setup |
| [docs/CONCEPTS.md](docs/CONCEPTS.md) | Parameters, runs, staleness rules, requirements, evidence, decisions, 4-pillar gating & waivers |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Module layout, plain-file store, adapters/importers, web UI, test suite map |
| [docs/MCP.md](docs/MCP.md) | Stdio JSON-RPC 2.0 MCP server and tool schemas |
| [examples/delta_uav/README.md](examples/delta_uav/README.md) | Runnable fictional 4-pillar delta UAV project (`demo.py` and `seed.py`) |

## Where it stands

**Implemented and verified today:**

- Plain-file `.datum/` store (schema v1 and v2 compatible, with zero-loss `datum migrate`), strict Pydantic models, safe AST expression evaluator, and optional SQLite index.
- Staleness engine (parameter tolerances, vectors, normalized text, input-file and `files_glob` SHA-256 hashing, artefact order, upstream propagation, baselines, unverified history) and dependency-ordered low-priority runner (`datum rerun --stale [--domain PILLAR]`, automatic adapter collection, `tolerate_exit_codes`).
- 4-pillar release gating, non-waivable hard gates, immutable SHA-256 audited waivers, evidence-file staleness, 5 output adapters + 4 rich verification importers (`datum import`, `datum evidence import`).
- 11-page local React/TypeScript web UI (`datum serve`, zero external CDNs), deterministic offline A4 Issue Evidence Pack (`datum issue pack`), static HTML report (`datum report`), and zero-dependency stdio MCP server (`datum mcp`).

**Next:**

- Direct issue-to-manufacturing hand-off package for OpenTraveler (parts, materials, revisions, and make/buy).
- Additional domain packs and adapters (FEA margin summaries, CAD mass-property exports, test-rig telemetry logs).
- Sensitivity sweeps and trade-space explorers over recorded runs.

## Licensing

Apache License 2.0. See [LICENSE](LICENSE), [NOTICE](NOTICE), and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). All direct dependencies use permissive licenses (MIT, BSD-3-Clause, Apache-2.0). The example project under `examples/delta_uav/` is fictional and describes no real product.

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) before starting; run `pytest -q`, `ruff check .`, and `(cd web && npm run typecheck && npm run build)` before opening a PR.
