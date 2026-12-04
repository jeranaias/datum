"""Export deterministic read-only demo JSON and Evidence Packs from examples/delta_uav/seed.py.

Runs the real ``examples/delta_uav/seed.py`` generator in a temporary directory, queries the
live FastAPI ``TestClient`` for every read endpoint used by the 11-page web UI, and writes:

- ``web/src/demoData.json`` — keyed by API path + query string (consumed only in ``--mode demo``)
- ``web/public/packs/<issue>.html`` — self-contained A4 Issue Evidence Packs

Usage:
    python web/scripts/export_demo_data.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from datum.api.app import create_app  # noqa: E402


def _load_seed():
    spec = importlib.util.spec_from_file_location("delta_uav_seed", REPO / "examples" / "delta_uav" / "seed.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sanitize(obj, tmp_root: str):
    if isinstance(obj, str):
        return obj.replace(tmp_root, "examples/delta_uav").replace(tmp_root.replace("\\", "/"), "examples/delta_uav")
    if isinstance(obj, list):
        return [_sanitize(v, tmp_root) for v in obj]
    if isinstance(obj, dict):
        return {k: _sanitize(v, tmp_root) for k, v in obj.items()}
    return obj


def export_demo(web_dir: Path | None = None) -> dict[str, int]:
    web = web_dir or (REPO / "web")
    out_json = web / "src" / "demoData.json"
    packs_dir = web / "public" / "packs"
    packs_dir.mkdir(parents=True, exist_ok=True)

    seed_mod = _load_seed()
    with tempfile.TemporaryDirectory(prefix="datum-demo-export-") as tmp:
        proj_dir = Path(tmp) / "delta_uav"
        seed_mod.seed(proj_dir)
        app = create_app(root=proj_dir, web_dist=False)
        client = TestClient(app)

        routes: dict[str, object] = {}

        def fetch(path: str):
            r = client.get(f"/api{path}")
            r.raise_for_status()
            data = _sanitize(r.json(), str(proj_dir))
            routes[path] = data
            return data

        summary = fetch("/summary")
        fetch("/project")
        fetch("/home")
        fetch("/graph")
        fetch("/readiness")
        fetch("/labels")
        fetch("/stale")
        fetch("/rerun/plan")
        waivers = fetch("/waivers")
        reqs = fetch("/requirements")
        params = fetch("/parameters")
        analyses = fetch("/analyses")
        runs = fetch("/runs")
        decisions = fetch("/decisions")
        issues = fetch("/issues")
        fetch("/issues/precheck")

        variants = summary["project"]["variants"]
        issue_names = summary["project"]["issues"]

        for v in variants:
            fetch(f"/readiness?variant={quote(v, safe='')}")
            fetch(f"/issues/precheck?variant={quote(v, safe='')}")
        for w in waivers:
            fetch(f"/waivers/{quote(w['id'], safe='')}")
        for req in reqs:
            fetch(f"/requirements/{quote(req['id'], safe='')}")
        for p in params:
            fetch(f"/parameters/{quote(p['id'], safe='')}")
        for a in analyses:
            fetch(f"/analyses/{quote(a['name'], safe='')}")
        for run in runs:
            fetch(f"/runs/{quote(run['id'], safe='')}")
        for d in decisions:
            fetch(f"/decisions/{quote(d['id'], safe='')}")
        for iss in issues:
            name = iss["name"]
            fetch(f"/issues/{quote(name, safe='')}")
            pack_resp = client.get(f"/api/issues/{quote(name, safe='')}/pack")
            pack_resp.raise_for_status()
            pack_html = _sanitize(pack_resp.text, str(proj_dir))
            (packs_dir / f"{name}.html").write_text(pack_html, encoding="utf-8")

        refs = [f"issue:{n}" for n in issue_names] + [f"variant:{v}" for v in variants]
        for a in refs:
            for b in refs:
                fetch(f"/trade?a={quote(a, safe='')}&b={quote(b, safe='')}")

        out_json.write_text(
            json.dumps(routes, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        return {"routes": len(routes), "packs": len(issues)}


def main() -> int:
    res = export_demo()
    print(f"datum demo export: {res['routes']} API snapshots, {res['packs']} evidence packs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
