"""Review fixes on the wave-2 branch.

1. Stores written by origin/main still load (legacy absolute import records, a removed active variant).
2. The store lock is short, cross-process, lives in the store directory, and is never held across a solver.
3. The subprocess env scrub strips *CREDENTIALS, *_PAT, *_DSN and database connection URLs.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
import time
import warnings
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

import datum
from datum.cli import app
from datum.model import Analysis, ImportedRecord, Project
from datum.service import Datum, _safe_subprocess_env, store_lock
from datum.store import DatumError

from conftest import PERSON, write_yaml

SRC = str(Path(datum.__file__).resolve().parents[1])  # the datum under test, for child processes
runner = CliRunner()


# --------------------------------------------------------------------------- 1. legacy stores load

LEGACY_RECORDS = ["/srv/plm/releases/ISSUE.txt", "C:\\records\\ISSUE.txt", "\\\\plm-server\\share\\ISSUE.txt"]


def _main_format_store(root: Path, record: str) -> Datum:
    """A store as origin/main wrote it: an imported issue with an absolute record, a removed active variant."""
    d = Datum.init(root, "Legacy")
    write_yaml(d.store.dir / "project.yaml", {
        "schema_version": 2, "name": "Legacy", "working_issue": "draft",
        "variants": ["baseline", "light"], "active_variant": "heavy",  # 'heavy' was deleted from variants by hand
    })
    write_yaml(d.store.dir / "parameters.yaml", [{"id": "a", "value": 1.0, "unit": "kg"}])
    issue = {
        "name": "A.1", "variant": "heavy", "time": "2026-01-02T03:04:05+00:00",
        "actor": {"kind": "person", "name": "tester"},
        "imported": {"record": record, "sha256": "ab" * 32, "record_time": "2026-01-01T00:00:00+00:00"},
        "manifest_sha256": "cd" * 32,
    }
    (d.store.dir / "issues" / "A.1.json").write_text(json.dumps(issue, indent=2) + "\n", encoding="utf-8")
    return d


@pytest.mark.parametrize("record", LEGACY_RECORDS)
def test_main_written_store_loads_and_commands_work(tmp_path, record):
    _main_format_store(tmp_path, record)

    with pytest.warns(UserWarning) as caught:
        s = Datum(tmp_path).state()
    messages = " | ".join(str(w.message) for w in caught)
    assert "absolute path" in messages and "falling back to 'baseline'" in messages
    assert s.project.active_variant == "baseline"
    assert [i.name for i in s.issues] == ["A.1"] and s.issues[0].imported.record == record.strip()

    # The ordinary commands work on it, including the one that repairs the project. They keep warning
    # about the legacy record; record those warnings so a warnings-as-errors config does not turn them
    # into command failures.
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        for args in (["status"], ["params"], ["variant"], ["set", "a", "2.5"], ["variant", "light"]):
            res = runner.invoke(app, ["-C", str(tmp_path), "--actor", "person:tester", *args])
            assert res.exit_code == 0, f"{args}: {res.output}"

    saved = yaml.safe_load((tmp_path / ".datum" / "project.yaml").read_text(encoding="utf-8"))
    assert saved["active_variant"] == "light"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        Datum(tmp_path).store.load_project()  # repaired: loads with no warning at all


def test_active_variant_falls_back_to_first_variant_when_no_baseline():
    with pytest.warns(UserWarning, match="falling back to 'light'"):
        p = Project(name="P", variants=["light", "heavy"], active_variant="gone")
    assert p.active_variant == "light"


def test_import_issue_still_refuses_new_absolute_or_traversal_references(chain):
    for ref in ("/abs/ISSUE.txt", "C:\\abs\\ISSUE.txt", "../ISSUE.txt"):
        with pytest.raises(DatumError, match="outside the project"):
            chain.import_issue("A.1", ref, PERSON, sha256="ab" * 32)
    assert chain.store.load_issues() == []
    i = chain.import_issue("A.1", "PLM:REL-42", PERSON, sha256="ab" * 32)  # opaque references still fine
    assert i.imported.record == "PLM:REL-42"


def test_relative_record_loads_without_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert ImportedRecord(record="docs/ISSUE.txt").record == "docs/ISSUE.txt"


# --------------------------------------------------------------------------- 2. store lock

SOLVER = textwrap.dedent("""
    import json, os, sys, time
    from pathlib import Path
    Path("started").write_text("1")
    deadline = time.time() + 60
    while not Path("go").exists() and time.time() < deadline:
        time.sleep(0.02)
    stanza = {"analysis": "S", "inputs": {"a": 1.0}, "outputs": {"y": 2.0}}
    Path(os.environ["DATUM_RUN_FILE"]).write_text(json.dumps(stanza))
""")


@pytest.fixture
def slow_project(tmp_path: Path) -> Datum:
    d = Datum.init(tmp_path, "Slow")
    (tmp_path / "solver.py").write_text(SOLVER, encoding="utf-8")
    write_yaml(d.store.dir / "parameters.yaml", [{"id": "a", "value": 1.0}, {"id": "y", "owner": "S"}])
    write_yaml(d.store.dir / "analyses.yaml",
               [{"name": "S", "command": "python solver.py", "consumes": ["a"], "produces": ["y"]}])
    return d


def _wait_for(path: Path, timeout: float = 60.0) -> None:
    end = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < end, f"{path} never appeared"
        time.sleep(0.02)


def _read_while_solver_runs(root: Path, start_run, read) -> float:
    """Start a run, wait until the solver is executing, then time ``read``; release the solver afterwards."""
    errors: list[BaseException] = []

    def runner_thread():
        try:
            start_run()
        except BaseException as e:  # noqa: BLE001 - surfaced below
            errors.append(e)

    t = threading.Thread(target=runner_thread, daemon=True)
    t.start()
    try:
        _wait_for(root / "started")
        done = threading.Event()
        elapsed: list[float] = []

        def reader():
            t0 = time.monotonic()
            read()
            elapsed.append(time.monotonic() - t0)
            done.set()

        threading.Thread(target=reader, daemon=True).start()
        finished = done.wait(15)
        assert not (root / "go").exists()
        assert finished, "a read of store state blocked while the solver was executing"
        return elapsed[0]
    finally:
        (root / "go").write_text("1")
        t.join(60)
        assert not t.is_alive()
        assert not errors, errors


def test_service_read_completes_while_solver_executes(slow_project):
    root = slow_project.root
    _read_while_solver_runs(root, lambda: slow_project.run("S", PERSON), lambda: Datum(root).state())
    assert [r.analysis for r in Datum(root).store.load_runs()] == ["S"]


def test_api_get_completes_while_api_run_executes(slow_project):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from datum.api.app import create_app

    root = slow_project.root
    application = create_app(root, web_dist=False)
    writer, reader = TestClient(application), TestClient(application)
    hdr = {"X-Datum-Actor": "person:Tess Tester"}
    statuses: list[int] = []

    def post():
        statuses.append(writer.post("/api/analyses/S/run", headers=hdr).status_code)

    def get():
        statuses.append(reader.get("/api/summary", headers=hdr).status_code)

    _read_while_solver_runs(root, post, get)
    assert sorted(statuses) == [200, 200]


def test_lock_file_lives_in_the_store_directory(chain):
    with store_lock(chain.store.dir):
        assert (chain.store.dir / ".lock").is_file()


def test_lock_is_released_when_the_body_raises(chain):
    with pytest.raises(RuntimeError):
        with store_lock(chain.store.dir):
            raise RuntimeError("boom")
    got: list[bool] = []

    def other_thread():
        with store_lock(chain.store.dir, timeout=2):
            got.append(True)

    t = threading.Thread(target=other_thread)
    t.start()
    t.join(10)
    assert got == [True]
    # and another process can take it too
    code = f"from pathlib import Path; from datum.service import store_lock\nwith store_lock(Path({str(chain.store.dir)!r}), timeout=5): pass"
    subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": SRC}, check=True, timeout=120)


def test_lock_times_out_instead_of_hanging(chain):
    held, release = threading.Event(), threading.Event()

    def holder():
        with store_lock(chain.store.dir):
            held.set()
            release.wait(10)

    t = threading.Thread(target=holder)
    t.start()
    try:
        assert held.wait(10)
        with pytest.raises(DatumError, match="busy|locked"):
            with store_lock(chain.store.dir, timeout=0.2):
                pass
    finally:
        release.set()
        t.join(10)


def test_lock_is_reentrant_within_a_thread(chain):
    with store_lock(chain.store.dir):
        with store_lock(chain.store.dir, timeout=0.2):
            chain.set_parameter("a", 3.0, PERSON)  # set_parameter takes the lock itself
    assert chain.store.load_parameters()["a"].value == 3.0


CONTENDER = textwrap.dedent("""
    import os, sys, time
    from pathlib import Path
    from datum.service import store_lock
    store, log, go = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    while not go.exists():
        time.sleep(0.005)
    for _ in range(3):
        with store_lock(store):
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"start {os.getpid()}\\n")
                f.flush()
            time.sleep(0.15)
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"end {os.getpid()}\\n")
                f.flush()
""")


def test_two_processes_are_serialised(chain, tmp_path):
    script = tmp_path / "contender.py"
    script.write_text(CONTENDER, encoding="utf-8")
    log, go = tmp_path / "lock.log", tmp_path / "go"
    env = {**os.environ, "PYTHONPATH": SRC}
    procs = [subprocess.Popen([sys.executable, str(script), str(chain.store.dir), str(log), str(go)], env=env)
             for _ in range(3)]
    time.sleep(3)  # let every interpreter start and park on the go file
    go.write_text("1")
    for p in procs:
        assert p.wait(timeout=180) == 0
    lines = log.read_text(encoding="utf-8").split()
    events = list(zip(lines[0::2], lines[1::2], strict=False))
    assert len(events) == 18
    for i in range(0, len(events), 2):  # every start is immediately followed by its own end
        (k1, pid1), (k2, pid2) = events[i], events[i + 1]
        assert (k1, k2) == ("start", "end") and pid1 == pid2, f"interleaved critical sections: {events}"


# --------------------------------------------------------------------------- 3. env scrub


def _env_for(monkeypatch, name: str, value: str = "s3cr3t") -> dict[str, str]:
    monkeypatch.setenv(name, value)
    return _safe_subprocess_env(Project(name="P"), Analysis(name="A"), PERSON, Path("."),
                                Path("in.json"), Path("run.json"))


@pytest.mark.parametrize("name", [
    "SERVICE_CREDENTIALS", "DB_CREDENTIALS", "DATABASE_URL", "REDIS_URL", "POSTGRES_URL", "BROKER_URL",
    "NPM_PAT", "ADO_PAT", "SENTRY_DSN", "MY_CREDENTIAL", "API_KEY",
])
def test_env_scrub_strips_secret_names(monkeypatch, name):
    assert name not in _env_for(monkeypatch, name)


@pytest.mark.parametrize("name", ["PATH", "PATHEXT", "HOME", "SYSTEMROOT", "MY_PATH", "DOCS_URL", "PATTERN"])
def test_env_scrub_keeps_ordinary_names(monkeypatch, name):
    value = os.environ.get(name) or "kept-value"
    assert _env_for(monkeypatch, name, value).get(name) == value
