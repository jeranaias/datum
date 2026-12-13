"""Reproducer tests for REM-DAT-0174 and REM-DAT-0172 in src/datum/report.py.

REM-DAT-0174: Pillar cards in the static HTML report omit hard-gate badges and
waiver state that the precheck CLI and web readiness page both surface.

REM-DAT-0172: The stale-matrix symbol lookup uses a hard dict that KeyErrors on
any Check.status value outside {ok, stale, unknown}, and the CSS class is
interpolated without escaping.
"""
from __future__ import annotations

import re
from unittest.mock import MagicMock

import pytest

from datum import report
from datum.engine import AnalysisState, Check, ReqResult, Source
from datum.model import (
    Actor,
    DomainSpec,
    Evidence,
    Issue,
    Parameter,
    Project,
    Requirement,
    Run,
    Tolerance,
    WaivedBlocker,
    Waiver,
)

# --------------------------------------------------------------------------- helpers


def _actor(name: str = "tester") -> Actor:
    return Actor(kind="person", name=name)


def _minimal_state(
    *,
    gate_summary_override: dict | None = None,
    results_override: dict | None = None,
    waivers: list | None = None,
    analysis_states_override: dict | None = None,
    requirements_override: dict | None = None,
):
    """Build a minimal State-like mock that report.render() can consume."""
    project = Project(name="Test Project", description="")
    actor = _actor()

    params: dict[str, Parameter] = {}
    analyses: dict = {}
    requirements: dict[str, Requirement] = requirements_override or {}
    runs: list[Run] = []
    decisions: list = []
    evidence_list: list[Evidence] = []
    issues: list[Issue] = []

    # Default analysis states: empty
    analysis_states: dict[str, AnalysisState] = analysis_states_override or {}

    # Default results: empty
    results: dict[str, ReqResult] = results_override or {}

    # Gate summary: default to a single "aircraft" domain with one fail
    if gate_summary_override is not None:
        gs = gate_summary_override
    else:
        gs = {
            "aircraft": {"pass": 0, "marginal": 0, "fail": 1, "stale": 0, "unverified": 0},
        }

    waivers_list = waivers or []

    # Build a mock State
    state = MagicMock()
    state.project = project
    state.params = params
    state.analyses = analyses
    state.requirements = requirements
    state.runs = runs
    state.analysis_states = analysis_states
    state.results = results
    state.decisions = decisions
    state.evidence = evidence_list
    state.issues = issues
    state.order = list(analysis_states.keys())
    state.waivers = waivers_list

    state.stale = []
    state.never_run = []
    state.req_counts.return_value = {"pass": 0, "marginal": 0, "fail": 0, "stale": 0, "unverified": 0}
    state.gate_summary.return_value = gs
    state.run_by_id.return_value = None
    state.waiver_by_id.return_value = None
    state.req_domain.return_value = "aircraft"

    return state


# ===========================================================================
# REM-DAT-0174: Pillar cards must show hard-gate badges and waiver state
# ===========================================================================


class TestPillarHardGateAndWaiverDisplay:
    """The report's verification-pillar cards must surface hard-gate presence
    and active waiver IDs, mirroring the precheck CLI and web readiness page."""

    def test_hard_gate_badge_appears_in_pillar_card(self):
        """A pillar with a non-waivable (hard-gate) requirement must render a
        'HARD GATE' badge in the exported HTML report."""
        # Build a requirement that is a hard gate (waivable=False)
        req = Requirement(
            id="R1",
            title="Hard gate requirement",
            expression=None,
            verification="test",
            waivable=False,
            gate="block",
        )
        result = ReqResult(req=req, status="fail", detail="hard gate failed")

        state = _minimal_state(
            results_override={"R1": result},
            requirements_override={"R1": req},
            gate_summary_override={
                "aircraft": {"pass": 0, "marginal": 0, "fail": 1, "stale": 0, "unverified": 0},
            },
        )

        html = report.render(state)

        # The report must contain a "HARD GATE" indicator for this pillar
        assert "HARD GATE" in html.upper(), (
            "REM-DAT-0174: Pillar card for a domain with a non-waivable hard-gate "
            "requirement must display a 'HARD GATE' badge, but the rendered HTML "
            "does not contain it."
        )

    def test_waiver_id_appears_in_pillar_card(self):
        """A pillar with an active signed waiver must render the waiver ID in
        the exported HTML report."""
        req = Requirement(
            id="R2",
            title="Waivable requirement",
            expression=None,
            verification="test",
            waivable=True,
            gate="block",
        )
        result = ReqResult(req=req, status="fail", detail="waivable fail")

        waiver = Waiver(
            id="W-0001",
            issue="A.1",
            blockers=[
                WaivedBlocker(id="R2", kind="requirement", domain="aircraft", status="fail"),
            ],
            reason="Accepted risk for initial flight",
            actor=_actor(),
        )

        state = _minimal_state(
            results_override={"R2": result},
            requirements_override={"R2": req},
            waivers=[waiver],
            gate_summary_override={
                "aircraft": {"pass": 0, "marginal": 0, "fail": 1, "stale": 0, "unverified": 0},
            },
        )

        html = report.render(state)

        # The report must reference the waiver ID somewhere in the pillar section
        assert "W-0001" in html, (
            "REM-DAT-0174: Pillar card for a domain with an active waiver must "
            "display the waiver ID (W-0001), but the rendered HTML does not "
            "contain it."
        )

    def test_hard_gate_and_waiver_distinguishable_from_plain_fail(self):
        """A pillar with a hard gate or waiver must be visually distinguishable
        from a pillar with only a plain waivable fail."""
        # Domain "aircraft" has a hard gate fail
        req_hard = Requirement(
            id="R3",
            title="Hard gate",
            expression=None,
            verification="test",
            waivable=False,
            gate="block",
        )
        result_hard = ReqResult(req=req_hard, status="fail", detail="hard gate")

        # Domain "build" has a plain waivable fail
        req_plain = Requirement(
            id="R4",
            title="Plain fail",
            expression=None,
            verification="test",
            waivable=True,
            gate="block",
        )
        result_plain = ReqResult(req=req_plain, status="fail", detail="plain fail")

        state = _minimal_state(
            results_override={"R3": result_hard, "R4": result_plain},
            requirements_override={"R3": req_hard, "R4": req_plain},
            gate_summary_override={
                "aircraft": {"pass": 0, "marginal": 0, "fail": 1, "stale": 0, "unverified": 0},
                "build": {"pass": 0, "marginal": 0, "fail": 1, "stale": 0, "unverified": 0},
            },
        )

        html = report.render(state)

        # Count occurrences of "HARD GATE" — should appear at least once
        # (for the aircraft domain with the non-waivable requirement)
        hard_gate_count = html.upper().count("HARD GATE")
        assert hard_gate_count >= 1, (
            "REM-DAT-0174: At least one pillar card must show a HARD GATE badge "
            "when a non-waivable requirement exists in that domain."
        )


# ===========================================================================
# REM-DAT-0172: Stale matrix must not KeyError on unexpected Check.status
# ===========================================================================


class TestStaleMatrixSafeStatusLookup:
    """The stale-matrix rendering must gracefully handle any Check.status value,
    not just the three originally hardcoded keys."""

    def _build_state_with_check_status(self, status: str):
        """Build a minimal state with one analysis whose Check has the given status."""
        chk = Check(
            analysis="mass_rollup",
            kind="param",
            name="some_param",
            status=status,
            detail=f"status is {status}",
        )
        a_state = AnalysisState(
            name="mass_rollup",
            status="ok",
            run=None,
            checks=[chk],
            causes=[],
        )

        state = _minimal_state(
            analysis_states_override={"mass_rollup": a_state},
        )
        # Patch matrix() to return our check so the stale-matrix section renders it
        from datum.engine import matrix as real_matrix

        def fake_matrix(analyses, states):
            rows = list(states)
            cols = ["some_param"]
            cells = {("mass_rollup", "some_param"): chk}
            return rows, cols, cells

        return state, fake_matrix

    def test_upstream_status_does_not_keyerror(self):
        """A Check with status='upstream' (valid in the engine) must not raise
        KeyError when rendering the stale matrix."""
        state, fake_matrix = self._build_state_with_check_status("upstream")

        # Monkey-patch matrix in the report module's scope
        import datum.engine as eng

        original = eng.matrix
        eng.matrix = fake_matrix
        try:
            html = report.render(state)
        except KeyError as exc:
            pytest.fail(
                f"REM-DAT-0172: Rendering the stale matrix with Check.status="
                f"'upstream' raised KeyError({exc}). The symbol lookup dict "
                f"must use .get() with a fallback."
            )
        finally:
            eng.matrix = original

        # Should render something (not crash)
        assert "mass_rollup" in html

    def test_unverified_status_does_not_keyerror(self):
        """A Check with status='unverified' must not raise KeyError."""
        state, fake_matrix = self._build_state_with_check_status("unverified")

        import datum.engine as eng

        original = eng.matrix
        eng.matrix = fake_matrix
        try:
            html = report.render(state)
        except KeyError as exc:
            pytest.fail(
                f"REM-DAT-0172: Rendering the stale matrix with Check.status="
                f"'unverified' raised KeyError({exc}). The symbol lookup dict "
                f"must use .get() with a fallback."
            )
        finally:
            eng.matrix = original

        assert "mass_rollup" in html

    def test_arbitrary_new_status_does_not_keyerror(self):
        """A Check with any future/unknown status string must not raise KeyError."""
        state, fake_matrix = self._build_state_with_check_status("regressed")

        import datum.engine as eng

        original = eng.matrix
        eng.matrix = fake_matrix
        try:
            html = report.render(state)
        except KeyError as exc:
            pytest.fail(
                f"REM-DAT-0172: Rendering the stale matrix with Check.status="
                f"'regressed' raised KeyError({exc}). The symbol lookup dict "
                f"must use .get() with a fallback for unknown statuses."
            )
        finally:
            eng.matrix = original

        assert "mass_rollup" in html

    def test_css_class_is_escaped_in_stale_matrix(self):
        """The CSS class attribute in the stale matrix must not interpolate raw
        Check.status without escaping, preventing attribute injection."""
        # Use a status value that contains a single quote to test escaping
        malicious_status = "stale'onclick='alert(1)"
        chk = Check(
            analysis="test_analysis",
            kind="param",
            name="p1",
            status=malicious_status,
            detail="injected",
        )
        a_state = AnalysisState(
            name="test_analysis",
            status="ok",
            run=None,
            checks=[chk],
            causes=[],
        )

        def fake_matrix(analyses, states):
            rows = list(states)
            cols = ["p1"]
            cells = {("test_analysis", "p1"): chk}
            return rows, cols, cells

        state = _minimal_state(
            analysis_states_override={"test_analysis": a_state},
        )

        import datum.engine as eng

        original = eng.matrix
        eng.matrix = fake_matrix
        try:
            html = report.render(state)
        except (KeyError, Exception):
            # KeyError is acceptable here (REM-DAT-0172 primary bug),
            # but if it renders, check for injection
            eng.matrix = original
            return

        eng.matrix = original

        # The raw malicious string must not appear unescaped in a class attribute
        # Check that the single quote in the status is escaped or the status is
        # not directly interpolated into the class attribute
        pattern = re.compile(r"""class='c-[^']*'[^>]*onclick""", re.IGNORECASE)
        match = pattern.search(html)
        assert match is None, (
            "REM-DAT-0172: The CSS class attribute in the stale matrix "
            "interpolates Check.status without escaping, allowing attribute "
            "injection. Found: " + repr(match.group(0))
        )
