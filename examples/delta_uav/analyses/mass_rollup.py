"""Toy mass and CG roll-up (uses the datum helper)."""
import json

import datum

x = datum.inputs()
with open("data/mass_layout.json", encoding="utf-8") as f:
    layout = json.load(f)

items = {
    "payload": (x["payload_mass_kg"], layout["x_m"]["payload"]),
    "battery": (x["battery_mass_kg"], layout["x_m"]["battery"]),
    "airframe": (x["airframe_mass_kg"], layout["x_m"]["airframe"]),
    "propulsion": (x["propulsion_mass_kg"], layout["x_m"]["propulsion"]),
}
for name, it in layout["fixed_items"].items():
    items[name] = (it["mass_kg"], it["x_m"])

mtow = sum(m for m, _ in items.values())
cg = sum(m * xm for m, xm in items.values()) / mtow
print(f"mtow {mtow:.3f} kg, cg {cg:.4f} m")
datum.record({"mtow_kg": round(mtow, 4), "cg_x_m": round(cg, 4)})
