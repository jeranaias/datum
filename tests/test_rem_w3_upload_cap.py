"""The record endpoint's upload cap is exactly MAX_UPLOAD decoded bytes, and the 413 says so."""
from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import datum.api.app as app_mod
from datum.api.app import create_app

LIMIT = 1000


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    d = tmp_path / ".datum"
    d.mkdir()
    (d / "project.yaml").write_text("name: t\nschema_version: 2\nvariants:\n  - baseline\n"
                                    "active_variant: baseline\n", encoding="utf-8")
    (d / "parameters.yaml").write_text("- id: mass_kg\n  name: Mass\n  unit: kg\n  owner: rollup\n",
                                       encoding="utf-8")
    (d / "analyses.yaml").write_text("- name: rollup\n  title: Rollup\n  produces: [mass_kg]\n", encoding="utf-8")
    (d / "requirements.yaml").write_text("[]\n", encoding="utf-8")
    for sub in ("runs", "decisions", "evidence", "issues", "waivers"):
        (d / sub).mkdir()
    monkeypatch.setattr(app_mod, "MAX_UPLOAD", LIMIT)
    return TestClient(create_app(tmp_path, web_dist=False))


def _post(client: TestClient, n: int):
    return client.post("/api/analyses/rollup/record",
                       json={"outputs": {"mass_kg": 2.5}, "file_name": "r.bin",
                             "file_b64": base64.b64encode(b"\x01" * n).decode()},
                       headers={"X-Datum-Actor": "person:tester"})


def test_exactly_max_upload_decoded_bytes_is_accepted(client: TestClient) -> None:
    resp = _post(client, LIMIT)
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("n", [LIMIT + 1, LIMIT + 2, LIMIT + 3, 2 * LIMIT])
def test_one_byte_over_is_rejected_with_the_real_limit(client: TestClient, n: int) -> None:
    resp = _post(client, n)
    assert resp.status_code == 413, resp.text
    assert f"{LIMIT} bytes" in resp.json()["detail"]


def test_limit_message_reads_in_mib_for_the_default() -> None:
    assert app_mod._upload_limit_text(25 * 1024 * 1024) == "25 MiB"
    assert app_mod._upload_limit_text(LIMIT) == f"{LIMIT} bytes"
