import json
import sys

import pytest

import datum
from datum.store import DatumError

from conftest import AGENT, PERSON, write_yaml


def test_helper_outside_runner(chain, monkeypatch):
    for k in ("DATUM_INPUTS_FILE", "DATUM_ANALYSIS", "DATUM_RUN_FILE", "DATUM_ROOT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(chain.root)
    x = datum.inputs("A")
    assert x == {"a": 1.0, "b": 2.0}
    path = datum.record({"x": 3.0})
    stanza = json.loads(path.read_text())
    assert stanza["analysis"] == "A" and stanza["inputs"]["a"] == 1.0
    assert list(stanza["inputs"]["files"]) == ["data/in.txt"]  # declared files hashed automatically
    res = chain.record(path, PERSON)
    assert res.run.files and chain.state().analysis_states["A"].status == "ok"


def test_helper_requires_analysis(monkeypatch, tmp_path):
    import datum.helper as h
    h._ctx.clear()
    monkeypatch.delenv("DATUM_ANALYSIS", raising=False)
    with pytest.raises(ValueError):
        datum.record({"y": 1}, path=tmp_path / "r.json")


def _script_project(chain, body: str, reader=None):
    (chain.root / "tool.py").write_text(body, encoding="utf-8")
    an = [{"name": "A", "command": "python tool.py", "consumes": ["a", "b"], "files": ["data/in.txt"],
           "produces": ["x"]}]
    if reader:
        an[0]["reader"] = reader
    write_yaml(chain.store.dir / "analyses.yaml", an)


def test_runner_with_helper(chain):
    _script_project(chain, "import os, datum\nx = datum.inputs()\n"
                           "print(os.environ['OMP_NUM_THREADS'])\n"
                           "datum.record({'x': x['a'] + x['b']})\n")
    res = chain.run("A", AGENT)
    assert res.run.outputs == {"x": 3.0} and res.run.actor == AGENT
    assert res.run.inputs == {"a": 1.0, "b": 2.0} and "data/in.txt" in res.run.files
    assert res.stdout.strip() == "2"  # thread cap passed to the tool
    assert not (chain.root / "datum.run.json").exists()  # ingested and removed
    assert chain.store.load_parameters()["x"].value == 3.0


def test_runner_with_reader(chain):
    _script_project(chain, "import json\njson.dump({'res': {'x': 7.5}}, open('out.json', 'w'))\n",
                    reader={"adapter": "json", "file": "out.json", "map": {"x": "res.x"}})
    res = chain.run("A", PERSON)
    assert res.run.outputs == {"x": 7.5} and res.run.inputs == {"a": 1.0, "b": 2.0}
    assert "runner" in res.run.notes


def test_runner_failure_records_nothing(chain):
    _script_project(chain, "import sys\nprint('boom', file=sys.stderr)\nsys.exit(3)\n")
    with pytest.raises(DatumError, match="exited 3"):
        chain.run("A", PERSON)
    assert chain.store.load_runs() == []
    _script_project(chain, "print('no stanza')\n")
    with pytest.raises(DatumError, match="no datum.run.json"):
        chain.run("A", PERSON)


def test_runner_refuses_manual_analysis_and_agents_when_disallowed(chain):
    with pytest.raises(DatumError, match="no command"):
        chain.run("A", PERSON)
    _script_project(chain, "pass\n")
    p = chain.store.load_project()
    p.runner.allow_agent_runs = False
    chain.store.save_project(p)
    with pytest.raises(DatumError, match="does not allow agents"):
        chain.run("A", AGENT)


def test_index_rebuild(chain):
    from conftest import record_all
    import sqlite3
    record_all(chain)
    path = chain.index()
    con = sqlite3.connect(path)
    assert con.execute("select count(*) from runs").fetchone()[0] == 3
    assert con.execute("select status from requirements where id='R1'").fetchone()[0] == "pass"
    con.close()


def test_report_renders(chain):
    from conftest import record_all
    record_all(chain)
    chain.set_parameter("a", 2.0, PERSON)
    html = chain.report().read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>") and "<svg" in html and "STALE" in html
    assert "http://" not in html.replace('xmlns="http://www.w3.org/2000/svg"', "")  # no external resources
