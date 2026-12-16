"""Regression tests for CLI serve host guardrails and MCP person-actor downgrade (REM-DAT-0110, REM-DAT-0111)."""

from __future__ import annotations

import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from datum.cli import app

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "delta_uav"
runner = CliRunner()


def _copy_example(tmp_path: Path) -> Path:
    dest = tmp_path / "delta_uav"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("out", "tmp", "__pycache__", "index.sqlite"))
    for f in (dest / ".datum").rglob("*.json"):
        f.unlink()
    return dest


def test_serve_rejects_non_loopback_without_allow_remote(tmp_path: Path) -> None:
    proj = _copy_example(tmp_path)
    res = runner.invoke(app, ["--root", str(proj), "serve", "--host", "0.0.0.0"])
    assert res.exit_code != 0
    assert "allow-remote" in res.output.lower()


def test_serve_allows_non_loopback_with_allow_remote_and_warns(tmp_path: Path) -> None:
    proj = _copy_example(tmp_path)
    fake_uvicorn = MagicMock()
    with patch.dict("sys.modules", {"uvicorn": fake_uvicorn}):
        res = runner.invoke(app, ["--root", str(proj), "serve", "--host", "0.0.0.0", "--allow-remote"])
    assert res.exit_code == 0, res.output
    assert "without built-in authentication" in res.output.lower()
    fake_uvicorn.run.assert_called_once()


def test_mcp_unconditionally_downgrades_person_actor_from_env_or_flag(tmp_path: Path) -> None:
    proj = _copy_example(tmp_path)
    captured: list = []

    def _fake_serve_stdio(*, root, actor):
        captured.append(actor)

    with patch("datum.mcp.serve_stdio", side_effect=_fake_serve_stdio):
        res_env = runner.invoke(app, ["--root", str(proj), "mcp"], env={"DATUM_ACTOR": "person:alice"})
        res_flag = runner.invoke(app, ["--root", str(proj), "--actor", "person:bob", "mcp"])

    assert res_env.exit_code == 0, res_env.output
    assert res_flag.exit_code == 0, res_flag.output
    assert len(captured) == 2
    assert all(not a.is_person and a.kind == "agent" for a in captured)
