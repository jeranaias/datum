"""Seed a copy of the fictional delta UAV with several weeks of made-up history, for the web UI.

Everything is invented: names, values, dates and people. The script copies the example to ``--out``
(default ``.demo/delta_uav`` in the repo, which git ignores) and replays a design story with a pinned
clock so the charts have time on their x axes:

  week 1  baseline runs (agent); airframe weigh-in correction; proof-load test evidence; issue A.1
  week 2  agent proposes a heavier payload, a person approves, the agent re-runs; long-range variant runs
  week 3  agent proposes a bigger wing, a person rejects it; better cells; issue A.2
  week 4  bench-tested propeller efficiency (endurance goes marginal); a supplier re-quotes the BOM
          (cost goes stale); the agent proposes a heavier battery, awaiting approval
  day 26  the production motor weighs in heavy and is not yet re-run: the dashboard's ripple story

Usage:  python examples/delta_uav/seed.py [--out DIR]   then   datum -C DIR serve
"""
from __future__ import annotations

import argparse
import datetime as dt
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))

from datum.model import Actor, set_clock  # noqa: E402
from datum.service import Datum  # noqa: E402

AGENT = Actor(kind="agent", name="design-agent", model="toy-model-1")
ANA = Actor(kind="person", name="Ana Reviewer")
BEN = Actor(kind="person", name="Ben Analyst")


class Clock:
    def __init__(self, start: dt.datetime):
        self.t = start
        set_clock(self.t)

    def day(self, d: float, hour: int = 9) -> None:
        self.t = (self.t + dt.timedelta(days=d)).replace(hour=hour, minute=0, second=0)
        set_clock(self.t)

    def tick(self, minutes: float = 7) -> None:
        self.t += dt.timedelta(minutes=minutes)
        set_clock(self.t)


def rerun(d: Datum, clock: Clock, actor: Actor = AGENT) -> None:
    while True:
        plan = [n for n in d.rerun_plan() if d.store.load_analyses()[n].command]
        if not plan:
            return
        clock.tick()
        d.run(plan[0], actor)


def seed(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(HERE, out, ignore=shutil.ignore_patterns("out", "tmp", "datum.run.json", "*.html",
                                                            "__pycache__", "index.sqlite", "demo.py", "seed.py"))
    for f in (out / ".datum").rglob("*.json"):
        f.unlink()
    d = Datum(out)
    c = Clock(dt.datetime(2026, 10, 19, 9, 0, tzinfo=dt.timezone.utc))

    # week 1
    rerun(d, c)
    c.day(1, 14)
    d.set_parameter("airframe_mass_kg", 5.3, BEN, note="first-article airframe weighed 0.3 kg over estimate")
    rerun(d, c)
    c.day(1, 11)
    d.add_evidence("R6", "pass", BEN, file="data/proof_load_test.txt", note="proof load 1.5 x limit, held 30 s")
    c.day(1, 16)
    d.issue("A.1", ANA)

    # week 2
    c.day(3, 10)
    dec = d.propose("Payload 2.0 -> 3.0 kg for the larger camera", AGENT, change="payload_mass_kg 2.0 -> 3.0",
                    rationale="Fictional customer asks for the larger gimbal camera. R2 endurance has about "
                              "8 min of slack, enough to absorb the extra kilogram.",
                    evidence=["R2", "performance-0002"], set_values={"payload_mass_kg": 3.0})
    c.day(1, 9)
    d.approve(dec.id, ANA, note="accepted; re-run before A.2")
    rerun(d, c)
    c.day(1, 13)
    d.set_variant("long_range")
    rerun(d, c)
    c.tick(30)
    d.set_variant("baseline")

    # week 3
    c.day(2, 10)
    dec = d.propose("Wing area 1.5 -> 1.6 m2 to lower stall speed", AGENT, change="wing_area_m2 1.5 -> 1.6",
                    rationale="Stall speed rose to 13.1 m/s with the heavier payload; a bigger wing restores "
                              "hand-launch margin.", evidence=["R1", "performance-0003"],
                    set_values={"wing_area_m2": 1.6})
    c.day(1, 15)
    d.reject(dec.id, ANA, note="not needed: R1 still has over 0.9 m/s of slack, and the wing jig is frozen")
    c.day(1, 10)
    d.set_parameter("battery_wh_per_kg", 160, BEN, note="new cell supplier datasheet: 160 Wh/kg at pack level")
    rerun(d, c)
    c.day(1, 16)
    d.issue("A.2", ANA)

    # week 4
    c.day(3, 11)
    d.set_parameter("prop_efficiency", 0.555, BEN, note="bench test of the folding propeller: 55.5 % at cruise")
    rerun(d, c)
    c.day(1, 14)
    bom = out / "data" / "bom.csv"
    bom.write_text(bom.read_text(encoding="utf-8").replace("battery pack,1,600", "battery pack,1,680"),
                   encoding="utf-8", newline="\n")
    c.day(0.1, 15)
    d.propose("Battery 3.0 -> 3.3 kg to restore endurance margin", AGENT, change="battery_mass_kg 3.0 -> 3.3",
              rationale="With the bench-tested propeller efficiency R2 endurance is marginal (inside the 5 % "
                        "band). 0.3 kg more battery buys about 4 minutes.",
              evidence=["R2", "performance-0006"], affects=["R2", "R4"], set_values={"battery_mass_kg": 3.3})
    c.day(1, 9)
    # the morning's news, not yet re-run: the dashboard shows it rippling through the graph
    d.set_parameter("propulsion_mass_kg", 2.14, BEN, note="weighed the production motor and ESC: 140 g over catalogue")
    set_clock(None)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=REPO / ".demo" / "delta_uav")
    args = ap.parse_args()
    out = seed(args.out.resolve())
    d = Datum(out)
    s = d.state()
    print(f"seeded {out}: {len(s.runs)} runs, {len(s.decisions)} decisions, {len(s.issues)} issues; "
          f"requirements {s.req_counts()}; stale {s.stale}")
    print(f"serve it:  datum -C {out} serve --port 8851")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
