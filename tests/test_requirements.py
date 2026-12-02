import pytest

from datum.engine import _judge
from datum.model import Requirement, Tolerance

from conftest import AGENT, PERSON, record_all


def req(op, t, band=None, rel=None):
    return Requirement(id="R", title="t", expression="v", op=op, threshold=t, margin=Tolerance(abs=band, rel=rel))


@pytest.mark.parametrize("value,r,expected", [
    (5.0, req("<=", 10, 1), "pass"),
    (9.0, req("<=", 10, 1), "pass"),       # slack exactly equal to the band is a pass
    (9.5, req("<=", 10, 1), "marginal"),
    (10.0, req("<=", 10, 1), "marginal"),  # on the threshold: allowed, but marginal
    (10.0, req("<", 10, 1), "fail"),
    (10.01, req("<=", 10, 1), "fail"),
    (47.0, req(">=", 45, rel=0.05), "marginal"),  # band 2.25
    (47.3, req(">=", 45, rel=0.05), "pass"),
    (44.9, req(">=", 45, rel=0.05), "fail"),
    (10.0, req("<=", 10), "pass"),         # no band, on threshold: pass
    (1.02, req("==", 1.0, 0.05), "pass"),
    (1.10, req("==", 1.0, 0.05), "fail"),
])
def test_judge(value, r, expected):
    assert _judge(value, r)[0] == expected


def test_requirement_states_through_project(chain):
    assert chain.state().results["R1"].status == "unverified"
    record_all(chain)
    r = chain.state().results["R1"]
    assert (r.status, r.value, r.slack) == ("pass", 6.0, 4.0)
    assert [s.run for s in r.sources] == ["B-0001"]
    # push y to the edge: x=4.6 -> y=9.2 -> marginal
    chain.record({"analysis": "B", "inputs": {"x": 3.0}, "outputs": {"y": 9.2}}, AGENT)
    assert chain.state().results["R1"].status == "marginal"
    chain.record({"analysis": "B", "inputs": {"x": 3.0}, "outputs": {"y": 12.0}}, AGENT)
    assert chain.state().results["R1"].status == "fail"
    # make B stale: R1 reports stale, not fail
    chain.set_parameter("a", 5.0, PERSON)
    r = chain.state().results["R1"]
    assert r.status == "stale" and "would be fail" in r.detail


def test_expression_over_several_params_and_inputs(chain):
    import yaml
    path = chain.store.dir / "requirements.yaml"
    data = yaml.safe_load(path.read_text())
    data.append({"id": "R3", "title": "ratio", "expression": "y / a", "op": "<=", "threshold": 7})
    data.append({"id": "R4", "title": "bad name", "expression": "nope * 2", "op": "<=", "threshold": 1})
    path.write_text(yaml.safe_dump(data))
    record_all(chain)
    res = chain.state().results
    assert res["R3"].status == "pass" and res["R3"].value == 6.0
    assert res["R4"].status == "unverified" and "not in the register" in res["R4"].detail


def test_missing_output_is_unverified(chain):
    record_all(chain)
    chain.record({"analysis": "B", "inputs": {"x": 3.0}, "outputs": {}}, AGENT)
    r = chain.state().results["R1"]
    assert r.status == "unverified" and "no output y" in r.detail


def test_manual_evidence_for_test_requirement(chain, tmp_path):
    import yaml
    path = chain.store.dir / "requirements.yaml"
    data = yaml.safe_load(path.read_text())
    data.append({"id": "T1", "title": "drop test", "verification": "test"})
    path.write_text(yaml.safe_dump(data))
    assert chain.state().results["T1"].status == "unverified"
    (chain.root / "report.txt").write_text("passed")
    e = chain.add_evidence("T1", "pass", PERSON, file="report.txt", note="lab")
    assert e.sha256 and e.file == "report.txt"
    assert chain.state().results["T1"].status == "pass"
    chain.add_evidence("T1", "fail", PERSON, note="retest")
    assert chain.state().results["T1"].status == "fail"
