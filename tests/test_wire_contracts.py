"""Contract tests for Datum's Apache-2.0 open wire contracts."""
from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from datum.wire_contracts import (
    AgentActor,
    ArtifactDigest,
    BilateralTolerance,
    EnvelopeFailure,
    EvidenceEnvelopeV1,
    ManufacturingHandoffV1,
    PersonActor,
    PrintFrameSpec,
    canonical_sha256,
    inward_convert_mm_to_in,
)

FAKE_SHA = "b" * 64


def _failure_envelope(result: str, severity: str) -> EvidenceEnvelopeV1:
    return EvidenceEnvelopeV1(
        envelope_id="env_sev",
        producer_system="opentraveler",
        producer_version="0.1.0",
        domain="build",
        analysis_name="assembly_gates",
        actor=AgentActor(name="worker", model="test-model-v1", verified_via="stdio_sandbox"),
        measurement_basis="CALCULATED_EQUIVALENCE",
        evidence_grade="verified",
        result=result,
        n_fail=1,
        metrics={},
        failures=[EnvelopeFailure(code="gate_1", severity=severity, detail="gate out of band")],
        artifacts=[
            ArtifactDigest(rel_path="out/report.json", sha256=FAKE_SHA, size_bytes=1, role="report", exists_verified=True)
        ],
        sqlite_sidecar_policy="not_applicable",
        timestamp_utc="2026-12-13T02:00:00Z",
    )


def test_envelope_failure_severity_gates_result():
    assert _failure_envelope("marginal", "minor").failures[0].severity == "minor"
    assert _failure_envelope("fail", "critical").result == "fail"
    with pytest.raises(ValidationError, match="critical or major failures require result='fail'"):
        _failure_envelope("marginal", "major")
    with pytest.raises(ValidationError, match="non-empty failures"):
        _failure_envelope("pass", "minor")


def test_open_wire_contracts_roundtrip():
    env = EvidenceEnvelopeV1(
        envelope_id="env_1",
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
        artifacts=[
            ArtifactDigest(rel_path=".datum/analyses.yaml", sha256=FAKE_SHA, size_bytes=64, role="input", exists_verified=True)
        ],
        sqlite_sidecar_policy="not_applicable",
        timestamp_utc="2026-12-13T02:00:00Z",
    )
    assert env.result == "pass"

    body = {
        "schema_version": "1.0",
        "handoff_id": "hf_1",
        "datum_issue_name": "A.1",
        "datum_manifest_sha256": FAKE_SHA,
        "part_number": "OT-1",
        "revision": "A",
        "canonical_unit": "mm",
        "quantity": 5,
        "process_family": "printed",
        "print_frame": PrintFrameSpec().model_dump(mode="json"),
        "requirements": {"bore": BilateralTolerance(unit="mm", plus=0.05, minus=0.05).model_dump(mode="json")},
        "artifacts": [
            ArtifactDigest(rel_path="cad/part.step", sha256=FAKE_SHA, size_bytes=120, role="step", exists_verified=True).model_dump(mode="json")
        ],
        "signoff": {
            "handoff_id": "hf_1",
            "signer": PersonActor(name="A. Engineer", verified_via="proxy_header").model_dump(mode="json"),
            "role": "approver",
            "auth_context": "proxy_sso",
            "signed_at_utc": "2026-12-13T02:00:00Z",
            "valid_until_utc": "2026-12-20T02:00:00Z",
            "revoked_at_utc": None,
            "payload_sha256": FAKE_SHA,
            "waiver_ids": [],
        },
    }
    h_in = copy.deepcopy(body)
    h_in["signoff"].pop("payload_sha256")
    h_in["signoff"].pop("revoked_at_utc")
    body["signoff"]["payload_sha256"] = canonical_sha256(h_in)
    hf = ManufacturingHandoffV1.model_validate(body)
    assert hf.is_authorized_at(datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc)) is True

    with pytest.raises(ValidationError):
        EvidenceEnvelopeV1(
            envelope_id="bad",
            producer_system="x-example-sim",
            producer_version="0.1",
            domain="build",
            analysis_name="surrogate",
            actor=AgentActor(name="w", model="m", verified_via="stdio_sandbox"),
            measurement_basis="PREDICTION_ONLY",
            evidence_grade="prediction_non_evidentiary",
            result="pass",
            n_fail=0,
            metrics={},
            failures=[],
            artifacts=[ArtifactDigest(rel_path="out/p.json", sha256=FAKE_SHA, size_bytes=1, role="report", exists_verified=True)],
            sqlite_sidecar_policy="not_applicable",
            timestamp_utc="2026-12-13T02:00:00Z",
        )
    assert inward_convert_mm_to_in(25.4, 25.654) == pytest.approx((1.0, 1.01))

    fail_env = EvidenceEnvelopeV1(
        envelope_id="env_fail_1",
        producer_system="alembic_qa_cell",
        producer_version="1.0.0",
        domain="drawings",
        analysis_name="drawing_qa",
        actor=AgentActor(name="qa-bot", model="m1", verified_via="stdio_sandbox"),
        measurement_basis="CALCULATED_EQUIVALENCE",
        evidence_grade="verified",
        result="fail",
        n_fail=1,
        metrics={"n_fail": 1},
        failures=[
            EnvelopeFailure(
                code="DWG_CRIT_01",
                severity="critical",
                detail="Missing GD&T datum A",
                metric_name="n_fail",
                observed=1,
                expected=0,
            )
        ],
        artifacts=[
            ArtifactDigest(rel_path="out/qa.json", sha256=FAKE_SHA, size_bytes=12, role="report", exists_verified=True)
        ],
        sqlite_sidecar_policy="not_applicable",
        timestamp_utc="2026-12-13T02:00:00Z",
    )
    assert fail_env.failures[0].code == "DWG_CRIT_01"

    with pytest.raises(ValidationError):
        EvidenceEnvelopeV1(
            envelope_id="bad_pre",
            producer_system="physics_vv",
            producer_version="0.1",
            domain="model",
            analysis_name="surrogate_pre_screen",
            actor=AgentActor(name="w", model="m", verified_via="stdio_sandbox"),
            measurement_basis="CALCULATED_EQUIVALENCE",
            evidence_grade="verified",
            result="pass",
            n_fail=0,
            metrics={},
            failures=[],
            artifacts=[ArtifactDigest(rel_path="out/p.json", sha256=FAKE_SHA, size_bytes=1, role="report", exists_verified=True)],
            sqlite_sidecar_policy="not_applicable",
            timestamp_utc="2026-12-13T02:00:00Z",
        )
