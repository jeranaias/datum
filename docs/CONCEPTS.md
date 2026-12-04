# Core Concepts

Datum keeps a hardware design consistent by storing every parameter, analysis run, verification check, requirement verdict, decision, waiver, and frozen issue as plain YAML and JSON files under `.datum/`. The files are the source of truth; the optional `.datum/index.sqlite` cache can be deleted and rebuilt at any time with `datum index`.

```mermaid
flowchart LR
  P["Parameters &<br/>Input files"] --> A["Analyses &<br/>Checks"]
  A --> R["Runs<br/>inputs + hashes + outputs"]
  R --> S{"Staleness<br/>engine"}
  E["Manual / Imported<br/>Evidence"] --> Q["Requirements<br/>4 verification pillars"]
  S --> Q
  D["Decisions<br/>propose -> human approve"] --> P
  Q --> G{"Release gate<br/>& audited waivers"}
  G -- human freeze --> I["Issue +<br/>Evidence Pack"]
```

---

## 1. Parameters (the register)

Declared in `.datum/parameters.yaml`. Every key number has:

- **Owner:** either `input` (a design input changed by people or approved decisions) or the name of the single analysis that produces it. Datum refuses accidental manual overwrites of analysis-owned parameters unless `--force` is passed.
- **Tolerance:** `abs`, `rel`, or `text: normalized` (compares strings ignoring case, spaces, and punctuation). A numeric parameter counts as unchanged when `|used - current| <= max(abs, rel * |current|)`. List/vector values are compared element by element with the same tolerance.
- **History:** an append-only list of `{time, value, source, actor, note}` entries recording every change.
- **Variants:** optional `variant_values` overrides (e.g. `baseline` vs `long_range`), switched with `datum variant NAME`.

## 2. Analyses, checks, and runs

Declared in `.datum/analyses.yaml`. An analysis is anything that turns inputs into outputs: a Python script, a CFD/FEA solver, a spreadsheet, a model-physics test suite, a drawing audit, or a manufacturing gate report. Each declaration specifies:

- `domain`: which verification pillar it belongs to (default pillars: `aircraft`, `model`, `drawings`, `build`; projects can define custom pillars in `project.yaml`).
- `kind`: `analysis`, `check`, `review`, or `gate`.
- `consumes`: parameter IDs read as inputs.
- `files` and `files_glob`: project-relative input files and glob patterns whose SHA-256 hashes are tracked.
- `produces` and `artefacts`: output parameter IDs and output files.
- `command` (optional) and `tolerate_exit_codes`: shell command executed by `datum run` at low CPU priority with capped BLAS/OpenMP threads. Check scripts that exit non-zero on assertion failures (such as exit code `1`) can be recorded cleanly when listed in `tolerate_exit_codes`.
- `reader` (optional): one of Datum's adapters or verification importers (`json`, `csv`, `excel`, `openfoam`, `keyvalue`, `model_physics`, `drawing_review`, `ot_gates`, `ot_findings`) for tools that do not write `datum.run.json` directly.

Every execution writes an immutable run record under `.datum/runs/<analysis>/<analysis>-0001.json` containing:

- `inputs`: exact parameter values used by that run.
- `files`: exact SHA-256 hashes of every input file (and glob match) read by that run.
- `outputs` and `artefacts`: produced values and output file hashes.
- `actor`: who ran it — `person:NAME` or `agent:NAME:MODEL`.
- `failures`: optional list of worst-first failing items (`{label, value, expected, error, unit, output}`) so red requirements name *what* failed rather than showing a bare count.
- `command`, `exit_code`, `duration_s`, and captured `log` tail.

## 3. Staleness

Staleness is computed deterministically by pure functions in `src/datum/engine.py` over the latest run of each analysis (for the active variant). Five mechanisms can mark an analysis out of date:

1. **Parameter drift (`param`):** a consumed parameter's used value differs from the current register value beyond its declared tolerance.
2. **Input file hash (`file`):** any declared file, `files_glob` match, or run-hashed file changed SHA-256, went missing, or was newly added to a watched glob since the run.
3. **Timestamp order (`order`):** a produced artefact is older than one of its input files, or an unrecorded input changed in the register after the run timestamp.
4. **Upstream propagation (`upstream`):** an analysis consumes a parameter owned by another analysis whose status is `stale`, `upstream`, or `never_run`. Even if the downstream run's cached numbers still match, it is marked `upstream` until the chain is re-run in topological order.
5. **Special states:**
   - **`unverified` history:** if a parameter was not recorded by an older run and was first added to the register *after* that run, Datum marks the check `unverified` (never fabricating false staleness).
   - **`baseline`:** an analysis explicitly tagged with `baseline: "reason"` in `analyses.yaml` still displays its staleness checks, but does not count as stale and does not propagate staleness downstream.

`datum stale` renders the full analysis-by-input matrix and exits with code **`2`** whenever anything is stale. `datum rerun --stale [--domain PILLAR]` prints the dependency-ordered plan (dry run by default); adding `--yes` executes commands and collects reader-only analyses in topological order.

## 4. Requirements and verification evidence

Declared in `.datum/requirements.yaml`. A requirement can be verified in two ways:

- **Expression requirement** (`expression`, `op`, `threshold`): evaluates a safe AST expression (`+ - * / ** abs min max`, never `eval`) over register parameters against a fixed numeric limit or another parameter (`threshold: "param:max_takeoff_mass_kg"`).
  - Status is **`pass`**, **`marginal`** (on the good side, inside the `margin` band), **`fail`**, **`stale`** (any backing analysis or threshold-parameter owner is stale/upstream), or **`unverified`** (no run or missing value).
  - `provisional: "reason"` flags an unconfirmed threshold until a person confirms or updates it.
- **Evidence requirement** (`verification: test | inspection | demonstration | review`, without `expression`): verified by attaching an immutable `.datum/evidence/E-0001.json` record via `datum evidence add` or `datum evidence import`.
  - Every `Evidence` record hashes its backing file(s) (`sha256` and multi-file `files` map). If any backing proof file is later modified or deleted on disk, the requirement automatically flips to **`stale`**.

Every requirement also declares its release-gating behaviour:

- `domain`: which verification pillar it belongs to (inherits its backing analysis's pillar when omitted).
- `gate`: `block` (default), `warn`, or `info`.
- `waivable`: `true` (default) or `false` (**hard gate** — cannot be bypassed even by a human waiver).
- `block_unverified`: inherits `project.policy.block_unverified_requirements` (default `true`).

`datum req [--domain PILLAR]` prints the table with value, slack, status, and backing run/evidence ID, exiting with code **`3`** if any shown requirement fails.

## 5. Decisions (humans approve, agents propose)

Design changes are tracked as immutable JSON records under `.datum/decisions/D-0001.json`:

- **Anyone** (person or agent, via CLI, web UI, or `datum mcp`) can propose a decision with its title, rationale, driving evidence IDs, affected items, and `set` parameter updates.
- **Only a person** (`person:NAME`) can approve or reject a decision. Inspect diffs and predicted staleness ripple beforehand with `datum decide show D-0001`. Approving atomically validates and applies `set` values to `.datum/parameters.yaml` (recording the decision ID as source) and immediately lights up downstream staleness. Agents attempting approval are refused by `datum.service.Datum` (CLI exit `1`, HTTP `403`).

## 6. Issues, 4-pillar release gating, and audited waivers

Freezing a configuration (`datum issue A.2`) snapshots every parameter, latest run + run-file SHA-256, input-file SHA-256, artefact hash, requirement status, and per-pillar gate counts into `.datum/issues/A.2.json`, sealed with a canonical `manifest_sha256`.

- **Precheck:** `datum issue precheck [--variant V] [--json]` evaluates all verification pillars and exits **`0`** when ready or **`3`** when blocked.
- **Refusal:** Freezing is human-only and refused while *any* pillar has a stale/never-run analysis, a failing or stale blocking requirement, or an unverified blocking requirement.
- **Hard gates (`waivable: false`):** Cannot be waived under any circumstance.
- **Audited waivers:** For waivable blockers only, a person can explicitly sign a waiver (`--waive REASON --waive-scope ... --waive-mitigation ... --waive-expires ... --waive-items ...`). Datum writes an immutable `.datum/waivers/W-0001.json` containing the signer, reason, operational scope, mitigation, expiry, frozen snapshot of every active blocker, and canonical SHA-256, and hashes that waiver into the issue manifest.
- **Imported issues:** Configurations frozen outside Datum can be mirrored with `datum issue import NAME --record FILE [--sha256 HASH]`, labelled `imported` and never treated as a Datum sign-off.
- **Evidence Pack:** `datum issue pack A.2` writes a deterministic, self-contained HTML document (zero network loads, A4 print-ready) containing the cover, 4-pillar readiness matrix, waiver audit table, per-requirement evidence chains, decision log, and hashed appendices.
