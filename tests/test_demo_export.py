"""Verify the static read-only browser demo snapshot and Evidence Packs are complete and clean."""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEMO_JSON = REPO / "web" / "src" / "demoData.json"
PACKS_DIR = REPO / "web" / "public" / "packs"

REQUIRED_ROUTES = [
    "/summary",
    "/project",
    "/home",
    "/graph",
    "/readiness",
    "/stale",
    "/requirements",
    "/parameters",
    "/analyses",
    "/runs",
    "/decisions",
    "/decisions/D-0003",
    "/issues",
    "/issues/A.2",
    "/issues/precheck",
    "/trade?a=issue%3AA.2&b=variant%3Along_range",
]


def test_demo_snapshot_covers_all_core_routes():
    assert DEMO_JSON.is_file(), "Run `python web/scripts/export_demo_data.py` to generate web/src/demoData.json"
    data = json.loads(DEMO_JSON.read_text(encoding="utf-8"))
    for route in REQUIRED_ROUTES:
        assert route in data, f"Missing route {route} in demoData.json"
    assert len(data["/readiness"]["pillars"]) == 4
    assert len(data["/requirements"]) == 12
    assert len(data["/runs"]) == 31


def test_demo_evidence_packs_present():
    for issue in ("A.1", "A.2"):
        p = PACKS_DIR / f"{issue}.html"
        assert p.is_file(), f"Missing static Evidence Pack {p}"
        txt = p.read_text(encoding="utf-8")
        assert "Example delta UAV" in txt
        assert f"Issue {issue}" in txt or issue in txt
