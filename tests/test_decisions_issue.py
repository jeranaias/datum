import json

import pytest

from datum.store import DatumError, sha256_bytes

from conftest import AGENT, PERSON, record_all


def test_agent_proposes_person_approves(chain):
    d = chain.propose("Heavier a", AGENT, change="a 1 -> 2", set_values={"a": 2.0}, evidence=["R1"])
    assert d.id == "D-0001" and d.status == "proposed" and d.affects == ["a"]
    assert chain.store.load_parameters()["a"].value == 1.0  # nothing applied yet
    with pytest.raises(DatumError, match="human-only"):
        chain.approve(d.id, AGENT)
    d = chain.approve(d.id, PERSON, note="ok")
    assert d.status == "approved" and d.approved_by == PERSON and d.approved_at
    p = chain.store.load_parameters()["a"]
    assert p.value == 2.0 and p.history[-1].source == "D-0001"
    with pytest.raises(DatumError, match="already approved"):
        chain.approve(d.id, PERSON)


def test_reject_and_validation(chain):
    d = chain.propose("No", AGENT)
    with pytest.raises(DatumError):
        chain.reject(d.id, AGENT)
    assert chain.reject(d.id, PERSON, "not needed").status == "rejected"
    with pytest.raises(DatumError, match="unknown parameter"):
        chain.propose("bad", AGENT, set_values={"nope": 1})
    with pytest.raises(DatumError, match="owned by analysis"):
        chain.propose("bad", AGENT, set_values={"x": 1})
    with pytest.raises(DatumError, match="unknown decision"):
        chain.approve("D-9999", PERSON)
    assert [x.id for x in chain.store.load_decisions()] == ["D-0001"]


def test_issue_refuses_never_run_and_stale(chain):
    with pytest.raises(DatumError, match="never run"):
        chain.issue("A.1", PERSON)
    record_all(chain)
    chain.set_parameter("a", 3.0, PERSON)
    with pytest.raises(DatumError, match="refusing to issue A.1: stale"):
        chain.issue("A.1", PERSON)
    assert not chain.store.issue_file("A.1").exists()


def test_issue_refuses_failing_and_waiver(chain):
    record_all(chain)
    chain.record({"analysis": "B", "inputs": {"x": 3.0}, "outputs": {"y": 12.0}}, AGENT)
    chain.record({"analysis": "C", "inputs": {"y": 12.0, "b": 2.0}, "outputs": {"z": 10.0}}, AGENT)
    with pytest.raises(DatumError, match="failing: R1"):
        chain.issue("A.1", PERSON)
    with pytest.raises(DatumError):
        chain.issue("A.1", PERSON, waive="   ")  # blank waiver does not count
    i = chain.issue("A.1", PERSON, waive="accepted for a ground test only")
    assert i.waiver == "accepted for a ground test only" and i.failing == ["R1"]


def test_issue_freeze_contents_and_immutability(chain):
    record_all(chain)
    with pytest.raises(DatumError, match="human-only"):
        chain.issue("A.1", AGENT)
    i = chain.issue("A.1", PERSON)
    assert i.runs == {"A": "A-0001", "B": "B-0001", "C": "C-0001"}
    assert set(i.files) == {"data/in.txt"} and i.parameters["a"] == 1.0
    assert i.requirements == {"R1": "pass", "R2": "pass"} and i.waiver is None
    body = json.dumps(i.model_dump(mode="json", exclude={"manifest_sha256"}), sort_keys=True)
    assert i.manifest_sha256 == sha256_bytes(body.encode())
    assert chain.store.load_project().current_issue == "A.1"
    with pytest.raises(DatumError, match="immutable"):
        chain.issue("A.1", PERSON)
    i2 = chain.issue("A.2", PERSON)
    assert i2.parent == "A.1"


def test_issue_variant(chain):
    project = chain.store.load_project()
    project.variants = ["baseline", "heavy"]
    chain.store.save_project(project)
    record_all(chain)
    with pytest.raises(DatumError, match="unknown variant"):
        chain.issue("A.1", PERSON, variant="nope")
    # runs are per variant: baseline runs do not verify the heavy variant
    with pytest.raises(DatumError, match="never run"):
        chain.issue("A.1", PERSON, variant="heavy")
    chain.set_variant("heavy")
    record_all(chain)  # now recorded while heavy is active
    i = chain.issue("A.1", PERSON, variant="heavy")
    assert i.variant == "heavy" and set(i.runs.values()) == {"A-0002", "B-0002", "C-0002"}
    assert chain.state_for("baseline").analysis_states["A"].run.id == "A-0001"
