"""Tests for the Bilder FastAPI application."""

from fastapi.testclient import TestClient

from bilder.api.app import create_app


def test_health_and_overview_on_empty_database(tmp_path):
    db_path = tmp_path / "empty.db"
    app = create_app(database_path=db_path, base_path="/bilder", static_dir=tmp_path / "none")

    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "application": "bilder"}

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
