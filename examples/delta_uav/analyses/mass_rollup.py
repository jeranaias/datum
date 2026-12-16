"""Toy mass and CG roll-up (uses the datum helper)."""
import json

import datum

x = datum.inputs()
try:
    with open("data/mass_layout.json", encoding="utf-8") as f:
        layout = json.load(f)
except FileNotFoundError as exc:
    raise SystemExit("mass_layout.json not found at data/mass_layout.json") from exc
except json.JSONDecodeError as exc:
    raise SystemExit(f"mass_layout.json contains invalid JSON: {exc}") from exc

if "x_m" not in layout:
    raise SystemExit("mass_layout.json missing required key 'x_m'")
for key in ("payload", "battery", "airframe", "propulsion"):
    if key not in layout["x_m"]:
        raise SystemExit(f"mass_layout.json missing required key 'x_m.{key}'")
if "fixed_items" not in layout:
    raise SystemExit("mass_layout.json missing required key 'fixed_items'")
for name, it in layout["fixed_items"].items():
    for field in ("mass_kg", "x_m"):
        if field not in it:
            raise SystemExit(f"mass_layout.json missing required key 'fixed_items.{name}.{field}'")
items = {
    "payload": (x["payload_mass_kg"], layout["x_m"]["payload"]),
    "battery": (x["battery_mass_kg"], layout["x_m"]["battery"]),
    "airframe": (x["airframe_mass_kg"], layout["x_m"]["airframe"]),
    "propulsion": (x["propulsion_mass_kg"], layout["x_m"]["propulsion"]),
}
for name, it in layout["fixed_items"].items():
    items[name] = (it["mass_kg"], it["x_m"])

for name, (m, _) in items.items():
    if m <= 0:
        raise SystemExit(f"non-positive mass for component '{name}': {m} kg")
mtow = sum(m for m, _ in items.values())
if mtow <= 0:
    raise SystemExit(f"non-positive total mass (mtow): {mtow} kg")
cg = sum(m * xm for m, xm in items.values()) / mtow
print(f"mtow {mtow:.3f} kg, cg {cg:.4f} m")
datum.record({"mtow_kg": mtow, "cg_x_m": cg})
