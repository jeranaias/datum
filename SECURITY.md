# Security

## Reporting a vulnerability

Please do not open a public issue for a security vulnerability. Use GitHub's private vulnerability
reporting ("Report a vulnerability" on the Security tab of this repository). We aim to reply within
7 days.

## Security model and scope notes

- **Local-first, zero telemetry:** Datum makes no outbound network calls, sends no telemetry, and
  loads no external CDN assets in the web UI or generated HTML reports/Evidence Packs.
- **Command execution (`datum run` / `datum rerun`):** `datum run` executes shell commands declared
  in `.datum/analyses.yaml`. Only run analyses inside repositories you trust, just as you would
  with a `Makefile` or CI script.
- **Expression evaluation:** Requirement expressions (`src/datum/expr.py`) are parsed with Python's
  `ast` module over a strict arithmetic allowlist (`+ - * / ** %`, unary `+ -`, and `abs min max sqrt`);
  `eval` is never used.
- **Read-only external database imports:** The `ot_gates` verification importer opens external
  SQLite databases strictly with URI `mode=ro` so it never modifies or creates WAL/SHM sidecars in
  neighbouring tools' databases.
- **Local web mode (`datum serve`):** By default `datum serve` binds to `127.0.0.1` with no
  sign-in; actor identity comes from `X-Datum-Actor`. If exposing `datum serve` beyond localhost,
  place it behind an authenticating reverse proxy.
- **Human-only governance boundary:** Approving/rejecting decisions, freezing issues, signing
  audited waivers, and confirming/changing requirement thresholds are enforced in
  `datum.service.Datum` and refused for `agent:*` actors across CLI, HTTP API (`403`), and MCP.
