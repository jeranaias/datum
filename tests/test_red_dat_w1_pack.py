"""REM-DAT-0673: Frozen issue evidence packs must not leak future-issue data.

When rendering the evidence pack for issue A.1, the history chart and table in
_requirement() must only include issues up to and including A.1.  If A.2 (or
any later issue) exists in the store, its rows must never appear in A.1's pack.
"""

import datetime as dt
import re

import pytest

from datum.model import (
    Actor,
    Analysis,
    DomainSpec,
    Issue,
    Parameter,
    Project,
    Requirement,
    Run,
    Tolerance,
)
from datum.pack import Frozen, render


# ------------------------------------------------------------------ helpers

_PERSON = Actor(kind="person", name="alice")
_AGENT = Actor(kind="agent", name="ci", model="v2")


def _make_project() -> Project:
    return Project(
        name="Test Vehicle",
        description="Pack leak test",
        domains=[DomainSpec(id="aircraft", label="Aircraft", order=1)],
    )


def _make_param(pid: str, value: float, owner: str = "input") -> Parameter:
    return Parameter(id=pid, value=value, owner=owner, unit="kg")


def _make_analysis(name: str, produces: list[str], consumes: list[str] | None = None) -> Analysis:
    return Analysis(
        name=name,
        produces=produces,
        consumes=consumes or [],
        command=f"echo {name}",
    )


def _make_run(analysis: str, run_id: str, outputs: dict, time: str) -> Run:
    return Run(
        id=run_id,
        analysis=analysis,
        time=time,
        actor=_AGENT,
        outputs=outputs,
        exit_code=0,
    )


def _make_req(rid: str, expression: str, threshold: float) -> Requirement:
    return Requirement(
        id=rid,
        title=f"Requirement {rid}",
        expression=expression,
        op="<=",
        threshold=threshold,
        unit="kg",
        verification="analysis",
    )


def _make_issue(
    name: str,
    time: str,
    parameters: dict[str, float],
    runs: dict[str, str],
    req_statuses: dict[str, str],
    parent: str | None = None,
) -> Issue:
    return Issue(
        name=name,
        variant="baseline",
        parent=parent,
        time=time,
        actor=_PERSON,
        parameters=parameters,
        runs=runs,
        requirements=req_statuses,
        manifest_sha256=f"abc123_{name}",
    )


# ------------------------------------------------------------------ fixtures


@pytest.fixture
def two_issue_state():
    """A project with two issues: A.1 (frozen earlier) and A.2 (frozen later).

    A.1 has mass=10.0 kg (pass), A.2 has mass=14.3 kg (marginal).
    Rendering A.1's pack must never show A.2's data.
    """
    project = _make_project()
    params = {
        "mass_kg": _make_param("mass_kg", 10.0),
    }
    analyses = {
        "mass_rollup": _make_analysis("mass_rollup", produces=["mass_kg"]),
    }
    reqs = {
        "R1": _make_req("R1", "mass_kg", 15.0),
    }
    runs = [
        _make_run("mass_rollup", "mass_rollup-0001", {"mass_kg": 10.0}, "2026-10-22T10:00:00Z"),
        _make_run("mass_rollup", "mass_rollup-0002", {"mass_kg": 14.3}, "2026-12-04T10:00:00Z"),
    ]

    issue_a1 = _make_issue(
        "A.1",
        "2026-10-22T12:00:00Z",
        parameters={"mass_kg": 10.0},
        runs={"mass_rollup": "mass_rollup-0001"},
        req_statuses={"R1": "pass"},
    )
    issue_a2 = _make_issue(
        "A.2",
        "2026-12-04T14:00:00Z",
        parameters={"mass_kg": 14.3},
        runs={"mass_rollup": "mass_rollup-0002"},
        req_statuses={"R1": "marginal"},
        parent="A.1",
    )

    # Build a minimal State-like object that pack.render() and Frozen expect.
    class _State:
        def __init__(self):
            self.project = project
            self.params = params
            self.analyses = analyses
            self.requirements = reqs
            self.runs = runs
            self.issues = [issue_a1, issue_a2]
            self.decisions = []
            self.evidence = []
            self.waivers = []

        def run_by_id(self, rid: str) -> Run | None:
            for r in self.runs:
                if r.id == rid:
                    return r
            return None

        def req_domain(self, rid: str) -> str:
            return "aircraft"

    return _State()


# ------------------------------------------------------------------ tests


class TestFrozenHistoryFiltering:
    """Frozen._requirement() history must be scoped to issues up to the target."""

    def test_frozen_history_excludes_future_issues(self, two_issue_state):
        """Frozen(s, A.1).history_chart points must not include A.2."""
        from datum.pack import Frozen

        issue_a1 = next(i for i in two_issue_state.issues if i.name == "A.1")
        f = Frozen(two_issue_state, issue_a1)

        # The history chart iterates over f.s.issues; after the fix it should
        # only include issues whose time <= issue_a1.time.
        # We replicate the logic from _requirement() to check.
        from datum.model import parse_time

        t_freeze = parse_time(issue_a1.time)
        future_issues = [iss for iss in two_issue_state.issues if parse_time(iss.time) > t_freeze]
        assert len(future_issues) > 0, "Test setup requires at least one future issue (A.2)"

        # Now check what Frozen actually exposes.  The bug is that Frozen
        # does not filter self.s.issues, so _requirement() renders all of them.
        # We assert that the Frozen object's issue list (as used by _requirement)
        # does NOT contain future issues.
        #
        # Currently Frozen.__init__ stores self.s which has ALL issues.
        # The fix should either filter in Frozen or in _requirement().
        # We test the observable outcome: the rendered HTML for A.1 must not
        # contain A.2's data.
        html = render(two_issue_state, "A.1")

        # A.2's distinctive value is 14.3; A.1's is 10.0.
        # The history chart/table for A.1 should show 10.0 but NOT 14.3.
        # We look for the A.2 issue label in the history section.
        #
        # Extract the history table rows for R1's section.
        # The history table is inside <section id="req-R1">.
        req_section = re.search(
            r'<section id="req-R1".*?</section>',
            html,
            re.DOTALL,
        )
        assert req_section is not None, "Could not find R1 requirement section in rendered HTML"
        section_html = req_section.group(0)

        # The history table should not contain "A.2" as a row label.
        hist_table = re.search(
            r'<table class="grid tight hist-table">.*?</table>',
            section_html,
            re.DOTALL,
        )
        assert hist_table is not None, "Could not find history table in R1 section"
        hist_html = hist_table.group(0)

        # A.2 must not appear in A.1's history table
        assert "A.2" not in hist_html, (
            "REM-DAT-0673: Frozen A.1 evidence pack history table contains "
            "future issue A.2 — retroactive data leak"
        )

    def test_frozen_history_chart_excludes_future_issue_points(self, two_issue_state):
        """The SVG history chart for A.1 must not plot A.2's value."""
        html = render(two_issue_state, "A.1")

        req_section = re.search(
            r'<section id="req-R1".*?</section>',
            html,
            re.DOTALL,
        )
        assert req_section is not None
        section_html = req_section.group(0)

        # The history chart SVG should not contain a circle for A.2's value.
        # A.2's value is 14.3.  In the chart, circles have class "h-pt".
        # We check that the chart does not reference A.2 in x-axis labels.
        hist_chart = re.search(
            r'<svg class="hist".*?</svg>',
            section_html,
            re.DOTALL,
        )
        if hist_chart:
            chart_html = hist_chart.group(0)
            assert "A.2" not in chart_html, (
                "REM-DAT-0673: Frozen A.1 history chart contains future issue A.2 label"
            )

    def test_frozen_req_value_uses_own_issue_not_future(self, two_issue_state):
        """Frozen.req_value() for A.1 must return A.1's value, not A.2's."""
        from datum.pack import Frozen

        issue_a1 = next(i for i in two_issue_state.issues if i.name == "A.1")
        f = Frozen(two_issue_state, issue_a1)

        req = two_issue_state.requirements["R1"]
        value = f.req_value(req)

        # A.1 froze mass_kg=10.0; the expression is just "mass_kg"
        assert value == pytest.approx(10.0), (
            f"Expected A.1's frozen value 10.0, got {value}"
        )

    def test_frozen_decisions_excludes_future_decisions(self, two_issue_state):
        """Frozen.decisions() must not include decisions proposed after the issue."""
        from datum.model import Decision
        from datum.pack import Frozen

        # Add a decision proposed after A.1 but before A.2
        future_decision = Decision(
            id="D-0001",
            title="Increase payload",
            proposed_by=_AGENT,
            proposed_at="2026-11-15T08:00:00Z",  # after A.1 (Oct 22) but before A.2 (Dec 4)
            set={"mass_kg": 14.3},
        )
        two_issue_state.decisions.append(future_decision)

        issue_a1 = next(i for i in two_issue_state.issues if i.name == "A.1")
        f = Frozen(two_issue_state, issue_a1)

        open_at_freeze, resolved = f.decisions()

        # The decision was proposed after A.1 was frozen, so it must not appear
        assert len(open_at_freeze) == 0, (
            "REM-DAT-0673: Decision proposed after A.1 freeze leaked into A.1's open decisions"
        )
        assert len(resolved) == 0, (
            "REM-DAT-0673: Decision proposed after A.1 freeze leaked into A.1's resolved decisions"
        )

    def test_rendered_a1_pack_has_no_a2_issue_label_anywhere(self, two_issue_state):
        """The entire rendered HTML for A.1 must not contain the string 'A.2'
        as an issue reference (excluding the 'Previous issue' field which
        legitimately names the parent)."""
        html = render(two_issue_state, "A.1")

        # A.1 has no parent, so "Previous issue: none" is expected.
        # But A.2 should not appear anywhere in A.1's pack.
        # We allow "A.2" to not appear at all in A.1's rendered output.
        # (A.1 is the first issue; it has no parent and no successor should be shown.)
        occurrences = [m.start() for m in re.finditer(r'\bA\.2\b', html)]

        # Filter out any occurrence that might be in a "next issue" or similar
        # legitimate context.  For A.1 (the first issue), there should be none.
        for pos in occurrences:
            context = html[max(0, pos - 80) : pos + 80]
            # If it appears in a history table row, chart label, or data cell,
            # that's a leak.
            assert False, (
                f"REM-DAT-0673: 'A.2' found in A.1's rendered pack at position {pos}. "
                f"Context: ...{context}..."
            )

    def test_a2_pack_includes_a1_but_not_future_beyond(self, two_issue_state):
        """A.2's pack should include A.1 in its history (it's a predecessor)."""
        html = render(two_issue_state, "A.2")

        req_section = re.search(
            r'<section id="req-R1".*?</section>',
            html,
            re.DOTALL,
        )
        assert req_section is not None
        section_html = req_section.group(0)

        hist_table = re.search(
            r'<table class="grid tight hist-table">.*?</table>',
            section_html,
            re.DOTALL,
        )
        assert hist_table is not None
        hist_html = hist_table.group(0)

        # A.2 should show both A.1 and A.2 in its history
        assert "A.1" in hist_html, "A.2's history should include its predecessor A.1"
        assert "A.2" in hist_html, "A.2's history should include itself"
