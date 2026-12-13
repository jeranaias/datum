"""Reproducer for REM-DAT-0054: reported n_fail overrides computed failure count.

When a physics_check_v1 or model_check JSON report contains a ``n_fail`` field
that is lower than the actual number of failing items, the current code trusts
the reported value and publishes it as the metric.  This allows a run with real
failures to emit a green (zero-failure) metric while ``failures[]`` is
non-empty — a dangerous inconsistency for release-gate evaluation.

Expected safe behaviour (post-fix):
  * The published failure-count metric must never be lower than the number of
    entries in ``failures[]``.
  * Either the code uses ``max(reported, computed)`` or raises ``DatumError``
    when the two disagree.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from datum.adapters.model_physics import import_data, read
from datum.store import DatumError, Store


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_json(tmp_path: Path, name: str, data: dict[str, Any]) -> Path:
    """Write *data* as JSON into *tmp_path* and return the path."""
    p = tmp_path / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def _make_store(tmp_path: Path) -> Store:
    """Create a minimal Store rooted at *tmp_path* (no .datum/ needed for reads)."""
    return Store(tmp_path)


# ---------------------------------------------------------------------------
# physics_check_v1: reported n_fail lower than actual failing checks
# ---------------------------------------------------------------------------

class TestPhysicsCheckV1NFailOverride:
    """A physics_check_v1 report with n_fail=0 but 3 failing checks must not
    produce sim_physics_failures=0."""

    @pytest.fixture()
    def report(self) -> dict[str, Any]:
        """Three checks, all failing, but n_fail is lied about as 0."""
        return {
            "checks": [
                {
                    "id": "c1",
                    "label": "Lateral stability",
                    "group": "inertia_sign",
                    "passed": False,
                    "measured": -0.05,
                    "expected": 0.02,
                    "error": "sign inverted",
                    "unit": "kg*m^2",
                },
                {
                    "id": "c2",
                    "label": "Ground-effect lift",
                    "group": "ground_effect",
                    "passed": False,
                    "measured": 1.3,
                    "expected": 1.005,
                    "error": "exceeds limit",
                },
                {
                    "id": "c3",
                    "label": "Roll damping",
                    "group": "aerodynamic",
                    "passed": False,
                    "measured": 0.1,
                    "expected": 0.5,
                    "error": "below tolerance",
                },
            ],
            "metrics": {"sim_lift_to_drag": 12.3},
            "n_fail": 0,  # <-- lies: claims zero failures
        }

    def test_read_metric_never_lower_than_failures_list(
        self, tmp_path: Path, report: dict[str, Any]
    ) -> None:
        """sim_physics_failures must reflect the actual number of failing checks."""
        p = _write_json(tmp_path, "physics.json", report)
        store = _make_store(tmp_path)

        payload = import_data(
            store,
            source=str(p),
            mapping={},
            options={},
        )

        actual_failures = len(payload.failures)
        published = payload.outputs.get("sim_physics_failures")

        assert published is not None, "sim_physics_failures key must be present"
        assert actual_failures == 3, "sanity: three checks should fail"
        # The core assertion: published metric must not be lower than the
        # number of failure entries.  On buggy code this is 0 vs 3.
        assert published >= actual_failures, (
            f"sim_physics_failures={published} is lower than "
            f"len(failures)={actual_failures}: reported n_fail overrode "
            f"computed count (REM-DAT-0054)"
        )

    def test_read_function_metric_matches_failures(
        self, tmp_path: Path, report: dict[str, Any]
    ) -> None:
        """The read() path must also refuse to return a green metric when
        checks are actually failing."""
        p = _write_json(tmp_path, "physics.json", report)

        value = read(p, "sim_physics_failures")

        assert value >= 3, (
            f"read() returned sim_physics_failures={value} but 3 checks "
            f"are failing (REM-DAT-0054)"
        )


# ---------------------------------------------------------------------------
# physics_check_v1: reported n_fail higher than computed (should still work)
# ---------------------------------------------------------------------------

class TestPhysicsCheckV1NFailHigher:
    """When reported n_fail is higher than computed, max() semantics should
    preserve the higher value (conservative)."""

    @pytest.fixture()
    def report(self) -> dict[str, Any]:
        return {
            "checks": [
                {"id": "c1", "label": "OK check", "group": "aero", "passed": True},
            ],
            "metrics": {},
            "n_fail": 5,  # claims more failures than actually present
        }

    def test_metric_uses_max_of_reported_and_computed(
        self, tmp_path: Path, report: dict[str, Any]
    ) -> None:
        """Published metric should be at least the reported n_fail (conservative)."""
        p = _write_json(tmp_path, "physics.json", report)
        store = _make_store(tmp_path)

        payload = import_data(store, source=str(p), mapping={}, options={})
        published = payload.outputs.get("sim_physics_failures")

        assert published is not None
        # Conservative: should be >= 5 (the reported value) even though
        # only 0 checks actually failed.
        assert published >= 5, (
            f"sim_physics_failures={published} should be >= 5 (reported n_fail)"
        )


# ---------------------------------------------------------------------------
# model_check: reported n_fail lower than actual failing items
# ---------------------------------------------------------------------------

class TestModelCheckNFailOverride:
    """A model_check report with n_fail=0 but 2 failing items must not
    produce sim_model_check_failures=0."""

    @pytest.fixture()
    def report(self) -> dict[str, Any]:
        return {
            "items": [
                {
                    "name": "Cl",
                    "alpha_deg": 5.0,
                    "passed": False,
                    "measured": 0.45,
                    "cfd": 0.52,
                    "err_pct": -13.5,
                    "unit": "",
                },
                {
                    "name": "Cm",
                    "alpha_deg": 10.0,
                    "passed": False,
                    "measured": -0.02,
                    "cfd": -0.08,
                    "err_pct": 75.0,
                    "unit": "",
                },
                {
                    "name": "Cn",
                    "alpha_deg": 0.0,
                    "passed": True,
                    "measured": 0.0,
                    "cfd": 0.0,
                    "err_pct": 0.0,
                    "unit": "",
                },
            ],
            "n_fail": 0,  # <-- lies: claims zero failures
            "passed": True,
        }

    def test_metric_never_lower_than_failures_list(
        self, tmp_path: Path, report: dict[str, Any]
    ) -> None:
        """sim_model_check_failures must reflect actual failing items."""
        p = _write_json(tmp_path, "model.json", report)
        store = _make_store(tmp_path)

        payload = import_data(store, source=str(p), mapping={}, options={})

        actual_failures = len(payload.failures)
        published = payload.outputs.get("sim_model_check_failures")

        assert published is not None, "sim_model_check_failures key must be present"
        assert actual_failures == 2, "sanity: two items should fail"
        assert published >= actual_failures, (
            f"sim_model_check_failures={published} is lower than "
            f"len(failures)={actual_failures}: reported n_fail overrode "
            f"computed count (REM-DAT-0054)"
        )

    def test_read_function_metric_matches_failures(
        self, tmp_path: Path, report: dict[str, Any]
    ) -> None:
        """read() must also refuse to return a green metric when items fail."""
        p = _write_json(tmp_path, "model.json", report)

        value = read(p, "sim_model_check_failures")

        assert value >= 2, (
            f"read() returned sim_model_check_failures={value} but 2 items "
            f"are failing (REM-DAT-0054)"
        )


# ---------------------------------------------------------------------------
# model_check: reported n_fail higher than computed (conservative)
# ---------------------------------------------------------------------------

class TestModelCheckNFailHigher:
    """When reported n_fail exceeds actual failures, the metric should
    conservatively use the higher value."""

    @pytest.fixture()
    def report(self) -> dict[str, Any]:
        return {
            "items": [
                {"name": "Cl", "alpha_deg": 5.0, "passed": True},
            ],
            "n_fail": 3,
            "passed": True,
        }

    def test_metric_uses_max_of_reported_and_computed(
        self, tmp_path: Path, report: dict[str, Any]
    ) -> None:
        p = _write_json(tmp_path, "model.json", report)
        store = _make_store(tmp_path)

        payload = import_data(store, source=str(p), mapping={}, options={})
        published = payload.outputs.get("sim_model_check_failures")

        assert published is not None
        assert published >= 3, (
            f"sim_model_check_failures={published} should be >= 3 "
            f"(reported n_fail)"
        )


# ---------------------------------------------------------------------------
# Backwards-compatibility: honest reports still work correctly
# ---------------------------------------------------------------------------

class TestHonestReportsStillPass:
    """Reports where n_fail matches the actual failure count must continue
    to work identically after the fix."""

    def test_physics_check_v1_all_pass(self, tmp_path: Path) -> None:
        report = {
            "checks": [
                {"id": "c1", "label": "OK", "group": "aero", "passed": True},
                {"id": "c2", "label": "OK2", "group": "inertia_sign", "passed": True},
            ],
            "metrics": {"sim_lift": 1.0},
            "n_fail": 0,
        }
        p = _write_json(tmp_path, "physics.json", report)
        store = _make_store(tmp_path)

        payload = import_data(store, source=str(p), mapping={}, options={})

        assert payload.outputs["sim_physics_failures"] == 0
        assert len(payload.failures) == 0

    def test_physics_check_v1_all_fail_honest(self, tmp_path: Path) -> None:
        report = {
            "checks": [
                {
                    "id": "c1",
                    "label": "Fail1",
                    "group": "inertia_sign",
                    "passed": False,
                    "measured": -1,
                    "expected": 1,
                },
                {
                    "id": "c2",
                    "label": "Fail2",
                    "group": "ground_effect",
                    "passed": False,
                    "measured": 2,
                    "expected": 1,
                },
            ],
            "metrics": {},
            "n_fail": 2,
        }
        p = _write_json(tmp_path, "physics.json", report)
        store = _make_store(tmp_path)

        payload = import_data(store, source=str(p), mapping={}, options={})

        assert payload.outputs["sim_physics_failures"] == 2
        assert len(payload.failures) == 2

    def test_model_check_honest(self, tmp_path: Path) -> None:
        report = {
            "items": [
                {
                    "name": "Cl",
                    "alpha_deg": 5.0,
                    "passed": False,
                    "measured": 0.4,
                    "cfd": 0.5,
                    "err_pct": -20.0,
                    "unit": "",
                },
            ],
            "n_fail": 1,
            "passed": False,
        }
        p = _write_json(tmp_path, "model.json", report)
        store = _make_store(tmp_path)

        payload = import_data(store, source=str(p), mapping={}, options={})

        assert payload.outputs["sim_model_check_failures"] == 1
        assert len(payload.failures) == 1

    def test_doublet_still_works(self, tmp_path: Path) -> None:
        """Doublet format is unaffected by this bug but must keep working."""
        report = {
            "damper_on": {
                "zeta_mean": 0.35,
                "wn_mean": 2.0,
                "n_good": 5,
            },
            "damper_off": {
                "zeta_mean": 0.10,
            },
            "pass": True,
        }
        p = _write_json(tmp_path, "doublet.json", report)
        store = _make_store(tmp_path)

        payload = import_data(store, source=str(p), mapping={}, options={})

        assert payload.outputs["sim_doublet_zeta_on"] == 0.35
        assert payload.outputs["sim_doublet_delta_zeta"] == 0.25
        assert payload.outputs["sim_doublet_failures"] == 0
        assert len(payload.failures) == 0
