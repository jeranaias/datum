"""Validation and hardening tests for Datum's site/ and .github/ configurations."""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
GITHUB_DIR = REPO / ".github"
SITE_DIR = REPO / "site"

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
EXPR_RE = re.compile(r"\$\{\{.*?\}\}", re.DOTALL)


def _workflow_files() -> list[Path]:
    return sorted((GITHUB_DIR / "workflows").glob("*.yml"))


def _issue_template_files() -> list[Path]:
    return sorted((GITHUB_DIR / "ISSUE_TEMPLATE").glob("*.yml"))


def _mjs_files() -> list[Path]:
    files = list(SITE_DIR.glob("*.mjs"))
    files.extend((SITE_DIR / "scripts").glob("*.mjs"))
    files.extend((SITE_DIR / "src").glob("*.mjs"))
    return sorted(files)


def test_github_workflows_parse_and_harden():
    workflows = _workflow_files()
    assert workflows, "Expected at least one workflow under .github/workflows/"

    for wf_path in workflows:
        data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        assert isinstance(data, dict), f"{wf_path.name} must parse to a YAML mapping"
        # Note: PyYAML (YAML 1.1) parses unquoted `on:` as boolean True unless quoted.
        on_section = data.get("on") if "on" in data else data.get(True)
        assert isinstance(on_section, dict), f"{wf_path.name} missing 'on' triggers"

        top_perms = data.get("permissions")
        assert isinstance(top_perms, dict), f"{wf_path.name} must set top-level permissions"
        assert top_perms == {"contents": "read"}, (
            f"{wf_path.name} top-level permissions must be least-privilege contents: read, got {top_perms}"
        )

        jobs = data.get("jobs", {})
        assert isinstance(jobs, dict) and jobs, f"{wf_path.name} must declare jobs"
        for job_id, job in jobs.items():
            assert isinstance(job, dict)
            for step in job.get("steps", []):
                uses = step.get("uses")
                if uses:
                    assert "@" in uses, f"{wf_path.name}:{job_id} unpinned action {uses}"
                    _, ref = uses.rsplit("@", 1)
                    assert SHA40_RE.match(ref), f"{wf_path.name}:{job_id} action must pin 40-char SHA: {uses}"
                    if uses.startswith("actions/checkout@"):
                        with_cfg = step.get("with") or {}
                        assert with_cfg.get("persist-credentials") is False, (
                            f"{wf_path.name}:{job_id} checkout must set persist-credentials: false"
                        )
                run_cmd = step.get("run")
                if isinstance(run_cmd, str):
                    assert not EXPR_RE.search(run_cmd), (
                        f"{wf_path.name}:{job_id} must pass expressions via env:, not inline in run:"
                    )
                    for py_match in re.finditer(r"python -c '([^']+)'", run_cmd):
                        ast.parse(textwrap.dedent(py_match.group(1)))
                if isinstance(uses, str) and uses.startswith("actions/upload-artifact@"):
                    with_cfg = step.get("with") or {}
                    assert with_cfg.get("if-no-files-found") != "ignore", (
                        f"{wf_path.name}:{job_id} upload-artifact must not ignore missing failure reports"
                    )


def test_pages_workflow_deploy_restrictions():
    pages_data = yaml.safe_load((GITHUB_DIR / "workflows" / "pages.yml").read_text(encoding="utf-8"))
    jobs = pages_data["jobs"]
    assert jobs["build"].get("permissions") == {"contents": "read"}
    deploy = jobs["deploy"]
    assert deploy.get("if") == "github.ref == 'refs/heads/main'"
    assert deploy.get("permissions") == {"contents": "read", "pages": "write", "id-token": "write"}


def test_issue_templates_parse_and_enforce_hygiene():
    templates = _issue_template_files()
    assert {p.name for p in templates} >= {
        "config.yml",
        "bug_report.yml",
        "adapter_or_staleness.yml",
        "feature_request.yml",
    }

    for path in templates:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict), f"{path.name} must parse to a YAML mapping"

    cfg = yaml.safe_load((GITHUB_DIR / "ISSUE_TEMPLATE" / "config.yml").read_text(encoding="utf-8"))
    assert cfg.get("blank_issues_enabled") is False
    urls = [item["url"] for item in cfg.get("contact_links", [])]
    assert "https://github.com/jeranaias/datum/security/advisories/new" in urls
    assert "https://github.com/jeranaias/datum/discussions" in urls

    bug = yaml.safe_load((GITHUB_DIR / "ISSUE_TEMPLATE" / "bug_report.yml").read_text(encoding="utf-8"))
    bug_fields = {item["id"]: item for item in bug["body"] if "id" in item}
    assert bug_fields["commit"]["validations"]["required"] is True
    assert bug_fields["surface"]["validations"]["required"] is True
    assert all(opt.get("required") is True for opt in bug_fields["scope_and_hygiene"]["attributes"]["options"])

    adapter = yaml.safe_load((GITHUB_DIR / "ISSUE_TEMPLATE" / "adapter_or_staleness.yml").read_text(encoding="utf-8"))
    adapter_fields = {item["id"]: item for item in adapter["body"] if "id" in item}
    assert adapter_fields["hygiene_confirm"]["attributes"]["options"][0]["required"] is True
    assert adapter_fields["version"]["validations"]["required"] is True

    feat = yaml.safe_load((GITHUB_DIR / "ISSUE_TEMPLATE" / "feature_request.yml").read_text(encoding="utf-8"))
    feat_fields = {item["id"]: item for item in feat["body"] if "id" in item}
    assert feat_fields["boundaries_confirm"]["attributes"]["options"][0]["required"] is True


def test_site_package_json_and_lockfile_valid():
    pkg = json.loads((SITE_DIR / "package.json").read_text(encoding="utf-8"))
    assert pkg["name"] == "datum-site"
    assert pkg["type"] == "module"
    for key in ("sync", "demo", "og", "build", "dev", "preview"):
        assert key in pkg["scripts"]
    assert "npm run sync" in pkg["scripts"]["build"]
    assert "npm run demo" in pkg["scripts"]["build"]
    assert "npm run og" in pkg["scripts"]["build"]

    lock = json.loads((SITE_DIR / "package-lock.json").read_text(encoding="utf-8"))
    assert isinstance(lock.get("packages"), dict) and len(lock["packages"]) > 0


def test_site_mjs_syntax_via_node_check():
    mjs_files = _mjs_files()
    assert len(mjs_files) >= 6
    for path in mjs_files:
        proc = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"node --check failed for {path}:\n{proc.stderr}"


def test_site_references_match_canonical_repo():
    # Every media file referenced via ${base}media/... must exist in docs/images/.
    images_dir = REPO / "docs" / "images"
    available_media = {p.name for p in images_dir.iterdir() if p.is_file()}
    for src_file in (SITE_DIR / "src").rglob("*"):
        if src_file.suffix not in {".astro", ".ts", ".mjs"}:
            continue
        txt = src_file.read_text(encoding="utf-8")
        for match in re.findall(r"\$\{base\}media/([A-Za-z0-9._-]+\.(?:webp|gif|png|jpe?g))", txt):
            assert match in available_media, f"{src_file} references missing docs/images/{match}"

    # Every src/datum/adapters/*.py or tests/test_*.py path printed in site pages must exist.
    for page in (SITE_DIR / "src" / "pages").rglob("*.astro"):
        txt = page.read_text(encoding="utf-8")
        for rel in re.findall(r"src/datum/adapters/[a-z0-9_]+\.py", txt):
            assert (REPO / rel).is_file(), f"{page} cites missing {rel}"
        for rel in re.findall(r"tests/test_[a-z0-9_]+\.py", txt):
            assert (REPO / rel).is_file(), f"{page} cites missing {rel}"

    # Every AppTour demoPreset must resolve in demo.astro presets or extraHashes.
    tour_txt = (SITE_DIR / "src" / "components" / "AppTour.astro").read_text(encoding="utf-8")
    demo_txt = (SITE_DIR / "src" / "pages" / "demo.astro").read_text(encoding="utf-8")
    demo_presets = set(re.findall(r"\{\s*id:\s*'([a-z0-9_-]+)'", demo_txt))
    demo_presets.update(re.findall(r"^\s*([a-z0-9_-]+):\s*'#/", demo_txt, re.MULTILINE))
    for preset in re.findall(r"demoPreset:\s*'([a-z0-9_-]+)'", tour_txt):
        assert preset in demo_presets, f"AppTour demoPreset {preset!r} missing from demo.astro"


def test_site_styles_zero_cdn_and_dark_token_parity():
    for css_file in (SITE_DIR / "src" / "styles").glob("*.css"):
        txt = css_file.read_text(encoding="utf-8")
        assert not re.search(r"https?://", txt, re.IGNORECASE), f"External URL found in {css_file.name}"

    tokens = (SITE_DIR / "src" / "styles" / "tokens.css").read_text(encoding="utf-8")
    m_media = re.search(
        r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root:not\(\[data-theme='light'\]\)\s*\{([^}]+)\}",
        tokens,
    )
    m_attr = re.search(r":root\[data-theme='dark'\]\s*\{([^}]+)\}", tokens)
    assert m_media and m_attr, "Missing expected dark theme blocks in tokens.css"
    norm = lambda block: [line.strip() for line in block.strip().splitlines() if line.strip()]  # noqa: E731
    assert norm(m_media.group(1)) == norm(m_attr.group(1)), "Dark theme token blocks must stay identical"

    sheet_css = (SITE_DIR / "src" / "styles" / "sheet.css").read_text(encoding="utf-8")
    assert "transition: all" not in sheet_css
    assert ":focus-visible" in sheet_css
    assert "@media (prefers-reduced-motion: reduce)" in sheet_css
    assert "@media (scripting: none)" in sheet_css


def test_sync_scripts_execute_cleanly_in_isolated_copy(tmp_path: Path):
    # Copy only minimal inputs + site/ into tmp_path so tests never mutate the repo tree.
    work = tmp_path / "repo"
    shutil.copytree(SITE_DIR, work / "site", ignore=shutil.ignore_patterns("node_modules", "dist", ".astro"))
    shutil.copytree(REPO / "docs", work / "docs")
    (work / "examples" / "delta_uav").mkdir(parents=True)
    shutil.copy2(REPO / "examples" / "delta_uav" / "README.md", work / "examples" / "delta_uav" / "README.md")
    (work / "src" / "datum" / "adapters").mkdir(parents=True)
    shutil.copy2(REPO / "src" / "datum" / "adapters" / "__init__.py", work / "src" / "datum" / "adapters" / "__init__.py")
    shutil.copy2(REPO / "src" / "datum" / "mcp.py", work / "src" / "datum" / "mcp.py")
    (work / "web" / "src").mkdir(parents=True)
    shutil.copy2(REPO / "web" / "src" / "App.tsx", work / "web" / "src" / "App.tsx")
    shutil.copy2(REPO / "web" / "src" / "demoData.json", work / "web" / "src" / "demoData.json")
    shutil.copytree(REPO / "web" / "public" / "packs", work / "web" / "public" / "packs")

    # Add a doc fixture with a fenced `# Fake H1` before the real H1 to verify fence-aware parsing.
    docs_sync = subprocess.run(
        ["node", str(work / "site" / "scripts" / "sync-docs.mjs")],
        cwd=work / "site",
        capture_output=True,
        text=True,
        check=False,
    )
    assert docs_sync.returncode == 0, docs_sync.stderr

    data_sync = subprocess.run(
        ["node", str(work / "site" / "scripts" / "sync-data.mjs")],
        cwd=work / "site",
        capture_output=True,
        text=True,
        check=False,
    )
    assert data_sync.returncode == 0, data_sync.stderr

    site_json = json.loads((work / "site" / "src" / "data" / "site.json").read_text(encoding="utf-8"))
    assert site_json["hasDemoData"] is True
    assert site_json["counts"]["pillars"] == 4
    assert site_json["counts"]["analyses"] == 9
    assert site_json["counts"]["analysesStale"] == 4
    assert site_json["counts"]["requirements"] == 12
    assert site_json["counts"]["runs"] == 31
    assert site_json["counts"]["decisions"] == 3
    assert site_json["counts"]["issues"] == 2
    assert site_json["counts"]["adapters"] == 5
    assert site_json["counts"]["importers"] == 4
    assert site_json["counts"]["mcpTools"] == 7
    assert site_json["counts"]["uiSections"] == 11
    assert site_json["ripple"] is not None

    # og.mjs should exit 0 gracefully when @resvg/resvg-js is absent in offline test image.
    og_run = subprocess.run(
        ["node", str(work / "site" / "scripts" / "og.mjs")],
        cwd=work / "site",
        capture_output=True,
        text=True,
        check=False,
    )
    assert og_run.returncode == 0, og_run.stderr

    # build-demo.mjs must fail cleanly and remove stale public/demo/app when web/package.json is absent.
    stale_app = work / "site" / "public" / "demo" / "app"
    stale_app.mkdir(parents=True)
    (stale_app / "stale.txt").write_text("old", encoding="utf-8")
    demo_run = subprocess.run(
        ["node", str(work / "site" / "scripts" / "build-demo.mjs")],
        cwd=work / "site",
        capture_output=True,
        text=True,
        check=False,
    )
    assert demo_run.returncode != 0
    assert not stale_app.exists()
    demo_status = json.loads((work / "site" / "src" / "data" / "demo.json").read_text(encoding="utf-8"))
    assert demo_status["built"] is False and demo_status["reason"] == "web/ is not present"


@pytest.mark.parametrize("snippet,expected_title", [
    ("```sh\n# not the title\n```\n# Real Heading\n\nBody paragraph.\n", "Real Heading"),
    ("~~~~yaml\n# also not title\n~~~~\n# Second Real\n\nBody.\n", "Second Real"),
    ("```sh\n~~~\n# still inside backtick fence\n```\n# Real After Mismatch\n", "Real After Mismatch"),
    ("    ```sh\n    # indented 4 spaces not a fence\n# Real After Indented\n", "Real After Indented"),
])
def test_sync_docs_fence_aware_h1_parsing(tmp_path: Path, snippet: str, expected_title: str):
    work = tmp_path / "repo"
    shutil.copytree(SITE_DIR, work / "site", ignore=shutil.ignore_patterns("node_modules", "dist", ".astro"))
    shutil.copytree(REPO / "docs", work / "docs")
    (work / "examples" / "delta_uav").mkdir(parents=True)
    shutil.copy2(REPO / "examples" / "delta_uav" / "README.md", work / "examples" / "delta_uav" / "README.md")
    (work / "docs" / "QUICKSTART.md").write_text(snippet, encoding="utf-8")

    proc = subprocess.run(
        ["node", str(work / "site" / "scripts" / "sync-docs.mjs")],
        cwd=work / "site",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    emitted = (work / "site" / "src" / "content" / "docs" / "quickstart.md").read_text(encoding="utf-8")
    assert f"title: {json.dumps(expected_title)}" in emitted


def test_sync_docs_blocks_traversal_and_missing_sources(tmp_path: Path):
    work = tmp_path / "repo"
    shutil.copytree(SITE_DIR, work / "site", ignore=shutil.ignore_patterns("node_modules", "dist", ".astro"))
    shutil.copytree(REPO / "docs", work / "docs")
    (work / "examples" / "delta_uav").mkdir(parents=True)
    shutil.copy2(REPO / "examples" / "delta_uav" / "README.md", work / "examples" / "delta_uav" / "README.md")

    # Parent traversal link must NOT be emitted into GitHub blob URLs.
    (work / "docs" / "QUICKSTART.md").write_text(
        "# Quickstart\n\nSee [bad](../../etc/passwd) and [good](CONCEPTS.md).\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["node", str(work / "site" / "scripts" / "sync-docs.mjs")],
        cwd=work / "site",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    emitted = (work / "site" / "src" / "content" / "docs" / "quickstart.md").read_text(encoding="utf-8")
    assert "etc/passwd)" in emitted and "blob/main/../" not in emitted
    assert "(/datum/docs/concepts/)" in emitted

    # Missing source must fail BEFORE destroying pre-existing output files.
    (work / "docs" / "QUICKSTART.md").unlink()
    sentinel = work / "site" / "src" / "content" / "docs" / "concepts.md"
    assert sentinel.is_file()
    fail_proc = subprocess.run(
        ["node", str(work / "site" / "scripts" / "sync-docs.mjs")],
        cwd=work / "site",
        capture_output=True,
        text=True,
        check=False,
    )
    assert fail_proc.returncode != 0
    assert sentinel.is_file()



def _demo_iframe_sandbox() -> set[str]:
    demo_txt = (SITE_DIR / "src" / "pages" / "demo.astro").read_text(encoding="utf-8")
    values = re.findall(r"""setAttribute\(\s*['"]sandbox['"]\s*,\s*['"]([^'"]*)['"]\s*\)""", demo_txt)
    values += re.findall(r"""<iframe\b[^>]*\bsandbox\s*=\s*['"]([^'"]*)['"]""", demo_txt)
    assert len(values) == 1, f"expected exactly one sandbox value for the demo iframe, found {values!r}"
    return set(values[0].split())


def test_demo_iframe_sandbox_is_not_escapable_and_allows_open_pack():
    tokens = _demo_iframe_sandbox()
    # allow-scripts + allow-same-origin together let the frame remove its own sandbox.
    assert not {"allow-scripts", "allow-same-origin"} <= tokens, tokens
    assert "allow-scripts" in tokens, "the demo is a React app and needs scripts"
    # web/src/pages/Issues.tsx opens the evidence pack with target="_blank"; it must open as a normal tab.
    assert {"allow-popups", "allow-popups-to-escape-sandbox"} <= tokens, tokens
    issues_tsx = (REPO / "web" / "src" / "pages" / "Issues.tsx").read_text(encoding="utf-8")
    assert re.search(r'href=\{packHref\(i\.name\)\}\s+target="_blank"', issues_tsx)


def test_demo_page_does_not_touch_opaque_frame_location():
    # Without allow-same-origin the frame is cross-origin to the page: location reads/writes throw,
    # and a concrete postMessage targetOrigin never matches.
    demo_txt = (SITE_DIR / "src" / "pages" / "demo.astro").read_text(encoding="utf-8")
    assert "contentWindow.location" not in demo_txt
    assert "location.origin);" not in demo_txt


def test_site_has_no_numeric_literal_fallbacks_for_live_counts():
    offenders = []
    for path in sorted((SITE_DIR / "src").rglob("*")):
        if path.suffix not in {".astro", ".ts", ".mjs", ".js", ".tsx"} or "data" in path.relative_to(SITE_DIR).parts:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\?\?\s*-?\d", line):
                offenders.append(f"{path.relative_to(REPO)}:{lineno}: {line.strip()}")
    assert not offenders, "made-up fallback numbers for live counts:\n" + "\n".join(offenders)


def test_hero_gate_facts_come_from_live_pillars():
    hero = (SITE_DIR / "src" / "components" / "HeroRipple.astro").read_text(encoding="utf-8")
    assert "Aircraft: 5 stale" not in hero
    assert re.search(r"facts:\s*gateFacts", hero)


def _isolated_sync_data_copy(tmp_path: Path, with_demo_data: bool) -> Path:
    work = tmp_path / "repo"
    shutil.copytree(SITE_DIR, work / "site", ignore=shutil.ignore_patterns("node_modules", "dist", ".astro", "data"))
    (work / "src" / "datum" / "adapters").mkdir(parents=True)
    shutil.copy2(REPO / "src" / "datum" / "adapters" / "__init__.py", work / "src" / "datum" / "adapters" / "__init__.py")
    shutil.copy2(REPO / "src" / "datum" / "mcp.py", work / "src" / "datum" / "mcp.py")
    (work / "web" / "src").mkdir(parents=True)
    shutil.copy2(REPO / "web" / "src" / "App.tsx", work / "web" / "src" / "App.tsx")
    if with_demo_data:
        shutil.copy2(REPO / "web" / "src" / "demoData.json", work / "web" / "src" / "demoData.json")
    return work


def _run_sync_data(work: Path, ci: bool) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "CI"}
    env["GITHUB_SHA"] = "0123456789abcdef"  # the copy is not a git checkout; keep the commit check out of the way
    if ci:
        env["CI"] = "1"
    return subprocess.run(
        ["node", str(work / "site" / "scripts" / "sync-data.mjs")],
        cwd=work / "site",
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def test_sync_data_fails_in_ci_without_demo_data(tmp_path: Path):
    work = _isolated_sync_data_copy(tmp_path, with_demo_data=False)
    proc = _run_sync_data(work, ci=True)
    assert proc.returncode != 0, proc.stdout
    assert "demo data missing" in proc.stderr
    assert not (work / "site" / "src" / "data" / "site.json").exists()


def test_sync_data_warns_locally_without_demo_data(tmp_path: Path):
    work = _isolated_sync_data_copy(tmp_path, with_demo_data=False)
    proc = _run_sync_data(work, ci=False)
    assert proc.returncode == 0, proc.stderr
    assert "demo data missing" in proc.stderr
    site_json = json.loads((work / "site" / "src" / "data" / "site.json").read_text(encoding="utf-8"))
    assert site_json["hasDemoData"] is False
    assert site_json["counts"]["runs"] is None


def test_sync_data_passes_in_ci_with_demo_data(tmp_path: Path):
    work = _isolated_sync_data_copy(tmp_path, with_demo_data=True)
    proc = _run_sync_data(work, ci=True)
    assert proc.returncode == 0, proc.stderr
    site_json = json.loads((work / "site" / "src" / "data" / "site.json").read_text(encoding="utf-8"))
    assert site_json["hasDemoData"] is True
