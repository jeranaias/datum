# Quickstart

Install Datum in a clean Python 3.11+ virtual environment, run the fictional delta UAV demo end to end, launch the local web app, or initialize a new `.datum/` project.

## 1. Install

Core CLI and Python helper (`pydantic`, `typer`, `pyyaml`):

```sh
git clone https://github.com/jeranaias/datum && cd datum
uv venv .venv && uv pip install -e ".[dev]"
# or with stdlib venv + pip:
# python -m venv .venv && .venv/bin/pip install -e ".[dev]"   # Windows: .venv\Scripts\pip
```

Optional extras in `pyproject.toml`:

- `.[web]` — FastAPI + uvicorn for `datum serve`
- `.[excel]` — openpyxl for the Excel adapter
- `.[dev]` — pytest, httpx, openpyxl, FastAPI, uvicorn

## 2. Run the scripted demo

```sh
.venv/bin/python examples/delta_uav/demo.py   # Windows: .venv\Scripts\python
```

`demo.py` copies `examples/delta_uav` into a fresh temporary folder (leaving the repository untouched) and walks through the full lifecycle:

1. An agent runs all 9 analyses across the 4 pillars (`Aircraft`, `Software & model`, `Drawings`, `Build & manufacturing`).
2. A person attaches manual test evidence (`R6`) and freezes Issue `A.1` (after proving an agent is refused).
3. The agent proposes increasing `payload_mass_kg` from `2.0` to `3.0` kg; the agent cannot approve it; a person approves.
4. `datum stale` (exit `2`) flags `mass_rollup`, `cost`, `performance`, `stability`, and requirements `R1`–`R5`; freezing `A.2` is refused.
5. The agent re-runs the stale analyses in dependency order (`mass_rollup -> cost -> performance -> stability`).
6. All 12 requirements pass; a person freezes Issue `A.2` and writes `datum-report.html`.

Pass `--out DIR` if you want to inspect the generated `.datum/` files and HTML report in a chosen directory.

## 3. Launch the local web app (demo dataset)

You need Node 22.6+ once to build `web/dist/`:

```sh
uv pip install -e ".[web]"
(cd web && npm install && npm run build)
.venv/bin/python examples/delta_uav/seed.py            # seeds .demo/delta_uav (gitignored)
.venv/bin/datum -C .demo/delta_uav serve --port 8851   # opens http://127.0.0.1:8851/
```

`seed.py` replays four weeks of fictional design history across all four verification pillars (31 runs, 3 decisions, 2 frozen issues `A.1` and `A.2`, live regressions on `M2`, `D1`, `B2`, `B3`, and an un-rerun motor weigh-in rippling through `R1`–`R5`).

Open `http://127.0.0.1:8851/readiness` for the 4-pillar release readiness wall, or `http://127.0.0.1:8851/` for Next actions.

## 4. Start your own project

```sh
datum init --name "My vehicle" my_vehicle
cd my_vehicle
```

This creates `.datum/project.yaml`, `parameters.yaml`, `analyses.yaml`, and `requirements.yaml`. Declare your key parameters, analysis commands (or adapters), and requirements (use `examples/delta_uav/.datum/` as a template), then run:

```sh
datum rerun --stale --yes      # run every analysis in dependency order
datum status                   # 4-pillar summary + analysis table
datum issue precheck           # exit 0 ready, exit 3 blocked
datum issue A.1                # freeze configuration A.1 (human-only)
datum issue pack A.1           # self-contained HTML/PDF evidence pack
```

### Wiring your tools

1. **Python helper** (`import datum`):
   ```python
   import datum

   x = datum.inputs()
   vs = (2 * x["mtow_kg"] * 9.81 / (1.225 * x["wing_area_m2"] * x["cl_max"])) ** 0.5
   datum.record({"stall_speed_ms": vs})
   ```
2. **Any language** (`datum.run.json`): under `datum run`, Datum sets `DATUM_INPUTS_FILE` and `DATUM_RUN_FILE` in the environment. Write JSON with `analysis`, `inputs`, `outputs`, optional `files` (`{rel_path: sha256}`), and optional `failures` (see `examples/delta_uav/analyses/performance.py`). Outside `datum run`, record with `datum record datum.run.json`.
3. **Adapters & verification importers**: declare a `reader:` block on the analysis in `.datum/analyses.yaml`, or import directly via `datum import KIND PATH... --analysis A` / `datum evidence import KIND PATH... --req R`.

---

## CLI reference

Global options: `--root / -C PATH` (project folder; defaults to searching upwards), `--actor person:NAME | agent:NAME[:MODEL]` (or `DATUM_ACTOR`).

| Command | Description |
|---|---|
| `datum init --name N [PATH]` | Create a new `.datum/` project |
| `datum status` | 4-pillar banner, analysis status table, requirement counts, pending decisions |
| `datum stale [--json]` | Analysis-by-input staleness matrix and causes; exits **`2`** if anything is stale |
| `datum params` | Parameter register with value, unit, owner, tolerance, history count |
| `datum set PARAM VALUE [-m REASON] [--force]` | Set a design-input parameter (recorded in history) |
| `datum run ANALYSIS [--echo]` | Run one analysis's declared command (low priority, capped threads) and record |
| `datum rerun --stale [--yes] [--skip-never-run] [--domain PILLAR]` | Dependency-ordered re-run plan (runs commands and collects reader-only analyses; dry run unless `--yes`) |
| `datum record [FILE] [--collect ANALYSIS]` | Record a `datum.run.json` stanza or collect outputs using an analysis's adapter |
| `datum import KIND PATH... --analysis A [-o k=v]` | Import verification output (`model-physics`, `drawing-review`, `ot-gates`, `ot-findings`) as a `Run` |
| `datum req [--domain PILLAR]` | Requirements table with value, slack, status, evidence; exits **`3`** if any shown fail |
| `datum evidence add REQ --result pass\|fail\|marginal [--file F] [--run R] [--note N]` | Attach manual evidence (backing file SHA-256 watched for staleness) |
| `datum evidence import KIND PATH... --req R [-o k=v]` | Import verification output directly as hashed `Evidence` with failures |
| `datum decide propose / show / approve / reject / list` | Decision log (`show` previews diffs & staleness ripple; `approve` and `reject` are human-only) |
| `datum issue precheck [--variant V] [--json]` | 4-pillar release readiness table and blockers; exits **`0`** ready, **`3`** blocked |
| `datum issue NAME [--waive REASON --waive-scope ... --waive-mitigation ... --waive-expires ... --waive-items ...]` | Freeze an issue or sign an immutable audited waiver `W-xxxx` (human-only; hard gates cannot be waived) |
| `datum issue pack ISSUE [-o FILE]` | Self-contained A4 HTML/PDF Evidence Pack |
| `datum issue import NAME --record FILE [--sha256 HASH]` | Mirror an external issue record (labelled `imported`) |
| `datum waivers [--json]` | List all audited waivers recorded in `.datum/waivers/` |
| `datum report [-o FILE]` | Static single-file HTML project report |
| `datum index` | Rebuild optional `.datum/index.sqlite` cache from plain files |
| `datum migrate [--dry-run] [--json] [-a NAME=PILLAR] [-r REQ=PILLAR]` | Idempotently upgrade a v1 project to schema v2 without modifying immutable records (SHA-256 verified) |
| `datum variant [NAME]` | List variants or switch the active variant |
| `datum serve [--port 8851] [--host 127.0.0.1] [--web-dist DIR]` | Serve the local web app and JSON API |
| `datum mcp` | Zero-dependency stdio JSON-RPC 2.0 MCP server for AI agents |

## HTTP API reference (`datum serve`)

All routes live under `/api`. Who is acting is sent via the `X-Datum-Actor` header (`person:NAME` or `agent:NAME[:MODEL]`, defaulting to `person:engineer` in local mode). Human-only actions from agents return HTTP `403`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/me` | Acting identity, mode (`local`), human flag, version |
| `GET` | `/api/summary`, `/api/project`, `/api/home`, `/api/labels` | Dashboard summary, counts, work queue, live ripple story, human labels |
| `GET` | `/api/readiness[?variant=V]` | 4-pillar release readiness payload, blockers, what turns each requirement green, waivers |
| `GET` | `/api/graph` | Layered dependency graph nodes and edges (with stale edge flags) |
| `GET` | `/api/requirements`, `/api/requirements/{rid}` | Requirement list and detail (margin, gauge, failing checks, 4-stage evidence chain, history) |
| `GET` | `/api/parameters`, `/api/parameters/{pid}` | Parameter register, history chart data, consumers |
| `GET` | `/api/analyses`, `/api/analyses/{name}` | Analyses, commands, readers, latest runs |
| `GET` | `/api/runs`, `/api/runs/{run_id}` | Run summaries and detail (inputs used vs current, hashes, failures, log) |
| `GET` | `/api/stale`, `/api/rerun/plan` | Stale matrix and topological re-run plan |
| `GET` | `/api/decisions`, `/api/decisions/{did}` | Decisions list and detail |
| `GET` | `/api/issues`, `/api/issues/precheck`, `/api/issues/{name}` | Frozen issues, precheck verdict, and issue detail |
| `GET` | `/api/issues/{name}/pack[?download=true]` | Self-contained HTML Evidence Pack |
| `GET` | `/api/waivers`, `/api/waivers/{wid}` | Audited waivers list and immutable waiver detail |
| `GET` | `/api/trade?a=...&b=...` | Side-by-side comparison of two issues or variants (`issue:A.2`, `variant:long_range`) |
| `POST` | `/api/rerun`, `/api/analyses/{name}/run`, `/api/analyses/{name}/record` | Execute stale/single analysis or record results (with optional base64 artefact <= 25 MB) |
| `POST` | `/api/parameters/{pid}`, `/api/variant` | Set design input parameter or switch active variant |
| `POST` | `/api/decisions`, `/api/decisions/{did}/approve`, `/api/decisions/{did}/reject` | Propose decision (anyone); approve/reject (human-only, 403 for agents) |
| `POST` | `/api/issues` | Freeze issue or sign audited waiver (human-only, 403 for agents) |
| `POST` | `/api/requirements/{rid}/confirm`, `/threshold`, `/evidence` | Confirm/update threshold (human-only) or attach manual evidence |
