# Contributing

Thanks for looking. Datum is meant to stay small: a core that tracks parameters, runs,
staleness, requirements and decisions, with everything else built on top. Open an issue
before starting a large change, so two people do not build the same thing.

## Development setup

You need Python 3.11 or later. With [uv](https://docs.astral.sh/uv/):

```sh
uv venv .venv
uv pip install -e ".[dev]"
.venv/bin/pytest            # Windows: .venv\Scripts\pytest
```

or with pip: `python -m venv .venv && .venv/bin/pip install -e ".[dev]"`.

Run the demo to see the whole loop:

```sh
python examples/delta_uav/demo.py
```

The web app lives in `web/` (React 18, Vite, TypeScript, @tanstack/react-table, React Flow
with dagre). You need Node 18 or later:

```sh
cd web && npm install
npm run build      # type-checks, then writes web/dist, which `datum serve` serves
npm run dev        # Vite dev server on :5173, proxying /api to a `datum serve` on :8851
```

`python examples/delta_uav/seed.py` builds `.demo/delta_uav`, a fictional project with several
runs, three decisions and two issues, for working on the pages.

## Layout

| path | what it is |
|---|---|
| `src/datum/model.py` | pydantic models: Project, Parameter, Analysis, Run, Requirement, Evidence, Decision, Issue |
| `src/datum/store.py` | plain-file storage under `.datum/` (YAML and JSON) |
| `src/datum/engine.py` | staleness engine and requirement evaluation (pure functions) |
| `src/datum/service.py` | the service layer: every operation, UI-independent |
| `src/datum/cli.py` | the Typer CLI, a thin shell over the service |
| `src/datum/helper.py` | `datum.inputs()` and `datum.record()` for analysis scripts |
| `src/datum/adapters/` | output readers: JSON path, CSV column, Excel name, OpenFOAM, key=value log |
| `src/datum/report.py` | the static HTML report |
| `src/datum/index.py` | the optional SQLite index |
| `src/datum/api/` | FastAPI app (`app.py`), JSON view builders (`views.py`) and human work queue (`work.py`) behind `datum serve` |
| `src/datum/mcp.py` | zero-dependency JSON-RPC stdio MCP server (`datum mcp`) over `service.py` |
| `web/src/` | the web app: `pages/` (one file per section), `components/` (UI kit, charts, graph, ripple, evidence chain), `api.ts`, `router.tsx` |

## Rules of the road

- **The files are the truth.** Anything in `.datum/` must be readable, diffable and mergeable
  by people. Caches (the SQLite index) are rebuilt from the files and never committed.
- **New features go in the service layer first**, with tests, and the CLI and the web API call
  them. The MCP server will call the same methods, so keep presentation out of `service.py`.
  Every API endpoint needs a test in `tests/test_api.py`.
- **Humans approve, agents propose.** Approving a decision and issuing a configuration must
  stay human-only. Do not add a bypass.
- **No real design data.** Examples and test fixtures must be fictional or synthetic. Never
  commit a client's, employer's or partner's names, part numbers, values, local file paths, personal
  email addresses, or private session URLs.
- **Adapters stay small:** one file, a `read(path, selector, **options)` function, and a test
  with synthetic data. No heavy dependencies in the core; optional ones go in an extra.
- Keep the suite, linter and web build green before opening a PR:
  `pytest -q`, `ruff check .`, and `(cd web && npm run typecheck && npm run build)`.

## Commit and pull request style

Small, focused commits with a message that says why. Add or update tests with every
behaviour change. By contributing you agree that your contribution is licensed under the
Apache License 2.0.
