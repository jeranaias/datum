# Datum

**Keep a hardware design honest while it changes.**

Datum is an open-source, local-first tool for teams designing physical things where several
analyses feed each other: aircraft and drones, boats, vehicles, tooling, structures. It tracks
the key numbers and which analysis owns each one, records exactly what every analysis run was
built from, works out what is now stale, links each requirement to the run that proves it, and
logs every decision with its evidence.

Change one input, and within a second Datum lists every stale result and every requirement whose
evidence is out of date. One command re-runs them in dependency order.

```
$ datum stale
analysis     ...  payload_mass_kg  ...  status
mass_rollup       STALE                 stale
cost                                    upstream
performance                             upstream
stability                               upstream

stale analysis  kind      input            detail
mass_rollup     param     payload_mass_kg  used 2, now 3 kg
cost            upstream  mass_rollup      upstream analysis mass_rollup is stale
...
requirements with stale evidence: R1, R2, R3, R4, R5
```

## Why

Most hardware programmes run on scripts, folders, spreadsheets and memory. The stall speed on
the summary page was computed three mass revisions ago; the cost roll-up used last month's
drag; nobody remembers why the fin grew. Datum makes that state explicit, in plain files that
live in your repository next to the analyses:

- **Register:** every key parameter with its unit, owner, tolerance and full history.
- **Provenance:** every run records the input values and file hashes it used, who ran it
  (a person, or an agent and its model) and what it produced.
- **Staleness:** a run is stale if an input it used now differs beyond tolerance, or an input
  file's hash changed, or its outputs are older than its inputs. Staleness propagates downstream.
- **Requirements:** each requirement evaluates against the latest run and shows **pass**,
  **marginal** (inside the margin band), **fail**, **stale** or **unverified**.
- **Decisions:** a change with its driving evidence and what it affects. Agents may propose;
  only a person approves.
- **Issues:** freezing a configuration hashes everything and refuses if anything is stale or
  failing, unless a person records a waiver with a reason.

**Humans approve decisions and issue configurations; agents can run analyses and propose.**
Every run and proposal is labelled with who made it, so the audit trail stays honest.

## Quick start

```sh
git clone <this repo> datum && cd datum
uv venv .venv && uv pip install -e ".[dev]"     # or: python -m venv .venv && pip install -e ".[dev]"
python examples/delta_uav/demo.py               # the full loop on a fictional delta UAV
```

The demo copies `examples/delta_uav` to a temp folder and: runs every analysis as an agent;
issues A.1 as a person; has the agent propose a heavier payload (the agent cannot approve it,
the person does); shows `datum stale` light up and the A.2 issue refused; re-runs the stale
analyses in order; passes; issues A.2 and writes `datum-report.html`.

## The web app

`datum serve` opens a local multi-page web app on the same files. Every page has its own address,
so links into a requirement, run or decision can be shared and bookmarked.

```sh
uv pip install -e ".[web]"                   # FastAPI + uvicorn
(cd web && npm install && npm run build)     # builds web/dist (React + Vite + TypeScript)
python examples/delta_uav/seed.py            # a fictional project with four weeks of history
datum -C .demo/delta_uav serve --port 8851   # http://127.0.0.1:8851/
```

| page | what it shows |
|---|---|
| Dashboard | the ripple story (latest change, what it made stale, which requirements it reaches), status tiles, requirement health with margin bars, a what-changed feed, analyses, pending decisions, issues, latest runs |
| Requirements | table with status chips and margin bars; each requirement has a gauge, the evidence chain (requirement, value, run, inputs), history over issues and its verification method |
| Graph | interactive dependency graph (pan, zoom, layered layout, stale edges in amber); the side panel shows used vs now, the runs and a re-run button |
| Parameters | the register with sparklines; each parameter has a history chart with run and issue markers, every consumer with the value it used, and its tolerance |
| Analyses | command, consumes and produces, a runs timeline and the latest outputs |
| Runs | inputs used vs current with changes highlighted, outputs, hashes, actor and model, duration and the captured log |
| Stale | the analysis-by-input matrix and the re-run plan: a dry run first, then confirm |
| Decisions | propose, approve and reject, with the human-only rule shown and enforced by the server |
| Issues | manifest, waivers and requirement status at freeze; the freeze form shows its pre-checks and refuses with reasons |
| Trade | two issues or variants side by side against the requirements, with deltas |

![Dashboard: one number changed this morning, and the ripple it sends through the analyses to the requirements](docs/screenshots/dashboard-hero.png)

The dashboard opens on the story Datum exists to tell: the latest change, how many analyses and
results it made stale, and which requirements now need fresh evidence, with the path pulsing
through the dependency graph.

| | |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Dependency graph](docs/screenshots/graph-selected.png) |
| Dashboard | Graph, with an analysis selected |
| ![Requirement detail](docs/screenshots/requirement-detail.png) | ![Stale matrix](docs/screenshots/stale.png) |
| Requirement: gauge, evidence chain, history over issues | Stale matrix |
| ![Re-run plan](docs/screenshots/rerun-plan-dialog.png) | ![Human-only refusal](docs/screenshots/human-only-refusal.png) |
| Re-run: the dry-run plan before anything runs | An agent trying to approve a decision is refused |
| ![Run detail](docs/screenshots/run-detail.png) | ![Trade view](docs/screenshots/trade.png) |
| Run: inputs used vs current | Trade view: an issue against a variant |

Every page at desktop and phone width is in `docs/screenshots/`.

The name box sets who is acting (`person:NAME`, or `agent:NAME:web-ui`). It is sent as the
`X-Datum-Actor` header, and the server refuses human-only actions from agents with HTTP 403.
The JSON API under `/api` covers everything the pages do.

### Issue evidence pack

`datum issue pack A.2`, or the **Evidence pack** button on an issue's page, writes one
self-contained HTML document for a frozen configuration, laid out for A4 (print it to PDF from
any browser). It holds:

- a cover (project, issue, date, who froze it, manifest hash, verdict);
- a requirements summary with status chips and a staleness statement ("0 stale at freeze", or
  what was stale and the waiver that let it through);
- one page per requirement with a gauge, the margin, the verification method, the evidence chain
  (the run, every input it used, input files and artefacts with their hashes) and the history
  across issues;
- the decisions open at freeze and those decided since the previous issue, with their evidence;
- appendices of every frozen parameter, run, file and artefact.

It is built from the issue record and the runs it froze, so regenerating it later gives the same
document. It loads nothing from the network.

| | |
|---|---|
| ![Pack cover](docs/screenshots/pack-cover.png) | ![Pack requirement page](docs/screenshots/pack-requirement.png) |

Start your own project:

```sh
datum init --name "My vehicle"
# declare .datum/parameters.yaml, analyses.yaml and requirements.yaml (see the example)
datum rerun --stale --yes      # run everything once
datum status                   # dashboard summary
```

## The commands

| command | what it does |
|---|---|
| `datum init --name N [PATH]` | create a `.datum/` project |
| `datum status` | dashboard: analyses current or stale, requirement counts, open decisions |
| `datum stale [--json]` | matrix of used vs current for every analysis input; exit 2 if anything is stale |
| `datum params` | the register |
| `datum set PARAM VALUE -m why` | change a design input (kept in its history) |
| `datum run ANALYSIS` | execute the declared command at low CPU priority with capped threads, record the run |
| `datum rerun --stale [--yes]` | re-run stale and never-run analyses in dependency order (dry run by default) |
| `datum record FILE` / `--collect ANALYSIS` | record a `datum.run.json`, or read outputs with the analysis's adapter |
| `datum req` | requirements table with value, slack, status and the evidence run; exit 3 if any fail |
| `datum evidence add REQ --result pass --file F` | manual evidence for test or inspection requirements |
| `datum decide propose / approve / reject / list` | the decision log (approve and reject are human-only) |
| `datum issue NAME [--waive "reason"]` | freeze a configuration (human-only) |
| `datum issue pack ISSUE [-o FILE]` | the issue evidence pack: one self-contained HTML document that prints to PDF |
| `datum report [-o FILE]` | static single-file HTML report: dashboard, requirements with evidence chains, graph, stale matrix, register, decisions, issues |
| `datum index` | rebuild the optional SQLite index from the files |
| `datum variant [NAME]` | show or switch the active variant |
| `datum serve [--port 8851]` | the local web app and JSON API (needs the `web` extra and a built `web/dist`) |

Set who is acting with `--actor person:NAME`, `--actor agent:NAME:MODEL` or `DATUM_ACTOR`.

## The run contract

Any tool, in any language, records a run by writing `datum.run.json` next to its outputs:

```json
{"analysis": "performance", "issue": "A.2",
 "inputs":  {"mtow_kg": 14.0, "cl_max": 0.9, "files": {"data/geometry.json": "sha256:..."}},
 "outputs": {"stall_speed_ms": 12.89, "endurance_min": 47.79}}
```

Record only what the run really used: if a value was an assumption, write that value, and Datum
will show it as stale honestly. Under `datum run` the file is picked up automatically; otherwise
`datum record datum.run.json`.

From Python there is a small helper:

```python
import datum

x = datum.inputs()                             # current values of what this analysis consumes
vs = (2 * x["mtow_kg"] * 9.81 / (1.225 * x["wing_area_m2"] * x["cl_max"])) ** 0.5
datum.record({"stall_speed_ms": vs})           # writes the stanza with the inputs actually used
```

Under `datum run` the runner passes the analysis name, a JSON snapshot of its inputs
(`DATUM_INPUTS_FILE`) and the run-file path (`DATUM_RUN_FILE`) in the environment, so a script
needs no Datum import at all (see `examples/delta_uav/analyses/performance.py`).

**Tools that cannot write the stanza** are read with an adapter declared on the analysis:

```yaml
- name: cost
  command: python analyses/cost.py
  consumes: [mtow_kg]
  files: [data/bom.csv]
  produces: [unit_cost_usd]
  reader: {adapter: csv, file: out/cost.csv, map: {unit_cost_usd: unit_cost_usd}}
```

| adapter | selector | options |
|---|---|---|
| `json` | dotted path with indexes, `results.cases[0].cd` | |
| `csv` | column name | `row`, `where: "case=cruise"`, `agg: mean/min/max/sum/first/last` |
| `excel` | defined name (openpyxl, cached values) | |
| `openfoam` | forceCoeffs column, `Cd` | `last_n` (mean of the last N iterations, default 100) |
| `keyvalue` | key in `key = value` or `key: value` log lines | `occurrence: first/last` |

## Files

Everything lives in `.datum/`, as plain files meant for git:

```
.datum/
  project.yaml         settings, variants, current issue, runner CPU policy
  parameters.yaml      the register, with history
  analyses.yaml        command, consumes, files, produces, artefacts, reader
  requirements.yaml    expression, operator, threshold, margin band, verification method
  runs/<analysis>/<analysis>-0001.json
  decisions/D-0001.json   evidence/E-0001.json   issues/A.1.json
  index.sqlite         optional cache (not committed)
```

Requirement expressions may combine parameters (`y / a`, `max(a, b)`); they are parsed
safely, never `eval`'d.

## How it pairs with OpenTraveler

[OpenTraveler](https://github.com/jeranaias/opentraveler) reviews parts for manufacture and
writes shop-floor travelers. Datum is the design-side partner: **Datum is design to issue,
OpenTraveler is issue to shop floor.** An issued Datum configuration is a frozen, hashed set of
parameters, runs and files, which is exactly what a manufacturing review should start from. The
direct hand-off (parts, materials and make/buy from an issue into OpenTraveler) is planned for
Phase 2. The two share a look so they feel like one family.

## Roadmap

- **Phase 1 (this release):** data model and plain-file store, run contract and Python helper,
  staleness engine, requirements and evidence, decisions, issue freeze, CLI, static HTML report,
  five adapters, the fictional delta UAV example.
- **Phase 2 (in progress):** the local web app (done: ten pages, JSON API, human-only actions
  enforced server-side, variant-aware runs). Next: an **MCP server**
  exposing the same operations to agents (`what_is_stale`, `record_run`, `propose_decision`,
  `check_requirement`, ...), with approval and issue still human-only. The OpenTraveler hand-off.
  Domain packs for vessels and production cells. More adapters (sim logs, FEA margins, CAD mass
  properties).
- **Phase 3:** trade studies across variants, sensitivity sweeps from recorded runs, runner CPU
  budgets and queues. (The issue evidence pack was pulled forward and ships now.)

The CLI and the web API are thin shells over `datum.service.Datum`, and the MCP server will call
the same service layer.

## Licence

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). The example project is
fictional and describes no real product.
