"""WP-1 tests: Evidence file-hash staleness, Analysis.files_glob staleness, and tolerate_exit_codes."""
from __future__ import annotations

import pytest
import yaml

from datum.model import Evidence, Failure
from datum.service import Datum
from datum.store import DatumError, sha256_file

from conftest import AGENT, PERSON, record_all, write_yaml


def test_evidence_single_file_edit_flips_requirement_stale_and_blocks_issue(chain):
    reqs = yaml.safe_load((chain.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs.append({"id": "T1", "title": "Drop test", "verification": "test"})
    write_yaml(chain.store.dir / "requirements.yaml", reqs)
    record_all(chain)
    report = chain.root / "drop_test.txt"
    report.write_text("passed: 1.5g\n", encoding="utf-8")
    ev = chain.add_evidence("T1", "pass", PERSON, file="drop_test.txt", note="bench")
    assert chain.state().results["T1"].status == "pass"
    assert chain.issue_precheck()["ok"] is True

    # Edit evidence file -> requirement turns stale and blocks issue!
    report.write_text("edited: 0.9g\n", encoding="utf-8")
    res = chain.state().results["T1"]
    assert res.status == "stale"
    assert f"evidence file drop_test.txt changed or missing since {ev.id}" in res.detail
    assert "T1" in chain.issue_precheck()["stale_requirements"]
    with pytest.raises(DatumError, match="requirement T1"):
        chain.issue("A.1", PERSON)


def test_evidence_deleted_file_flips_requirement_stale(chain):
    reqs = yaml.safe_load((chain.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs.append({"id": "T1", "title": "Inspection", "verification": "inspection"})
    write_yaml(chain.store.dir / "requirements.yaml", reqs)
    record_all(chain)
    f = chain.root / "inspect.txt"
    f.write_text("ok\n", encoding="utf-8")
    chain.add_evidence("T1", "pass", PERSON, file="inspect.txt")
    assert chain.state().results["T1"].status == "pass"
    f.unlink()
    assert chain.state().results["T1"].status == "stale"


def test_evidence_multifile_map_detects_any_changed_or_missing_file(chain):
    reqs = yaml.safe_load((chain.store.dir / "requirements.yaml").read_text(encoding="utf-8"))
    reqs.append({"id": "REV1", "title": "Batch review", "verification": "review"})
    write_yaml(chain.store.dir / "requirements.yaml", reqs)
    record_all(chain)
    f1 = chain.root / "batch1.csv"
    f2 = chain.root / "batch2.csv"
    f1.write_text("a,1\n", encoding="utf-8")
    f2.write_text("b,2\n", encoding="utf-8")
    ev = Evidence(
        id=chain.store.next_evidence_id(),
        requirement="REV1",
        result="pass",
        files={"batch1.csv": sha256_file(f1), "batch2.csv": sha256_file(f2)},
        failures=[Failure(label="sample", value=0, expected=0)],
        metrics={"checked": 2},
        source_kind="ot_findings",
        actor=PERSON,
    )
    chain.store.save_evidence(ev)
    assert chain.state().results["REV1"].status == "pass"

    # Mutate second file -> stale
    f2.write_text("b,999\n", encoding="utf-8")
    res = chain.state().results["REV1"]
    assert res.status == "stale" and "batch2.csv" in res.detail


def test_files_glob_detects_edit_add_and_delete(chain):
    chunks = chain.root / "chunks"
    chunks.mkdir()
    c1 = chunks / "part_1.csv"
    c2 = chunks / "part_2.csv"
    c1.write_text("id,sev\n1,minor\n", encoding="utf-8")
    c2.write_text("id,sev\n2,minor\n", encoding="utf-8")

    an = yaml.safe_load((chain.store.dir / "analyses.yaml").read_text(encoding="utf-8"))
    an[0]["files_glob"] = ["chunks/part_*.csv"]
    write_yaml(chain.store.dir / "analyses.yaml", an)

    # Snapshot + record with all matched glob files
    inputs, files = chain._snapshot(chain.store.load_analyses()["A"])
    assert "chunks/part_1.csv" in files and "chunks/part_2.csv" in files
    chain.record({"analysis": "A", "inputs": {**inputs, "files": files}, "outputs": {"x": 3.0}}, AGENT)
    assert chain.state().analysis_states["A"].status == "ok"

    # 1. Edit matched file -> stale
    c1.write_text("id,sev\n1,critical\n", encoding="utf-8")
    st = chain.state().analysis_states["A"]
    assert st.status == "stale"
    assert any(c.name == "chunks/part_1.csv" and c.status == "stale" for c in st.checks)

    # Re-record fresh
    inputs, files = chain._snapshot(chain.store.load_analyses()["A"])
    chain.record({"analysis": "A", "inputs": {**inputs, "files": files}, "outputs": {"x": 3.0}}, AGENT)
    assert chain.state().analysis_states["A"].status == "ok"

    # 2. Add new file matching glob -> stale!
    c3 = chunks / "part_3.csv"
    c3.write_text("id,sev\n3,critical\n", encoding="utf-8")
    st = chain.state().analysis_states["A"]
    assert st.status == "stale"
    assert any(c.name == "chunks/part_3.csv" and c.detail == "new file added since the run" for c in st.checks)

    # Re-record fresh with 3 files
    inputs, files = chain._snapshot(chain.store.load_analyses()["A"])
    chain.record({"analysis": "A", "inputs": {**inputs, "files": files}, "outputs": {"x": 3.0}}, AGENT)
    assert chain.state().analysis_states["A"].status == "ok"

    # 3. Delete one previously matched file -> stale!
    c2.unlink()
    st = chain.state().analysis_states["A"]
    assert st.status == "stale"
    assert any(c.name == "chunks/part_2.csv" and c.detail == "file missing" for c in st.checks)


def test_files_glob_supports_parent_relative_paths(tmp_path):
    sibling = tmp_path / "external_review"
    (sibling / "batch_1").mkdir(parents=True)
    (sibling / "batch_2").mkdir(parents=True)
    (sibling / "batch_1" / "findings.csv").write_text("a\n", encoding="utf-8")
    (sibling / "batch_2" / "findings.csv").write_text("b\n", encoding="utf-8")

    proj = tmp_path / "proj"
    d = Datum.init(proj, "Relative glob test")
    expanded = d.store.expand_globs(["../external_review/batch_*/findings.csv"])
    assert expanded == ["../external_review/batch_1/findings.csv", "../external_review/batch_2/findings.csv"]
    for rel in expanded:
        assert d.store.path(rel).is_file()


def test_tolerate_exit_codes_records_failing_verification_check(chain):
    script = chain.root / "check_phys.py"
    script.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "stanza = {\n"
        "  'analysis': 'A',\n"
        "  'inputs': {'a': 1.0, 'b': 2.0},\n"
        "  'outputs': {'x': 1},\n"
        "  'failures': [{'label': 'Sign check', 'value': 1.0, 'expected': -1.0, 'error': 'sign inverted'}],\n"
        "}\n"
        "Path(os.environ['DATUM_RUN_FILE']).write_text(json.dumps(stanza), encoding='utf-8')\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    an = yaml.safe_load((chain.store.dir / "analyses.yaml").read_text(encoding="utf-8"))
    an[0]["command"] = "python check_phys.py"
    an[0]["files"] = []
    # Without tolerate_exit_codes, exit 1 raises DatumError
    write_yaml(chain.store.dir / "analyses.yaml", an)
    with pytest.raises(DatumError, match="exited 1"):
        chain.run("A", AGENT)

    # With tolerate_exit_codes: [1], run is recorded cleanly with exit_code == 1 and failures preserved
    an[0]["tolerate_exit_codes"] = [1]
    write_yaml(chain.store.dir / "analyses.yaml", an)
    res = chain.run("A", AGENT)
    assert res.run.exit_code == 1
    assert res.run.outputs["x"] == 1
    assert len(res.run.failures) == 1 and res.run.failures[0].label == "Sign check"

    # Exit code 2 (unexpected crash) is still refused
    script.write_text("import sys; sys.exit(2)\n", encoding="utf-8")
    with pytest.raises(DatumError, match="exited 2"):
        chain.run("A", AGENT)
