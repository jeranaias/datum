"""Basic UI smoke test: the built web app is served, deep-links, and carries every page.

Skipped when web/dist has not been built (`cd web && npm run build`). A browser walk of every page
is done by hand with Playwright; this test only guards the wiring a release depends on.
"""
import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from datum.api.app import create_app  # noqa: E402

from conftest import record_all  # noqa: E402

DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
pytestmark = pytest.mark.skipif(not (DIST / "index.html").exists(), reason="web/dist not built")

ROUTES = ["/", "/readiness", "/requirements", "/requirements/R1", "/graph", "/graph?node=a:mass", "/parameters",
          "/parameters/span", "/analyses", "/analyses/mass", "/runs", "/stale", "/decisions", "/decisions/new",
          "/issues", "/issues/freeze", "/issues/A.1", "/trade?a=variant:baseline&b=variant:baseline"]

# One heading or label per page, so a page dropped from the bundle fails the test.
PAGE_TEXT = ["Release readiness", "What changed", "Evidence chain", "Dependency graph", "Value over time", "Input checks for the latest run",
             "Inputs used vs current", "Advanced: input matrix", "Propose a decision", "Approve or reject", "Freeze an issue",
             "Requirements at freeze", "Trade view", "No page here", "Human-only", "How one change spreads", "What to do next", "Record a new result"]


@pytest.fixture
def client(chain):
    record_all(chain)
    return TestClient(create_app(chain.root, web_dist=DIST))


def test_every_route_serves_the_app_shell(client):
    for r in ROUTES:
        res = client.get(r)
        assert res.status_code == 200, r
        assert '<div id="root">' in res.text, r


def test_bundle_is_served_and_contains_every_page(client):
    html = client.get("/").text
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
    js = [a for a in assets if a.endswith(".js")]
    css = [a for a in assets if a.endswith(".css")]
    assert js and css
    bundle = "".join(client.get(a).text for a in js)
    for a in css:
        res = client.get(a)
        assert res.status_code == 200 and "--accent" in res.text
    for text in PAGE_TEXT:
        assert text in bundle, text
    assert "X-Datum-Actor" in bundle  # the name box reaches the API


def test_api_still_wins_over_the_spa(client):
    assert client.get("/api/summary").status_code == 200
    rd = client.get("/api/readiness")
    assert rd.status_code == 200 and len(rd.json()["pillars"]) == 4
    assert client.get("/api/nope").status_code == 404
    assert client.get("/assets/missing.js").status_code == 404
