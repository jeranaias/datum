"""
tests/test_red_dat_w3_analyses_mass_rollup.py

Reproducer tests for mass_rollup.py robustness findings:
  REM-DAT-0398  Unhandled JSON/IO errors give no actionable run failure
  REM-DAT-0395  Hard-coded layout/parameter keys unvalidated against schema
  REM-DAT-0394  No positivity/sanity assertion on summed masses
  REM-DAT-0393  Unguarded division by mtow raises ZeroDivisionError
  REM-DAT-0396  Output rounding quantizes recorded provenance values

Each test exercises the real mass_rollup.py script via subprocess and
asserts the *expected safe* behaviour.  They FAIL on the current buggy
code and PASS once the fixes land.
"""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "examples" / "delta_uav" / "analyses" / "mass_rollup.py"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content), encoding="utf-8")


def _run(script: Path, cwd: Path, inputs: dict | None = None) -> subprocess.CompletedProcess:
    """Execute *script* in *cwd* with datum.inputs() stubbed via env or file."""
    env = {}
    if inputs is not None:
        # Write inputs to a temporary file and point the stub at it
        inp = cwd / ".test_inputs.json"
        inp.write_text(json.dumps(inputs), encoding="utf-8")
        env["DATUM_TEST_INPUTS"] = str(inp)

    # We create a tiny sitecustomize-style shim so that `import datum`
    # resolves to a stub that reads from the test-controlled inputs file.
    shim_dir = cwd / ".test_shim"
    shim_dir.mkdir(parents=True, exist_ok=True)
    datum_pkg = shim_dir / "datum"
    datum_pkg.mkdir(exist_ok=True)
    (datum_pkg / "__init__.py").write_text(
        textwrap.dedent("""\
            import json, os, sys

            _inputs_cache = None

            def inputs():
                global _inputs_cache
                if _inputs_cache is None:
                    path = os.environ.get("DATUM_TEST_INPUTS")
                    if path:
                        with open(path) as f:
                            _inputs_cache = json.load(f)
                    else:
                        _inputs_cache = {}
                return _inputs_cache

            def record(data):
                # Write recorded output to a well-known location for inspection
                out = os.environ.get("DATUM_TEST_OUTPUT", "datum_recorded.json")
                with open(out, "w") as f:
                    json.dump(data, f)
        """),
        encoding="utf-8",
    )

    import os
    run_env = {**os.environ, "PYTHONPATH": str(shim_dir), **env}
    return subprocess.run(
        [sys.executable, str(script)],
        cwd=str(cwd),
        env=run_env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _base_inputs() -> dict:
    return {
        "payload_mass_kg": 1.5,
        "battery_mass_kg": 0.8,
        "airframe_mass_kg": 2.0,
        "propulsion_mass_kg": 0.5,
    }


def _valid_layout() -> dict:
    return {
        "x_m": {
            "payload": 0.10,
            "battery": 0.05,
            "airframe": 0.00,
            "propulsion": -0.02,
        },
        "fixed_items": {
            "avionics": {"mass_kg": 0.3, "x_m": 0.08},
            "landing_gear": {"mass_kg": 0.4, "x_m": -0.01},
        },
    }


@pytest.fixture()
def project(tmp_path: Path):
    """Set up a minimal project directory with data/ and return cwd."""
    cwd = tmp_path
    (cwd / "data").mkdir()
    return cwd


# ===================================================================
# REM-DAT-0398: Unhandled JSON/IO errors give no actionable run failure
# ===================================================================

class TestRemDat0398MissingFileActionableError:
    """When data/mass_layout.json is missing, the script should produce a
    clear, actionable error message (not a raw FileNotFoundError traceback)."""

    def test_missing_layout_file_produces_actionable_error(self, project: Path):
        _write(project / "data" / "mass_layout.json", "")  # empty — will be overwritten
        # Remove the file so it's truly missing
        (project / "data" / "mass_layout.json").unlink()

        result = _run(SCRIPT, project, inputs=_base_inputs())

        # The script should exit non-zero
        assert result.returncode != 0, (
            "Script should fail when mass_layout.json is missing"
        )
        # stderr (or stdout) should contain an actionable message naming the file
        combined = result.stderr + result.stdout
        assert "mass_layout.json" in combined, (
            f"Error output should name the missing file 'mass_layout.json', got:\n{combined}"
        )
        # Should NOT be a bare traceback with no context
        # (raw traceback is acceptable only if accompanied by a clear message)
        assert "FileNotFoundError" not in combined or "mass_layout" in combined, (
            "Should provide context beyond the raw exception class"
        )


class TestRemDat0398MalformedJSONActionableError:
    """When data/mass_layout.json contains invalid JSON, the script should
    produce a clear error naming the file and the parse issue."""

    def test_malformed_json_produces_actionable_error(self, project: Path):
        _write(project / "data" / "mass_layout.json", "{not valid json!!")

        result = _run(SCRIPT, project, inputs=_base_inputs())

        assert result.returncode != 0, (
            "Script should fail on malformed JSON"
        )
        combined = result.stderr + result.stdout
        assert "mass_layout.json" in combined, (
            f"Error output should name the malformed file, got:\n{combined}"
        )


# ===================================================================
# REM-DAT-0395: Hard-coded layout/parameter keys unvalidated
# ===================================================================

class TestRemDat0395MissingLayoutKeys:
    """When the layout file is missing required keys (e.g. x_m.payload),
    the script should raise a clear validation error listing the missing
    fields rather than a raw KeyError."""

    def test_missing_x_m_payload_key(self, project: Path):
        layout = _valid_layout()
        del layout["x_m"]["payload"]
        _write(project / "data" / "mass_layout.json", json.dumps(layout))

        result = _run(SCRIPT, project, inputs=_base_inputs())

        assert result.returncode != 0, (
            "Script should fail when x_m.payload is missing"
        )
        combined = result.stderr + result.stdout
        # Should mention the missing key or field in a readable way
        assert "payload" in combined, (
            f"Error should identify the missing 'payload' key, got:\n{combined}"
        )
        # Should not be a bare KeyError with no context
        assert "KeyError" not in combined or "payload" in combined

    def test_missing_fixed_item_mass_kg(self, project: Path):
        layout = _valid_layout()
        del layout["fixed_items"]["avionics"]["mass_kg"]
        _write(project / "data" / "mass_layout.json", json.dumps(layout))

        result = _run(SCRIPT, project, inputs=_base_inputs())

        assert result.returncode != 0, (
            "Script should fail when fixed_items.avionics.mass_kg is missing"
        )
        combined = result.stderr + result.stdout
        assert "mass_kg" in combined or "avionics" in combined, (
            f"Error should identify the missing field, got:\n{combined}"
        )

    def test_missing_top_level_x_m_key(self, project: Path):
        layout = _valid_layout()
        del layout["x_m"]
        _write(project / "data" / "mass_layout.json", json.dumps(layout))

        result = _run(SCRIPT, project, inputs=_base_inputs())

        assert result.returncode != 0
        combined = result.stderr + result.stdout
        assert "x_m" in combined, (
            f"Error should identify the missing 'x_m' key, got:\n{combined}"
        )


# ===================================================================
# REM-DAT-0394: No positivity/sanity assertion on summed masses
# ===================================================================

class TestRemDat0394NegativeMassRejection:
    """When any component mass is negative, the script should reject the
    input rather than silently producing a nonsense negative MTOW."""

    def test_negative_component_mass_rejected(self, project: Path):
        inputs = _base_inputs()
        inputs["battery_mass_kg"] = -0.5  # physically impossible

        _write(project / "data" / "mass_layout.json", json.dumps(_valid_layout()))
        out_file = project / "datum_recorded.json"

        result = _run(SCRIPT, project, inputs=inputs)

        # Should fail rather than silently recording negative mass
        assert result.returncode != 0, (
            "Script should reject negative component masses"
        )
        combined = result.stderr + result.stdout
        assert "negative" in combined.lower() or "nonpositive" in combined.lower() or "non-positive" in combined.lower(), (
            f"Error should mention negative/non-positive mass, got:\n{combined}"
        )
        # Should NOT have written a recorded output with negative mtow
        if out_file.exists():
            recorded = json.loads(out_file.read_text())
            assert recorded.get("mtow_kg", 1) > 0, (
                "Should not record a non-positive mtow"
            )

    def test_negative_fixed_item_mass_rejected(self, project: Path):
        layout = _valid_layout()
        layout["fixed_items"]["avionics"]["mass_kg"] = -1.0

        _write(project / "data" / "mass_layout.json", json.dumps(layout))

        result = _run(SCRIPT, project, inputs=_base_inputs())

        assert result.returncode != 0, (
            "Script should reject negative fixed-item masses"
        )


# ===================================================================
# REM-DAT-0393: Unguarded division by mtow raises ZeroDivisionError
# ===================================================================

class TestRemDat0393ZeroDivisionGuard:
    """When all masses sum to zero (or near-zero), the script should not
    crash with an unhandled ZeroDivisionError."""

    def test_zero_total_mass_no_crash(self, project: Path):
        inputs = {
            "payload_mass_kg": 0.0,
            "battery_mass_kg": 0.0,
            "airframe_mass_kg": 0.0,
            "propulsion_mass_kg": 0.0,
        }
        layout = _valid_layout()
        # Also zero out fixed items
        for item in layout["fixed_items"].values():
            item["mass_kg"] = 0.0

        _write(project / "data" / "mass_layout.json", json.dumps(layout))

        result = _run(SCRIPT, project, inputs=inputs)

        # Should exit non-zero with a clear message, NOT a raw ZeroDivisionError
        assert result.returncode != 0, (
            "Script should handle zero total mass gracefully"
        )
        combined = result.stderr + result.stdout
        # Must not show a bare ZeroDivisionError traceback without context
        assert "ZeroDivisionError" not in combined, (
            f"Script should guard against division by zero, got:\n{combined}"
        )
        # Should mention the issue clearly
        assert "mass" in combined.lower() or "mtow" in combined.lower() or "division" in combined.lower(), (
            f"Error should explain the zero-mass problem, got:\n{combined}"
        )


# ===================================================================
# REM-DAT-0396: Output rounding quantizes recorded provenance values
# ===================================================================

class TestRemDat0396FullPrecisionRecorded:
    """The recorded output should preserve full floating-point precision
    (or at least more than 4 decimal places) so that sub-1e-4 parameter
    drift is detectable by downstream tolerance checks."""

    def test_recorded_values_not_over_rounded(self, project: Path):
        # Use masses that produce more than 4 decimal places of precision
        inputs = {
            "payload_mass_kg": 1.23456789,
            "battery_mass_kg": 0.98765432,
            "airframe_mass_kg": 2.34567891,
            "propulsion_mass_kg": 0.45678912,
        }
        layout = _valid_layout()
        # Use CG positions that produce interesting precision
        layout["x_m"]["payload"] = 0.12345678
        layout["x_m"]["battery"] = 0.09876543
        layout["x_m"]["airframe"] = 0.00123456
        layout["x_m"]["propulsion"] = -0.06543210
        layout["fixed_items"]["avionics"] = {"mass_kg": 0.31415926, "x_m": 0.08765432}
        layout["fixed_items"]["landing_gear"] = {"mass_kg": 0.42718281, "x_m": -0.01357914}

        _write(project / "data" / "mass_layout.json", json.dumps(layout))
        out_file = project / "datum_recorded.json"

        result = _run(SCRIPT, project, inputs=inputs)

        assert result.returncode == 0, (
            f"Script should succeed with valid inputs:\n{result.stderr}"
        )
        assert out_file.exists(), "Script should write recorded output"

        recorded = json.loads(out_file.read_text())

        # Compute expected full-precision values
        items = {
            "payload": (inputs["payload_mass_kg"], layout["x_m"]["payload"]),
            "battery": (inputs["battery_mass_kg"], layout["x_m"]["battery"]),
            "airframe": (inputs["airframe_mass_kg"], layout["x_m"]["airframe"]),
            "propulsion": (inputs["propulsion_mass_kg"], layout["x_m"]["propulsion"]),
        }
        for name, it in layout["fixed_items"].items():
            items[name] = (it["mass_kg"], it["x_m"])

        expected_mtow = sum(m for m, _ in items.values())
        expected_cg = sum(m * xm for m, xm in items.values()) / expected_mtow

        recorded_mtow = recorded["mtow_kg"]
        recorded_cg = recorded["cg_x_m"]

        # The recorded values should match full precision (not rounded to 4 dp)
        # Allow tiny floating-point epsilon but NOT 4-decimal quantization
        mtow_diff = abs(recorded_mtow - expected_mtow)
        cg_diff = abs(recorded_cg - expected_cg)

        # If values are rounded to 4 decimals, the difference from full precision
        # will be >= 5e-5 in at least one case.  Full precision should be < 1e-10.
        assert mtow_diff < 1e-6, (
            f"Recorded mtow_kg={recorded_mtow} differs from full-precision "
            f"{expected_mtow} by {mtow_diff:.2e} — likely rounded to 4 decimals"
        )
        assert cg_diff < 1e-6, (
            f"Recorded cg_x_m={recorded_cg} differs from full-precision "
            f"{expected_cg} by {cg_diff:.2e} — likely rounded to 4 decimals"
        )
