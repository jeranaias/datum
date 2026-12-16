"""Toy static margin (uses the datum helper)."""
import math

import datum

_REQUIRED_KEYS = ("x_np_m", "cg_x_m", "mac_m")
_UNITS = "MAC"  # static margin is a fraction of the mean aerodynamic chord, not a length
_FRAME = "x_aft_positive"

x = datum.inputs()

# REM-DAT-0407: validate every required key exists and is a real number.
for _k in _REQUIRED_KEYS:
    if _k not in x:
        raise ValueError(f"missing/non-numeric input: {_k}")
    if not isinstance(x[_k], (int, float)) or isinstance(x[_k], bool):
        raise ValueError(f"missing/non-numeric input: {_k}")

if not x["mac_m"] > 0:
    raise ValueError(f"mac_m must be positive, got {x['mac_m']!r}")

sm = (x["x_np_m"] - x["cg_x_m"]) / x["mac_m"]

# An unstable (sm < 0) or very stable design is a result for R3 to judge, not an analysis error;
# only a value that is not a number at all is refused.
if not math.isfinite(sm):
    raise ValueError(f"static_margin={sm} is not finite; check x_np_m, cg_x_m and mac_m")

# REM-DAT-0409: record full-precision value; round only at render time.
datum.record({
    "static_margin": sm,
    "units": _UNITS,
    "frame": _FRAME,
})
