"""Every API endpoint, including human-only enforcement and error codes."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from datum.api.app import create_app, name_problem, parse_actor  # noqa: E402

from conftest import record_all, write_yaml  # noqa: E402

PERSON = {"X-Datum-Actor": "person:Tess Tester"}
AGENT = {"X-Datum-Actor": "agent:bot:m1"}


@pytest.fixture
def client(chain):
    record_all(chain)
    return TestClient(create_app(chain.root, web_dist=False))


def test_me_and_actor_parsing(client):
    j = client.get("/api/me", headers=PERSON).json()
    assert j["actor"]["name"] == "Tess Tester" and j["human"] is True and j["mode"] == "local"
    j = client.get("/api/me", headers=AGENT).json()
    assert j["actor"]["kind"] == "agent" and j["actor"]["model"] == "m1" and j["human"] is False
    assert client.get("/api/me").json()["actor"]["name"] == "engineer"  # default in local mode
    assert client.get("/api/me", headers={"X-Datum-Actor": "person:<script>"}).status_code == 400
    assert client.get("/api/me", headers={"X-Datum-Actor": "robot:x"}).status_code == 400
    assert name_problem("") and name_problem("123") and name_problem("x" * 81) and not name_problem("Ana O'Neil")
    assert parse_actor(None).name == "engineer"


def test_read_endpoints(client):
    s = client.get("/api/summary").json()
    assert s["project"]["name"] == "Chain test"
    assert s["counts"]["analyses"]["ok"] == 3 and s["counts"]["requirements"]["pass"] == 2
    assert {n["kind"] for n in s["graph"]["nodes"]} >= {"input", "file", "analysis", "output", "requirement"}
    assert s["latest_runs"] and s["feed"]
    assert client.get("/api/project").json()["counts"]["runs"] == 3
    g = client.get("/api/graph").json()
    assert any(e["source"] == "a:A" and e["target"] == "p:x" for e in g["edges"])

    reqs = client.get("/api/requirements").json()
    assert [r["id"] for r in reqs] == ["R1", "R2"] and reqs[0]["margin"]["band"] == 1
    r1 = client.get("/api/requirements/R1").json()
    assert r1["chain"][0]["run"]["id"] == "B-0001" and r1["history"][-1]["label"] == "now"
    assert client.get("/api/requirements/NOPE").status_code == 404

    params = client.get("/api/parameters").json()
    assert {p["id"] for p in params} == {"a", "b", "x", "y", "z"}
    a = client.get("/api/parameters/a").json()
    assert a["consumer_detail"][0]["analysis"] == "A" and a["tolerance"]["abs"] == 0.1
    assert client.get("/api/parameters/nope").status_code == 404

    an = client.get("/api/analyses").json()
    assert [x["name"] for x in an] == ["A", "B", "C"]
    det = client.get("/api/analyses/A").json()
    assert det["downstream"] == ["B", "C"] or set(det["downstream"]) == {"B", "C"}
    assert det["file_status"][0]["exists"] and det["latest_outputs"][0]["name"] == "x"
    assert client.get("/api/analyses/Z").status_code == 404

    runs = client.get("/api/runs").json()
    assert len(runs) == 3 and runs[0]["latest"]
    run = client.get("/api/runs/A-0001").json()
    assert run["inputs"][0]["status"] == "ok" and run["files"][0]["status"] == "ok"
    assert client.get("/api/runs/A-9999").status_code == 404

    st = client.get("/api/stale").json()
    assert [r["name"] for r in st["rows"]] == ["A", "B", "C"] and st["plan"] == []
    assert client.get("/api/rerun/plan").json() == {"plan": []}
    assert client.get("/api/decisions").json() == [] and client.get("/api/issues").json() == []
    assert client.get("/api/issues/precheck").json()["ok"] is True
    assert client.get("/api/nope").status_code == 404


def test_set_parameter_makes_things_stale(client):
    r = client.post("/api/parameters/a", json={"value": 2.0, "reason": "heavier"}, headers=PERSON)
    assert r.status_code == 200 and r.json()["value"] == 2.0
    st = client.get("/api/stale").json()
    assert st["cells"]["A|a"]["status"] == "stale" and [p["name"] for p in st["plan"]] == ["A", "B", "C"]
    assert st["affected_requirements"] == ["R1", "R2"]
    pre = client.get("/api/issues/precheck").json()
    assert pre["ok"] is False and pre["stale"] == ["A", "B", "C"]
    assert client.post("/api/parameters/x", json={"value": 1}, headers=PERSON).status_code == 409
    run = client.get("/api/runs/A-0001").json()
    assert next(i for i in run["inputs"] if i["name"] == "a")["status"] == "stale"


def test_decisions_human_only(client):
    r = client.post("/api/decisions", json={"title": "Heavier a", "set": {"a": 2.0}, "evidence": ["R1", "B-0001"]},
                    headers=AGENT)
    assert r.status_code == 200
    d = r.json()
    assert d["id"] == "D-0001" and d["status"] == "proposed" and d["proposed_by"]["kind"] == "agent"
    assert d["impact"] == ["A", "B", "C"] and d["evidence_links"][1]["kind"] == "run"
    r = client.post("/api/decisions/D-0001/approve", json={"note": "x"}, headers=AGENT)
    assert r.status_code == 403 and r.json()["human_only"] is True
    assert client.post("/api/decisions/D-0001/reject", json={}, headers=AGENT).status_code == 403
    r = client.post("/api/decisions/D-0001/approve", json={"note": "ok"}, headers=PERSON)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert client.post("/api/decisions/D-0001/approve", json={}, headers=PERSON).status_code == 409
    assert client.get("/api/decisions/D-0001").json()["approved_by"]["name"] == "Tess Tester"
    assert client.get("/api/decisions").json()[0]["id"] == "D-0001"
    assert client.get("/api/decisions/D-0404").status_code == 404
    assert client.post("/api/decisions", json={"title": "bad", "set": {"x": 1}}, headers=AGENT).status_code == 409
    r = client.post("/api/decisions", json={"title": "no"}, headers=AGENT).json()
    assert client.post(f"/api/decisions/{r['id']}/reject", json={"note": "n"}, headers=PERSON).json()["status"] \
        == "rejected"


def test_issue_freeze_human_only_and_refusal(client):
    r = client.post("/api/issues", json={"name": "A.1"}, headers=AGENT)
    assert r.status_code == 403
    r = client.post("/api/issues", json={"name": "A.1"}, headers=PERSON)
    assert r.status_code == 200 and r.json()["name"] == "A.1" and r.json()["requirements"][0]["status"] == "pass"
    assert client.post("/api/issues", json={"name": "A.1"}, headers=PERSON).status_code == 409  # immutable
    client.post("/api/parameters/a", json={"value": 5.0}, headers=PERSON)
    r = client.post("/api/issues", json={"name": "A.2"}, headers=PERSON)
    assert r.status_code == 409 and "refusing to issue" in r.json()["detail"]
    r = client.post("/api/issues", json={"name": "A.2", "waive": "ground test only"}, headers=PERSON)
    assert r.status_code == 200 and r.json()["waiver"] == "ground test only"
    det = client.get("/api/issues/A.2").json()
    assert next(p for p in det["parameters"] if p["id"] == "a")["changed"] is True
    assert [i["name"] for i in client.get("/api/issues").json()] == ["A.2", "A.1"]
    assert client.get("/api/issues/Z").status_code == 404
    # requirement history now carries both issues
    hist = client.get("/api/requirements/R1").json()["history"]
    assert [h["label"] for h in hist] == ["A.1", "A.2", "now"] and hist[0]["value"] == 6.0


def test_runner_endpoints(chain):
    (chain.root / "tool.py").write_text("import datum\nx = datum.inputs()\nprint('hello from tool')\n"
                                        "datum.record({'x': x['a'] + x['b']})\n", encoding="utf-8")
    write_yaml(chain.store.dir / "analyses.yaml", [
        {"name": "A", "command": "python tool.py", "consumes": ["a", "b"], "produces": ["x"]}])
    write_yaml(chain.store.dir / "requirements.yaml", [])
    c = TestClient(create_app(chain.root, web_dist=False))
    plan = c.post("/api/rerun", json={}, headers=AGENT).json()
    assert plan["dry_run"] is True and plan["plan"][0]["name"] == "A"
    done = c.post("/api/rerun", json={"yes": True}, headers=AGENT).json()
    assert done["dry_run"] is False and done["runs"][0]["analysis"] == "A"
    r = c.post("/api/analyses/A/run", headers=PERSON).json()
    assert r["run"]["id"] == "A-0002"
    assert "hello from tool" in c.get("/api/runs/A-0002").json()["log"]


@pytest.fixture
def two_tools(chain):
    """Independent runnable analyses: A consumes a -> x, B consumes b -> y; both already run once."""
    (chain.root / "ta.py").write_text("import datum\ndatum.record({'x': datum.inputs()['a']})\n", encoding="utf-8")
    (chain.root / "tb.py").write_text("import datum\ndatum.record({'y': datum.inputs()['b']})\n", encoding="utf-8")
    write_yaml(chain.store.dir / "parameters.yaml", [
        {"id": "a", "value": 1.0}, {"id": "b", "value": 2.0}, {"id": "x", "owner": "A"}, {"id": "y", "owner": "B"}])
    write_yaml(chain.store.dir / "analyses.yaml", [
        {"name": "A", "command": "python ta.py", "consumes": ["a"], "produces": ["x"]},
        {"name": "B", "command": "python tb.py", "consumes": ["b"], "produces": ["y"]}])
    write_yaml(chain.store.dir / "requirements.yaml", [])
    c = TestClient(create_app(chain.root, web_dist=False))
    assert len(c.post("/api/rerun", json={"yes": True}, headers=PERSON).json()["runs"]) == 2
    return c


def _run_count(c) -> int:
    return c.get("/api/project").json()["counts"]["runs"]


def test_rerun_reviewed_plan_matches_runs(two_tools):
    c = two_tools
    c.post("/api/parameters/a", json={"value": 5.0}, headers=PERSON)
    reviewed = [p["name"] for p in c.post("/api/rerun", json={}, headers=PERSON).json()["plan"]]
    assert reviewed == ["A"]
    r = c.post("/api/rerun", json={"yes": True, "reviewed_plan": reviewed}, headers=PERSON)
    assert r.status_code == 200 and [x["analysis"] for x in r.json()["runs"]] == ["A"]


def test_rerun_refuses_plan_drift_after_review(two_tools):
    c = two_tools
    c.post("/api/parameters/a", json={"value": 5.0}, headers=PERSON)
    reviewed = [p["name"] for p in c.post("/api/rerun", json={}, headers=PERSON).json()["plan"]]
    assert reviewed == ["A"]
    c.post("/api/parameters/b", json={"value": 7.0}, headers=PERSON)  # B goes stale after the review
    before = _run_count(c)
    r = c.post("/api/rerun", json={"yes": True, "reviewed_plan": reviewed}, headers=PERSON)
    assert r.status_code == 409 and "changed since review" in r.json()["detail"]
    assert _run_count(c) == before  # nothing ran
    # order matters too: the same names in a different order are not the reviewed plan
    r = c.post("/api/rerun", json={"yes": True, "reviewed_plan": ["B", "A"]}, headers=PERSON)
    assert r.status_code == 409 and _run_count(c) == before


@pytest.mark.parametrize("bad", ["A", [1, 2], [{"name": "A"}], {"A": True}])
def test_rerun_malformed_reviewed_plan_is_422(two_tools, bad):
    c = two_tools
    c.post("/api/parameters/a", json={"value": 5.0}, headers=PERSON)
    before = _run_count(c)
    r = c.post("/api/rerun", json={"yes": True, "reviewed_plan": bad}, headers=PERSON)
    assert r.status_code == 422 and _run_count(c) == before


def test_trade_variant_and_evidence(chain):
    p = chain.store.load_project()
    p.variants = ["baseline", "heavy"]
    chain.store.save_project(p)
    record_all(chain)
    c = TestClient(create_app(chain.root, web_dist=False))
    assert c.post("/api/issues", json={"name": "A.1"}, headers=PERSON).status_code == 200
    assert c.post("/api/variant", json={"variant": "heavy"}, headers=PERSON).json()["active_variant"] == "heavy"
    assert c.post("/api/variant", json={"variant": "nope"}, headers=PERSON).status_code == 409
    c.post("/api/parameters/a", json={"value": 3.0}, headers=PERSON)  # heavy-only value
    record_all(chain)
    t = c.get("/api/trade", params={"a": "issue:A.1", "b": "variant:heavy"}).json()
    r1 = next(r for r in t["rows"] if r["id"] == "R1")
    assert r1["a"]["value"] == 6.0 and r1["b"]["value"] == 10.0 and r1["delta"] == 4.0 and r1["better"] == "a"
    assert any(x["id"] == "a" and x["delta"] == 2.0 for x in t["params"])
    t2 = c.get("/api/trade", params={"a": "variant:baseline", "b": "variant:heavy"}).json()
    assert next(r for r in t2["rows"] if r["id"] == "R1")["a"]["value"] == 6.0
    assert c.get("/api/trade", params={"a": "x:1", "b": "issue:A.1"}).status_code == 409
    assert c.get("/api/trade", params={"a": "issue:Q", "b": "issue:A.1"}).status_code == 404
    r = c.post("/api/requirements/R1/evidence", json={"result": "pass", "note": "wind tunnel"}, headers=PERSON)
    assert r.status_code == 200 and r.json()["evidence"][0]["note"] == "wind tunnel"
    assert c.post("/api/requirements/R1/evidence", json={"result": "maybe"}, headers=PERSON).status_code == 422


def test_spa_served_with_deep_link_fallback(chain, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    c = TestClient(create_app(chain.root, web_dist=dist))
    assert "root" in c.get("/").text
    assert "root" in c.get("/requirements/R1").text  # client-side route
    assert "root" in c.get("/issues/A.2").text  # route names may contain dots
    assert c.get("/favicon.ico").status_code == 404
    assert c.get("/assets/app.js").text == "console.log(1)"
    assert c.get("/assets/missing.js").status_code == 404
    assert c.get("/api/summary").status_code == 200


def test_summary_ripple_story(chain):
    record_all(chain)
    c = TestClient(create_app(chain.root, web_dist=False))
    # nothing changed since the runs: no story yet
    assert c.get("/api/summary").json()["ripple"] is None
    # change an input: the story is live and follows the graph to both requirements
    c.post("/api/parameters/a", json={"value": 1.5, "reason": "weighed"}, headers=PERSON)
    r = c.get("/api/summary").json()["ripple"]
    assert r["state"] == "live" and r["kind"] == "param" and r["id"] == "a"
    assert (r["from"], r["to"], r["unit"]) == (1.0, 1.5, "kg")
    assert r["analyses"] == ["A", "B", "C"] and sorted(r["requirements"]) == ["R1", "R2"]
    assert r["depth"]["p:a"] == 0 and r["depth"]["a:A"] == 1 and r["depth"]["r:R2"] > r["depth"]["a:A"]
    assert r["note"] == "weighed" and r["actor"].startswith("person:")
    # a changed file is a second root; the parameter reaches as far, so it stays the headline
    (chain.root / "data" / "in.txt").write_text("two\n", encoding="utf-8")
    r = c.get("/api/summary").json()["ripple"]
    assert r["others"] == ["data/in.txt"]
    # record fresh runs of everything: the story turns into the resolved last change
    record_all(chain)
    r = c.get("/api/summary").json()["ripple"]
    assert r["state"] == "resolved" and r["id"] == "a" and r["others"] == []
