"""Reproducer tests for aero_polar.py defects REM-DAT-0381, REM-DAT-0384, REM-DAT-0382.

Each test asserts the *expected safe* behaviour so it FAILS on the current
buggy code and PASSES once the fix lands.
"""

import json
import math
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_DIR = REPO_ROOT / "examples" / "delta_uav" / "analyses"
AERO_POLAR = ANALYSIS_DIR / "aero_polar.py"

GEOMETRY_DEFAULTS = {
    "oswald_e": 0.8,
    "skin_friction_cf": 0.003,
    "swet_over_sref": 2.5,
    "cd_misc": 0.002,
    "apex_x_m": 0.0,
    "clmax": 1.4,
}

PARAMS_DEFAULTS = {
    "wing_area_m2": 0.5,
    "span_m": 1.2,
}


def _run_analysis(
    tmp_path: Path,
    *,
    params: dict | None = None,
    geometry: dict | None = None,
) -> subprocess.CompletedProcess:
    """Execute aero_polar.py in *tmp_path* with supplied params/geometry.

    A minimal ``datum`` helper package is injected so the script can call
    ``datum.inputs()`` and ``datum.record(...)`` without the full library.
    """
    work = tmp_path / "work"
    work.mkdir()
    (work / "data").mkdir()
    (work / "out").mkdir()

    # Write input files
    p = {**PARAMS_DEFAULTS, **(params or {})}
    g = {**GEOMETRY_DEFAULTS, **(geometry or {})}
    (work / "data" / "inputs.json").write_text(json.dumps(p))
    (work / "data" / "geometry.json").write_text(json.dumps(g))

    # Minimal datum shim that captures record() payload
    shim_dir = work / "_datum_shim"
    shim_dir.mkdir()
    (shim_dir / "datum.py").write_text(textwrap.dedent("""\
        import json, os, sys

        _PARAMS_PATH = os.path.join(os.getcwd(), "data", "inputs.json")
        _RECORD_PATH = os.path.join(os.getcwd(), "_record.json")

        def inputs():
            with open(_PARAMS_PATH) as f:
                return json.load(f)

        def record(metrics, artefacts=None):
            payload = {"metrics": metrics, "artefacts": artefacts or []}
            with open(_RECORD_PATH, "w") as f:
                json.dump(payload, f)
    """))

    env = {**os.environ, "PYTHONPATH": str(shim_dir)}
    return subprocess.run(
        [sys.executable, str(AERO_POLAR)],
        cwd=str(work),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _read_record(work: Path) -> dict | None:
    rec = work / "_record.json"
    if rec.exists():
        return json.loads(rec.read_text())
    return None


def _read_polar(work: Path) -> list[tuple[float, float]]:
    polar = work / "out" / "polar.csv"
    if not polar.exists():
        return []
    rows: list[tuple[float, float]] = []
    for line in polar.read_text().strip().splitlines()[1:]:  # skip header
        cl, cd = line.split(",")
        rows.append((float(cl), float(cd)))
    return rows


# ===================================================================
# REM-DAT-0381: Unguarded division by S and by (pi*oswald_e*ar)
# ===================================================================


class TestRemDat0381UnguardedDivision:
    """Zero or missing wing_area_m2, span_m, or oswald_e must not produce a
    raw traceback; instead the analysis should record a structured failure."""

    @pytest.mark.parametrize(
        "params, geometry, label",
        [
            ({"wing_area_m2": 0.0}, None, "zero wing_area_m2"),
            ({"span_m": 0.0}, None, "zero span_m"),
            (None, {"oswald_e": 0.0}, "zero oswald_e"),
            ({"wing_area_m2": -1.0}, None, "negative wing_area_m2"),
            ({"span_m": -0.5}, None, "negative span_m"),
            (None, {"oswald_e": -0.1}, "negative oswald_e"),
        ],
        ids=lambda v: v if isinstance(v, str) else "",
    )
    def test_zero_or_negative_inputs_no_raw_traceback(
        self, tmp_path: Path, params: dict | None, geometry: dict | None, label: str
    ) -> None:
        """Analysis must not crash with ZeroDivisionError / ValueError on
        degenerate inputs; it should exit cleanly (0 or structured failure)."""
        result = _run_analysis(tmp_path, params=params, geometry=geometry)
        # A raw traceback means the process died with an unhandled exception
        assert "ZeroDivisionError" not in result.stderr, (
            f"Raw ZeroDivisionError for {label}"
        )
        assert "Traceback" not in result.stderr, (
            f"Raw traceback for {label}"
        )

    def test_missing_wing_area_key_no_raw_traceback(self, tmp_path: Path) -> None:
        """Absent wing_area_m2 must not produce a raw KeyError traceback."""
        # Remove the key entirely
        work = tmp_path / "work"
        work.mkdir()
        (work / "data").mkdir()
        (work / "out").mkdir()

        p = {k: v for k, v in PARAMS_DEFAULTS.items() if k != "wing_area_m2"}
        g = dict(GEOMETRY_DEFAULTS)
        (work / "data" / "inputs.json").write_text(json.dumps(p))
        (work / "data" / "geometry.json").write_text(json.dumps(g))

        shim_dir = work / "_datum_shim"
        shim_dir.mkdir()
        (shim_dir / "datum.py").write_text(textwrap.dedent("""\
            import json, os
            _PARAMS_PATH = os.path.join(os.getcwd(), "data", "inputs.json")
            _RECORD_PATH = os.path.join(os.getcwd(), "_record.json")
            def inputs():
                with open(_PARAMS_PATH) as f:
                    return json.load(f)
            def record(metrics, artefacts=None):
                payload = {"metrics": metrics, "artefacts": artefacts or []}
                with open(_RECORD_PATH, "w") as f:
                    json.dump(payload, f)
        """))

        env = {**os.environ, "PYTHONPATH": str(shim_dir)}
        result = subprocess.run(
            [sys.executable, str(AERO_POLAR)],
            cwd=str(work),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert "KeyError" not in result.stderr, (
            "Raw KeyError for missing wing_area_m2"
        )
        assert "Traceback" not in result.stderr, (
            "Raw traceback for missing wing_area_m2"
        )

    def test_missing_oswald_e_key_no_raw_traceback(self, tmp_path: Path) -> None:
        """Absent oswald_e in geometry must not produce a raw KeyError."""
        work = tmp_path / "work"
        work.mkdir()
        (work / "data").mkdir()
        (work / "out").mkdir()

        p = dict(PARAMS_DEFAULTS)
        g = {k: v for k, v in GEOMETRY_DEFAULTS.items() if k != "oswald_e"}
        (work / "data" / "inputs.json").write_text(json.dumps(p))
        (work / "data" / "geometry.json").write_text(json.dumps(g))

        shim_dir = work / "_datum_shim"
        shim_dir.mkdir()
        (shim_dir / "datum.py").write_text(textwrap.dedent("""\
            import json, os
            _PARAMS_PATH = os.path.join(os.getcwd(), "data", "inputs.json")
            _RECORD_PATH = os.path.join(os.getcwd(), "_record.json")
            def inputs():
                with open(_PARAMS_PATH) as f:
                    return json.load(f)
            def record(metrics, artefacts=None):
                payload = {"metrics": metrics, "artefacts": artefacts or []}
                with open(_RECORD_PATH, "w") as f:
                    json.dump(payload, f)
        """))

        env = {**os.environ, "PYTHONPATH": str(shim_dir)}
        result = subprocess.run(
            [sys.executable, str(AERO_POLAR)],
            cwd=str(work),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert "KeyError" not in result.stderr, (
            "Raw KeyError for missing oswald_e"
        )
        assert "Traceback" not in result.stderr, (
            "Raw traceback for missing oswald_e"
        )


# ===================================================================
# REM-DAT-0384: Polar sweep truncates at cl=0.9, omitting cl=1.0
# ===================================================================


class TestRemDat0384PolarSweepTruncation:
    """The polar CSV must include cl=1.0 (and ideally extend to clmax)."""

    def test_polar_includes_cl_1p0(self, tmp_path: Path) -> None:
        """range(0, 10) yields cl 0.0..0.9 only; cl=1.0 must be present."""
        result = _run_analysis(tmp_path)
        assert result.returncode == 0, f"Analysis failed: {result.stderr}"

        work = tmp_path / "work"
        rows = _read_polar(work)
        cl_values = [cl for cl, _ in rows]
        assert 1.0 in cl_values or any(
            abs(cl - 1.0) < 1e-9 for cl in cl_values
        ), (
            f"Polar sweep stops at cl={max(cl_values):.1f}; "
            "cl=1.0 is missing (range(0,10) bug)"
        )

    def test_polar_spans_up_to_clmax(self, tmp_path: Path) -> None:
        """The sweep should reach at least clmax (1.4 in defaults)."""
        result = _run_analysis(tmp_path)
        assert result.returncode == 0, f"Analysis failed: {result.stderr}"

        work = tmp_path / "work"
        rows = _read_polar(work)
        cl_values = [cl for cl, _ in rows]
        max_cl = max(cl_values)
        # clmax is 1.4 in defaults; the sweep should cover it
        assert max_cl >= 1.4 - 1e-9, (
            f"Polar sweep max cl={max_cl:.2f} < clmax=1.4; "
            "sweep does not span the full lift range"
        )


# ===================================================================
# REM-DAT-0382: Mixed rounding precision — cl_max emitted raw
# ===================================================================


class TestRemDat0382MixedRoundingPrecision:
    """cl_max must be rounded to the same declared precision as other metrics."""

    def test_cl_max_is_rounded(self, tmp_path: Path) -> None:
        """cl_max should be rounded (e.g. to 5 decimals) like cd0/k/x_np_m/mac_m."""
        # Use a clmax value that would expose raw pass-through
        high_precision_clmax = 1.4123456789
        result = _run_analysis(
            tmp_path,
            geometry={"clmax": high_precision_clmax},
        )
        assert result.returncode == 0, f"Analysis failed: {result.stderr}"

        work = tmp_path / "work"
        record = _read_record(work)
        assert record is not None, "datum.record() was never called"

        metrics = record["metrics"]
        cl_max = metrics["cl_max"]

        # If cl_max is rounded to 5 decimals it should equal round(1.4123456789, 5)
        expected_rounded = round(high_precision_clmax, 5)
        assert cl_max == expected_rounded, (
            f"cl_max={cl_max!r} is not rounded to 5 decimals "
            f"(expected {expected_rounded!r}); "
            "raw geometry value leaks through unrounded"
        )

    def test_all_metrics_have_consistent_precision(self, tmp_path: Path) -> None:
        """Every numeric metric in the record should have at most 5 decimal places."""
        result = _run_analysis(tmp_path)
        assert result.returncode == 0, f"Analysis failed: {result.stderr}"

        work = tmp_path / "work"
        record = _read_record(work)
        assert record is not None, "datum.record() was never called"

        metrics = record["metrics"]
        for key, value in metrics.items():
            if isinstance(value, float):
                # Count decimal places by string representation
                s = f"{value}"
                if "." in s:
                    decimals = len(s.split(".")[1].rstrip("0"))
                    assert decimals <= 5, (
                        f"Metric '{key}' has {decimals} decimal places "
                        f"(value={value}); expected ≤5 for consistency"
                    )
