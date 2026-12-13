"""Toy unit-cost roll-up. Knows nothing about Datum: it writes out/cost.csv and Datum reads it with the CSV
adapter declared in analyses.yaml. (It takes the mass from --inputs / DATUM_INPUTS_FILE, or argv[1].)"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import tempfile
from pathlib import Path

_MAX_MTOW_KG = 500.0
_MASS_KEY_SCALES: tuple[tuple[str, float], ...] = (
    ("mtow_kg", 1.0),
    ("max_takeoff_mass_kg", 1.0),
    ("mtow_g", 0.001),
)


def _fail(message: str, *, code: str = "COST_INPUT_ERROR", exit_code: int = 1) -> None:
    payload = {"failures": [{"code": code, "message": message}]}
    print(json.dumps(payload), file=sys.stderr)
    raise SystemExit(exit_code)


def _resolve_root() -> Path:
    env_root = os.environ.get("DATUM_PROJECT_ROOT") or os.environ.get("DATUM_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return Path(__file__).resolve().parents[1]


def _load_mtow_kg(argv: list[str]) -> float:
    ap = argparse.ArgumentParser(description="Compute unit cost roll-up from BOM and MTOW.")
    ap.add_argument("mtow", nargs="?", type=float, help="Optional explicit takeoff mass in kg")
    ap.add_argument("--inputs", type=Path, help="Path to runner inputs JSON file (overrides DATUM_INPUTS_FILE)")
    ap.add_argument("--max-mtow-kg", type=float, default=_MAX_MTOW_KG, help="Upper sanity bound in kg")
    args = ap.parse_args(argv)

    max_mtow = args.max_mtow_kg
    if not math.isfinite(max_mtow) or max_mtow <= 0:
        _fail(f"invalid --max-mtow-kg sanity bound: {max_mtow!r}", code="INVALID_BOUND")

    if args.mtow is not None:
        mtow = float(args.mtow)
    else:
        inputs_env = os.environ.get("DATUM_INPUTS_FILE")
        inputs_path = args.inputs or (Path(inputs_env) if inputs_env else None)
        if inputs_path is None:
            _fail(
                "missing DATUM_INPUTS_FILE environment variable (pass --inputs, positional mtow, or set DATUM_INPUTS_FILE)",
                code="MISSING_DATUM_INPUTS_FILE",
            )
        if not inputs_path.is_file():
            _fail(f"inputs file does not exist: {inputs_path}", code="INPUTS_FILE_NOT_FOUND")
        try:
            doc = json.loads(inputs_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            _fail(f"failed to parse inputs JSON {inputs_path}: {exc}", code="INVALID_INPUTS_JSON")

        raw_inputs = doc.get("inputs") if isinstance(doc, dict) else None
        if not isinstance(raw_inputs, dict):
            _fail(f"inputs JSON missing object 'inputs': {inputs_path}", code="MISSING_INPUTS_OBJECT")

        mtow = None
        for key, scale in _MASS_KEY_SCALES:
            if key in raw_inputs and raw_inputs[key] is not None:
                val = raw_inputs[key]
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    _fail(f"input '{key}' must be numeric, got {val!r}", code="INVALID_MASS_TYPE")
                mtow = float(val) * scale
                break
        if mtow is None:
            expected = ", ".join(k for k, _ in _MASS_KEY_SCALES)
            _fail(f"inputs missing mass key (expected one of: {expected})", code="MISSING_MASS_KEY")

    if not math.isfinite(mtow) or mtow <= 0.0 or mtow > max_mtow:
        _fail(
            f"mtow_kg={mtow!r} outside valid kg range (0, {max_mtow}]",
            code="MASS_OUT_OF_RANGE",
        )
    return mtow


def _parse_number(raw: str | None, *, row_num: int, column: str, integer: bool = False) -> float | int:
    if raw is None:
        _fail(f"BOM row {row_num}: missing column '{column}'", code="MISSING_BOM_COLUMN")
    cleaned = raw.lstrip("\ufeff").strip().replace(",", "").lstrip("$")
    if not cleaned:
        _fail(f"BOM row {row_num}: empty value in column '{column}'", code="EMPTY_BOM_CELL")
    try:
        if integer:
            num = int(cleaned)
            if num <= 0:
                _fail(f"BOM row {row_num}: '{column}' must be > 0, got {num}", code="INVALID_BOM_VALUE")
            return num
        val = float(cleaned)
    except ValueError:
        _fail(f"BOM row {row_num}: invalid value {raw!r} in column '{column}'", code="INVALID_BOM_CELL")
    if not math.isfinite(val) or val < 0.0:
        _fail(f"BOM row {row_num}: '{column}' must be finite and >= 0, got {val!r}", code="INVALID_BOM_VALUE")
    return val


def main(argv: list[str] | None = None) -> int:
    mtow = _load_mtow_kg(sys.argv[1:] if argv is None else argv)
    root = _resolve_root()
    bom_path = (root / "data" / "bom.csv").resolve()
    out_path = (root / "out" / "cost.csv").resolve()

    if not bom_path.is_file():
        _fail(f"BOM file not found: {bom_path}", code="BOM_NOT_FOUND")

    with bom_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or ())
        missing_cols = {"qty", "unit_cost_usd"} - fields
        if missing_cols:
            _fail(f"BOM {bom_path} missing required columns: {sorted(missing_cols)}", code="MISSING_BOM_COLUMNS")
        parts = 0.0
        for idx, row in enumerate(reader, start=2):
            qty = _parse_number(row.get("qty"), row_num=idx, column="qty", integer=True)
            unit_cost = _parse_number(row.get("unit_cost_usd"), row_num=idx, column="unit_cost_usd")
            parts += qty * unit_cost

    assembly = 60.0 * mtow  # toy: assembly and test labour scale with mass
    total = parts + assembly

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".cost.", suffix=".csv.tmp", dir=str(out_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["parts_usd", "assembly_usd", "unit_cost_usd"])
            writer.writerow([repr(parts), repr(assembly), repr(total)])
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, out_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    print(f"cost: bom={bom_path} out={out_path} parts={parts} assembly={assembly} total={total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
