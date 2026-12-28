"""Tests for the shared photo-diff Index API (GET /api/v1/index)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bilder.api.app import create_app
from bilder.catalog import connect_catalog, initialize_catalog

TEST_TOKEN = "test-secret-index-token-12345"


def _seed_catalog(db_path: Path) -> None:
    """Populate a synthetic Phase 2-4 SQLite catalogue covering all 4 statuses."""

    conn = connect_catalog(db_path)
    try:
        initialize_catalog(conn)

        conn.execute(
            "INSERT INTO scan_root (id, path, label) VALUES (1, '/data/photos', 'NAS')"
        )
        conn.execute(
            "INSERT INTO scan_root_role (scan_root_id, role) VALUES (1, 'canonical')"
        )
        conn.execute(
            "INSERT INTO scan_root (id, path, label) VALUES (2, '/data/inbox', 'Inbox')"
        )
        conn.execute(
            "INSERT INTO scan_root_role (scan_root_id, role) VALUES (2, 'external')"
        )

        # 1. Active canonical file
        conn.execute(
            "INSERT INTO photo (id, status, created_at, updated_at) "
            "VALUES (1, 'active', '2024-01-15 10:20:30', '2026-12-20 08:00:00')"
        )
        conn.execute(
            "INSERT INTO file (id, photo_id, scan_root_id, rel_path, filename, state, created_at, updated_at) "
            "VALUES (1, 1, 1, '2024/01/sample_0001.jpg', 'sample_0001.jpg', 'present', '2024-01-15 10:20:30', '2026-12-20 08:00:00')"
        )
        conn.execute(
            "INSERT INTO file_version (id, file_id, sha256, size_bytes, filesystem_mtime, observed_at) "
            "VALUES (1, 1, ?, 3000, '2024-01-15T10:20:30Z', '2024-01-15 10:20:30')",
            ("a" * 64,),
        )

        # 2. Quarantined file (with quarantine_item + original_rel_path)
        conn.execute(
            "INSERT INTO photo (id, status, created_at, updated_at) "
            "VALUES (2, 'quarantined', '2024-02-10 11:00:00', '2026-12-21 09:30:00')"
        )
        conn.execute(
            "INSERT INTO file (id, photo_id, scan_root_id, rel_path, filename, state, created_at, updated_at) "
            "VALUES (2, 2, 2, 'quarantine/sample_0002.heic', 'sample_0002.heic', 'excluded', '2024-02-10 11:00:00', '2026-12-21 09:30:00')"
        )
        conn.execute(
            "INSERT INTO file_version (id, file_id, sha256, size_bytes, filesystem_mtime, observed_at) "
            "VALUES (2, 2, ?, 2000, '2024-02-10T11:00:00Z', '2024-02-10 11:00:00')",
            ("b" * 64,),
        )
        conn.execute(
            "INSERT INTO preservation_operation "
            "(id, operation_type, status, photo_id, file_id, reason, dry_run) "
            "VALUES (1, 'quarantine_file', 'verified', 2, 2, 'duplicate_sha256', 0)"
        )
        conn.execute(
            "INSERT INTO quarantine_item "
            "(id, photo_id, file_id, operation_id, original_root_id, original_rel_path, "
            "quarantine_path, sha256, size_bytes, state, quarantined_at, notes) "
            "VALUES (1, 2, 2, 1, 2, 'inbox/sample_0002.heic', "
            "'quarantine/sample_0002.heic', ?, 2000, 'quarantined', '2026-12-21 09:30:00', 'duplicate_sha256')",
            ("b" * 64,),
        )

        # 3. Deleted file (via deleted_content_fingerprint)
        conn.execute(
            "INSERT INTO photo (id, status, created_at, updated_at) "
            "VALUES (3, 'active', '2023-11-05 14:15:00', '2026-12-22 12:00:00')"
        )
        conn.execute(
            "INSERT INTO file (id, photo_id, scan_root_id, rel_path, filename, state, created_at, updated_at) "
            "VALUES (3, 3, 1, '2023/11/sample_0003.mp4', 'sample_0003.mp4', 'missing', '2023-11-05 14:15:00', '2026-12-22 12:00:00')"
        )
        conn.execute(
            "INSERT INTO file_version (id, file_id, sha256, size_bytes, filesystem_mtime, observed_at) "
            "VALUES (3, 3, ?, 15000, '2023-11-05T14:15:00Z', '2023-11-05 14:15:00')",
            ("c" * 64,),
        )
        conn.execute(
            "INSERT INTO deleted_content_fingerprint "
            "(id, photo_id, sha256, reason, deleted_at) "
            "VALUES (1, 3, ?, 'removed_by_user', '2026-12-22 12:00:00')",
            ("c" * 64,),
        )

        # 4. Missing file (no file_version sha256 yet -> sha256=null)
        conn.execute(
            "INSERT INTO photo (id, status, created_at, updated_at) "
            "VALUES (4, 'missing', '2022-07-01 07:45:00', '2026-12-27 18:00:00')"
        )
        conn.execute(
            "INSERT INTO file (id, photo_id, scan_root_id, rel_path, filename, state, created_at, updated_at) "
            "VALUES (4, 4, 1, '2022/07/sample_0004.png', 'sample_0004.png', 'missing', '2022-07-01 07:45:00', '2026-12-27 18:00:00')"
        )

        # 5. Excluded non-quarantined file (must NOT appear in index)
        conn.execute(
            "INSERT INTO photo (id, status, created_at, updated_at) "
            "VALUES (5, 'active', '2025-01-01 00:00:00', '2025-01-01 00:00:00')"
        )
        conn.execute(
            "INSERT INTO file (id, photo_id, scan_root_id, rel_path, filename, state, created_at, updated_at) "
            "VALUES (5, 5, 1, 'ignored/thumb.jpg', 'thumb.jpg', 'excluded', '2025-01-01 00:00:00', '2025-01-01 00:00:00')"
        )

        conn.commit()
    finally:
        conn.close()


def _make_client(tmp_path: Path, token: str | None = TEST_TOKEN) -> TestClient:
    db_path = tmp_path / "catalog.db"
    _seed_catalog(db_path)
    app = create_app(
        database_path=db_path,
        catalog_database_path=db_path,
        base_path="/bilder",
        index_api_token=token,
    )
    return TestClient(app)


def test_index_requires_bearer_token(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    resp_missing = client.get("/api/v1/index?summary=true")
    assert resp_missing.status_code == 401
    assert resp_missing.headers["www-authenticate"].startswith("Bearer ")
    assert resp_missing.json()["error"] == "unauthorized"

    resp_wrong = client.get(
        "/api/v1/index?summary=true",
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert resp_wrong.status_code == 401
    assert resp_wrong.json()["error"] == "unauthorized"


def test_index_disabled_when_token_unconfigured(tmp_path: Path) -> None:
    client = _make_client(tmp_path, token="")
    resp = client.get(
        "/api/v1/index?summary=true",
        headers={"Authorization": "Bearer anything"},
    )
    assert resp.status_code == 401
    assert "not configured" in resp.json()["message"].lower() or "disabled" in resp.json()["message"].lower()


def test_index_summary_mode(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    resp = client.get(
        "/api/v1/index?summary=true",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["schema_version"] == "1.0"
    assert data["source"] == "bilder"
    assert data["mode"] == "summary"
    assert "entries" not in data
    assert data["total_files"] == 4
    assert data["total_bytes"] == 20000
    assert data["last_modified"] == "2026-12-27T18:00:00Z"
    assert isinstance(data["digest_sha256"], str)
    assert len(data["digest_sha256"]) == 64

    assert data["by_status"] == {
        "active": {"count": 1, "size_bytes": 3000},
        "quarantined": {"count": 1, "size_bytes": 2000},
        "deleted": {"count": 1, "size_bytes": 15000},
        "missing": {"count": 1, "size_bytes": 0},
    }


def test_index_full_and_base_path(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    resp = client.get(
        "/bilder/api/v1/index",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["mode"] == "full"
    assert data["source"] == "bilder"
    assert data["total_files"] == 4
    assert data["total_bytes"] == 20000
    assert data["since"] is None
    assert data["pagination"] == {
        "cursor": None,
        "next_cursor": None,
        "has_more": False,
        "limit": 5000,
        "returned": 4,
    }

    by_id = {entry["id"]: entry for entry in data["entries"]}
    assert set(by_id) == {"file-1", "file-2", "file-3", "file-4"}

    assert by_id["file-1"]["status"] == "active"
    assert by_id["file-1"]["is_canonical"] is True
    assert by_id["file-1"]["mime_type"] == "image/jpeg"
    assert by_id["file-1"]["sha256"] == "a" * 64

    assert by_id["file-2"]["status"] == "quarantined"
    assert by_id["file-2"]["original_path"] == "inbox/sample_0002.heic"
    assert by_id["file-2"]["reason"] == "duplicate_sha256"
    assert by_id["file-2"]["mime_type"] == "image/heic"
    assert by_id["file-2"]["is_canonical"] is False

    assert by_id["file-3"]["status"] == "deleted"
    assert by_id["file-3"]["reason"] == "removed_by_user"
    assert by_id["file-3"]["mime_type"] == "video/mp4"

    assert by_id["file-4"]["status"] == "missing"
    assert by_id["file-4"]["sha256"] is None
    assert by_id["file-4"]["mime_type"] == "image/png"


def test_index_pagination_and_since_filter(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}

    collected: list[str] = []
    cursor: str | None = None
    pages = 0

    while True:
        params: dict[str, str | int] = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        resp = client.get("/api/v1/index", params=params, headers=headers)
        assert resp.status_code == 200
        page = resp.json()
        pages += 1
        assert page["pagination"]["returned"] == len(page["entries"])
        collected.extend(e["id"] for e in page["entries"])
        if not page["pagination"]["has_more"]:
            assert page["pagination"]["next_cursor"] is None
            break
        cursor = page["pagination"]["next_cursor"]
        assert cursor is not None

    assert pages == 2
    assert collected == ["file-1", "file-2", "file-3", "file-4"]

    delta_resp = client.get(
        "/api/v1/index",
        params={"since": "2026-12-22T00:00:00Z"},
        headers=headers,
    )
    assert delta_resp.status_code == 200
    delta = delta_resp.json()
    assert delta["since"] == "2026-12-22T00:00:00Z"
    assert [e["id"] for e in delta["entries"]] == ["file-3", "file-4"]


def test_index_invalid_params(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}

    bad_since = client.get(
        "/api/v1/index",
        params={"since": "not-a-timestamp"},
        headers=headers,
    )
    assert bad_since.status_code == 400
    assert bad_since.json()["error"] == "invalid_parameter"

    bad_cursor = client.get(
        "/api/v1/index",
        params={"cursor": "!!!not-valid-base64!!!"},
        headers=headers,
    )
    assert bad_cursor.status_code == 400
    assert bad_cursor.json()["error"] == "invalid_cursor"


def test_index_conforms_to_photo_diff_schema(tmp_path: Path) -> None:
    schema_path = Path(__file__).resolve().parents[2] / "photo-diff" / "spec" / "index.schema.json"
    if not schema_path.is_file():
        pytest.skip("Sibling photo-diff repository not present")

    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(
        schema,
        format_checker=jsonschema.FormatChecker(),
    )

    client = _make_client(tmp_path)
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}

    for url in ("/api/v1/index?summary=true", "/api/v1/index"):
        resp = client.get(url, headers=headers)
        assert resp.status_code == 200
        errors = list(validator.iter_errors(resp.json()))
        assert not errors, f"Schema validation failed for {url}: {errors}"
