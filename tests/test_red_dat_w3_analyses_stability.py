"""Reproducer tests for stability.py input validation, unit/frame contract, and precision."""

import sys
import types
from pathlib import Path
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# Helpers – build a minimal fake ``datum`` package so we can exercise the
# analysis script in isolation without a full Datum project on disk.
# ---------------------------------------------------------------------------

_ANALYSIS_DIR = Path(__file__).resolve().parent.parent / "examples" / "delta_uav" / "analyses"


def _make_fake_datum(inputs: dict, recorded: list) -> types.ModuleType:
    """Return a stand-in ``datum`` module whose ``inputs()`` yields *inputs*
    and whose ``record()`` appends to *recorded*."""

    mod = types.ModuleType("datum")
    mod.inputs = lambda: dict(inputs)  # type: ignore[attr-defined]
    mod.record = lambda payload: recorded.append(dict(payload))  # type: ignore[attr-defined]
    return mod


def _run_stability(inputs: dict) -> dict:
    """Execute ``stability.py`` with a fake datum module and return the
    single recorded payload (or raise)."""

    recorded: list[dict] = []
    fake = _make_fake_datum(inputs, recorded)

    # Ensure a fresh import of the analysis module each time so module-level
    # state does not leak between tests.
    mod_name = "stability_under_test"
    sys.modules.pop(mod_name, None)

    source = (_ANALYSIS_DIR / "stability.py").read_text()
    code = compile(source, str(_ANALYSIS_DIR / "stability.py"), "exec")

    with patch.dict(sys.modules, {"datum": fake}):
        exec(code, {"__name__": mod_name})  # noqa: S102

    assert len(recorded) == 1, "stability.py must call datum.record exactly once"
    return recorded[0]


# ---------------------------------------------------------------------------
# Baseline: the happy-path inputs that the existing code already handles.
# ---------------------------------------------------------------------------

GOOD_INPUTS = {"x_np_m": 0.35, "cg_x_m": 0.25, "mac_m": 0.12}


# ===================================================================
# REM-DAT-0407 — Unchecked dict indexing on analysis inputs
# ===================================================================


class TestInputKeyValidation:
    """stability.py must raise a clear, named error when a required input key
    is missing or non-numeric, instead of a bare KeyError / TypeError."""

    @pytest.mark.parametrize("missing_key", ["x_np_m", "cg_x_m", "mac_m"])
    def test_missing_key_raises_value_error_naming_param(self, missing_key: str):
        """A missing input key must produce a ValueError that names the key."""
        inputs = {k: v for k, v in GOOD_INPUTS.items() if k != missing_key}

        with pytest.raises(ValueError, match=missing_key):
            _run_stability(inputs)

    @pytest.mark.parametrize("bad_key", ["x_np_m", "cg_x_m", "mac_m"])
    def test_string_value_raises_value_error_naming_param(self, bad_key: str):
        """A string-typed value must produce a ValueError that names the key."""
        inputs = dict(GOOD_INPUTS)
        inputs[bad_key] = "not_a_number"

        with pytest.raises(ValueError, match=bad_key):
            _run_stability(inputs)

    @pytest.mark.parametrize("bad_key", ["x_np_m", "cg_x_m", "mac_m"])
    def test_none_value_raises_value_error_naming_param(self, bad_key: str):
        """A None value must produce a ValueError that names the key."""
        inputs = dict(GOOD_INPUTS)
        inputs[bad_key] = None

        with pytest.raises(ValueError, match=bad_key):
            _run_stability(inputs)

    @pytest.mark.parametrize("bad_key", ["x_np_m", "cg_x_m", "mac_m"])
    def test_list_value_raises_value_error_naming_param(self, bad_key: str):
        """A list value must produce a ValueError that names the key."""
        inputs = dict(GOOD_INPUTS)
        inputs[bad_key] = [1, 2, 3]

        with pytest.raises(ValueError, match=bad_key):
            _run_stability(inputs)

    def test_all_missing_raises_value_error(self):
        """When every key is absent the error must still be a ValueError."""
        with pytest.raises(ValueError):
            _run_stability({})


# ===================================================================
# REM-DAT-0408 — Implicit unit / frame contract
# ===================================================================


class TestUnitFrameContract:
    """stability.py must declare units and axis convention, validate them,
    and record a unit/frame tag in the output payload."""

    def test_recorded_payload_contains_unit_tag(self):
        """The recorded payload must carry a 'units' (or equivalent) field so
        downstream consumers can verify dimensional consistency."""
        payload = _run_stability(GOOD_INPUTS)
        assert "units" in payload, (
            "Recorded payload must include a 'units' key to declare the "
            "length-unit convention (e.g. 'm')."
        )

    def test_recorded_payload_contains_frame_tag(self):
        """The recorded payload must carry a 'frame' (or equivalent) field so
        downstream consumers can verify the longitudinal-axis convention."""
        payload = _run_stability(GOOD_INPUTS)
        assert "frame" in payload, (
            "Recorded payload must include a 'frame' key to declare the "
            "longitudinal-axis convention (e.g. 'x_aft_positive')."
        )

    def test_unit_tag_is_mac_fraction(self):
        """static_margin is (x_np - x_cg) / MAC, a fraction of MAC (parameters.yaml
        unit: MAC), not a length, so the tag must not say metres."""
        payload = _run_stability(GOOD_INPUTS)
        assert payload.get("units") == "MAC", (
            f"Expected units='MAC', got {payload.get('units')!r}"
        )

    def test_static_margin_of_good_inputs(self):
        payload = _run_stability(GOOD_INPUTS)
        assert payload["static_margin"] == pytest.approx((0.35 - 0.25) / 0.12)


# ===================================================================
# Unstable designs are results, not analysis errors
# ===================================================================

UNSTABLE_INPUTS = {"x_np_m": 0.25, "cg_x_m": 0.30, "mac_m": 0.12}  # CG aft of NP


class TestUnstableDesignIsRecorded:
    """A negative static margin is a legitimate (failing) design result: the
    analysis must record it so R3 (static_margin >= 0.05) shows FAIL."""

    def test_negative_static_margin_is_recorded(self):
        payload = _run_stability(UNSTABLE_INPUTS)
        assert payload["static_margin"] == pytest.approx((0.25 - 0.30) / 0.12)
        assert payload["static_margin"] < 0

    def test_margin_above_one_is_recorded(self):
        payload = _run_stability({"x_np_m": 0.40, "cg_x_m": 0.20, "mac_m": 0.12})
        assert payload["static_margin"] == pytest.approx(0.20 / 0.12)

    @pytest.mark.parametrize("bad", [
        {"x_np_m": float("nan"), "cg_x_m": 0.25, "mac_m": 0.12},
        {"x_np_m": float("inf"), "cg_x_m": 0.25, "mac_m": 0.12},
        {"x_np_m": 0.35, "cg_x_m": 0.25, "mac_m": 0.0},
    ])
    def test_non_finite_static_margin_is_rejected(self, bad: dict):
        with pytest.raises(ValueError):
            _run_stability(bad)

    def test_r3_evaluates_to_fail_for_the_recorded_value(self, tmp_path: Path):
        import shutil

        from datum.model import Actor
        from datum.service import Datum

        example = _ANALYSIS_DIR.parent
        dest = tmp_path / "delta_uav"
        shutil.copytree(example, dest, ignore=shutil.ignore_patterns(
            "out", "tmp", "datum.run.json", "*.html", "__pycache__", "index.sqlite"))
        for f in (dest / ".datum").rglob("*.json"):
            f.unlink()

        # A heavy tail motor (propulsion at x=1.05 m) drags the CG aft of the neutral point.
        svc = Datum(dest)
        person = Actor(kind="person", name="Tester")
        svc.set_parameter("propulsion_mass_kg", 8.0, person, note="unstable test design")
        for name in ("mass_rollup", "aero_polar", "stability"):
            svc.run(name, person)

        s = svc.state()
        assert s.analysis_states["stability"].status == "ok", s.analysis_states["stability"].status
        r3 = s.results["R3"]
        assert r3.value is not None and r3.value < 0
        assert r3.status == "fail", (r3.status, r3.detail)


# ===================================================================
# REM-DAT-0409 — round() quantizes the recorded value
# ===================================================================


class TestFullPrecisionRecording:
    """stability.py must record the full-precision static margin so that
    staleness tolerances and margin bands narrower than 5e-5 are not
    silently defeated by quantization."""

    def test_recorded_value_is_full_precision(self):
        """The recorded static_margin must not be rounded to 4 decimal places.

        We construct inputs whose exact static margin has more than 4
        significant decimal digits so that round(sm, 4) would differ from the
        true value.
        """
        # (0.350001 - 0.250001) / 0.120001 = 0.100000 / 0.120001
        # ≈ 0.833329997...  — more than 4 decimal places of precision.
        inputs = {"x_np_m": 0.350001, "cg_x_m": 0.250001, "mac_m": 0.120001}
        payload = _run_stability(inputs)
        sm = payload["static_margin"]

        exact = (inputs["x_np_m"] - inputs["cg_x_m"]) / inputs["mac_m"]
        assert sm == exact, (
            f"Recorded static_margin {sm!r} differs from full-precision "
            f"computation {exact!r}.  The value appears to be rounded; "
            "record the full-precision result and round only at render time."
        )

    def test_recorded_value_not_quantized_to_four_decimals(self):
        """Explicitly verify that the recorded value is NOT equal to
        round(sm, 4) when the true value has meaningful digits beyond the
        fourth decimal place."""
        inputs = {"x_np_m": 0.350001, "cg_x_m": 0.250001, "mac_m": 0.120001}
        payload = _run_stability(inputs)
        sm = payload["static_margin"]

        exact = (inputs["x_np_m"] - inputs["cg_x_m"]) / inputs["mac_m"]
        rounded = round(exact, 4)

        # If the code still rounds, sm == rounded and this test fails.
        assert sm != rounded or exact == rounded, (
            "Recorded value matches round(sm, 4) — the analysis is still "
            "quantizing before recording."
        )
