"""Toy static margin (uses the datum helper)."""
import datum

x = datum.inputs()
sm = (x["x_np_m"] - x["cg_x_m"]) / x["mac_m"]
datum.record({"static_margin": round(sm, 4)})
