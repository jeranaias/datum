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
import os
import re
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, unquote

from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
if importlib.util.find_spec("datum") is None:
    sys.path.insert(0, str(REPO / "src"))

from datum.api.app import create_app  # noqa: E402

_SAFE_ISSUE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_TEMP_PREFIX_RE = re.compile(r"(?:[A-Za-z]:)?[/\\][^\s\"']*datum-demo-export-[A-Za-z0-9_-]+[/\\]delta_uav")


def _load_seed():
    spec = importlib.util.spec_from_file_location("delta_uav_seed", REPO / "examples" / "delta_uav" / "seed.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load examples/delta_uav/seed.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sanitize_str(text: str, tmp_root: str) -> str:
    slash_root = tmp_root.replace("\\", "/")
    candidates = (
        f"file://{slash_root}",
        f"file:///{slash_root.lstrip('/')}",
        tmp_root,
        slash_root,
        quote(tmp_root, safe=""),
        quote(slash_root, safe=""),
        tmp_root.replace("\\", "%5C"),
    )
    out = text
    for needle in candidates:
        if needle and needle in out:
            out = out.replace(needle, "examples/delta_uav")
    if "%" in out and "datum-demo-export-" in out:
        decoded = unquote(out)
        if decoded != out:
            replaced = _TEMP_PREFIX_RE.sub("examples/delta_uav", decoded)
            if replaced != decoded:
                out = replaced
    return _TEMP_PREFIX_RE.sub("examples/delta_uav", out)


def _sanitize(obj, tmp_root: str):
    if isinstance(obj, str):
        return _sanitize_str(obj, tmp_root)
    if isinstance(obj, list):
        return [_sanitize(v, tmp_root) for v in obj]
    if isinstance(obj, dict):
        return {
            (_sanitize_str(k, tmp_root) if isinstance(k, str) else k): _sanitize(v, tmp_root)
            for k, v in obj.items()
        }
    return obj


def _safe_pack_filename(issue_name: str) -> str:
    candidate = Path(issue_name).name
    if not candidate or candidate != issue_name or ".." in issue_name or not _SAFE_ISSUE_FILENAME_RE.fullmatch(candidate):
        raise ValueError(f"unsafe issue filename for demo pack export: {issue_name!r}")
    return f"{candidate}.html"


def export_demo(web_dir: Path | None = None, *, max_trade_pairs: int = 256) -> dict[str, int]:
    web = web_dir or (REPO / "web")
    out_json = web / "src" / "demoData.json"
    packs_dir = web / "public" / "packs"
    packs_dir.mkdir(parents=True, exist_ok=True)
    packs_root = packs_dir.resolve()

    seed_mod = _load_seed()
    with tempfile.TemporaryDirectory(prefix="datum-demo-export-") as tmp:
        proj_dir = Path(tmp) / "delta_uav"
        seed_mod.seed(proj_dir)
        app = create_app(root=proj_dir, web_dist=False)

        with TestClient(app) as client:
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

            project = summary.get("project") if isinstance(summary, dict) else None
            if not isinstance(project, dict):
                raise RuntimeError("summary payload missing required 'project' dict")
            variants = project.get("variants")
            issue_names = project.get("issues")
            if not isinstance(variants, list) or not isinstance(issue_names, list):
                raise RuntimeError("summary['project'] missing required 'variants'/'issues' lists")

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

            expected_pack_names: set[str] = set()
            for iss in issues:
                name = iss["name"]
                pack_filename = _safe_pack_filename(name)
                expected_pack_names.add(pack_filename)
                fetch(f"/issues/{quote(name, safe='')}")
                pack_resp = client.get(f"/api/issues/{quote(name, safe='')}/pack")
                pack_resp.raise_for_status()
                pack_html = _sanitize(pack_resp.text, str(proj_dir))
                target = (packs_dir / pack_filename).resolve()
                if not target.is_relative_to(packs_root):
                    raise ValueError(f"resolved pack path escapes packs_dir: {target}")
                target.write_text(pack_html, encoding="utf-8")

            for stale_pack in packs_dir.glob("*.html"):
                if stale_pack.name not in expected_pack_names:
                    stale_pack.unlink()

            refs = [f"issue:{n}" for n in issue_names] + [f"variant:{v}" for v in variants]
            encoded_refs = [(ref, quote(ref, safe="")) for ref in refs]
            pair_count = 0
            for a_raw, a_enc in encoded_refs:
                for b_raw, b_enc in encoded_refs:
                    if a_raw == b_raw:
                        continue
                    if pair_count >= max_trade_pairs:
                        break
                    fetch(f"/trade?a={a_enc}&b={b_enc}")
                    pair_count += 1
                if pair_count >= max_trade_pairs:
                    break

        out_json.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(routes, ensure_ascii=False, separators=(",", ":")) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=".demoData.", suffix=".json.tmp", dir=str(out_json.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, out_json)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        return {"routes": len(routes), "packs": len(issues)}


def main() -> int:
    res = export_demo()
    print(f"datum demo export: {res['routes']} API snapshots, {res['packs']} evidence packs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
