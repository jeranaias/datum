"""Seed a copy of the fictional delta UAV with four weeks of made-up history and 4-pillar checks.

Everything is invented: names, values, dates and people. The script copies the example to ``--out``
(default ``.demo/delta_uav`` in the repo, which git ignores) and replays a design story with a pinned
clock so the charts and 4-pillar Release Readiness screen have realistic data:

  week 1  baseline runs across all 4 pillars (agent); airframe weigh-in correction; proof-load evidence; issue A.1
  week 2  agent proposes a heavier payload, a person approves, agent re-runs; long-range variant runs
  week 3  agent proposes a bigger wing, a person rejects it; better cells; issue A.2 (clean gated)
  week 4  bench-tested propeller efficiency (endurance marginal); supplier re-quotes BOM;
          synthetic model ground-effect regression, 1 critical drawing QA defect, 1 blocking assembly
          gate failure, and 2 critical shop-floor findings recorded so all 4 pillars show live gating
  day 26  production motor weighs in heavy (not yet re-run): the dashboard's ripple story

Usage:  python examples/delta_uav/seed.py [--out DIR]   then   datum -C DIR serve
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if importlib.util.find_spec("datum") is None:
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
    analyses = d.store.load_analyses()
    max_iters = max(len(analyses) * 3, 16)
    seen_progress: dict[str, int] = {}
    for _ in range(max_iters):
        plan = [n for n in d.rerun_plan() if analyses[n].command]
        if not plan:
            return
        nxt = plan[0]
        run_count = len(d.store.load_runs())
        if seen_progress.get(nxt) == run_count:
            raise RuntimeError(f"rerun made no progress for analysis {nxt!r} at {run_count} runs")
        seen_progress[nxt] = run_count
        clock.tick()
        d.run(nxt, actor)
    raise RuntimeError(f"rerun exceeded {max_iters} iterations without clearing plan")


def _unique_match(items: list[dict], key: str, value: object, *, label: str) -> dict:
    matches = [item for item in items if isinstance(item, dict) and item.get(key) == value]
    if len(matches) != 1:
        raise ValueError(f"expected single match for {label} ({key}={value!r}), found {len(matches)}")
    return matches[0]


SEED_MARKER = ".datum-seed-output"  # written into every seed output so a re-run knows it may wipe it


def _key(p: Path) -> str:
    return os.path.normcase(os.path.realpath(p))


def _protected_reason(resolved: Path) -> str | None:
    """Why ``resolved`` must never be wiped, even with --force (None when it may be)."""
    target = _key(resolved)
    for label, keep in (("the system temp directory", Path(tempfile.gettempdir())), ("your home directory", Path.home()),
                        ("the datum repository", REPO), ("the example source", HERE)):
        k = _key(keep)
        try:
            covers = os.path.commonpath([target, k]) == target  # the path itself or one of its ancestors
        except ValueError:  # different drives
            covers = False
        if covers:
            return f"{label} ({keep})" if target == k else f"an ancestor of {label} ({keep})"
    return None


def _is_safe_auto_clean_target(resolved: Path) -> bool:
    """Only an empty directory or one an earlier seed.py run marked as its own output is wiped without --force."""
    if _protected_reason(resolved) is not None or not resolved.is_dir():
        return False
    return (resolved / SEED_MARKER).is_file() or not any(resolved.iterdir())


def seed(out: Path, *, force: bool = False) -> Path:
    if out.is_symlink():
        raise ValueError(f"refusing symlink seed destination: {out}")
    resolved_out = out.resolve()
    if resolved_out == Path(resolved_out.anchor):
        raise ValueError(f"refusing filesystem root seed destination: {resolved_out}")
    reason = _protected_reason(resolved_out)
    if reason is not None:
        raise ValueError(f"refusing seed destination {resolved_out}: it is {reason}; pick a subdirectory")
    if resolved_out.exists():
        if not resolved_out.is_dir():
            raise ValueError(f"refusing seed destination that is not a directory: {resolved_out}")
        if not force and not _is_safe_auto_clean_target(resolved_out):
            raise ValueError(
                f"refusing to overwrite {resolved_out}: it is not empty and has no {SEED_MARKER} marker from an "
                "earlier seed run; pass --force (force=True) to wipe it"
            )
        shutil.rmtree(resolved_out)
    shutil.copytree(HERE, resolved_out, ignore=shutil.ignore_patterns("out", "tmp", "datum.run.json", "*.html",
                                                                     "__pycache__", "index.sqlite", "demo.py", "seed.py",
                                                                     SEED_MARKER))
    (resolved_out / SEED_MARKER).write_text("written by examples/delta_uav/seed.py; safe to re-seed over\n",
                                            encoding="utf-8")
    for f in (resolved_out / ".datum").rglob("*.json"):
        f.unlink()
    d = Datum(resolved_out)
    c = Clock(dt.datetime(2026, 10, 19, 9, 0, tzinfo=dt.timezone.utc))
    try:
        return _populate_seed(d, c, resolved_out)
    finally:
        set_clock(None)


def _populate_seed(d: Datum, c: Clock, out: Path) -> Path:

    # week 1 — clean baseline across all 4 pillars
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
    # Intentionally evaluate long_range once, then revert active variant to baseline so trade
    # comparisons see long_range runs while preserving the deterministic 31-run dataset.
    d.set_variant("long_range")
    rerun(d, c)
    c.tick(30)
    d.set_variant("baseline")

    # week 3 — clean A.2 freeze across all 4 pillars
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

    # week 4 — live regressions across all 4 verification pillars for interactive demo
    c.day(3, 11)
    d.set_parameter("prop_efficiency", 0.555, BEN, note="bench test of the folding propeller: 55.5 % at cruise")
    rerun(d, c)

    # Synthetic model ground-effect regression + drawing balloon defect + assembly overlap + shop findings
    c.day(1, 10)
    phys_p = out / "checks" / "model_physics.json"
    phys = json.loads(phys_p.read_text(encoding="utf-8"))
    _unique_match(phys["checks"], "id", "ge_kge_1b", label="model_physics.checks").update(
        passed=False, measured=1.058, error="exceeds <= 1.005 (h/b double-divided)"
    )
    _unique_match(phys["checks"], "id", "ge_phi_td", label="model_physics.checks").update(
        passed=False, measured=0.145, error="below >= 0.80"
    )
    phys["metrics"]["sim_ge_kge_1b"] = 1.058
    phys["metrics"]["sim_ge_phi_td"] = 0.145
    phys["n_fail"] = 2
    phys["passed"] = False
    phys_p.write_text(json.dumps(phys, indent=2) + "\n", encoding="utf-8")

    dwg_p = out / "checks" / "drawing_audit.json"
    dwg = json.loads(dwg_p.read_text(encoding="utf-8"))
    _unique_match(dwg["records"], "pn", "DUAV-AVN-001", label="drawing_audit.records").update(
        r3_c=1, r3_notes="2 missing callout balloons on avionics tray sheet"
    )
    dwg_p.write_text(json.dumps(dwg, indent=2) + "\n", encoding="utf-8")

    gates_p = out / "checks" / "ot_gates.json"
    gates = json.loads(gates_p.read_text(encoding="utf-8"))
    _unique_match(gates["checks"], "id", "ASM-09", label="ot_gates.checks").update(
        ok=False,
        findings=["Avionics tray bracket overlaps nose bulkhead flange by 0.4 mm at op 120"],
    )
    gates_p.write_text(json.dumps(gates, indent=2) + "\n", encoding="utf-8")

    find_p = out / "checks" / "ot_findings.csv"
    find_p.write_text(
        "finding_id,scope,item_id,severity,category,what_is_wrong,fix,where_fix_belongs\n"
        "SYS-01,SYSTEMIC,ALL-COMPOSITE,critical,curing,Cure ramp rate missing from shop traveler,Add 2 C/min ramp note,shop_cfg\n"
        "F-002,ITEM,DUAV-AVN-001,critical,fasteners,Battery strap bolt length undersized by 4 mm,Specify M4x16 SHCS,bom.csv\n"
        "F-001,ITEM,DUAV-WNG-101,minor,notes,Deburr callout uses shorthand,Spell out deburr spec,drawings\n",
        encoding="utf-8",
        newline="\n",
    )
    rerun(d, c)

    c.day(1, 14)
    bom = out / "data" / "bom.csv"
    bom_text = bom.read_text(encoding="utf-8")
    old_row = "battery pack,1,600"
    new_row = "battery pack,1,680"
    if bom_text.count(old_row) != 1:
        raise ValueError(f"expected single {old_row!r} entry in {bom}, found {bom_text.count(old_row)}")
    bom.write_text(bom_text.replace(old_row, new_row, 1), encoding="utf-8", newline="\n")
    c.day(0.1, 15)
    d.propose("Battery 3.0 -> 3.3 kg to restore endurance margin", AGENT, change="battery_mass_kg 3.0 -> 3.3",
              rationale="With the bench-tested propeller efficiency R2 endurance is marginal (inside the 5 % "
                        "band). 0.3 kg more battery buys about 4 minutes.",
              evidence=["R2", "performance-0006"], affects=["R2", "R4"], set_values={"battery_mass_kg": 3.3})
    c.day(1, 9)
    # the morning's news, not yet re-run: the dashboard shows it rippling through the graph
    d.set_parameter("propulsion_mass_kg", 2.14, BEN, note="weighed the production motor and ESC: 140 g over catalogue")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=REPO / ".demo" / "delta_uav")
    ap.add_argument("--force", action="store_true", help="allow wiping an existing directory that is not an earlier seed output "
                         "(the temp, home and repo directories are never wiped)")
    args = ap.parse_args()
    out = seed(args.out, force=args.force)
    d = Datum(out)
    s = d.state()
    print(f"seeded {out}: {len(s.runs)} runs, {len(s.decisions)} decisions, {len(s.issues)} issues; "
          f"requirements {s.req_counts()}; stale {s.stale}")
    print(f"serve it:  datum -C {out} serve --port 8851")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
