# Example delta UAV (fictional)

A made-up small delta-wing UAV with five toy analyses. Every name and number is invented.

| analysis | how it records | consumes | produces |
|---|---|---|---|
| `mass_rollup` | Python helper | four input masses, `data/mass_layout.json` | `mtow_kg`, `cg_x_m` |
| `aero_polar` | Python helper | `wing_area_m2`, `span_m`, `data/geometry.json` | `cd0`, `k`, `cl_max`, `x_np_m`, `mac_m` |
| `performance` | plain JSON, no Datum import | mass, polar, battery | `stall_speed_ms`, `endurance_min` |
| `stability` | Python helper | `cg_x_m`, `x_np_m`, `mac_m` | `static_margin` |
| `cost` | CSV adapter (tool knows nothing of Datum) | `mtow_kg`, `data/bom.csv` | `unit_cost_usd` |

Requirements R1 to R5 are evaluated from runs; R6 is a test requirement verified by attaching
evidence. Run `python demo.py` (from anywhere) to see the full loop in a temp copy, or work
in place with `datum -C examples/delta_uav status`.
