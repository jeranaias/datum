"""Reproducer tests for store.py robustness defects.

Each test asserts the *expected safe* behaviour so that it **fails** against the
current buggy code and **passes** once the corresponding fix lands.

REM-DAT-0192  Atomic-write temp suffix is deterministic → cross-process collision
REM-DAT-0194  Single corrupt JSON aborts entire directory load, no file identified
REM-DAT-0195  load_project raises raw pydantic.ValidationError instead of DatumError
REM-DAT-0196  load_runs re-parses every file on every call with no incremental cache
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from datum.store import DatumError, Store


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _init_store(tmp_path: Path) -> Store:
    """Create a minimal valid Datum project rooted at *tmp_path*."""
    store = Store(tmp_path)
    store.init("test-project")
    return store


def _write_run_json(
    store: Store,
    analysis: str,
    run_id: str,
    *,
    corrupt: bool = False,
) -> Path:
    """Write a run JSON file (valid or deliberately corrupt) into the store."""
    run_dir = store.dir / "runs" / analysis
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / f"{run_id}.json"
    if corrupt:
        path.write_text("{ THIS IS NOT VALID JSON !!!", encoding="utf-8")
    else:
        payload = {
            "id": run_id,
            "analysis": analysis,
            "actor": {"kind": "person", "name": "tester"},
            "time": "2025-01-01T00:00:00.000+00:00",
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
    return path


# ===========================================================================
# REM-DAT-0192 — Atomic-write temp file suffix is deterministic
# ===========================================================================

class TestAtomicWriteTempUniqueness:
    """The temp file used by ``_write_text`` must be unique per writer so that
    two processes targeting the same destination cannot race on an identical
    ``.tmp`` path and corrupt each other's output via ``os.replace``."""

    def test_concurrent_writes_to_same_target_do_not_collide(self, tmp_path: Path):
        """Two threads calling ``_write_text`` on the same target must each
        produce a unique intermediate temp path, preventing one thread's
        ``os.replace`` from consuming the other's partially-written file."""
        store = _init_store(tmp_path)
        target = store.dir / "parameters.yaml"
        target.write_text("[]\n", encoding="utf-8")

        barrier = threading.Barrier(2, timeout=5)
        observed_tmp_paths: list[str] = []
        original_replace = os.replace

        def tracking_replace(src, dst):
            """Record every temp source path seen by os.replace."""
            observed_tmp_paths.append(str(src))
            return original_replace(src, dst)

        def writer(content: str) -> None:
            barrier.wait()  # synchronise so both threads hit _write_text together
            store._write_text(target, content)

        with patch("os.replace", side_effect=tracking_replace):
            t1 = threading.Thread(target=writer, args=("[]\n",))
            t2 = threading.Thread(target=writer, args=("# updated\n[]\n",))
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

        # After the fix, each writer must have used a distinct temp path. On Windows a writer may
        # retry os.replace after a sharing violation, so count distinct temp paths, not calls.
        distinct = set(observed_tmp_paths)
        assert len(distinct) == 2, (
            "Both writers used the identical temp path (or a write never reached os.replace): "
            f"{sorted(distinct)}. The temp suffix must include a per-writer discriminator (pid, uuid, etc.)."
        )
        assert target.read_text(encoding="utf-8") in ("[]\n", "# updated\n[]\n")
        assert not list(target.parent.glob("parameters.yaml.*.tmp")), "temp files left behind"


# ===========================================================================
# REM-DAT-0194 — Single corrupt JSON aborts entire directory load
# ===========================================================================

class TestCorruptJsonDoesNotAbortDirectoryLoad:
    """``_read_dir`` (and its callers ``load_runs``, ``load_decisions``, etc.)
    must not let one malformed JSON file prevent loading every other valid
    file in the same directory.  The error must also identify the offending
    file."""

    def test_load_runs_survives_one_corrupt_file(self, tmp_path: Path):
        """With two valid runs and one corrupt run, ``load_runs`` must still
        return the two valid runs (or raise a ``DatumError`` that names the
        corrupt file) rather than propagating a raw parse/validation error."""
        store = _init_store(tmp_path)

        _write_run_json(store, "mass_rollup", "mass_rollup-0001")
        _write_run_json(store, "mass_rollup", "mass_rollup-0002", corrupt=True)
        _write_run_json(store, "mass_rollup", "mass_rollup-0003")

        try:
            runs = store.load_runs()
        except DatumError as exc:
            # Acceptable: DatumError that names the corrupt file
            msg = str(exc)
            assert "mass_rollup-0002" in msg, (
                f"DatumError was raised but does not identify the corrupt "
                f"file: {msg}"
            )
            return
        except Exception as exc:
            pytest.fail(
                f"load_runs raised {type(exc).__name__} instead of "
                f"handling the corrupt file gracefully or raising DatumError: "
                f"{exc}"
            )

        # If no exception was raised, the two valid runs must be present.
        ids = {r.id for r in runs}
        assert "mass_rollup-0001" in ids, (
            "Valid run mass_rollup-0001 was lost because of a corrupt sibling"
        )
        assert "mass_rollup-0003" in ids, (
            "Valid run mass_rollup-0003 was lost because of a corrupt sibling"
        )

    def test_load_decisions_survives_one_corrupt_file(self, tmp_path: Path):
        """Same guarantee for the decisions directory."""
        store = _init_store(tmp_path)
        dec_dir = store.dir / "decisions"
        dec_dir.mkdir(parents=True, exist_ok=True)

        valid = {
            "id": "D-0001",
            "title": "Good decision",
            "proposed_by": {"kind": "person", "name": "alice"},
        }
        (dec_dir / "D-0001.json").write_text(json.dumps(valid), encoding="utf-8")
        (dec_dir / "D-0002.json").write_text("NOT JSON", encoding="utf-8")

        try:
            decisions = store.load_decisions()
        except DatumError as exc:
            assert "D-0002" in str(exc), (
                f"DatumError raised but does not name the corrupt file: {exc}"
            )
            return
        except Exception as exc:
            pytest.fail(
                f"load_decisions raised {type(exc).__name__} instead of "
                f"handling the corrupt file: {exc}"
            )

        ids = {d.id for d in decisions}
        assert "D-0001" in ids, "Valid decision was lost due to corrupt sibling"


# ===========================================================================
# REM-DAT-0195 — load_project raises raw pydantic.ValidationError
# ===========================================================================

class TestLoadProjectWrapsValidationError:
    """``load_project`` must wrap pydantic validation failures in
    ``DatumError`` so the CLI's error handler can present a user-friendly
    message instead of a raw traceback."""

    def test_missing_required_field_raises_datum_error(self, tmp_path: Path):
        """A ``project.yaml`` missing the required ``name`` field must cause
        ``load_project`` to raise ``DatumError``, not ``ValidationError``."""
        store = _init_store(tmp_path)

        # Overwrite with a schema-invalid project (no 'name' key).
        bad = {"schema_version": 2, "description": "no name field"}
        (store.dir / "project.yaml").write_text(
            yaml.safe_dump(bad), encoding="utf-8"
        )

        with pytest.raises(DatumError) as exc_info:
            store.load_project()

        # The error message should reference the project file for debuggability.
        msg = str(exc_info.value).lower()
        assert "project" in msg, (
            f"DatumError message should mention 'project': {exc_info.value}"
        )

    def test_wrong_type_field_raises_datum_error(self, tmp_path: Path):
        """A ``project.yaml`` with a wrong-typed field must also produce
        ``DatumError``."""
        store = _init_store(tmp_path)

        bad = {"name": 12345, "schema_version": 2}  # name must be str
        (store.dir / "project.yaml").write_text(
            yaml.safe_dump(bad), encoding="utf-8"
        )

        with pytest.raises(DatumError):
            store.load_project()


# ===========================================================================
# REM-DAT-0196 — load_runs has no incremental cache
# ===========================================================================

class TestLoadRunsIncrementalCache:
    """``load_runs`` should not re-parse every run JSON file on every
    invocation.  After the fix, a second call (with no new files) must not
    re-read the JSON files from disk."""

    def test_second_load_does_not_reparse_all_files(self, tmp_path: Path):
        """Create three runs, call ``load_runs`` twice, and verify the second
        call does not re-read every file from disk (i.e. an incremental cache
        or mtime-based short-circuit is in place)."""
        store = _init_store(tmp_path)

        for i in range(1, 4):
            _write_run_json(store, "mass_rollup", f"mass_rollup-{i:04d}")

        # First call — populates whatever cache exists.
        first = store.load_runs()
        assert len(first) == 3

        # Patch Path.read_text to detect whether files are re-read.
        original_read_text = Path.read_text
        read_count = 0
        run_dir = store.dir / "runs"

        def counting_read_text(self_path, *args, **kwargs):
            nonlocal read_count
            try:
                self_path.resolve().relative_to(run_dir.resolve())
                read_count += 1
            except (ValueError, OSError):
                pass
            return original_read_text(self_path, *args, **kwargs)

        with patch.object(Path, "read_text", counting_read_text):
            second = store.load_runs()

        assert len(second) == 3, "Second load returned wrong count"
        assert read_count == 0, (
            f"load_runs re-read {read_count} run file(s) from disk on the "
            "second call despite no changes.  An incremental cache or "
            "mtime/hash check should avoid redundant I/O."
        )
