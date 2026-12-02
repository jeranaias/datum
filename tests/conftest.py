"""Shared fixtures: a small synthetic project built in a temp folder (no example data needed)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from datum.model import Actor
from datum.service import Datum

PERSON = Actor(kind="person", name="tester")
AGENT = Actor(kind="agent", name="bot", model="m1")


def write_yaml(path: Path, data) -> None:
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


@pytest.fixture
def chain(tmp_path: Path) -> Datum:
    """Inputs a, b -> analysis A (makes x) -> analysis B (makes y) -> analysis C (makes z).

    A also hashes data/in.txt. Requirements: y <= 10 (margin 1), z >= 0.
    """
    d = Datum.init(tmp_path, "Chain test")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "in.txt").write_text("one\n", encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [
        {"id": "a", "value": 1.0, "unit": "kg", "tolerance": {"abs": 0.1}},
        {"id": "b", "value": 2.0, "tolerance": {"rel": 0.05}},
        {"id": "x", "owner": "A"},
        {"id": "y", "owner": "B"},
        {"id": "z", "owner": "C"},
    ])
    write_yaml(d.store.dir / "analyses.yaml", [
        {"name": "A", "consumes": ["a", "b"], "files": ["data/in.txt"], "produces": ["x"]},
        {"name": "B", "consumes": ["x"], "produces": ["y"]},
        {"name": "C", "consumes": ["y", "b"], "produces": ["z"]},
    ])
    write_yaml(d.store.dir / "requirements.yaml", [
        {"id": "R1", "title": "y limit", "expression": "y", "op": "<=", "threshold": 10, "margin": {"abs": 1}},
        {"id": "R2", "title": "z positive", "expression": "z", "op": ">=", "threshold": 0},
    ])
    return d


def record_all(d: Datum, actor: Actor = AGENT) -> None:
    """Record a consistent set of runs for the chain fixture using current values."""
    from datum.store import sha256_file
    p = d.store.load_parameters()
    h = sha256_file(d.root / "data" / "in.txt")
    v = d.store.load_project().active_variant
    a, b = p["a"].current(v), p["b"].current(v)
    x = a + b
    d.record({"analysis": "A", "inputs": {"a": a, "b": b, "files": {"data/in.txt": h}}, "outputs": {"x": x}}, actor)
    y = 2 * x
    d.record({"analysis": "B", "inputs": {"x": x}, "outputs": {"y": y}}, actor)
    d.record({"analysis": "C", "inputs": {"y": y, "b": b}, "outputs": {"z": y - b}}, actor)


def write_json(path: Path, data) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path
