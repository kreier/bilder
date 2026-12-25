"""Tests for the Bilder FastAPI application."""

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
        assert payload["latest_scan"] is None
        assert payload["counts"] == {
            "sources": 0,
            "scan_sessions": 0,
            "file_versions": 0,
            "source_copies": 0,
            "file_observations": 0,
        }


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
