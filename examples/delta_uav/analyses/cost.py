"""Toy unit-cost roll-up. Knows nothing about Datum: it writes out/cost.csv and Datum reads it with the CSV
adapter declared in analyses.yaml. (It takes the mass from the runner's inputs file, or argv[1].)"""
import csv
import json
import os
import sys

if len(sys.argv) > 1:
    mtow = float(sys.argv[1])
else:
    with open(os.environ["DATUM_INPUTS_FILE"], encoding="utf-8") as f:
        mtow = json.load(f)["inputs"]["mtow_kg"]

with open("data/bom.csv", newline="", encoding="utf-8") as f:
    parts = sum(int(r["qty"]) * float(r["unit_cost_usd"]) for r in csv.DictReader(f))
assembly = 60.0 * mtow            # toy: assembly and test labour scale with mass
total = parts + assembly

os.makedirs("out", exist_ok=True)
with open("out/cost.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["parts_usd", "assembly_usd", "unit_cost_usd"])
    w.writerow([round(parts, 2), round(assembly, 2), round(total, 2)])
