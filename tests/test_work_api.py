"""The human layer: the work queue, plain-language stories, and the guided record / confirm endpoints."""
import base64
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from datum.api.app import create_app  # noqa: E402
from datum.api.work import fmt_q, humanise  # noqa: E402

from conftest import AGENT as AGENT_ACTOR, record_all, write_yaml  # noqa: E402

PERSON = {"X-Datum-Actor": "person:Tess Tester"}
AGENT = {"X-Datum-Actor": "agent:bot:m1"}


@pytest.fixture
def client(chain):
    record_all(chain)
    return TestClient(create_app(chain.root, web_dist=False))


def test_formatting_and_labels():
    assert humanise("wing_area_m2") == "Wing area"  # unit suffix dropped
    assert fmt_q(0.0412, "fraction") == "4.1 %"
    assert fmt_q(12345.6, "AUD") == "A$12,346"
    assert fmt_q(14.304, "kg") == "14.3 kg"


def test_home_when_everything_is_current(client):
    h = client.get("/api/home").json()
    assert h["actions"] == [] and h["sentence"]["ready"] is True
    assert h["sentence"]["counts"]["met"] == 2
    assert client.get("/api/labels").json()["analyses"]["A"]["label"]


def test_home_queue_after_a_change(client):
    client.post("/api/parameters/a", json={"value": 50.0, "reason": "heavier"}, headers=PERSON)
    h = client.get("/api/home").json()
    assert h["sentence"]["ready"] is False and "not ready" in h["sentence"]["head"]
    groups = [a["group"] for a in h["actions"]]
    assert groups == sorted(groups, key=["fail", "rerun", "person", "housekeeping"].index)  # priority order
    rerun = next(a for a in h["actions"] if a["group"] == "rerun")
    assert rerun["analysis"] == "A" and rerun["primary"]["action"] == "plan"
    assert any("went" in w or "changed" in w for w in rerun["why"] + rerun["changes"])
    assert h["changes"]["since"] or h["changes"]["earlier"]
    story = client.get("/api/requirements/R1").json()["story"]
    assert story["why"] and story["next"] and story["met"] is False


def test_record_result_form_and_stanza_and_attachment(client, chain):
    client.post("/api/parameters/a", json={"value": 2.0}, headers=PERSON)
    r = client.post("/api/analyses/A/record", json={"outputs": {"x": 99}}, headers=AGENT)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
    rid = r.json()["run"]["id"]
    full = client.get(f"/api/runs/{rid}").json()
    assert {i["name"]: i["used"] for i in full["inputs"]}["a"] == 2.0
    assert {o["name"]: o["value"] for o in full["outputs"]}["x"] == 99
    assert client.get("/api/stale").json()["rows"][0]["status"] == "ok"
    # unknown output is refused
    assert client.post("/api/analyses/A/record", json={"outputs": {"nope": 1}}, headers=AGENT).status_code == 409
    # a datum.run.json stanza is recorded as-is
    stanza = {"analysis": "B", "inputs": {"x": 99}, "outputs": {"y": 198}}
    b64 = base64.b64encode(json.dumps(stanza).encode()).decode()
    r = client.post("/api/analyses/B/record", json={"file_name": "datum.run.json", "file_b64": b64}, headers=AGENT)
    assert r.status_code == 200 and r.json()["run"]["outputs"]["y"] == 198
    # any other file is kept as an attachment
    b64 = base64.b64encode(b"report body").decode()
    r = client.post("/api/analyses/C/record", json={"outputs": {"z": 197}, "file_name": "report.pdf", "file_b64": b64},
                    headers=AGENT)
    assert r.status_code == 200
    att = list((chain.store.dir / "attachments" / "C").glob("*report.pdf"))
    assert att and att[0].read_bytes() == b"report body"


def test_confirm_and_change_threshold_are_human_only(chain):
    write_yaml(chain.store.dir / "requirements.yaml", [
        {"id": "R1", "title": "y limit", "expression": "y", "op": "<=", "threshold": 10, "provisional": "assumed"},
    ])
    record_all(chain)
    c = TestClient(create_app(chain.root, web_dist=False))
    h = c.get("/api/home").json()
    assert any(a["group"] == "person" and a["person_only"] for a in h["actions"])
    assert c.post("/api/requirements/R1/confirm", json={"note": "ok"}, headers=AGENT).status_code == 403
    assert c.post("/api/requirements/R1/threshold", json={"threshold": 12}, headers=AGENT).status_code == 403
    assert c.post("/api/requirements/R1/confirm", json={"note": "agreed"}, headers=PERSON).status_code == 200
    assert c.get("/api/requirements/R1").json()["provisional"] == ""
    assert c.post("/api/requirements/R1/threshold", json={"threshold": "param:nope"}, headers=PERSON).status_code == 409
    assert c.post("/api/requirements/R1/threshold", json={"threshold": 12, "note": "relaxed"},
                  headers=PERSON).json()["threshold"] == 12


def test_cards_describe_files_by_label_and_keep_names_in_detail(chain):
    import yaml
    p = chain.store.dir / "analyses.yaml"
    an = yaml.safe_load(p.read_text(encoding="utf-8"))
    an[0]["file_labels"] = {"data/in.txt": "wing geometry"}
    write_yaml(p, an)
    record_all(chain)
    (chain.root / "data" / "in.txt").write_text("changed\n", encoding="utf-8")
    c = TestClient(create_app(chain.root, web_dist=False))
    card = next(a for a in c.get("/api/home").json()["actions"] if a.get("analysis") == "A")
    assert "the wing geometry changed" in card["why"][0] and "in.txt" not in " ".join(card["why"])
    assert any("wing geometry (in.txt)" in x for x in card["changes"])  # names only in the detail toggle
    assert c.get("/api/labels").json()["files"] == {"data/in.txt": "wing geometry"}
    an[0]["file_labels"] = {}
    write_yaml(p, an)
    card = next(a for a in c.get("/api/home").json()["actions"] if a.get("analysis") == "A")
    assert "an input file changed" in card["why"][0] and "in.txt" not in " ".join(card["why"])


def test_count_requirement_card_names_what_failed(chain):
    write_yaml(chain.store.dir / "requirements.yaml", [
        {"id": "R1", "title": "Model agrees with reference", "expression": "y", "op": "<=", "threshold": 0},
    ])
    record_all(chain)
    fails = [{"label": f"Check {i}", "value": 0.42, "expected": 0.35, "error": "+20 %",
              "value_label": "model", "expected_label": "reference"} for i in range(4)]
    chain.record({"analysis": "B", "inputs": {"x": chain.state().params["x"].value}, "outputs": {"y": 4},
                  "failures": fails}, AGENT_ACTOR)
    c = TestClient(create_app(chain.root, web_dist=False))
    card = next(a for a in c.get("/api/home").json()["actions"] if a["id"] == "req-R1")
    assert "Check 0, Check 1 and 2 more are outside tolerance" in card["title"] and "shown" not in card["title"]
    assert card["why"][0] == "What failed: Check 0: model 0.42 vs reference 0.35, +20 %."
    assert sum(w.startswith("What failed") for w in card["why"]) == 3 and "And 1 more" in " ".join(card["why"])
    story = c.get("/api/requirements/R1").json()["story"]
    assert story["why"].startswith("Check 0: model") and "and 1 more" in story["why"]
    run = c.get("/api/requirements/R1").json()["sources"][0]["run"]
    assert len(c.get(f"/api/runs/{run}").json()["failures"]) == 4


def test_failure_text_uses_a_true_minus():
    from datum.api.work import failure_text
    from datum.model import Failure
    assert failure_text(Failure(label="x", value=-1.5, error="+5 %")) == "x: found −1.5, +5 %"


def test_requirement_chain_issues_what_turns_green_and_graph_labels(chain):
    import yaml

    p = chain.store.dir / "analyses.yaml"
    an = yaml.safe_load(p.read_text(encoding="utf-8"))
    an[0]["file_labels"] = {"data/in.txt": "wing geometry"}
    write_yaml(p, an)
    record_all(chain)
    c = TestClient(create_app(chain.root, web_dist=False))
    # Ready sentence links to /issues/freeze (not /issues/new)
    h = c.get("/api/home").json()
    assert h["sentence"]["ready"] is True and h["sentence"]["parts"][0]["link"] == "/issues/freeze"
    # Freeze issue A.1 and verify chain includes issue + file label
    assert c.post("/api/issues", json={"name": "A.1"}, headers=PERSON).status_code == 200
    r1 = c.get("/api/requirements/R1").json()
    assert r1["what_turns_green"].startswith("Met with")
    assert r1["chain"][0]["issues"] == ["A.1"]
    # Graph uses human file labels
    g = c.get("/api/graph").json()
    fnode = next(n for n in g["nodes"] if n["kind"] == "file")
    assert fnode["label"] == "wing geometry" and fnode["sub"] == "data/in.txt"
    # Failing requirement explains what turns it green
    c.post("/api/parameters/a", json={"value": 50.0, "reason": "heavy"}, headers=PERSON)
    r1_stale = c.get("/api/requirements/R1").json()
    assert "Re-run" in r1_stale["what_turns_green"]
    record_all(chain)
    r1_fail = c.get("/api/requirements/R1").json()
    assert r1_fail["status"] == "fail" and "Reduce by" in r1_fail["what_turns_green"]
