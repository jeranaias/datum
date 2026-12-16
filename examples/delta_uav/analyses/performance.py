"""Toy stall speed and endurance. Deliberately uses NO datum import: it reads the inputs file the runner
provides and writes the datum.run.json stanza with plain json, to show the zero-dependency contract."""
import json
import math
import os
import tempfile

RHO, G = 1.225, 9.81
BATTERY_USABLE_FRACTION = 0.8
SECONDS_PER_MINUTE = 60

_inputs_path = os.environ.get("DATUM_INPUTS_FILE")
if not _inputs_path:
    raise SystemExit(
        "performance analysis: DATUM_INPUTS_FILE environment variable is not set"
    )
with open(_inputs_path, encoding="utf-8") as f:
    x = json.load(f)["inputs"]

_POSITIVE_KEYS = [
    "mtow_kg", "wing_area_m2", "cl_max", "cd0", "k",
    "prop_efficiency", "battery_mass_kg", "battery_wh_per_kg",
]
for _key in _POSITIVE_KEYS:
    _val = x.get(_key)
    if _val is None or not isinstance(_val, (int, float)) or not math.isfinite(_val) or _val <= 0:
        raise ValueError(f"invalid {_key}: expected finite > 0, got {_val!r}")

W = x["mtow_kg"] * G
S = x["wing_area_m2"]
vs = math.sqrt(2 * W / (RHO * S * x["cl_max"]))
cl_mp = math.sqrt(3 * x["cd0"] / x["k"])          # minimum-power lift coefficient
v_mp = math.sqrt(2 * W / (RHO * S * cl_mp))
cd = x["cd0"] + x["k"] * cl_mp ** 2
power_w = W * cd / cl_mp * v_mp / x["prop_efficiency"]
if power_w <= 0 or not math.isfinite(power_w):
    raise ValueError(f"invalid power_w: expected finite > 0, got {power_w!r}")
energy_wh = BATTERY_USABLE_FRACTION * x["battery_mass_kg"] * x["battery_wh_per_kg"]
endurance_min = energy_wh / power_w * SECONDS_PER_MINUTE

stanza = {
    "analysis": "performance",
    "inputs": dict(x),
    "assumptions": {
        "battery_usable_fraction": BATTERY_USABLE_FRACTION,
        "seconds_per_minute": SECONDS_PER_MINUTE,
    },
    "outputs": {"stall_speed_ms": vs, "endurance_min": endurance_min,
                "best_endurance_speed_ms": v_mp},
}
_run_file = os.environ.get("DATUM_RUN_FILE", "datum.run.json")
_dir = os.path.dirname(os.path.abspath(_run_file)) or "."
_tmp_fd, _tmp_path = tempfile.mkstemp(dir=_dir, suffix=".tmp")
try:
    with os.fdopen(_tmp_fd, "w", encoding="utf-8") as f:
        json.dump(stanza, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(_tmp_path, _run_file)
except BaseException:
    try:
        os.unlink(_tmp_path)
    except OSError:
        pass
    raise
