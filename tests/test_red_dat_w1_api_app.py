"""Tests for REM-DAT-0087: strict-auth enforcement and base64 size pre-check.

Two security issues are exercised:

1. When ``strict_auth=True`` (or ``DATUM_STRICT_AUTH=1``) or the request originates
   from a non-loopback host, an omitted ``X-Datum-Actor`` header must NOT silently
   fall back to ``person:engineer``.  It must either reject with 401 or downgrade
   to a non-person agent.

2. The ``/api/analyses/{name}/record`` endpoint must check the base64-encoded
   payload length *before* calling ``base64.b64decode``, preventing memory
   exhaustion from oversized uploads.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datum.api.app import create_app


# --------------------------------------------------------------------------- fixtures

@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """Minimal Datum project with one analysis that produces a single parameter."""
    datum_dir = tmp_path / ".datum"
    datum_dir.mkdir()
    (datum_dir / "project.yaml").write_text(
        "name: test-project\n"
        "schema_version: 2\n"
        "variants:\n"
        "  - baseline\n"
        "active_variant: baseline\n",
        encoding="utf-8",
    )
    (datum_dir / "parameters.yaml").write_text(
        "- id: mass_kg\n"
        "  name: Mass\n"
        "  unit: kg\n"
        "  value: 1.0\n"
        "  owner: input\n",
        encoding="utf-8",
    )
    (datum_dir / "analyses.yaml").write_text(
        "- name: mass_rollup\n"
        "  title: Mass roll-up\n"
        "  consumes:\n"
        "    - mass_kg\n"
        "  produces:\n"
        "    - total_mass_kg\n",
        encoding="utf-8",
    )
    (datum_dir / "requirements.yaml").write_text("[]\n", encoding="utf-8")
    for sub in ("runs", "decisions", "evidence", "issues", "waivers"):
        (datum_dir / sub).mkdir(parents=True, exist_ok=True)
    return tmp_path


# --------------------------------------------------------------------------- strict auth

class TestStrictAuthRejectsOmittedActor:
    """When strict_auth is active, an omitted X-Datum-Actor must not become person:engineer."""

    def test_strict_auth_param_rejects_omitted_actor(self, project: Path) -> None:
        """create_app(strict_auth=True) must reject GET /api/me with no actor header."""
        app = create_app(project, web_dist=False, strict_auth=True)
        client = TestClient(app)
        resp = client.get("/api/me")
        assert resp.status_code != 200, (
            "strict_auth=True must not allow an omitted X-Datum-Actor to "
            "silently fall back to person:engineer"
        )
        assert resp.status_code in (401, 403), (
            f"Expected 401 or 403, got {resp.status_code}"
        )

    def test_strict_auth_env_var_rejects_omitted_actor(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DATUM_STRICT_AUTH=1 must have the same effect as strict_auth=True."""
        monkeypatch.setenv("DATUM_STRICT_AUTH", "1")
        app = create_app(project, web_dist=False)
        client = TestClient(app)
        resp = client.get("/api/me")
        assert resp.status_code != 200, (
            "DATUM_STRICT_AUTH=1 must not allow an omitted X-Datum-Actor to "
            "silently fall back to person:engineer"
        )
        assert resp.status_code in (401, 403), (
            f"Expected 401 or 403, got {resp.status_code}"
        )

    def test_strict_auth_allows_explicit_person_actor(self, project: Path) -> None:
        """With strict_auth=True, an explicit person actor header is still accepted."""
        app = create_app(project, web_dist=False, strict_auth=True)
        client = TestClient(app)
        resp = client.get("/api/me", headers={"X-Datum-Actor": "person:alice"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["actor"]["name"] == "alice"
        assert data["human"] is True

    def test_strict_auth_allows_explicit_agent_actor(self, project: Path) -> None:
        """With strict_auth=True, an explicit agent actor header is still accepted."""
        app = create_app(project, web_dist=False, strict_auth=True)
        client = TestClient(app)
        resp = client.get("/api/me", headers={"X-Datum-Actor": "agent:ci-bot"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["actor"]["kind"] == "agent"
        assert data["human"] is False


class TestDefaultLoopbackBackwardsCompat:
    """Default loopback behaviour must be preserved: omitted actor -> person:engineer."""

    def test_loopback_default_allows_omitted_actor(self, project: Path) -> None:
        """Without strict_auth, loopback requests with no header still get person:engineer."""
        app = create_app(project, web_dist=False)
        client = TestClient(app)
        resp = client.get("/api/me")
        assert resp.status_code == 200, (
            "Default loopback GET /api/me without X-Datum-Actor must still "
            "return 200 with person:engineer for backwards compatibility"
        )
        data = resp.json()
        assert data["actor"]["kind"] == "person"
        assert data["actor"]["name"] == "engineer"
        assert data["human"] is True


# --------------------------------------------------------------------------- base64 size pre-check

class TestBase64SizePreCheck:
    """The record endpoint must reject oversized base64 payloads before decoding."""

    def test_oversized_base64_rejected_before_decode(self, project: Path) -> None:
        """A base64 string whose encoded length exceeds MAX_UPLOAD must be rejected
        with 413 without attempting base64.b64decode (which would allocate the
        full decoded buffer in memory)."""
        app = create_app(project, web_dist=False)
        client = TestClient(app)
        # MAX_UPLOAD is 25 * 1024 * 1024 = 26_214_400 bytes.
        # A base64 string of that many 'A' characters decodes to ~19.6 MB of
        # zeros.  We send a string whose *encoded* length exceeds MAX_UPLOAD so
        # the pre-check must fire before any decode attempt.
        oversized = "A" * (26 * 1024 * 1024)  # 26 MiB of base64 chars
        resp = client.post(
            "/api/analyses/mass_rollup/record",
            json={
                "outputs": {"total_mass_kg": 2.5},
                "file_b64": oversized,
            },
            headers={"X-Datum-Actor": "person:tester"},
        )
        assert resp.status_code == 413, (
            f"Oversized base64 payload (encoded length {len(oversized)} > MAX_UPLOAD) "
            f"must be rejected with 413 before decoding; got {resp.status_code}"
        )
