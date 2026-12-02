import os
import time

import pytest

from datum.engine import compare, downstream, topo_order
from datum.model import Analysis, Parameter, Tolerance
from datum.store import DatumError

from conftest import PERSON, record_all


# --------------------------------------------------------------------------- tolerance edge cases
@pytest.mark.parametrize("used,current,tol,expected", [
    (1.0, 1.1, Tolerance(abs=0.1), "ok"),            # exactly on the band edge is ok
    (1.0, 1.1000001, Tolerance(abs=0.1), "stale"),   # just beyond it is stale
    (100.0, 104.9, Tolerance(rel=0.05), "ok"),       # rel uses |current|
    (100.0, 94.0, Tolerance(rel=0.05), "stale"),
    (1.0, 1.04, Tolerance(abs=0.05, rel=0.01), "ok"),   # max(abs, rel*|cur|)
    (10.0, 10.4, Tolerance(abs=0.05, rel=0.05), "ok"),
    (0.1 + 0.2, 0.3, Tolerance(), "ok"),             # exact allows float round-off only
    (1.0, 1.0001, Tolerance(), "stale"),
    (3, 3.0, Tolerance(), "ok"),                     # int vs float
    ("A.1", "A.1", Tolerance(abs=1), "ok"),          # non-numeric: equality
    ("A.1", "A.2", Tolerance(abs=1), "stale"),
    (None, 1.0, Tolerance(), "unknown"),
    (1.0, None, Tolerance(), "unknown"),
    (True, 1, Tolerance(), "stale"),                 # bools are not numbers
    ([1.0, 2.0], [1.01, 2.03], Tolerance(rel=0.02), "ok"),     # vectors: element-wise tolerance
    ([1.0, 2.0], [1.01, 2.1], Tolerance(rel=0.02), "stale"),
    ([1.0, 2.0], [1.0, 2.0, 3.0], Tolerance(rel=0.5), "stale"),  # length change is a change
    ([1.0, None], [1.0, 2.0], Tolerance(), "unknown"),
])
def test_compare(used, current, tol, expected):
    assert compare(used, current, tol) == expected


# --------------------------------------------------------------------------- graph
def test_topo_order_and_cycle():
    params = {"x": Parameter(id="x", owner="A"), "y": Parameter(id="y", owner="B")}
    an = {"B": Analysis(name="B", consumes=["x"], produces=["y"]), "A": Analysis(name="A", produces=["x"]),
          "C": Analysis(name="C", consumes=["y", "x"])}
    assert topo_order(an, params) == ["A", "B", "C"]
    assert sorted(downstream("A", an, params)) == ["B", "C"]
    an["A"] = Analysis(name="A", consumes=["y"], produces=["x"])
    with pytest.raises(DatumError, match="cycle"):
        topo_order(an, params)


# --------------------------------------------------------------------------- engine on a project
def test_never_run_then_all_ok(chain):
    s = chain.state()
    assert all(a.status == "never_run" for a in s.analysis_states.values())
    assert {r.status for r in s.results.values()} == {"unverified"}
    record_all(chain)
    s = chain.state()
    assert [a.status for a in s.analysis_states.values()] == ["ok", "ok", "ok"]
    assert s.results["R1"].status == "pass" and s.results["R2"].status == "pass"


def test_input_change_within_tolerance_is_not_stale(chain):
    record_all(chain)
    chain.set_parameter("a", 1.05, PERSON)
    assert chain.state().stale == []


def test_input_change_propagates_downstream(chain):
    record_all(chain)
    chain.set_parameter("a", 1.5, PERSON, note="heavier")
    s = chain.state()
    st = s.analysis_states
    assert st["A"].status == "stale"
    assert st["B"].status == "upstream" and st["B"].causes == ["A"]
    assert st["C"].status == "upstream"
    chk = [c for c in st["A"].checks if c.name == "a"][0]
    assert (chk.used, chk.current, chk.status) == (1.0, 1.5, "stale")
    assert s.results["R1"].status == "stale" and "would be pass" in s.results["R1"].detail
    # history keeps the old value and the change
    hist = chain.store.load_parameters()["a"].history
    assert [h.value for h in hist] == [1.0, 1.5] and hist[-1].note == "heavier"


def test_mid_chain_input_makes_only_consumer_stale(chain):
    record_all(chain)
    chain.set_parameter("b", 2.5, PERSON)  # consumed by A and C
    st = chain.state().analysis_states
    assert st["A"].status == "stale" and st["C"].status == "stale" and st["B"].status == "upstream"


def test_file_hash_change_is_stale(chain):
    record_all(chain)
    (chain.root / "data" / "in.txt").write_text("two\n", encoding="utf-8")
    st = chain.state().analysis_states
    chk = [c for c in st["A"].checks if c.kind == "file"][0]
    assert chk.status == "stale" and st["A"].status == "stale" and st["C"].status == "upstream"


def test_missing_file_is_stale(chain):
    record_all(chain)
    (chain.root / "data" / "in.txt").unlink()
    assert chain.state().analysis_states["A"].status == "stale"


def test_unrecorded_input_unknown_then_order_stale(chain):
    record_all(chain)
    # a run of B that does not record what it used
    chain.record({"analysis": "B", "outputs": {"y": 6.0}, "time": "2000-01-01T00:00:00+00:00"}, PERSON)
    # latest run of B is still the newer recorded one; record an even newer unrecorded run
    chain.record({"analysis": "B", "outputs": {"y": 6.0}}, PERSON)
    st = chain.state().analysis_states["B"]
    assert [c.status for c in st.checks if c.name == "x"] == ["unknown"]
    assert st.status == "ok"
    # now the input changes after the run: the order check makes it stale
    time.sleep(0.05)
    chain.set_parameter("x", 9.0, PERSON, force=True)
    st = chain.state().analysis_states["B"]
    assert [c.kind for c in st.checks if c.name == "x"] == ["order"] and st.status == "stale"


def test_artefact_older_than_input_is_order_stale(chain):
    from datum.store import Store
    import yaml
    path = chain.store.dir / "analyses.yaml"
    data = yaml.safe_load(path.read_text())
    data[0]["artefacts"] = ["out.txt"]
    path.write_text(yaml.safe_dump(data))
    (chain.root / "out.txt").write_text("result")
    old = time.time() - 100
    os.utime(chain.root / "out.txt", (old, old))
    record_all(chain)
    st = chain.state().analysis_states["A"]
    assert any(c.kind == "order" and c.name == "out.txt" for c in st.checks) and st.status == "stale"


def test_owner_value_updated_by_run_and_foreign_outputs_ignored(chain):
    record_all(chain)
    p = chain.store.load_parameters()
    assert p["x"].value == 3.0 and p["y"].value == 6.0 and p["z"].value == 4.0
    res = chain.record({"analysis": "B", "inputs": {"x": 3.0}, "outputs": {"y": 6.0, "x": 99.0, "extra": 1}},
                       PERSON)
    assert chain.store.load_parameters()["x"].value == 3.0  # owned by A, not B
    assert res.run.outputs["extra"] == 1


def test_record_validation(chain, tmp_path):
    from conftest import write_json
    from datum.store import DatumError
    with pytest.raises(DatumError, match="unknown analysis"):
        chain.record({"analysis": "nope"}, PERSON)
    f = write_json(tmp_path / "run.json", {"analysis": "B", "inputs": {"x": 3}, "outputs": {"y": 6}})
    chain.record(f, PERSON)
    with pytest.raises(DatumError, match="already been recorded"):
        chain.record(f, PERSON)
    res = chain.record({"analysis": "B", "outputs": {}}, PERSON)
    assert any("declared output" in w for w in res.warnings)
