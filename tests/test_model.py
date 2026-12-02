import pytest
import yaml

from datum import expr
from datum.model import Actor, Parameter, Tolerance
from datum.store import DatumError, Store, find_root, norm_sha

from conftest import PERSON


def test_actor_parse_and_label():
    assert Actor.parse("alice") == Actor(kind="person", name="alice")
    a = Actor.parse("agent:bot:model-x")
    assert (a.kind, a.name, a.model) == ("agent", "bot", "model-x")
    assert a.label() == "agent:bot (model-x)" and not a.is_person
    with pytest.raises(ValueError):
        Actor.parse("robot:bot")


def test_tolerance_band_and_describe():
    t = Tolerance(abs=0.1, rel=0.05)
    assert t.band(1.0) == pytest.approx(0.1)
    assert t.band(10.0) == pytest.approx(0.5)  # the larger of abs and rel*|ref|
    assert Tolerance().band(5) == 0
    assert "exact" == Tolerance().describe()
    assert "+-0.1 kg" in t.describe("kg")


def test_parameter_variant_value():
    p = Parameter(id="m", value=1.0, variant_values={"heavy": 2.0})
    assert p.current() == 1.0 and p.current("baseline") == 1.0 and p.current("heavy") == 2.0


def test_store_init_roundtrip_keeps_history_times(tmp_path):
    st = Store(tmp_path)
    st.init("P")
    assert find_root(tmp_path / ".datum") == tmp_path.resolve()
    from datum.model import HistoryEntry
    p = Parameter(id="m", value=2.0, unit="kg", history=[HistoryEntry(value=2.0, source="set", actor="person:x")])
    st.save_parameters({"m": p})
    raw = yaml.safe_load((tmp_path / ".datum" / "parameters.yaml").read_text())
    assert raw[0]["id"] == "m" and "owner" not in raw[0]  # default owner omitted
    assert raw[0]["history"][0]["time"]  # timestamps never dropped
    assert st.load_parameters()["m"].history[0].time == p.history[0].time
    with pytest.raises(DatumError):
        st.init("again")


def test_store_rejects_unsafe_names(tmp_path):
    st = Store(tmp_path)
    st.init("P")
    from datum.model import Run
    with pytest.raises(DatumError):
        st.save_run(Run(id="../evil", analysis="A", actor=PERSON))


def test_find_root_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("DATUM_ROOT", raising=False)
    with pytest.raises(DatumError):
        find_root(tmp_path)


def test_norm_sha():
    assert norm_sha("SHA256:ABC") == "abc"


def test_expression_names_and_eval():
    assert expr.names("max(a, b) / c + sqrt(d)") == ["a", "b", "c", "d"]
    assert expr.evaluate("a * 2 + abs(-b)", {"a": 1.5, "b": 2}) == 5.0
    for bad in ("__import__('os')", "a.b", "'text'", "f(a)", "a if b else c"):
        with pytest.raises(DatumError):
            expr.evaluate(bad, {"a": 1, "b": 1, "c": 1})
    with pytest.raises(DatumError):
        expr.evaluate("a / 0", {"a": 1})
