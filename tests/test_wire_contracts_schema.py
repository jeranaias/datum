"""Producer naming, published JSON Schemas and local-path leak rules of the open wire contracts."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from datum.wire_contracts import (
    CONTRACT_MODELS,
    LOCAL_PATH_LEAK_RE,
    AgentActor,
    ArtifactDigest,
    EvidenceEnvelopeV1,
    contract_json_schema_text,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FAKE_SHA = "c" * 64


def _envelope(**overrides) -> EvidenceEnvelopeV1:
    fields = dict(
        envelope_id="env_x",
        producer_system="opentraveler",
        producer_version="0.1.0",
        domain="build",
        analysis_name="assembly_gates",
        actor=AgentActor(name="worker", model="test-model-v1", verified_via="stdio_sandbox"),
        measurement_basis="CALCULATED_EQUIVALENCE",
        evidence_grade="verified",
        result="pass",
        n_fail=0,
        metrics={"checked": 4},
        artifacts=[ArtifactDigest(rel_path="out/report.json", sha256=FAKE_SHA, size_bytes=1, role="report", exists_verified=True)],
        sqlite_sidecar_policy="not_applicable",
        timestamp_utc="2026-12-13T02:00:00Z",
    )
    fields.update(overrides)
    return EvidenceEnvelopeV1(**fields)


@pytest.mark.parametrize("name", ["datum", "opentraveler", "x-example", "x-example-qa", "x-acme_sim2", "x-" + "a" * 63])
def test_producer_system_accepts_core_and_x_prefixed_names(name):
    assert _envelope(producer_system=name).producer_system == name


@pytest.mark.parametrize(
    "name",
    ["", "x-", "x--a", "x-_a", "X-example", "x-Example", "example", "plugin", "opentraveler2", "x-" + "a" * 64, "x-a b", " datum"],
)
def test_producer_system_rejects_unprefixed_or_malformed_names(name):
    with pytest.raises(ValidationError):
        _envelope(producer_system=name)


@pytest.mark.parametrize("name", sorted(CONTRACT_MODELS))
def test_published_json_schema_matches_model(name):
    published = (REPO_ROOT / "docs" / "contracts" / f"{name}.json").read_text(encoding="utf-8")
    assert json.loads(published) == json.loads(contract_json_schema_text(name)), (
        f"docs/contracts/{name}.json is stale; regenerate with "
        "python -c \"from datum.wire_contracts import write_contract_schemas as w; w('docs/contracts')\""
    )


def test_published_schema_pins_producer_pattern():
    schema = json.loads((REPO_ROOT / "docs" / "contracts" / "EvidenceEnvelopeV1.json").read_text(encoding="utf-8"))
    prop = schema["properties"]["producer_system"]
    assert "enum" not in prop
    assert prop["pattern"] == "^(datum|opentraveler|x-[a-z0-9][a-z0-9_-]{0,62})$"


LEAKS = [
    "C:/work/part.step",
    "see D:/work/part.step",
    "C:\\work\\part.step",
    "copied from D:\\work\\x",
    "/mnt/scratch/x",
    "out=/tmp/run/x",
    "path: /data/run.json",
    "file:///etc/passwd",
    "~/notes.txt",
    "\\\\fileserver\\share\\x",
]
NOT_LEAKS = [
    "Q: is the gate closed?",
    "A: yes",
    "https://example.org/data/x",
    "http://example.org/home/y",
    "ratio 1:2",
    "time 10:30",
    "checked 4 of 4",
    "docs/contracts/x.json",
]


@pytest.mark.parametrize("text", LEAKS)
def test_local_path_leaks_are_detected_anywhere_in_text(text):
    assert LOCAL_PATH_LEAK_RE.search(text)
    with pytest.raises(ValidationError, match="machine-local path leak"):
        _envelope(metadata={"note": text})


@pytest.mark.parametrize("text", NOT_LEAKS)
def test_ordinary_text_is_not_a_path_leak(text):
    assert not LOCAL_PATH_LEAK_RE.search(text)
    assert _envelope(metadata={"note": text}, metrics={"label": text}).metadata["note"] == text
