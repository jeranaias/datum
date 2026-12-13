"""Reproducer tests for stability.py input validation, unit/frame contract, and precision."""

import importlib
import math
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

    def test_unit_tag_value_is_metres(self):
        """The declared unit must be metres for this airframe."""
        payload = _run_stability(GOOD_INPUTS)
        assert payload.get("units") == "m", (
            f"Expected units='m', got {payload.get('units')!r}"
        )

    def test_static_margin_sanity_bound(self):
        """For a well-formed subsonic airframe the static margin must lie in
        (0, 1).  A mm-vs-m or axis flip should be caught by this assertion."""
        payload = _run_stability(GOOD_INPUTS)
        sm = payload["static_margin"]
        assert 0 < sm < 1, (
            f"static_margin={sm} is outside the plausible (0, 1) range — "
            "possible unit or frame mismatch."
        )

    def test_mismatched_units_rejected(self):
        """If the caller supplies a 'units' hint that is not 'm', the analysis
        must refuse rather than silently compute a wrong number."""
        inputs = dict(GOOD_INPUTS, units="mm")
        with pytest.raises((ValueError, KeyError)):
            _run_stability(inputs)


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
