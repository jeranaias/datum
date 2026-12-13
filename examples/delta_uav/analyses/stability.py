"""Toy static margin (uses the datum helper)."""
import datum

_REQUIRED_KEYS = ("x_np_m", "cg_x_m", "mac_m")
_UNITS = "m"
_FRAME = "x_aft_positive"

x = datum.inputs()

# REM-DAT-0407: validate every required key exists and is a real number.
for _k in _REQUIRED_KEYS:
    if _k not in x:
        raise ValueError(f"missing/non-numeric input: {_k}")
    if not isinstance(x[_k], (int, float)) or isinstance(x[_k], bool):
        raise ValueError(f"missing/non-numeric input: {_k}")

# REM-DAT-0408: reject mismatched unit hints at the input boundary.
if "units" in x and x["units"] != _UNITS:
    raise ValueError(f"unsupported units: {x['units']!r}, expected {_UNITS!r}")

sm = (x["x_np_m"] - x["cg_x_m"]) / x["mac_m"]

# REM-DAT-0408: sanity bound for a well-formed subsonic airframe.
if not (0 < sm < 1):
    raise ValueError(
        f"static_margin={sm} is outside the plausible (0, 1) range "
        "— possible unit or frame mismatch."
    )

# REM-DAT-0409: record full-precision value; round only at render time.
datum.record({
    "static_margin": sm,
    "units": _UNITS,
    "frame": _FRAME,
})
