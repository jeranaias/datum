# Third-party notices

Datum is licensed under the Apache License, Version 2.0 (see [LICENSE](LICENSE)). It uses the
packages below unmodified as installed dependencies; none of their source code is committed in
this repository. Versions follow `pyproject.toml` and `web/package.json`; check each package's
own license file for the exact terms of the version you install.

## Python runtime dependencies

| Package | License | Scope |
|---|---|---|
| pydantic | MIT | Core data models and validation |
| Typer | MIT | Command-line interface (`datum`) |
| PyYAML | MIT | Plain-file `.datum/*.yaml` serialization |

## Optional Python extras

| Package | License | Extra |
|---|---|---|
| openpyxl | MIT | `excel` (Excel defined-name output adapter) |
| FastAPI | MIT | `web` (`datum serve` HTTP JSON API) |
| uvicorn | BSD-3-Clause | `web` (`datum serve` ASGI server) |

## Python development dependencies

| Package | License | Scope |
|---|---|---|
| pytest | MIT | Test suite |
| httpx | BSD-3-Clause | FastAPI TestClient transport |
| ruff | MIT | Linter (optional dev tool) |

## Web UI (`web/`)

| Package | License | Scope |
|---|---|---|
| React, React DOM | MIT | UI runtime |
| @xyflow/react | MIT | Interactive dependency graph |
| @dagrejs/dagre | MIT | Layered dependency graph layout |
| @tanstack/react-table | MIT | Sortable/filterable tables |
| Vite, @vitejs/plugin-react | MIT | Build tool (dev/build only) |
| TypeScript | Apache-2.0 | Type checking (dev/build only) |

All direct dependencies are under permissive licenses (MIT, BSD-3-Clause, Apache-2.0).
