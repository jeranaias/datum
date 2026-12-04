"""Synthetic physics-check runner for the fictional Example delta UAV.

Reads checks/model_physics.json, exits 1 when any physics assertion fails (tolerated by Datum via
``tolerate_exit_codes: [1]``) while letting the declared ``model_physics`` reader record the run.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
data = json.loads((ROOT / "checks" / "model_physics.json").read_text(encoding="utf-8"))
n_fail = int(data.get("n_fail", 0))
print(f"model_physics: {len(data.get('checks', [])) - n_fail}/{len(data.get('checks', []))} passed")
raise SystemExit(1 if n_fail > 0 else 0)
