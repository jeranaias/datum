"""WP-6 full E2E regression on examples/delta_uav + Apache 2.0 public repo leak scan."""
from __future__ import annotations

import json
import re
import shutil
import struct
from pathlib import Path

from typer.testing import CliRunner

from datum.cli import app

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "delta_uav"
runner = CliRunner()


def _cli(root: Path, *args: str, actor: str = "person:Chief Reviewer", code: int = 0) -> str:
    res = runner.invoke(app, ["--root", str(root), "--actor", actor, *args])
    assert res.exit_code == code, f"datum {' '.join(args)} -> {res.exit_code}\n{res.output}"
    return res.output


def test_delta_uav_four_pillar_regression_waiver_fix_and_clean_issue(tmp_path: Path):
    """Green baseline -> synthetic physics regression -> refused -> audited waiver -> fix -> green -> clean issue + pack."""
    dest = tmp_path / "delta_uav"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("out", "tmp", "datum.run.json", "*.html",
                                                                 "__pycache__", "index.sqlite"))
    for f in (dest / ".datum").rglob("*.json"):
        f.unlink()

    # 1. Green baseline across all 4 pillars
    _cli(dest, "rerun", "--stale", "--yes", actor="agent:ci:v2")
    _cli(dest, "evidence", "add", "R6", "--result", "pass", "--file", "data/proof_load_test.txt")
    pre_ok = json.loads(_cli(dest, "issue", "precheck", "--json", code=0))
    assert pre_ok["ok"] is True and pre_ok["counts"]["pillars_green"] == 4
    _cli(dest, "issue", "A.1")

    # 2. Introduce synthetic model-physics regression -> file hash changes -> stale -> re-run turns M2 red!
    phys_file = dest / "checks" / "model_physics.json"
    orig_phys = phys_file.read_text(encoding="utf-8")
    broken = json.loads(orig_phys)
    broken["checks"][1].update(passed=False, measured=1.06, error="exceeds <= 1.005")
    broken["n_fail"] = 1
    broken["passed"] = False
    phys_file.write_text(json.dumps(broken, indent=2), encoding="utf-8")

    # Stale immediately lights up model_physics
    stale_out = _cli(dest, "stale", code=2)
    assert "model_physics" in stale_out
    # Re-run records exit_code=1 cleanly via tolerate_exit_codes: [1]
    _cli(dest, "run", "model_physics", actor="agent:ci:v2")
    req_mod = _cli(dest, "req", "--domain", "model", code=3)
    assert "M2" in req_mod and "FAIL" in req_mod

    # 3. Clean issue refused; agent waiver refused; audited human waiver succeeds
    _cli(dest, "issue", "A.2-GROUND", code=1)
    _cli(dest, "issue", "A.2-GROUND", "--waive", "auto", actor="agent:ci:v2", code=1)
    w_out = _cli(
        dest, "issue", "A.2-GROUND",
        "--waive", "Ground-taxi check only; model ground-effect fix in progress",
        "--waive-scope", "Static ground run only",
        "--waive-mitigation", "Manual envelope check signed",
        "--waive-expires", "2026-12-31",
        "--waive-items", "M2",
    )
    assert "WAIVED (W-0001" in w_out
    assert "W-0001" in _cli(dest, "waivers")

    # 4. Fix regression -> re-run -> all 4 pillars green -> clean issue A.2 + evidence pack!
    phys_file.write_text(orig_phys, encoding="utf-8")
    _cli(dest, "stale", code=2)
    _cli(dest, "rerun", "--stale", "--yes", actor="agent:ci:v2")
    pre_clean = json.loads(_cli(dest, "issue", "precheck", "--json", code=0))
    assert pre_clean["ok"] is True and pre_clean["counts"]["pillars_green"] == 4
    _cli(dest, "issue", "A.2")
    pack_path = dest / "pack-A.2-GROUND.html"
    _cli(dest, "issue", "pack", "A.2-GROUND", "-o", str(pack_path))
    html = pack_path.read_text(encoding="utf-8")
    assert "4-Pillar readiness matrix" in html and "W-0001" in html and "Static ground run only" in html


def test_seed_script_runs_cleanly_in_temp(tmp_path: Path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("delta_uav_seed", EXAMPLE / "seed.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = mod.seed(tmp_path / "seeded_uav")
    pre = json.loads(_cli(out, "issue", "precheck", "--json", code=3))
    assert pre["ok"] is False and len(pre["pillars"]) == 4
    # All 4 pillars have requirements populated
    assert all(p["counts"]["total"] >= 1 for p in pre["pillars"])


def test_public_repo_hygiene_no_local_paths_or_private_metadata():
    """Verify the public repo contains no local workstation paths, personal emails, session URLs, or image metadata."""
    patterns = [
        re.compile(r"[A-Za-z]:\\Users\\|/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/", re.IGNORECASE),
        re.compile(r"[A-Za-z0-9._%+-]+@(?:gmail|yahoo|outlook|hotmail|icloud|protonmail)\.com", re.IGNORECASE),
        re.compile(r"https?://[^\s)]*(?:/code/sess[a-z]+_[0-9a-zA-Z]+|/c/[0-9a-f-]{16,})", re.IGNORECASE),
    ]
    scan_roots = [
        REPO / "src", REPO / "web" / "src", REPO / "web" / "scripts",
        REPO / "site" / "src", REPO / "site" / "scripts",
        REPO / "tests", REPO / "examples", REPO / "docs", REPO / "README.md",
    ]
    hits: list[str] = []
    this_file = Path(__file__).resolve()
    for root in scan_roots:
        if not root.exists():
            continue
        paths = [root] if root.is_file() else [
            p for p in root.rglob("*")
            if p.is_file() and p.suffix in {".py", ".ts", ".tsx", ".css", ".json", ".yaml", ".yml", ".csv", ".md", ".astro", ".mjs"}
            and "__pycache__" not in p.parts
        ]
        for p in paths:
            if p.resolve() == this_file:
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
            for pat in patterns:
                for m in pat.finditer(text):
                    hits.append(f"{p.relative_to(REPO)}: {m.group(0)!r}")
    # Also ensure tracked PNG/WebP assets under docs/images/ carry no text/EXIF/XMP/time metadata chunks.
    img_dir = REPO / "docs" / "images"
    if img_dir.is_dir():
        for png in sorted(img_dir.glob("*.png")):
            data = png.read_bytes()
            pos = 8
            while pos + 8 <= len(data):
                length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
                name = ctype.decode("latin1")
                if name in {"tEXt", "iTXt", "zTXt", "eXIf", "tIME"}:
                    hits.append(f"{png.relative_to(REPO)}: forbidden PNG chunk {name}")
                pos += 12 + length
        for webp in sorted(img_dir.glob("*.webp")):
            data = webp.read_bytes()
            pos = 12  # skip RIFF + size + WEBP
            while pos + 8 <= len(data):
                ctype = data[pos:pos + 4].decode("latin1")
                length = struct.unpack("<I", data[pos + 4:pos + 8])[0]
                if ctype in {"EXIF", "XMP "}:
                    hits.append(f"{webp.relative_to(REPO)}: forbidden WebP chunk {ctype}")
                pos += 8 + length + (length % 2)
    assert not hits, "Public repo hygiene violations:\n" + "\n".join(hits[:20])
