# Example delta UAV (fictional)

A made-up small delta-wing UAV with nine toy analyses across all four verification pillars (`Aircraft`, `Software & model`, `Drawings`, `Build & manufacturing`). Every name and number is invented.

| analysis | pillar | how it records | consumes / watches | produces |
|---|---|---|---|---|
| `mass_rollup` | `aircraft` | Python helper | four input masses, `data/mass_layout.json` | `mtow_kg`, `cg_x_m` |
| `aero_polar` | `aircraft` | Python helper | `wing_area_m2`, `span_m`, `data/geometry.json` | `cd0`, `k`, `cl_max`, `x_np_m`, `mac_m` |
| `performance` | `aircraft` | plain JSON, no Datum import | mass, polar, battery | `stall_speed_ms`, `endurance_min` |
| `stability` | `aircraft` | Python helper | `cg_x_m`, `x_np_m`, `mac_m` | `static_margin` |
| `cost` | `aircraft` | CSV adapter | `mtow_kg`, `data/bom.csv` | `unit_cost_usd` |
| `model_physics` | `model` | `model_physics` importer (`tolerate_exit_codes: [1]`) | `checks/model_physics.json` | `sim_ixz_sign_failures`, `sim_ge_hb_failures` |
| `drawing_audit` | `drawings` | `drawing_review` importer | `checks/drawing_audit.json` | `dwg_qa_issued_critical` |
| `assembly_gates` | `build` | `ot_gates` importer | `checks/ot_gates.json` | `ot_asm_gates_checked`, `ot_asm_gates_blocking_fail`, `ot_asm_critical_findings` |
| `build_findings` | `build` | `ot_findings` importer (`files_glob`) | `checks/ot_findings*.csv` | `ot_findings_issued_critical` |

Requirements R1–R5, M1–M2, D1, and B1–B3 (`B1` is a non-waivable hard gate) are evaluated from runs; R6 is a test requirement verified by attaching evidence. Run `python demo.py` (from anywhere) to see the full loop in a temp copy, `python seed.py` to populate `.demo/delta_uav` with four weeks of history for the web UI, or work in place with `datum -C examples/delta_uav status`.
