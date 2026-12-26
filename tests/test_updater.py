"""Tests for the Bilder update checker, host trigger coordination, and GHCR cleanup."""

import importlib.util
import json
from pathlib import Path

from fastapi.testclient import TestClient

from bilder.api.app import create_app
from bilder.updater import UpdateManager, is_newer_version, parse_semver


def _load_cleanup_module():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "cleanup-ghcr.py"
    spec = importlib.util.spec_from_file_location("cleanup_ghcr", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_semver_parsing_and_comparison():
    assert parse_semver("v0.3.1") == (0, 3, 1)
    assert parse_semver("0.3.0") == (0, 3, 0)
    assert parse_semver("not-a-version") is None

    assert is_newer_version("0.3.0", "0.3.1") is True
    assert is_newer_version("0.3.1", "v0.4.0") is True
    assert is_newer_version("0.3.1", "0.3.1") is False
    assert is_newer_version("0.3.1", "0.3.0") is False
    assert is_newer_version("0.3.1", None) is False


def test_update_endpoints_and_safe_host_trigger(tmp_path):
    calls = {"count": 0}

    def fake_fetcher(repo: str):
        calls["count"] += 1
        return {
            "latest_version": "0.3.2",
            "latest_tag": "v0.3.2",
            "release_name": "v0.3.2",
            "release_url": f"https://github.com/{repo}/releases/tag/v0.3.2",
            "published_at": "2026-12-26T10:00:00Z",
        }

    # 1. Trigger disabled by default -> request returns 400
    mgr_disabled = UpdateManager(
        state_dir=tmp_path / "db_disabled",
        current_version="0.3.1",
        trigger_enabled=False,
        in_docker=True,
        fetcher=fake_fetcher,
    )
    app_disabled = create_app(
        database_path=tmp_path / "db_disabled" / "bilder.db",
        base_path="/bilder",
        static_dir=tmp_path / "none",
        update_manager=mgr_disabled,
    )
    with TestClient(app_disabled) as client:
        status = client.get("/bilder/api/system/update").json()
        assert status["current_version"] == "0.3.1"
        assert status["latest_version"] == "0.3.2"
        assert status["update_available"] is True
        assert status["running_in_docker"] is True
        assert status["trigger_enabled"] is False
        assert calls["count"] == 1

        # Cached on second GET
        client.get("/bilder/api/system/update")
        assert calls["count"] == 1

        # POST /check forces refresh
        client.post("/bilder/api/system/update/check")
        assert calls["count"] == 2

        # Trigger rejected when disabled
        denied = client.post("/bilder/api/system/update/request", json={})
        assert denied.status_code == 400

    # 2. Trigger enabled -> writes .update-request.json and reflects host status
    state_dir = tmp_path / "db_enabled"
    mgr_enabled = UpdateManager(
        state_dir=state_dir,
        current_version="0.3.1",
        trigger_enabled=True,
        in_docker=True,
        fetcher=fake_fetcher,
    )
    app_enabled = create_app(
        database_path=state_dir / "bilder.db",
        base_path="/bilder",
        static_dir=tmp_path / "none",
        update_manager=mgr_enabled,
    )
    with TestClient(app_enabled) as client:
        req = client.post(
            "/bilder/api/system/update/request",
            json={"target_version": "0.3.2"},
        )
        assert req.status_code == 200
        payload = req.json()
        assert payload["trigger"]["state"] == "requested"
        assert (state_dir / ".update-request.json").is_file()

        # Second request while pending returns 409
        dup = client.post("/bilder/api/system/update/request", json={})
        assert dup.status_code == 409

        # Simulate host script transitioning to updating
        (state_dir / ".update-status.json").write_text(
            json.dumps(
                {
                    "state": "updating",
                    "target_version": "0.3.2",
                    "updated_at": "2026-12-26T10:01:00Z",
                    "message": "Pulling image...",
                }
            ),
            encoding="utf-8",
        )
        updating = client.get("/bilder/api/system/update").json()
        assert updating["trigger"]["state"] == "updating"


def test_ghcr_cleanup_protects_multiarch_children_and_prunes_orphans():
    cleanup = _load_cleanup_module()

    versions = [
        {
            "id": 100,
            "name": "sha256:idx-031",
            "created_at": "2026-12-26T10:00:00Z",
            "metadata": {"container": {"tags": ["latest", "0.3.1", "0.3"]}},
        },
        {
            "id": 99,
            "name": "sha256:child-031-amd64",
            "created_at": "2026-12-26T10:00:00Z",
            "metadata": {"container": {"tags": []}},
        },
        {
            "id": 98,
            "name": "sha256:child-031-arm64",
            "created_at": "2026-12-26T10:00:00Z",
            "metadata": {"container": {"tags": []}},
        },
        {
            "id": 90,
            "name": "sha256:idx-030",
            "created_at": "2026-12-26T08:00:00Z",
            "metadata": {"container": {"tags": ["0.3.0"]}},
        },
        {
            "id": 89,
            "name": "sha256:child-030-arm64",
            "created_at": "2026-12-26T08:00:00Z",
            "metadata": {"container": {"tags": []}},
        },
        {
            "id": 70,
            "name": "sha256:stale-sha-only",
            "created_at": "2026-12-25T10:00:00Z",
            "metadata": {"container": {"tags": ["sha-b886523"]}},
        },
        {
            "id": 69,
            "name": "sha256:child-of-stale-sha",
            "created_at": "2026-12-25T10:00:00Z",
            "metadata": {"container": {"tags": []}},
        },
        {
            "id": 50,
            "name": "sha256:old-release-020",
            "created_at": "2026-09-11T10:00:00Z",
            "metadata": {"container": {"tags": ["0.2.0"]}},
        },
        {
            "id": 40,
            "name": "sha256:orphan-untagged",
            "created_at": "2026-09-10T10:00:00Z",
            "metadata": {"container": {"tags": []}},
        },
    ]

    referenced = {
        "sha256:idx-031": {"sha256:child-031-amd64", "sha256:child-031-arm64"},
        "sha256:idx-030": {"sha256:child-030-arm64"},
        "sha256:stale-sha-only": {"sha256:child-of-stale-sha"},
    }

    plan = cleanup.plan_cleanup(
        versions,
        referenced_digests_by_parent=referenced,
        prune_sha_only=True,
        keep_releases=2,
    )

    assert [v["id"] for v in plan["keep_tagged"]] == [100, 90]
    assert sorted(v["id"] for v in plan["keep_untagged_children"]) == [89, 98, 99]
    assert sorted(v["id"] for v in plan["delete_tagged"]) == [50, 70]
    assert sorted(v["id"] for v in plan["delete_untagged_orphans"]) == [40, 69]
