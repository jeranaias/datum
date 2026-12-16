"""Clean-room firewall: the Apache-2.0 open core must not import or mention proprietary systems.

Scans source, docs (including the published JSON Schemas under docs/contracts), examples and the
web/site sources for every forbidden name, both as imports and as plain text, case-insensitively and
tolerant of the usual separators ("QuotePro", "quote_pro", "Physics V&V", "alembic_qa_cell").
The tests/ tree is not scanned because this list itself lives there.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

# The forbidden names, each with a pattern tolerant of case and separators.
_SEP = r"[\s_\-.]?"
FORBIDDEN = {
    "thornveil": rf"thorn{_SEP}veil",
    "quotepro": rf"quote{_SEP}pro(?![a-z])",
    "datum_cev": rf"datum{_SEP}cev(?![a-z])",
    "linetwin": rf"line{_SEP}twin",
    "physics_vv": rf"physics{_SEP}v\s*(?:&|and|_)?\s*v(?![a-z])",
    "qa_cell": rf"(?<![a-z0-9])qa{_SEP}cell",
    "alembic": r"alembic",
    "lanchester": r"lanchester",
}
FORBIDDEN_RE = {name: re.compile(pat, re.IGNORECASE) for name, pat in FORBIDDEN.items()}

SCAN_DIRS = ("src", "docs", "examples", "web/src", "web/scripts", "site/src", "site/scripts", "ci", ".github")
SCAN_TOP_LEVEL = ("README.md", "NOTICE", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "pyproject.toml")
TEXT_SUFFIXES = {
    ".py", ".pyi", ".md", ".json", ".yaml", ".yml", ".toml", ".txt", ".cfg", ".ini", ".csv",
    ".ts", ".tsx", ".js", ".mjs", ".cjs", ".astro", ".html", ".css", ".svg", ".sh", ".ps1",
}
SKIP_PARTS = {"node_modules", "dist", ".astro", "__pycache__", ".datum-cache"}


def _scanned_files() -> list[Path]:
    files: list[Path] = []
    for d in SCAN_DIRS:
        root = REPO_ROOT / d
        if not root.is_dir():
            continue
        for p in root.rglob("*"):
            if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES and not SKIP_PARTS.intersection(p.relative_to(REPO_ROOT).parts):
                files.append(p)
    files.extend(REPO_ROOT / f for f in SCAN_TOP_LEVEL if (REPO_ROOT / f).is_file())
    return sorted(files)


def text_violations(text: str) -> list[str]:
    hits = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for name, rx in FORBIDDEN_RE.items():
            if rx.search(line):
                hits.append(f"{lineno}: {name}")
    return hits


def import_violations(source: str, filename: str) -> list[str]:
    hits = []
    for node in ast.walk(ast.parse(source, filename=filename)):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = [node.module]
        for mod in modules:
            for name, rx in FORBIDDEN_RE.items():
                if rx.search(mod):
                    hits.append(f"{node.lineno}: import {mod} ({name})")
    return hits


def test_scan_covers_the_contract_schemas_and_source():
    rels = {p.relative_to(REPO_ROOT).as_posix() for p in _scanned_files()}
    assert "docs/contracts/EvidenceEnvelopeV1.json" in rels
    assert "docs/contracts/ManufacturingHandoffV1.json" in rels
    assert "src/datum/wire_contracts.py" in rels


@pytest.mark.parametrize(
    "sample",
    [
        "Thornveil", "QuotePro", "quote_pro", "datum_cev", "LineTwin", "line-twin", "Physics V&V", "physics_vv",
        "alembic_qa_cell", "QA cell", "Alembic", "LANCHESTER",
    ],
)
def test_detector_catches_each_spelling(sample):
    assert text_violations(f'producer = "{sample}"'), sample


@pytest.mark.parametrize("sample", ["quote provided", "datum_cevian", "aqua cell", "physics validation", "opentraveler", "x-example-qa"])
def test_detector_ignores_lookalikes(sample):
    assert text_violations(sample) == [], sample


def test_detector_catches_imports():
    src = "import alembic\nfrom thornveil.core import x\nimport datum_cev.plugin\n"
    assert len(import_violations(src, "<sample>")) == 3


def test_open_core_tree_has_no_proprietary_references():
    violations: list[str] = []
    for path in _scanned_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        violations += [f"{rel}:{v}" for v in text_violations(text)]
        if path.suffix == ".py":
            violations += [f"{rel}:{v}" for v in import_violations(text, rel)]
    assert violations == [], "open-core firewall violations:\n" + "\n".join(violations)
