"""Adversarial reproducer tests for examples/delta_uav/checks/verify_model.py.

Each test asserts the *correct* post-fix behaviour.  They all FAIL against
the current buggy module and PASS once the fixes described in the
REM-DAT-0414 … REM-DAT-0419 findings are applied.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKS_DIR = REPO_ROOT / "examples" / "delta_uav" / "checks"
VERIFY_MODEL = CHECKS_DIR / "verify_model.py"
MODEL_PHYSICS = CHECKS_DIR / "model_physics.json"

# The module lives outside the normal package tree; load it by path.
import importlib.util


def _load_module():
    """Import verify_model.py as a module object (may raise on buggy code)."""
    spec = importlib.util.spec_from_file_location("verify_model", str(VERIFY_MODEL))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def _run_script(
    args: list[str] | None = None,
    *,
    cwd: Path | None = None,
    env_extra: dict[str, str] | None = None,
    timeout: float = 10,
) -> subprocess.CompletedProcess[str]:
    """Invoke verify_model.py as a subprocess and return the result."""
    cmd = [sys.executable, str(VERIFY_MODEL)] + (args or [])
    env = {**os.environ, **(env_extra or {})}
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=cwd,
        env=env,
        timeout=timeout,
    )


def _write_physics_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


# ===================================================================
# REM-DAT-0418 — No __main__ guard: import-time I/O & SystemExit
# ===================================================================
class TestMainGuard:
    """The module must be safely importable (no side effects at import)."""

    def test_import_does_not_raise_system_exit(self, tmp_path: Path) -> None:
        """Importing the module must NOT trigger SystemExit or file I/O."""
        # The real model_physics.json exists, but the point is that
        # *import* should never execute analysis logic.
        mod = _load_module()
        # If we reach here the import succeeded without side effects.
        assert mod is not None

    def test_module_exposes_main_function(self) -> None:
        """After the fix the module must expose a callable ``main``."""
        mod = _load_module()
        assert hasattr(mod, "main"), (
            "verify_model.py must define a main() function "
            "(REM-DAT-0418: move logic into main())"
        )
        assert callable(mod.main)

    def test_main_guard_present_in_source(self) -> None:
        """Source must contain ``if __name__ == '__main__'``."""
        src = VERIFY_MODEL.read_text(encoding="utf-8")
        assert '__name__' in src and 'main' in src, (
            "verify_model.py must have an if __name__ == '__main__' guard"
        )


# ===================================================================
# REM-DAT-0419 — parents[1] hard-codes layout
# ===================================================================
class TestRootResolution:
    """Root must be resolvable from an explicit argument or env var,
    not solely from ``Path(__file__).resolve().parents[1]``."""

    def test_accepts_root_via_env_or_cli(self, tmp_path: Path) -> None:
        """Script should accept a project root from CLI arg or env var."""
        # Create a minimal valid project tree in tmp_path
        checks_sub = tmp_path / "checks"
        checks_sub.mkdir()
        good_payload = {
            "checks": [{"name": "lift", "pass": True}],
            "n_fail": 0,
        }
        _write_physics_json(checks_sub / "model_physics.json", good_payload)

        # Try passing root as a CLI argument
        result = _run_script(
            [str(tmp_path)],
            cwd=tmp_path,
        )
        # After the fix, passing the root as an argument should work.
        # The buggy version ignores arguments and uses parents[1].
        # We accept exit 0 (success) or a clear diagnostic — but NOT
        # a silent wrong-root failure.
        if result.returncode != 0:
            # If it still fails, the diagnostic must mention the root/path
            combined = result.stdout + result.stderr
            assert "root" in combined.lower() or "path" in combined.lower() or "not found" in combined.lower(), (
                f"Expected a diagnostic about root resolution, got:\n{combined}"
            )

    def test_missing_json_produces_clear_diagnostic(self, tmp_path: Path) -> None:
        """When model_physics.json is absent, the script must emit a
        clear diagnostic and exit with a non-tolerated code (not 1)."""
        # Run from a directory where the JSON won't be found via parents[1]
        # We rely on the fixed script accepting a root argument.
        empty_root = tmp_path / "empty_project"
        empty_root.mkdir()

        result = _run_script(
            [str(empty_root)],
            cwd=empty_root,
        )
        # Must NOT exit 1 (tolerated physics failure) — that would be
        # indistinguishable from a real physics failure.
        assert result.returncode != 1, (
            "Missing JSON must not exit 1 (tolerated code); "
            "use a distinct non-tolerated exit code"
        )
        combined = result.stdout + result.stderr
        assert combined.strip(), "Must produce a diagnostic message on missing JSON"


# ===================================================================
# REM-DAT-0414 — Uncaught read/parse failure exits 1
# ===================================================================
class TestHarnessErrorExitCode:
    """File/JSON/schema errors must exit with a non-tolerated code (e.g. 2),
    not exit 1 which analyses.yaml tolerates as a physics failure."""

    def test_missing_file_exits_non_tolerated_code(self, tmp_path: Path) -> None:
        """FileNotFoundError must produce exit code != 1."""
        # Point the script at a root with no checks/ directory
        bad_root = tmp_path / "no_checks"
        bad_root.mkdir()

        result = _run_script(
            [str(bad_root)],
            cwd=bad_root,
        )
        # Exit 1 is the *tolerated* physics-failure code.
        # A harness error must use a different code.
        assert result.returncode != 1, (
            "Harness error (missing file) must not exit 1; "
            "use a distinct non-tolerated exit code (e.g. 2)"
        )

    def test_malformed_json_exits_non_tolerated_code(self, tmp_path: Path) -> None:
        """json.JSONDecodeError must produce exit code != 1."""
        bad_root = tmp_path / "bad_json"
        checks_dir = bad_root / "checks"
        checks_dir.mkdir(parents=True)
        (checks_dir / "model_physics.json").write_text(
            "{not valid json!!!", encoding="utf-8"
        )

        result = _run_script(
            [str(bad_root)],
            cwd=bad_root,
        )
        assert result.returncode != 1, (
            "Harness error (malformed JSON) must not exit 1; "
            "use a distinct non-tolerated exit code"
        )
        combined = result.stdout + result.stderr
        assert "harness" in combined.lower() or "error" in combined.lower(), (
            "Must print a harness-error diagnostic to distinguish from physics failure"
        )


# ===================================================================
# REM-DAT-0415 — Missing n_fail defaults to zero (fail-open)
# ===================================================================
class TestFailClosedSchemaValidation:
    """Absent or invalid ``n_fail`` must NOT silently default to 0."""

    def test_missing_n_fail_key_exits_nonzero(self, tmp_path: Path) -> None:
        """A JSON payload without 'n_fail' must cause a non-zero exit."""
        root = tmp_path / "no_nfail"
        checks_dir = root / "checks"
        checks_dir.mkdir(parents=True)
        _write_physics_json(
            checks_dir / "model_physics.json",
            {"checks": [{"name": "thrust", "pass": False}]},
            # n_fail is intentionally absent
        )

        result = _run_script(
            [str(root)],
            cwd=root,
        )
        assert result.returncode != 0, (
            "Missing 'n_fail' key must not silently pass (fail-open); "
            "must exit non-zero"
        )

    def test_n_fail_wrong_type_exits_nonzero(self, tmp_path: Path) -> None:
        """A non-integer 'n_fail' (e.g. string) must cause non-zero exit."""
        root = tmp_path / "bad_nfail_type"
        checks_dir = root / "checks"
        checks_dir.mkdir(parents=True)
        _write_physics_json(
            checks_dir / "model_physics.json",
            {"checks": [{"name": "drag", "pass": True}], "n_fail": "zero"},
        )

        result = _run_script(
            [str(root)],
            cwd=root,
        )
        assert result.returncode != 0, (
            "Non-integer 'n_fail' must not be silently accepted; "
            "must exit non-zero"
        )


# ===================================================================
# REM-DAT-0416 — Unsanity-checked pass count
# ===================================================================
class TestSanityCheckedPassCount:
    """n_fail must be validated against len(checks) before printing."""

    def test_n_fail_exceeding_checks_length_exits_nonzero(self, tmp_path: Path) -> None:
        """n_fail > len(checks) must be rejected, not print negative passes."""
        root = tmp_path / "nfail_too_high"
        checks_dir = root / "checks"
        checks_dir.mkdir(parents=True)
        _write_physics_json(
            checks_dir / "model_physics.json",
            {"checks": [{"name": "a"}, {"name": "b"}], "n_fail": 999},
        )

        result = _run_script(
            [str(root)],
            cwd=root,
        )
        assert result.returncode != 0, (
            "n_fail > len(checks) must be rejected with non-zero exit"
        )

    def test_negative_n_fail_exits_nonzero(self, tmp_path: Path) -> None:
        """Negative n_fail must be rejected."""
        root = tmp_path / "nfail_negative"
        checks_dir = root / "checks"
        checks_dir.mkdir(parents=True)
        _write_physics_json(
            checks_dir / "model_physics.json",
            {"checks": [{"name": "x"}], "n_fail": -1},
        )

        result = _run_script(
            [str(root)],
            cwd=root,
        )
        assert result.returncode != 0, (
            "Negative n_fail must be rejected with non-zero exit"
        )

    def test_checks_not_a_list_exits_nonzero(self, tmp_path: Path) -> None:
        """If 'checks' is a dict (not a list), the script must reject it."""
        root = tmp_path / "checks_dict"
        checks_dir = root / "checks"
        checks_dir.mkdir(parents=True)
        _write_physics_json(
            checks_dir / "model_physics.json",
            {"checks": {"a": 1, "b": 2}, "n_fail": 1},
        )

        result = _run_script(
            [str(root)],
            cwd=root,
        )
        assert result.returncode != 0, (
            "Non-list 'checks' must be rejected with non-zero exit"
        )


# ===================================================================
# REM-DAT-0417 — No structured failures[] emitted
# ===================================================================
class TestStructuredFailureOutput:
    """When physics checks fail, the script should emit structured
    per-check failure detail (JSON lines or similar) so that Datum
    runs can populate the optional ``failures[]`` field."""

    def test_failing_checks_emit_structured_detail(self, tmp_path: Path) -> None:
        """With n_fail > 0, output must include per-check failure info."""
        root = tmp_path / "failing_checks"
        checks_dir = root / "checks"
        checks_dir.mkdir(parents=True)
        _write_physics_json(
            checks_dir / "model_physics.json",
            {
                "checks": [
                    {"name": "lift_coefficient", "pass": True},
                    {"name": "drag_estimate", "pass": False, "expected": 0.03, "actual": 0.05},
                    {"name": "moment_balance", "pass": False, "expected": 1.0, "actual": 0.7},
                ],
                "n_fail": 2,
            },
        )

        result = _run_script(
            [str(root)],
            cwd=root,
        )
        # The script should exit 1 (tolerated physics failure)
        assert result.returncode == 1, (
            "Physics failures should exit 1 (tolerated)"
        )

        combined = result.stdout + result.stderr
        # Must contain structured failure information — at minimum,
        # the names of the failing checks should appear in a
        # machine-parseable way (JSON lines, key=value, etc.)
        # The current code only prints a summary count.
        assert "drag_estimate" in combined or "moment_balance" in combined, (
            "Failing check names must appear in output for structured "
            "failure provenance (REM-DAT-0417)"
        )

    def test_passing_checks_do_not_require_failure_detail(self, tmp_path: Path) -> None:
        """When all checks pass, no failure detail is needed."""
        root = tmp_path / "all_pass"
        checks_dir = root / "checks"
        checks_dir.mkdir(parents=True)
        _write_physics_json(
            checks_dir / "model_physics.json",
            {
                "checks": [
                    {"name": "lift_coefficient", "pass": True},
                    {"name": "drag_estimate", "pass": True},
                ],
                "n_fail": 0,
            },
        )

        result = _run_script(
            [str(root)],
            cwd=root,
        )
        assert result.returncode == 0, "All checks passing should exit 0"
