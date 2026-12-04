"""Tests for idempotent, zero-loss v1 -> v2 project migration (Datum.migrate_v2 and `datum migrate`)."""
from __future__ import annotations

import json

import pytest
import yaml
from typer.testing import CliRunner

from datum.cli import app
from datum.service import Datum
from datum.store import DatumError, sha256_file

from conftest import AGENT, PERSON, record_all

runner = CliRunner()


def _make_v1_project(chain: Datum) -> tuple[Datum, dict[str, str]]:
    """Downgrade a fresh chain project into an authentic schema_version=1 layout with immutable history."""
    record_all(chain)
    dec = chain.propose("Tune input a", AGENT, change="a 1.0 -> 1.05", set_values={"a": 1.05})
    chain.approve(dec.id, PERSON, note="within tolerance")
    chain.add_evidence("R1", "pass", PERSON, file="data/in.txt", note="bench check")
    chain.issue("A.1", PERSON)

    # Rewrite project.yaml to schema_version 1 without domains/policy, and strip domains & waivers dir
    proj_path = chain.store.dir / "project.yaml"
    proj_raw = yaml.safe_load(proj_path.read_text(encoding="utf-8"))
    proj_raw["schema_version"] = 1
    proj_raw.pop("domains", None)
    proj_raw.pop("policy", None)
    proj_path.write_text(yaml.safe_dump(proj_raw, sort_keys=False), encoding="utf-8")

    an_path = chain.store.dir / "analyses.yaml"
    an_raw = yaml.safe_load(an_path.read_text(encoding="utf-8"))
    for item in an_raw:
        item.pop("domain", None)
    an_path.write_text(yaml.safe_dump(an_raw, sort_keys=False), encoding="utf-8")

    req_path = chain.store.dir / "requirements.yaml"
    req_raw = yaml.safe_load(req_path.read_text(encoding="utf-8"))
    for item in req_raw:
        item.pop("domain", None)
    req_path.write_text(yaml.safe_dump(req_raw, sort_keys=False), encoding="utf-8")

    wdir = chain.store.dir / "waivers"
    if wdir.exists():
        for f in wdir.iterdir():
            f.unlink()
        wdir.rmdir()

    # Record pre-migration SHA-256 of every immutable JSON record
    hashes: dict[str, str] = {}
    for sub in ("runs", "decisions", "evidence", "issues"):
        for f in sorted((chain.store.dir / sub).rglob("*.json")):
            hashes[f.relative_to(chain.store.dir).as_posix()] = sha256_file(f)
    assert len(hashes) == 6  # 3 runs + 1 decision + 1 evidence + 1 issue
    return chain, hashes


def test_migrate_v2_dry_run_execute_zero_loss_and_idempotency(chain: Datum):
    d, before_hashes = _make_v1_project(chain)

    # 1. Dry run previews changes without mutating project.yaml or creating waivers/
    dry = d.migrate_v2(analysis_domains={"B": "model"}, dry_run=True)
    assert dry["dry_run"] is True and dry["changed"] is True
    assert dry["schema_before"] == 1 and dry["schema_after"] == 2
    assert dry["tagged_analyses"] == {"A": "aircraft", "B": "model", "C": "aircraft"}
    assert dry["tagged_requirements"] == {"R1": "model", "R2": "aircraft"}
    assert dry["created_waivers_dir"] is True
    assert dry["immutable_files_verified"] == 6
    assert d.store.load_project().schema_version == 1
    assert not (d.store.dir / "waivers").exists()

    # 2. Live migration upgrades cleanly and preserves every immutable JSON byte-for-byte
    res = d.migrate_v2(analysis_domains={"B": "model"}, min_waiver_chars=12)
    assert res["dry_run"] is False and res["changed"] is True
    assert res["schema_before"] == 1 and res["schema_after"] == 2
    assert res["immutable_files_verified"] == 6
    assert (d.store.dir / "waivers" / ".gitkeep").is_file()
    assert (d.store.dir / "index.sqlite").is_file()

    proj = d.store.load_project()
    assert proj.schema_version == 2
    assert [dom.id for dom in proj.domains] == ["aircraft", "model", "drawings", "build"]
    assert proj.policy.min_waiver_chars == 12
    assert d.store.load_analyses()["B"].domain == "model"
    assert d.store.load_requirements()["R1"].domain == "model"
    assert d.store.load_requirements()["R2"].domain == "aircraft"

    # Independent byte-identical SHA-256 assertion over every pre-existing immutable JSON record
    for rel, expected in before_hashes.items():
        assert sha256_file(d.store.dir / rel) == expected

    # 3. Re-running migration is strictly idempotent (+0 changes)
    again = d.migrate_v2(analysis_domains={"B": "model"}, min_waiver_chars=12)
    assert again["changed"] is False
    assert again["tagged_analyses"] == {} and again["tagged_requirements"] == {}
    assert again["added_domains"] == [] and again["created_waivers_dir"] is False


def test_migrate_v2_custom_domain_and_validation(chain: Datum):
    d, _ = _make_v1_project(chain)
    with pytest.raises(DatumError, match="unknown analysis"):
        d.migrate_v2(analysis_domains={"NOPE": "model"})
    with pytest.raises(DatumError, match="unknown requirement"):
        d.migrate_v2(requirement_domains={"NOPE": "model"})
    with pytest.raises(DatumError, match="min_waiver_chars"):
        d.migrate_v2(min_waiver_chars=0)

    res = d.migrate_v2(analysis_domains={"C": "thermal_env"}, requirement_domains={"R2": "thermal_env"})
    assert "thermal_env" in res["added_domains"]
    doms = {x.id: x.label for x in d.store.load_project().domains}
    assert doms["thermal_env"] == "Thermal Env"


def test_cli_migrate_dry_run_json_and_live(chain: Datum):
    d, before_hashes = _make_v1_project(chain)

    r_dry = runner.invoke(app, [
        "--root", str(d.root), "migrate", "--dry-run", "--json",
        "--analysis-domain", "B=model",
    ])
    assert r_dry.exit_code == 0, r_dry.output
    payload = json.loads(r_dry.output)
    assert payload["dry_run"] is True and payload["tagged_analyses"]["B"] == "model"

    r_run = runner.invoke(app, [
        "--root", str(d.root), "migrate",
        "--analysis-domain", "B=model",
        "--no-block-unverified",
    ])
    assert r_run.exit_code == 0, r_run.output
    assert "migrated schema v1 -> v2" in r_run.output
    assert "6 pre-existing immutable JSON record(s) verified byte-identical" in r_run.output
    assert d.store.load_project().policy.block_unverified_requirements is False

    # Second CLI invocation reports already up to date
    r_idemp = runner.invoke(app, ["--root", str(d.root), "migrate"])
    assert r_idemp.exit_code == 0 and "already up to date" in r_idemp.output

    for rel, expected in before_hashes.items():
        assert sha256_file(d.store.dir / rel) == expected
