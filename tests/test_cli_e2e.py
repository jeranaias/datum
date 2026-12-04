"""End-to-end on the shipped example: baseline, change, stale, refuse, rerun, pass, issue, report."""
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from datum.cli import app

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "delta_uav"
runner = CliRunner()


@pytest.fixture
def example(tmp_path):
    dest = tmp_path / "delta_uav"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("out", "tmp", "datum.run.json", "*.html",
                                                                 "__pycache__", "index.sqlite"))
    for f in (dest / ".datum").rglob("*.json"):
        f.unlink()
    return dest


def cli(root, *args, actor="person:tester", code=0):
    res = runner.invoke(app, ["--root", str(root), "--actor", actor, *args])
    assert res.exit_code == code, f"datum {' '.join(args)} -> {res.exit_code}\n{res.output}"
    return res.output


def test_example_end_to_end(example):
    out = cli(example, "status")
    assert "9 never run" in out
    out = cli(example, "rerun", "--stale")
    assert "dry run" in out and "aero_polar ->" in out and "mass_rollup" in out
    assert not list((example / ".datum" / "runs").rglob("*.json"))  # dry run executed nothing
    out = cli(example, "rerun", "--stale", "--yes", actor="agent:ci")
    assert "9/9 current" in out
    out = cli(example, "req")
    assert out.count("PASS") == 11 and "UNVERIFIED" in out
    cli(example, "evidence", "add", "R6", "--result", "pass", "--file", "data/proof_load_test.txt")
    cli(example, "issue", "A.1", actor="agent:ci", code=1)
    assert "issued A.1" in cli(example, "issue", "A.1")

    cli(example, "decide", "propose", "-t", "Heavier payload", "--set", "payload_mass_kg=3.0", actor="agent:ci")
    cli(example, "decide", "approve", "D-0001", actor="agent:ci", code=1)
    cli(example, "decide", "approve", "D-0001")
    assert "approved" in cli(example, "decide", "list")

    out = cli(example, "stale", code=2)
    assert "used 2, now 3 kg" in out and "requirements with stale evidence: R1, R2, R3, R4, R5" in out
    assert "STALE" in cli(example, "req")
    assert "refusing to issue A.2" in cli(example, "issue", "A.2", code=1)

    out = cli(example, "rerun", "--stale", "--yes", actor="agent:ci")
    assert "mass_rollup -> cost -> performance -> stability" in out and "mtow_kg=14" in out
    cli(example, "stale")
    out = cli(example, "req")
    assert out.count("PASS") == 12
    assert "issued A.2" in cli(example, "issue", "A.2")
    cli(example, "report")
    assert (example / "datum-report.html").stat().st_size > 5000
    cli(example, "index")
    assert "payload_mass_kg" in cli(example, "params")


def test_set_refuses_analysis_owned(example):
    out = cli(example, "set", "mtow_kg", "12", code=1)
    assert "owned by analysis" in out
    assert "payload_mass_kg = 2.5" in cli(example, "set", "payload_mass_kg", "2.5", "-m", "trial")


def test_record_and_collect(example):
    run_file = example / "my.run.json"
    run_file.write_text('{"analysis": "stability", "inputs": {"cg_x_m": 0.6, "x_np_m": 0.75, "mac_m": 1.0},'
                        ' "outputs": {"static_margin": 0.15}}')
    assert "recorded stability-0001" in cli(example, "record", str(run_file))
    assert "already been recorded" in cli(example, "record", str(run_file), code=1)
    (example / "out").mkdir()
    (example / "out" / "cost.csv").write_text("parts_usd,assembly_usd,unit_cost_usd\n2800,700,3500\n")
    assert "unit_cost_usd=3500" in cli(example, "record", "--collect", "cost")


def test_init_new_project(tmp_path):
    res = runner.invoke(app, ["init", "--name", "Fresh", str(tmp_path / "p")])
    assert res.exit_code == 0 and (tmp_path / "p" / ".datum" / "project.yaml").exists()
    assert "0/0 current" in cli(tmp_path / "p", "status")
