"""Scripted Datum demo on the fictional "Example delta UAV".

Copies this example to a scratch folder (the repo copy is never modified), then:

 1. an agent runs every analysis (baseline) and all requirements pass;
 2. a person attaches the proof-load test report and issues A.1;
 3. an agent proposes a heavier payload; the agent cannot approve it; a person approves;
 4. `datum stale` lights up the mass roll-up and everything downstream, and issuing A.2 is refused;
 5. the agent re-runs the stale analyses in dependency order, the requirements pass again;
 6. a person issues A.2 and writes the HTML report.

Usage:  python examples/delta_uav/demo.py [--out DIR]
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "src"
AGENT = "agent:example-agent:toy-model-1"
PERSON = "person:reviewer"
_DEFAULT_TIMEOUT_S = 600


def copy_example(dest: Path) -> None:
    ignore = shutil.ignore_patterns("out", "tmp", "datum.run.json", "datum-report.html", "index.sqlite",
                                    "__pycache__", "demo.py")
    shutil.copytree(HERE, dest, ignore=ignore, dirs_exist_ok=True)
    # Remove all runtime JSON state under .datum (runs, decisions, evidence, issues, waivers, etc.)
    # while keeping declarative YAML config files untouched.
    datum_dir = dest / ".datum"
    if datum_dir.exists():
        for f in datum_dir.rglob("*.json"):
            f.unlink()


def datum(root: Path, *args: str, actor: str = PERSON, ok_codes: tuple[int, ...] = (0,),
          timeout_s: int = _DEFAULT_TIMEOUT_S) -> int:
    shown = " ".join(a if " " not in a else f'"{a}"' for a in args)
    print(f"\n$ datum --actor {actor} {shown}", flush=True)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if importlib.util.find_spec("datum") is None:
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(SRC) + (os.pathsep + existing if existing else "")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "datum.cli", "--root", str(root), "--actor", actor, *args],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        raise SystemExit(f"demo step timed out after {timeout_s}s ({actor}): datum {shown} ({exc})") from exc
    out = (proc.stdout + proc.stderr).rstrip()
    if out:
        lines = out.splitlines()
        if len(lines) > 120:
            lines = lines[:40] + [f"... ({len(lines) - 80} lines omitted) ..."] + lines[-40:]
        print("\n".join("  " + line for line in lines), flush=True)
    if proc.returncode not in ok_codes:
        raise SystemExit(f"demo step failed (exit {proc.returncode}): datum {shown}")
    if ok_codes != (0,):
        if proc.returncode == 0:
            raise SystemExit(f"demo expected nonzero status {ok_codes} but exited 0: datum {shown}")
        if ok_codes == (1,) and not re.search(r"refus|human|agent|cannot|only|blocked|gate|fail", out, re.IGNORECASE):
            raise SystemExit(f"demo expected refusal diagnostic for exit 1: datum {shown}")
        if ok_codes == (2,) and "stale" not in out.lower():
            raise SystemExit(f"demo expected 'stale' diagnostic for exit 2: datum {shown}")
    return proc.returncode


def _latest_run_id(root: Path, analysis: str) -> str:
    if importlib.util.find_spec("datum") is None and str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    from datum.store import Store

    matches = [r.id for r in Store(root).load_runs() if r.analysis == analysis]
    if not matches:
        raise SystemExit(f"no {analysis!r} run found under {root} to cite as decision evidence")
    return matches[-1]


def banner(text: str) -> None:
    print(f"\n=== {text} " + "=" * max(0, 72 - len(text)), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, help="folder to run the demo in (default: a new temp folder)")
    ap.add_argument("--force", action="store_true", help="allow wiping an existing --out directory with .datum/")
    args = ap.parse_args()
    if args.out is None:
        root = Path(tempfile.mkdtemp(prefix="datum-demo-"))
    else:
        if args.out.is_symlink():
            raise SystemExit(f"refusing symlink --out path: {args.out}")
        root = args.out.resolve()
        if root == Path(root.anchor):
            raise SystemExit(f"refusing filesystem root --out path: {root}")
        if root.exists() and any(root.iterdir()):
            if not (root / ".datum").exists():
                raise SystemExit(f"refusing to overwrite non-empty directory without .datum/: {root}")
            if not args.force:
                raise SystemExit(f"existing demo directory {root}; pass --force to replace it")
            shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    copy_example(root)
    print(f"demo project: {root}")

    banner("1. baseline: an agent runs everything")
    datum(root, "status")
    datum(root, "rerun", "--stale", "--yes", actor=AGENT)
    datum(root, "req")

    banner("2. a person attaches test evidence and issues A.1")
    datum(root, "evidence", "add", "R6", "--result", "pass", "--file", "data/proof_load_test.txt",
          "--note", "synthetic proof-load test record")
    datum(root, "issue", "A.1", actor=AGENT, ok_codes=(1,))
    datum(root, "issue", "A.1")

    banner("3. a design change: heavier payload, proposed by the agent")
    perf_run_id = _latest_run_id(root, "performance")
    datum(root, "decide", "propose", "--title", "Payload 2.0 -> 3.0 kg for the larger camera",
          "--why", "fictional customer request; R2 endurance has 8 min of slack",
          "--set", "payload_mass_kg=3.0", "--evidence", "R2", "--evidence", perf_run_id, actor=AGENT)
    datum(root, "decide", "approve", "D-0001", actor=AGENT, ok_codes=(1,))
    datum(root, "decide", "approve", "D-0001", "--note", "accepted; re-run before A.2")

    banner("4. what is stale now?")
    datum(root, "stale", ok_codes=(2,))
    datum(root, "req")
    datum(root, "issue", "A.2", ok_codes=(1,))

    banner("5. the agent re-runs the stale analyses in dependency order")
    datum(root, "rerun", "--stale", actor=AGENT)
    datum(root, "rerun", "--stale", "--yes", actor=AGENT)
    datum(root, "req")

    banner("6. a person issues A.2 and writes the report")
    datum(root, "issue", "A.2")
    datum(root, "status")
    datum(root, "report")
    print(f"\nopen {root / 'datum-report.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
