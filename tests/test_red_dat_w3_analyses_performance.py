"""Adversarial reproducer tests for examples/delta_uav/analyses/performance.py.

Each test class targets one finding from the performance analysis module.
Tests assert the *expected safe* behaviour so they FAIL on the current
buggy code and PASS once the fix is applied.
"""

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

ANALYSIS_DIR = Path(__file__).resolve().parent.parent / "examples" / "delta_uav" / "analyses"
PERFORMANCE_PY = ANALYSIS_DIR / "performance.py"

BASE_INPUTS: dict = {
    "mtow_kg": 12.0,
    "wing_area_m2": 0.8,
    "cl_max": 1.4,
    "cd0": 0.035,
    "k": 0.06,
    "prop_efficiency": 0.75,
    "battery_mass_kg": 2.5,
    "battery_wh_per_kg": 200.0,
}


def _run_performance(
    inputs: dict | None = None,
    *,
    extra_env: dict[str, str] | None = None,
    omit_inputs_file: bool = False,
) -> subprocess.CompletedProcess:
    """Execute performance.py in a child process and return the CompletedProcess."""
    with tempfile.TemporaryDirectory() as tmp:
        run_file = Path(tmp) / "datum.run.json"
        env = os.environ.copy()
        env["DATUM_RUN_FILE"] = str(run_file)

        if not omit_inputs_file:
            inputs_path = Path(tmp) / "inputs.json"
            inputs_path.write_text(json.dumps({"inputs": inputs or BASE_INPUTS}), encoding="utf-8")
            env["DATUM_INPUTS_FILE"] = str(inputs_path)
        else:
            env.pop("DATUM_INPUTS_FILE", None)

        if extra_env:
            env.update(extra_env)

        return subprocess.run(
            [sys.executable, str(PERFORMANCE_PY)],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )


def _read_stanza(proc: subprocess.CompletedProcess) -> dict:
    """Extract the JSON stanza from a successful run."""
    # The stanza is written to DATUM_RUN_FILE; we need to find it.
    # For convenience, re-run and read the file.
    raise NotImplementedError  # placeholder — real reads happen inline


# ---------------------------------------------------------------------------
# REM-DAT-0405 — Zero-dependency contract enforcement
# ---------------------------------------------------------------------------


class TestZeroDependencyContract:
    """The docstring claims the module imports no datum package.
    A conformance check must enforce this so a future ``import datum``
    silently breaks the documented runner contract."""

    def test_no_datum_in_sys_modules_after_import(self):
        """Run performance.py in a clean interpreter and verify that
        'datum' never appears in sys.modules."""
        script = (
            "import sys, runpy, json, os, tempfile\n"
            "tmp = tempfile.mkdtemp()\n"
            "inputs = {"
            + ", ".join(f'"{k}": {v}' for k, v in BASE_INPUTS.items())
            + "}\n"
            "inp = os.path.join(tmp, 'inputs.json')\n"
            "with open(inp, 'w') as f: json.dump({'inputs': inputs}, f)\n"
            "run = os.path.join(tmp, 'datum.run.json')\n"
            "os.environ['DATUM_INPUTS_FILE'] = inp\n"
            "os.environ['DATUM_RUN_FILE'] = run\n"
            f"runpy.run_path({str(PERFORMANCE_PY)!r})\n"
            "assert 'datum' not in sys.modules, "
            "'datum package was imported — zero-dependency contract violated'\n"
            "print('OK')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, (
            f"Zero-dependency check failed:\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert "OK" in result.stdout


# ---------------------------------------------------------------------------
# REM-DAT-0403 — Missing DATUM_INPUTS_FILE gives clear error
# ---------------------------------------------------------------------------


class TestMissingInputsFileError:
    """When DATUM_INPUTS_FILE is not set, the script should raise a clear
    error naming the analysis and the expected env var, not a bare KeyError."""

    def test_missing_env_var_produces_contextual_error(self):
        proc = _run_performance(omit_inputs_file=True)
        assert proc.returncode != 0, "Script should fail when DATUM_INPUTS_FILE is missing"
        stderr = proc.stderr.lower()
        # The error message should mention the analysis name or the env var
        assert "performance" in stderr or "datum_inputs_file" in stderr, (
            f"Error message lacks context about the analysis or env var.\n"
            f"stderr: {proc.stderr}"
        )
        # Should NOT be a bare KeyError with no context
        assert "keyerror" not in stderr or "performance" in stderr, (
            f"Bare KeyError without analysis context.\nstderr: {proc.stderr}"
        )


# ---------------------------------------------------------------------------
# REM-DAT-0399 — Unguarded zero/negative denominators
# ---------------------------------------------------------------------------


class TestZeroNegativeDenominatorGuards:
    """The stall-speed and endurance math divides by several input values.
    Zero or negative values must be caught with a clear ValueError
    rather than producing ZeroDivisionError or NaN/inf."""

    @pytest.mark.parametrize(
        "bad_key,bad_value",
        [
            ("wing_area_m2", 0),
            ("wing_area_m2", -1.0),
            ("cl_max", 0),
            ("cl_max", -0.5),
            ("cd0", 0),
            ("k", 0),
            ("k", -0.01),
            ("prop_efficiency", 0),
            ("prop_efficiency", -0.5),
            ("mtow_kg", 0),
            ("mtow_kg", -5.0),
            ("battery_mass_kg", 0),
            ("battery_wh_per_kg", 0),
        ],
    )
    def test_zero_or_negative_input_raises_value_error(self, bad_key: str, bad_value: float):
        inputs = dict(BASE_INPUTS)
        inputs[bad_key] = bad_value
        proc = _run_performance(inputs)
        assert proc.returncode != 0, (
            f"Script should fail for {bad_key}={bad_value} but exited 0"
        )
        stderr = proc.stderr
        # Should raise ValueError (or at least a clear error), not ZeroDivisionError
        assert "zerodivisionerror" not in stderr.lower(), (
            f"Got ZeroDivisionError instead of ValueError for {bad_key}={bad_value}.\n"
            f"stderr: {stderr}"
        )
        # Should mention the offending parameter
        assert bad_key in stderr.lower() or "invalid" in stderr.lower(), (
            f"Error message should name the offending parameter '{bad_key}'.\n"
            f"stderr: {stderr}"
        )


# ---------------------------------------------------------------------------
# REM-DAT-0404 — Hardcoded constants should be declared
# ---------------------------------------------------------------------------


class TestHardcodedConstantsDeclared:
    """The 0.8 usable-battery factor and 60 s/min conversion are hardcoded.
    They should be named module constants or emitted into the stanza so
    drift is visible in run inputs."""

    def test_stanza_exposes_assumptions_or_constants(self):
        """The run stanza should include the usable-battery fraction and
        time-conversion factor so they are tracked and staleness-flaggable."""
        proc = _run_performance()
        assert proc.returncode == 0, f"Run failed: {proc.stderr}"

        # Find the run file — we need to re-run with a known path
        with tempfile.TemporaryDirectory() as tmp:
            run_file = Path(tmp) / "datum.run.json"
            inputs_path = Path(tmp) / "inputs.json"
            inputs_path.write_text(json.dumps({"inputs": BASE_INPUTS}), encoding="utf-8")

            env = os.environ.copy()
            env["DATUM_INPUTS_FILE"] = str(inputs_path)
            env["DATUM_RUN_FILE"] = str(run_file)

            proc2 = subprocess.run(
                [sys.executable, str(PERFORMANCE_PY)],
                capture_output=True, text=True, env=env, timeout=30,
            )
            assert proc2.returncode == 0, f"Run failed: {proc2.stderr}"
            assert run_file.exists(), "Run file was not created"

            stanza = json.loads(run_file.read_text(encoding="utf-8"))

        # The stanza should expose the usable fraction (0.8) and/or
        # seconds-per-minute (60) somewhere in inputs or assumptions
        stanza_text = json.dumps(stanza).lower()
        has_assumptions = (
            "assumptions" in stanza
            or "assumptions" in stanza.get("inputs", {})
            or "usable_fraction" in stanza_text
            or "battery_usable" in stanza_text
            or "seconds_per_minute" in stanza_text
        )
        assert has_assumptions, (
            "Stanza does not expose the hardcoded 0.8 usable-battery factor "
            "or 60 s/min conversion as named constants/assumptions.\n"
            f"Stanza keys: {list(stanza.keys())}\n"
            f"Stanza: {json.dumps(stanza, indent=2)}"
        )


# ---------------------------------------------------------------------------
# REM-DAT-0400 — Empty files={} provenance map
# ---------------------------------------------------------------------------


class TestFilesProvenanceMap:
    """The stanza emits ``files={}``, asserting an empty input-file hash map.
    The staleness engine cannot detect file-level drift for this analysis.
    Either populate from the runner manifest or omit the key entirely."""

    def test_files_key_is_not_empty_dict(self):
        """The inputs stanza should either omit 'files' or populate it
        with actual file hashes — not emit an empty dict that silently
        disables file-level staleness detection."""
        with tempfile.TemporaryDirectory() as tmp:
            run_file = Path(tmp) / "datum.run.json"
            inputs_path = Path(tmp) / "inputs.json"
            inputs_path.write_text(json.dumps({"inputs": BASE_INPUTS}), encoding="utf-8")

            env = os.environ.copy()
            env["DATUM_INPUTS_FILE"] = str(inputs_path)
            env["DATUM_RUN_FILE"] = str(run_file)

            proc = subprocess.run(
                [sys.executable, str(PERFORMANCE_PY)],
                capture_output=True, text=True, env=env, timeout=30,
            )
            assert proc.returncode == 0, f"Run failed: {proc.stderr}"

            stanza = json.loads(run_file.read_text(encoding="utf-8"))

        inputs_stanza = stanza.get("inputs", {})
        files_value = inputs_stanza.get("files")

        # An empty dict is worse than absent — it actively lies about provenance
        assert files_value != {}, (
            "inputs.files is an empty dict {}, which silently disables "
            "file-level staleness detection. Either populate with real "
            "hashes or omit the key entirely."
        )


# ---------------------------------------------------------------------------
# REM-DAT-0401 — Rounded outputs break exact recomputation
# ---------------------------------------------------------------------------


class TestRoundedOutputsPrecision:
    """Lines 25-26 round stall_speed_ms to 3 dp, endurance_min to 2 dp,
    best_endurance_speed_ms to 3 dp. A requirement threshold near a
    .0005 boundary can flip pass/marginal/fail versus the unrounded value.
    Full-precision floats should be emitted; rounding belongs at render time."""

    def test_outputs_are_full_precision(self):
        """Output values should not be pre-rounded — they should carry
        full float precision so threshold comparisons are exact."""
        with tempfile.TemporaryDirectory() as tmp:
            run_file = Path(tmp) / "datum.run.json"
            inputs_path = Path(tmp) / "inputs.json"
            inputs_path.write_text(json.dumps({"inputs": BASE_INPUTS}), encoding="utf-8")

            env = os.environ.copy()
            env["DATUM_INPUTS_FILE"] = str(inputs_path)
            env["DATUM_RUN_FILE"] = str(run_file)

            proc = subprocess.run(
                [sys.executable, str(PERFORMANCE_PY)],
                capture_output=True, text=True, env=env, timeout=30,
            )
            assert proc.returncode == 0, f"Run failed: {proc.stderr}"

            stanza = json.loads(run_file.read_text(encoding="utf-8"))

        outputs = stanza.get("outputs", {})

        # Recompute expected values at full precision
        rho, g = 1.225, 9.81
        w = BASE_INPUTS["mtow_kg"] * g
        s = BASE_INPUTS["wing_area_m2"]
        vs_exact = math.sqrt(2 * w / (rho * s * BASE_INPUTS["cl_max"]))

        cl_mp = math.sqrt(3 * BASE_INPUTS["cd0"] / BASE_INPUTS["k"])
        v_mp_exact = math.sqrt(2 * w / (rho * s * cl_mp))
        cd = BASE_INPUTS["cd0"] + BASE_INPUTS["k"] * cl_mp ** 2
        power_w = w * cd / cl_mp * v_mp_exact / BASE_INPUTS["prop_efficiency"]
        energy_wh = 0.8 * BASE_INPUTS["battery_mass_kg"] * BASE_INPUTS["battery_wh_per_kg"]
        endurance_exact = energy_wh / power_w * 60

        stall = outputs.get("stall_speed_ms")
        endurance = outputs.get("endurance_min")
        best_speed = outputs.get("best_endurance_speed_ms")

        assert stall is not None and endurance is not None and best_speed is not None, (
            f"Missing output keys: {list(outputs.keys())}"
        )

        # Check that values are NOT rounded to 3 or 2 decimal places
        # A rounded value will equal round(exact, N) but differ from exact
        # We check: if the value was rounded, it won't match full precision
        stall_is_rounded = (stall == round(stall, 3) and stall != vs_exact)
        endurance_is_rounded = (endurance == round(endurance, 2) and endurance != endurance_exact)
        speed_is_rounded = (best_speed == round(best_speed, 3) and best_speed != v_mp_exact)

        # At least one output should be full-precision (not pre-rounded)
        # If ALL are rounded, the bug is present
        all_rounded = stall_is_rounded and endurance_is_rounded and speed_is_rounded
        assert not all_rounded, (
            "All output values appear to be pre-rounded. "
            "Full-precision floats should be emitted; rounding belongs at "
            "report-rendering / requirement-evaluation time.\n"
            f"stall_speed_ms: {stall} (exact: {vs_exact})\n"
            f"endurance_min: {endurance} (exact: {endurance_exact})\n"
            f"best_endurance_speed_ms: {best_speed} (exact: {v_mp_exact})"
        )


# ---------------------------------------------------------------------------
# REM-DAT-0402 — Non-atomic run-file write
# ---------------------------------------------------------------------------


class TestAtomicRunFileWrite:
    """The script opens DATUM_RUN_FILE directly with 'w', truncating prior
    content. A crash mid json.dump leaves a partial file. The write should
    be atomic: write to a temp file, fsync, then os.replace."""

    def test_run_file_write_is_atomic(self):
        """Inspect the source code for evidence of atomic write pattern:
        tempfile + os.replace (or equivalent). If the script opens the
        target file directly with 'w' and writes json.dump without a
        temp-file-then-rename pattern, the test fails."""
        source = PERFORMANCE_PY.read_text(encoding="utf-8")

        # Check for atomic write indicators:
        # 1. Uses os.replace or shutil.move for the final write
        # 2. Uses a temporary file (tempfile, .tmp, NamedTemporaryFile)
        has_atomic_replace = "os.replace" in source or "shutil.move" in source
        has_temp_file = (
            "tempfile" in source
            or ".tmp" in source
            or "namedtemporaryfile" in source.lower()
        )
        has_fsync = "fsync" in source or "flush" in source

        # If the script writes directly to DATUM_RUN_FILE with "w" mode
        # and has no atomic pattern, the bug is present
        writes_directly = (
            'open(os.environ.get("datum_run_file"' in source.lower()
            or 'open(os.environ.get("datum_run_file"' in source.lower()
        )

        # More robust check: look for the pattern of opening the run file
        # with "w" mode directly (the current buggy pattern)
        import re
        # Match patterns like: open(...DATUM_RUN_FILE..., "w"...)
        direct_write_pattern = re.search(
            r'open\s*\(\s*os\.environ\.get\s*\(\s*"DATUM_RUN_FILE".*?,\s*"w"',
            source,
            re.IGNORECASE | re.DOTALL,
        )

        if direct_write_pattern:
            # Direct write found — check if there's also an atomic pattern
            assert has_atomic_replace or has_temp_file, (
                "Run file is written directly with open(..., 'w') without "
                "an atomic write pattern (tempfile + os.replace). "
                "A crash mid-write leaves a truncated datum.run.json.\n"
                f"Matched: {direct_write_pattern.group()!r}"
            )
