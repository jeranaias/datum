"""Synthetic physics-check runner for the fictional Example delta UAV.

Reads checks/model_physics.json, exits 1 when any physics assertion fails (tolerated by Datum via
``tolerate_exit_codes: [1]``) while letting the declared ``model_physics`` reader record the run.

Exit codes:
  0 - all physics checks passed
  1 - physics failures detected (tolerated by analyses.yaml)
  2 - harness / schema error (not tolerated)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    """Run physics checks and exit with the appropriate code."""
    # REM-DAT-0419: resolve root from CLI argument, not parents[1]
    if len(sys.argv) > 1:
        root = Path(sys.argv[1]).resolve()
    else:
        root = Path(__file__).resolve().parents[1]

    json_path = root / "checks" / "model_physics.json"

    # REM-DAT-0414: catch file/parse errors with distinct exit code
    try:
        raw = json_path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        print(f"harness error: {json_path} not found", file=sys.stderr)
        raise SystemExit(2) from exc
    except OSError as exc:
        print(f"harness error: cannot read {json_path}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"harness error: malformed JSON in {json_path}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    # REM-DAT-0415: require n_fail key, validate it is an integer
    if "n_fail" not in data:
        print("harness error: missing required key 'n_fail'", file=sys.stderr)
        raise SystemExit(2)

    n_fail = data["n_fail"]
    if not isinstance(n_fail, int) or isinstance(n_fail, bool):
        print(f"harness error: 'n_fail' must be an integer, got {type(n_fail).__name__}", file=sys.stderr)
        raise SystemExit(2)

    # REM-DAT-0416: validate checks is a list and n_fail is in bounds
    checks = data.get("checks", [])
    if not isinstance(checks, list):
        print(f"harness error: 'checks' must be a list, got {type(checks).__name__}", file=sys.stderr)
        raise SystemExit(2)

    if n_fail < 0 or n_fail > len(checks):
        print(
            f"harness error: n_fail={n_fail} out of range [0, {len(checks)}]",
            file=sys.stderr,
        )
        raise SystemExit(2)

    n_total = len(checks)
    n_pass = n_total - n_fail
    print(f"model_physics: {n_pass}/{n_total} passed")

    # REM-DAT-0417: emit structured per-check failure detail
    if n_fail > 0:
        for check in checks:
            # schema of checks/model_physics.json (and seed.py): id, label, passed, measured, expected, error
            if isinstance(check, dict) and check.get("passed") is False:
                detail = json.dumps({
                    "id": check.get("id", "unknown"),
                    "label": check.get("label"),
                    "expected": check.get("expected"),
                    "measured": check.get("measured"),
                    "unit": check.get("unit"),
                    "error": check.get("error"),
                })
                print(f"FAIL: {detail}")
        raise SystemExit(1)

    raise SystemExit(0)


if __name__ == "__main__":
    main()
