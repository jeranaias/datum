"""Toy drag polar for a straight-trailing-edge delta (uses the datum helper)."""
import json
import math
import os
import sys

import datum

x = datum.inputs()
with open("data/geometry.json", encoding="utf-8") as f:
    g = json.load(f)

# --- REM-DAT-0381: validate required inputs before any division ---
_errors: list[str] = []
for _key in ("wing_area_m2", "span_m"):
    if _key not in x:
        _errors.append(f"missing parameter {_key}")
for _key in ("oswald_e", "skin_friction_cf", "swet_over_sref",
             "cd_misc", "apex_x_m", "clmax"):
    if _key not in g:
        _errors.append(f"missing geometry key {_key}")
if not _errors:
    S, b = x["wing_area_m2"], x["span_m"]
    if S <= 0:
        _errors.append(f"wing_area_m2 must be > 0, got {S}")
    if b <= 0:
        _errors.append(f"span_m must be > 0, got {b}")
    if g["oswald_e"] <= 0:
        _errors.append(f"oswald_e must be > 0, got {g['oswald_e']}")
if _errors:
    print("aero_polar: input validation failed: " + "; ".join(_errors))
    sys.exit(1)

S, b = x["wing_area_m2"], x["span_m"]
ar = b * b / S
k = 1.0 / (math.pi * g["oswald_e"] * ar)
cd0 = g["skin_friction_cf"] * g["swet_over_sref"] + g["cd_misc"]
root_chord = 2.0 * S / b               # triangle planform
mac = 2.0 / 3.0 * root_chord
x_mac_le = g["apex_x_m"] + root_chord / 3.0
x_np = x_mac_le + 0.25 * mac           # toy: quarter-MAC neutral point

os.makedirs("out", exist_ok=True)
with open("out/polar.csv", "w", encoding="utf-8") as f:
    f.write("cl,cd\n")
    for i in range(0, 15):
        cl = 0.1 * i
        f.write(f"{cl:.2f},{cd0 + k * cl * cl:.5f}\n")

datum.record({"cd0": round(cd0, 5), "k": round(k, 5), "cl_max": round(g["clmax"], 5), "x_np_m": round(x_np, 4),
              "mac_m": round(mac, 4)}, artefacts=["out/polar.csv"])
