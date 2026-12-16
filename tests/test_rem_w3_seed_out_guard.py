"""seed.py --out must never wipe the system temp dir (or an ancestor) and only auto-cleans its own output."""
from __future__ import annotations

import importlib.util
import os
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture()
def seed_mod():
    spec = importlib.util.spec_from_file_location("seed_guard_mod", REPO / "examples" / "delta_uav" / "seed.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def fake_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point tempfile.gettempdir() at a sandbox so a broken guard cannot wipe the real temp dir."""
    root = tmp_path / "sys" / "Temp"
    root.mkdir(parents=True)
    (root / "someone_elses_file.txt").write_text("keep me", encoding="utf-8")
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    assert Path(tempfile.gettempdir()) == root
    return root


@pytest.fixture()
def fast_populate(seed_mod, monkeypatch: pytest.MonkeyPatch):
    """Skip the four-week replay; the guard runs before it."""
    monkeypatch.setattr(seed_mod, "_populate_seed", lambda d, c, out: out)


@pytest.mark.parametrize("force", [False, True])
def test_out_equal_to_system_temp_is_refused_and_nothing_deleted(seed_mod, fake_tmp, fast_populate, force):
    with pytest.raises(ValueError, match="temp"):
        seed_mod.seed(Path(tempfile.gettempdir()), force=force)
    assert (fake_tmp / "someone_elses_file.txt").read_text(encoding="utf-8") == "keep me"


def test_ancestor_of_system_temp_is_refused(seed_mod, fake_tmp, fast_populate):
    with pytest.raises(ValueError, match="temp"):
        seed_mod.seed(fake_tmp.parent, force=True)
    assert (fake_tmp / "someone_elses_file.txt").exists()


@pytest.mark.skipif(os.name != "nt", reason="case-insensitive paths are a Windows property")
def test_case_variant_of_system_temp_is_refused(seed_mod, fake_tmp, fast_populate):
    with pytest.raises(ValueError, match="temp"):
        seed_mod.seed(Path(str(fake_tmp).upper()), force=True)
    assert (fake_tmp / "someone_elses_file.txt").exists()


def test_unrelated_non_empty_dir_under_temp_is_refused(seed_mod, fake_tmp, fast_populate):
    victim = fake_tmp / "my_project"
    victim.mkdir()
    (victim / "work.txt").write_text("precious", encoding="utf-8")
    with pytest.raises(ValueError, match="force"):
        seed_mod.seed(victim)
    assert (victim / "work.txt").read_text(encoding="utf-8") == "precious"


def test_previous_seed_output_is_cleaned(seed_mod, fake_tmp, fast_populate):
    out = fake_tmp / "datum-seed"
    seed_mod.seed(out)
    assert (out / seed_mod.SEED_MARKER).is_file()
    (out / "leftover.txt").write_text("from last run", encoding="utf-8")

    seed_mod.seed(out)  # no force needed: it is our own output
    assert not (out / "leftover.txt").exists()
    assert (out / ".datum" / "project.yaml").is_file()
    assert (out / seed_mod.SEED_MARKER).is_file()


def test_force_still_cleans_an_unmarked_dir(seed_mod, fake_tmp, fast_populate):
    out = fake_tmp / "old_seed_without_marker"
    out.mkdir()
    (out / "stale.txt").write_text("x", encoding="utf-8")
    seed_mod.seed(out, force=True)
    assert not (out / "stale.txt").exists()
    assert (out / seed_mod.SEED_MARKER).is_file()
