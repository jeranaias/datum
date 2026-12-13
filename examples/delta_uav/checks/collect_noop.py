"""Verification artefact collector for declarative analyses routed through registered adapters."""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml


def _resolve_targets(root: Path, analysis_name: str | None) -> list[dict[str, Any]]:
    analyses_path = root / ".datum" / "analyses.yaml"
    if not analyses_path.is_file():
        raise FileNotFoundError(f"missing analyses declaration: {analyses_path}")
    entries = yaml.safe_load(analyses_path.read_text(encoding="utf-8")) or []
    if not isinstance(entries, list):
        raise ValueError(f"invalid analyses.yaml structure in {analyses_path}")
    if analysis_name:
        matches = [e for e in entries if isinstance(e, dict) and e.get("name") == analysis_name]
        if not matches:
            raise KeyError(f"analysis {analysis_name!r} not found in {analyses_path}")
        return matches
    return [
        e for e in entries
        if isinstance(e, dict) and "collect_noop.py" in str(e.get("command", ""))
    ]


def _validate_artefact(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"artefact missing or empty: {path}")
    if path.suffix.lower() == ".json":
        json.loads(path.read_text(encoding="utf-8"))
    elif path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        if not rows or not rows[0]:
            raise ValueError(f"CSV artefact has no header row: {path}")


def collect(root: Path, analysis_name: str | None = None) -> tuple[int, dict[str, Any]]:
    try:
        targets = _resolve_targets(root, analysis_name)
    except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
        payload = {"analysis_id": analysis_name, "collected_count": 0, "missing_count": 1, "errors": [str(exc)]}
        print(json.dumps(payload), file=sys.stderr)
        return 1, payload

    collected: list[str] = []
    missing: list[str] = []
    adapters: list[str] = []
    for entry in targets:
        reader = entry.get("reader") or {}
        adapter = reader.get("adapter")
        if adapter and adapter not in adapters:
            adapters.append(str(adapter))
        patterns: list[str] = []
        if isinstance(entry.get("files"), list):
            patterns.extend(str(p) for p in entry["files"])
        if isinstance(entry.get("files_glob"), list):
            patterns.extend(str(p) for p in entry["files_glob"])
        if not patterns and isinstance(reader.get("file"), str):
            patterns.append(reader["file"])
        if not patterns:
            missing.append(f"{entry.get('name', 'unknown')}: no files declared")
            continue
        for pat in patterns:
            matches = sorted(Path(p) for p in glob.glob(str(root / pat), recursive=True))
            if not matches:
                missing.append(pat)
                continue
            for m in matches:
                try:
                    resolved = m.resolve()
                    if not resolved.is_relative_to(root.resolve()):
                        missing.append(f"{pat} (escapes root)")
                        continue
                    _validate_artefact(resolved)
                    collected.append(str(resolved.relative_to(root.resolve())))
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    missing.append(f"{m.name}: {exc}")

    payload = {
        "analysis_id": analysis_name or "all_declarative",
        "adapter_kinds": adapters,
        "collected_count": len(collected),
        "missing_count": len(missing),
        "collected": collected,
        "missing": missing,
    }
    print(json.dumps(payload))
    if missing or not collected:
        print(f"collection failed: {len(missing)} missing/invalid, {len(collected)} collected", file=sys.stderr)
        return 1, payload
    print(f"collecting verification outputs via adapter ({len(collected)} verified)")
    return 0, payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate declarative verification artefacts before adapter collection.")
    ap.add_argument("--root", type=Path, help="Project root directory (defaults to DATUM_ROOT or example root)")
    ap.add_argument("--analysis", type=str, help="Declared analysis name (defaults to DATUM_ANALYSIS)")
    args = ap.parse_args(argv)
    root = (args.root or Path(os.environ.get("DATUM_ROOT") or Path(__file__).resolve().parents[1])).resolve()
    analysis_name = args.analysis or os.environ.get("DATUM_ANALYSIS")
    code, _ = collect(root, analysis_name)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
