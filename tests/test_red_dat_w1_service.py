"""Regression tests for the issue-freeze boundary in :mod:`datum.service`.

Three invariants are exercised:

* a freeze that fails must not leave an orphan, human-signed waiver behind;
* ``import_issue`` must never read, hash or record a path outside the project root;
* freezing another variant must not repoint the project's active variant on disk.
"""
from __future__ import annotations

import pytest

from datum import service
from datum.model import Actor, Analysis, Parameter, Requirement, Run
from datum.service import Datum
from datum.store import DatumError

PERSON = Actor(kind="person", name="ada")
WAIVER_REASON = "Mass growth accepted for the demonstration flight; re-analysis is scheduled."


class FreezeFailure(RuntimeError):
    """Injected failure standing in for a freeze that cannot complete."""


@pytest.fixture
def project(tmp_path):
    """An initialised project carrying a second variant, nothing else."""
    d = Datum.init(tmp_path / "proj", "Freeze boundary project")
    p = d.store.load_project()
    p.variants = ["baseline", "alt"]
    d.store.save_project(p)
    return d


@pytest.fixture
def blocked_project(project):
    """The same project with one analysis run and one hard-failing requirement."""
    project.store.save_analyses({"mass_rollup": Analysis(name="mass_rollup", title="Mass roll-up")})
    project.store.save_run(Run(id="mass_rollup-0001", analysis="mass_rollup", actor=PERSON, outputs={}))
    project.store.save_parameters({"mass_kg": Parameter(id="mass_kg", unit="kg", value=200.0, owner="input")})
    project.store.save_requirements({
        "R1": Requirement(id="R1", title="Take-off mass", expression="mass_kg", op="<=",
                          threshold=100.0, unit="kg"),
    })
    return project


# --------------------------------------------------------------------------- waiver atomicity


def test_blocked_project_reports_an_active_blocker(blocked_project):
    """Sanity: the fixture really does force the waiver branch of ``issue``."""
    pre = blocked_project.issue_precheck()
    assert pre["ok"] is False
    assert pre["blockers"], "expected an active blocker so a waiver has to be signed"


def test_failed_freeze_leaves_no_orphan_waiver(blocked_project, monkeypatch):
    """A freeze that raises after the waiver was signed must not strand the waiver."""

    def explode(self, *args, **kwargs):
        raise FreezeFailure("freeze could not complete")

    monkeypatch.setattr(service.Datum, "_freeze", explode)

    with pytest.raises((FreezeFailure, DatumError)):
        blocked_project.issue("A.1", PERSON, waive=WAIVER_REASON)

    assert blocked_project.store.load_waivers() == []
    assert not list((blocked_project.store.dir / "waivers").glob("W-*.json"))
    assert blocked_project.store.next_waiver_id() == "W-0001"
    assert not blocked_project.store.issue_file("A.1").exists()


def test_failed_freeze_during_run_hashing_leaves_no_orphan_waiver(blocked_project, monkeypatch):
    """The concrete failure from the report: hashing a run file inside the freeze."""
    real_sha256_file = service.sha256_file

    def flaky(path):
        if str(path).endswith("mass_rollup-0001.json"):
            raise OSError("run file vanished mid-freeze")
        return real_sha256_file(path)

    monkeypatch.setattr(service, "sha256_file", flaky)

    with pytest.raises((OSError, DatumError)):
        blocked_project.issue("A.1", PERSON, waive=WAIVER_REASON)

    assert blocked_project.store.load_waivers() == []
    assert not list((blocked_project.store.dir / "waivers").glob("W-*.json"))
    assert blocked_project.store.next_waiver_id() == "W-0001"


def test_successful_issue_still_records_a_signed_waiver(blocked_project):
    """Backwards compatibility: waivers are still written when the freeze succeeds."""
    issue = blocked_project.issue("A.1", PERSON, waive=WAIVER_REASON)

    assert issue.waiver_id == "W-0001"
    assert issue.waiver_record is not None
    assert issue.waiver_record.reason == WAIVER_REASON
    assert blocked_project.store.waiver_file("W-0001").exists()


# --------------------------------------------------------------------------- import confinement


def test_import_issue_refuses_a_record_outside_the_project_root(project, tmp_path):
    """A ``../`` record must be rejected, not hashed and stored as a traversal path."""
    outside = tmp_path / "outside.txt"
    outside.write_text("host secret\n", encoding="utf-8")

    with pytest.raises(DatumError):
        project.import_issue("A.1", "../outside.txt", PERSON)

    assert project.store.load_issues() == []
    assert not project.store.issue_file("A.1").exists()


def test_import_issue_refuses_an_absolute_record_path(project, tmp_path):
    """An absolute path outside the root must be rejected before it is hashed."""
    outside = tmp_path / "outside.txt"
    outside.write_text("host secret\n", encoding="utf-8")

    with pytest.raises(DatumError):
        project.import_issue("A.1", str(outside), PERSON)

    assert project.store.load_issues() == []


def test_import_issue_stores_a_normalized_relative_record(project):
    """Backwards compatibility: an in-root record is still imported under its relative path."""
    record = project.root / "docs" / "ISSUE.txt"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("frozen elsewhere\n", encoding="utf-8")

    issue = project.import_issue("A.1", "docs/ISSUE.txt", PERSON)

    assert issue.imported is not None
    assert issue.imported.record == "docs/ISSUE.txt"
    assert issue.imported.sha256


def test_import_issue_accepts_an_opaque_external_record_with_a_hash(project):
    """Backwards compatibility: a non-path label is fine when its sha256 is supplied."""
    issue = project.import_issue("A.1", "PLM release 42", PERSON, sha256="a" * 64)

    assert issue.imported is not None
    assert issue.imported.record == "PLM release 42"
    assert issue.imported.sha256 == "a" * 64


# --------------------------------------------------------------------------- variant handling


def test_freezing_another_variant_does_not_repoint_the_project(project):
    """Issuing variant ``alt`` must leave the project's active variant on disk untouched."""
    issue = project.issue("A.2", PERSON, variant="alt")

    assert issue.variant == "alt"

    saved = project.store.load_project()
    assert saved.active_variant == "baseline"
    assert saved.current_issue == "A.2"


def test_set_variant_still_switches_the_active_variant(project):
    """Backwards compatibility: the explicit switch remains available."""
    project.set_variant("alt", PERSON)

    assert project.store.load_project().active_variant == "alt"
