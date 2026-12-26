"""Tests for the Bilder FastAPI application."""

import time

from fastapi.testclient import TestClient

from bilder import __version__
from bilder.api.app import create_app
from bilder.sources import FilesystemSourceConnector


def test_health_and_overview_on_empty_database(tmp_path):
    db_path = tmp_path / "empty.db"
    app = create_app(database_path=db_path, base_path="/bilder", static_dir=tmp_path / "none")

    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {
            "status": "ok",
            "application": "bilder",
            "version": __version__,
        }

        overview = client.get("/api/overview")
        assert overview.status_code == 200
        payload = overview.json()
        assert payload["schema"] == "phase2"
        assert payload["latest_scan"] is None
        assert payload["counts"]["photos"] == 0
        assert payload["counts"]["files"] == 0
        assert payload["counts"]["file_versions"] == 0
        assert payload["counts"]["findings"] == 0
        assert payload["counts"]["scan_roots"] == 0
        assert payload["counts"]["scan_runs"] == 0
        assert payload["counts"]["sources"] == 0
        assert payload["counts"]["scan_sessions"] == 0


def test_base_path_prefix_and_static_serving(tmp_path):
    db_path = tmp_path / "bilder.db"
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>Bilder UI</body></html>", encoding="utf-8")
    (dist_dir / "assets" / "app.js").write_text("console.log('bilder');", encoding="utf-8")

    app = create_app(database_path=db_path, base_path="/bilder", static_dir=dist_dir)

    with TestClient(app) as client:
        # Exact base path redirects to trailing slash
        redirect = client.get("/bilder", follow_redirects=False)
        assert redirect.status_code == 307
        assert redirect.headers["location"] == "/bilder/"

        # Prefixed API routes work without Traefik StripPrefix
        health = client.get("/bilder/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Prefixed SPA index and assets work
        index = client.get("/bilder/")
        assert index.status_code == 200
        assert "Bilder UI" in index.text

        asset = client.get("/bilder/assets/app.js")
        assert asset.status_code == 200
        assert "console.log('bilder');" in asset.text

        # Unknown API endpoints still return 404 (not index.html)
        missing_api = client.get("/bilder/api/does-not-exist")
        assert missing_api.status_code == 404


def test_source_connect_folders_scans_and_system_endpoints(tmp_path):
    db_path = tmp_path / "bilder.db"
    photo_root = tmp_path / "nas_photos"
    (photo_root / "2024" / "summer").mkdir(parents=True)
    (photo_root / "2023").mkdir()
    (photo_root / "@eaDir").mkdir()
    (photo_root / "cover.jpg").write_bytes(b"img")

    connector = FilesystemSourceConnector(name="Synthetic DS", root_path=photo_root)
    app = create_app(
        database_path=db_path,
        base_path="/bilder",
        static_dir=tmp_path / "none",
        source_connector=connector,
    )

    with TestClient(app) as client:
        initial = client.get("/bilder/api/source")
        assert initial.status_code == 200
        assert initial.json()["configured"] is True
        assert initial.json()["connected"] is False

        connected = client.post("/bilder/api/source/connect")
        assert connected.status_code == 200
        assert connected.json()["connected"] is True

        folders = client.get("/bilder/api/source/folders")
        assert folders.status_code == 200
        listing = folders.json()["listing"]
        assert [f["name"] for f in listing["folders"]] == ["2023", "2024"]
        assert listing["file_count"] == 1
        assert listing["hidden_count"] == 1

        nested = client.get("/bilder/api/source/folders?path=2024")
        assert nested.status_code == 200
        assert [f["name"] for f in nested.json()["listing"]["folders"]] == ["summer"]

        bad_path = client.get("/bilder/api/source/folders?path=../outside")
        assert bad_path.status_code == 400

        scans = client.get("/bilder/api/scans")
        assert scans.status_code == 200
        assert scans.json() == {"scans": []}

        system = client.get("/bilder/api/system")
        assert system.status_code == 200
        assert system.json()["version"] == __version__
        assert system.json()["source"]["connected"] is True


def test_background_estimate_and_folder_scan_endpoints(tmp_path):
    db_path = tmp_path / "bilder.db"
    photo_root = tmp_path / "nas_photos"
    (photo_root / "1993").mkdir(parents=True)
    (photo_root / "1993" / "p1.jpg").write_bytes(b"photo-one")
    (photo_root / "1993" / "p2.jpg").write_bytes(b"photo-two")
    (photo_root / "1993" / "@eaDir").mkdir()
    (photo_root / "1993" / "@eaDir" / "thumb.jpg").write_bytes(b"skip-me")

    connector = FilesystemSourceConnector(name="Synthetic DS", root_path=photo_root)
    app = create_app(
        database_path=db_path,
        base_path="/bilder",
        static_dir=tmp_path / "none",
        source_connector=connector,
    )

    with TestClient(app) as client:
        # 1. Start background metadata estimate
        est_start = client.post("/bilder/api/source/estimate", json={"path": ""})
        assert est_start.status_code == 200

        est_status = None
        for _ in range(50):
            est_status = client.get("/bilder/api/source/estimate").json()
            if est_status["status"] != "running":
                break
            time.sleep(0.02)

        assert est_status is not None
        assert est_status["status"] == "completed"
        assert est_status["result"]["total_files"] == 2
        assert est_status["result"]["children"][0]["name"] == "1993"
        assert est_status["result"]["children"][0]["file_count"] == 2

        # 2. Start background scan of just the 1993 folder
        scan_start = client.post("/bilder/api/scans/start", json={"path": "1993"})
        assert scan_start.status_code == 200

        scan_status = None
        for _ in range(50):
            scan_status = client.get("/bilder/api/scans/job").json()
            if scan_status["status"] != "running":
                break
            time.sleep(0.02)

        assert scan_status is not None
        assert scan_status["status"] == "completed"
        assert scan_status["scan_session_id"] == 1
        assert scan_status["files_processed"] == 2

        # 3. Verify Phase 2 SQLite overview, scans, and Data Inspector updated (excluding @eaDir)
        overview = client.get("/bilder/api/overview").json()
        assert overview["counts"]["photos"] == 2
        assert overview["counts"]["files"] == 2
        assert overview["counts"]["file_versions"] == 2
        assert overview["counts"]["scan_runs"] == 1
        assert overview["latest_scan"]["source_name"] == "Synthetic DS (1993)"

        inspector_dash = client.get("/bilder/api/inspector/dashboard").json()
        assert inspector_dash["dataset"] == "catalog"
        assert inspector_dash["counts"]["photos"]["total"] == 2
        assert inspector_dash["counts"]["files"]["present"] == 2

        # 4. Verify folder listing now flags 1993 as already scanned
        folders_after = client.get("/bilder/api/source/folders").json()
        folder_1993 = folders_after["listing"]["folders"][0]
        assert folder_1993["name"] == "1993"
        assert folder_1993["last_scan"]["status"] == "completed"
        assert folder_1993["last_scan"]["present_files"] == 2

        # Path traversal still rejected on scan start
        bad_scan = client.post("/bilder/api/scans/start", json={"path": "../outside"})
        assert bad_scan.status_code == 400

    # 5. Simulate backend restart: persisted estimate must survive in SQLite
    restarted_app = create_app(
        database_path=db_path,
        base_path="/bilder",
        static_dir=tmp_path / "none",
        source_connector=connector,
    )
    with TestClient(restarted_app) as restarted_client:
        cached = restarted_client.get("/bilder/api/source/estimate?path=").json()
        assert cached["status"] == "completed"
        assert cached["result"]["total_files"] == 2
        assert cached["result"]["children"][0]["name"] == "1993"
