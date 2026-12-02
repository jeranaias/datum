"""Toy stall speed and endurance. Deliberately uses NO datum import: it reads the inputs file the runner
provides and writes the datum.run.json stanza with plain json, to show the zero-dependency contract."""
import json
import math
import os

RHO, G = 1.225, 9.81

with open(os.environ["DATUM_INPUTS_FILE"], encoding="utf-8") as f:
    x = json.load(f)["inputs"]

W = x["mtow_kg"] * G
S = x["wing_area_m2"]
vs = math.sqrt(2 * W / (RHO * S * x["cl_max"]))
cl_mp = math.sqrt(3 * x["cd0"] / x["k"])          # minimum-power lift coefficient
v_mp = math.sqrt(2 * W / (RHO * S * cl_mp))
cd = x["cd0"] + x["k"] * cl_mp ** 2
power_w = W * cd / cl_mp * v_mp / x["prop_efficiency"]
energy_wh = 0.8 * x["battery_mass_kg"] * x["battery_wh_per_kg"]   # 80 % usable
endurance_min = energy_wh / power_w * 60

stanza = {
    "analysis": "performance",
    "inputs": dict(x, files={}),
    "outputs": {"stall_speed_ms": round(vs, 3), "endurance_min": round(endurance_min, 2),
                "best_endurance_speed_ms": round(v_mp, 3)},
}
with open(os.environ.get("DATUM_RUN_FILE", "datum.run.json"), "w", encoding="utf-8") as f:
    json.dump(stanza, f, indent=2)
