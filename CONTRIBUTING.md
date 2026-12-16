# Contributing

Thanks for looking. Datum is meant to stay small and auditable: a plain-file core that tracks
parameters, runs, staleness, requirements, verification evidence, decisions, waivers, and frozen
issues, with every interface built cleanly on top. Open an issue before starting a large change so
two people do not build the same thing.

New here? Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and
[docs/CONCEPTS.md](docs/CONCEPTS.md) first. All participation is covered by our
[Code of Conduct](CODE_OF_CONDUCT.md).

## Development setup

You need Python 3.11 or later. With [uv](https://docs.astral.sh/uv/):

```sh
git clone https://github.com/jeranaias/datum && cd datum
uv venv .venv
uv pip install -e ".[dev]"
.venv/bin/pytest -q            # Windows: .venv\Scripts\pytest -q
```

Or with standard library `venv` and `pip`:

```sh
python -m venv .venv
.venv/bin/pip install -e ".[dev]"   # Windows: .venv\Scripts\pip install -e ".[dev]"
```

Run the scripted demo to exercise the full loop in a clean temporary folder:

```sh
python examples/delta_uav/demo.py
```

The web app lives in `web/` (React 18, Vite, TypeScript, `@tanstack/react-table`, `@xyflow/react`
with `@dagrejs/dagre`, zero external CDNs). You need Node 22.6 or later (`npm test` uses
`--experimental-strip-types`):

```sh
cd web
npm install
npm run build      # type-checks and writes web/dist/, which `datum serve` serves
npm test           # logic unit tests
npm run dev        # Vite dev server on :5173, proxying /api to `datum serve` on :8851
```

Populate `.demo/delta_uav` (gitignored) with four weeks of fictional 4-pillar history for local UI
development:

```sh
python examples/delta_uav/seed.py
datum -C .demo/delta_uav serve --port 8851
```

## Checks before opening a pull request

Run all three checks locally and keep them green:

```sh
pytest -q
ruff check src tests examples
cd web && npm run typecheck && npm run build && npm run build:demo
```

## Layout

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full module and test map. Key entry points:

| Path | Responsibility |
|---|---|
| `src/datum/model.py` | Strict Pydantic v2 models (`Project`, `Parameter`, `Analysis`, `Run`, `Failure`, `Requirement`, `Evidence`, `Decision`, `Waiver`, `Issue`) |
| `src/datum/store.py` | Plain-file storage under `.datum/` (YAML and JSON), SHA-256 hashing, glob expansion |
| `src/datum/engine.py` | Pure-function staleness engine and requirement / evidence evaluation |
| `src/datum/service.py` | UI-independent service layer (`Datum`) — every write and gating rule lives here |
| `src/datum/cli.py` | Typer CLI shell over `Datum` |
| `src/datum/helper.py` | `datum.inputs()` and `datum.record()` helpers for analysis scripts |
| `src/datum/adapters/` | Basic output adapters (`json`, `csv`, `excel`, `openfoam`, `keyvalue`) and verification importers (`model_physics`, `drawing_review`, `ot_gates`, `ot_findings`) |
| `src/datum/api/` | FastAPI app (`app.py`), JSON view builders (`views.py`), and human work queue (`work.py`) |
| `src/datum/mcp.py` | Zero-dependency JSON-RPC 2.0 stdio MCP server (`datum mcp`) |
| `src/datum/pack.py`, `report.py` | Offline A4 Issue Evidence Pack and static single-file HTML report |
| `src/datum/index.py` | Optional rebuildable SQLite index |
| `web/src/` | React + TypeScript SPA (`pages/`, `components/`, `api.ts`, `router.tsx`, `styles.css`) |

## Rules of the road

- **The files are the truth.** Anything under `.datum/` must stay readable, diffable, and mergeable
  by people. Caches (`.datum/index.sqlite`) are rebuilt from the files and never committed.
- **Service layer first.** New behaviour goes into `src/datum/service.py` (and `engine.py` for pure
  evaluation) with unit tests first; CLI, FastAPI, and MCP stay thin shells over `Datum`. Add API
  tests in `tests/test_api.py` or `tests/test_v2_api_readiness.py` for new endpoints.
- **Humans approve, agents propose.** Approving/rejecting decisions, freezing issues, signing
  audited waivers, and confirming/editing requirement thresholds must remain human-only. Do not add
  a bypass or expose them in `src/datum/mcp.py`.
- **No real design or private data.** Examples, screenshots, and test fixtures must be fictional or
  synthetic. Never commit client, employer, or partner names, real part numbers or programme data,
  local workstation paths, personal email addresses, private session URLs, or image EXIF/text
  metadata.
- **Adapters stay small and clean.** Basic adapters expose `read(path, selector, **options)`; rich
  verification importers also expose `import_data(store, source, mapping, options, analysis)` and
  keep external reads strictly read-only. Heavy or optional dependencies belong in an optional extra
  in `pyproject.toml`, never in core dependencies.

## Licensing and clean-room rule

Datum is licensed under Apache-2.0.

- **New dependencies must be permissive** (MIT, BSD, Apache-2.0, ISC, MPL-2.0). Do not add GPL,
  LGPL, AGPL, SSPL, non-commercial, or unlicensed dependencies. Update
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) in the same pull request.
- **External tool interoperability** (e.g. OpenTraveler, OpenFOAM) uses only public file/database
  schemas and never copies external source code.
- **Security issues** go through private reporting, not public issues — see
  [SECURITY.md](SECURITY.md).

## Commits and pull requests

- Keep each PR focused on one change, explain *why*, and add or update tests with every behaviour
  change.
- Sign off commits (`git commit -s`) under the
  [Developer Certificate of Origin](https://developercertificate.org/).
- By contributing you agree your contribution is licensed under the Apache License, Version 2.0.
