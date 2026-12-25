"""FastAPI application for the Bilder web interface."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from .. import __version__
from ..database import connect, count_rows, initialize_database
from ..sources import (
    InvalidSourcePathError,
    SourceConnector,
    SourceError,
    SourceStatus,
    load_source_from_env,
)


load_dotenv(override=False)


def normalize_base_path(base_path: str | None) -> str:
    """Normalize a URL base path to '' or '/prefix' with no trailing slash."""

    if not base_path:
        return ""

    stripped = base_path.strip()
    if not stripped or stripped == "/":
        return ""

    return "/" + stripped.strip("/")


def resolve_default_static_dir() -> Path | None:
    """Locate the built frontend directory if present."""

    env_dir = os.environ.get("BILDER_STATIC_DIR")
    if env_dir:
        candidate = Path(env_dir).expanduser()
        return candidate if (candidate / "index.html").is_file() else None

    repo_dist = Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if (repo_dist / "index.html").is_file():
        return repo_dist

    return None


class BasePathMiddleware:
    """Allow the app to work under both '/' and an optional URL prefix.

    This ensures consistent behavior behind Traefik regardless of whether
    StripPrefix is configured, as well as when accessed directly on port 8000.
    """

    def __init__(self, app: ASGIApp, base_path: str) -> None:
        self.app = app
        self.base_path = normalize_base_path(base_path)

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if not self.base_path or scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")

        if path == self.base_path and scope["type"] == "http":
            query = scope.get("query_string", b"").decode("latin-1")
            target = f"{self.base_path}/"
            if query:
                target = f"{target}?{query}"
            response = RedirectResponse(url=target, status_code=307)
            await response(scope, receive, send)
            return

        prefix_with_slash = f"{self.base_path}/"
        if path.startswith(prefix_with_slash):
            updated_scope = dict(scope)
            updated_scope["path"] = path[len(self.base_path) :]
            await self.app(updated_scope, receive, send)
            return

        await self.app(scope, receive, send)


def create_app(
    database_path: str | Path | None = None,
    *,
    base_path: str | None = None,
    static_dir: str | Path | None = None,
    source_connector: SourceConnector | None = None,
) -> FastAPI:
    """Create and configure the Bilder FastAPI application."""

    db_path = Path(
        database_path
        if database_path is not None
        else os.environ.get("BILDER_DATABASE", "bilder.db")
    )

    effective_base_path = normalize_base_path(
        base_path
        if base_path is not None
        else os.environ.get("BILDER_BASE_PATH", "/bilder")
    )

    resolved_static_dir: Path | None
    if static_dir is not None:
        candidate = Path(static_dir)
        resolved_static_dir = (
            candidate if (candidate / "index.html").is_file() else None
        )
    else:
        resolved_static_dir = resolve_default_static_dir()

    connector = (
        source_connector
        if source_connector is not None
        else load_source_from_env()
    )
    last_source_status: dict[str, SourceStatus | None] = {"value": None}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        connection = connect(db_path)
        try:
            initialize_database(connection)
        finally:
            connection.close()
        yield

    application = FastAPI(
        title="Bilder API",
        version=__version__,
        lifespan=lifespan,
    )

    cors_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    extra_origins = os.environ.get("BILDER_CORS_ORIGINS", "")
    if extra_origins:
        cors_origins.extend(
            origin.strip()
            for origin in extra_origins.split(",")
            if origin.strip()
        )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if effective_base_path:
        application.add_middleware(
            BasePathMiddleware,
            base_path=effective_base_path,
        )

    @application.get("/api/health")
    def health() -> dict[str, str]:
        """Return a simple API health status."""

        return {
            "status": "ok",
            "application": "bilder",
            "version": __version__,
        }

    @application.get("/api/overview")
    def overview() -> dict[str, Any]:
        """Return the current catalogue overview."""

        connection = connect(db_path)

        try:
            initialize_database(connection)

            counts = {
                "sources": count_rows(connection, "source"),
                "scan_sessions": count_rows(connection, "scan_session"),
                "file_versions": count_rows(connection, "file_version"),
                "source_copies": count_rows(connection, "source_copy"),
                "file_observations": count_rows(
                    connection,
                    "file_observation",
                ),
            }

            latest_scan = connection.execute(
                """
                SELECT
                    scan_session.id,
                    scan_session.started_at,
                    scan_session.completed_at,
                    scan_session.status,
                    scan_session.scan_root,
                    scan_session.scanner_version,
                    source.name AS source_name
                FROM scan_session
                JOIN source
                    ON source.id = scan_session.source_id
                ORDER BY scan_session.id DESC
                LIMIT 1
                """
            ).fetchone()

            return {
                "database": str(db_path),
                "counts": counts,
                "latest_scan": (
                    dict(latest_scan)
                    if latest_scan is not None
                    else None
                ),
            }

        finally:
            connection.close()

    @application.get("/api/scans")
    def list_scans(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        """Return recent scan sessions from the SQLite catalogue."""

        connection = connect(db_path)

        try:
            initialize_database(connection)

            rows = connection.execute(
                """
                SELECT
                    scan_session.id,
                    scan_session.started_at,
                    scan_session.completed_at,
                    scan_session.status,
                    scan_session.scan_root,
                    scan_session.scanner_version,
                    source.name AS source_name
                FROM scan_session
                JOIN source
                    ON source.id = scan_session.source_id
                ORDER BY scan_session.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            return {
                "scans": [dict(row) for row in rows],
            }

        finally:
            connection.close()

    @application.get("/api/source")
    def source_status() -> dict[str, Any]:
        """Return sanitized configuration and last verified status of the active source."""

        status = last_source_status["value"] or connector.describe()
        return status.to_dict()

    @application.post("/api/source/connect")
    def source_connect() -> dict[str, Any]:
        """Actively test connectivity to the configured read-only source."""

        status = connector.test_connection()
        last_source_status["value"] = status
        return status.to_dict()

    @application.get("/api/source/folders")
    def source_folders(
        path: str = Query(default=""),
        include_hidden: bool = Query(default=False),
    ) -> dict[str, Any]:
        """List folders at a single directory layer of the configured source."""

        try:
            listing = connector.list_layer(
                path,
                include_hidden=include_hidden,
            )
        except InvalidSourcePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except SourceError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        return {
            "source": (last_source_status["value"] or connector.describe()).to_dict(),
            "listing": listing.to_dict(),
        }

    @application.get("/api/system")
    def system_info() -> dict[str, Any]:
        """Return sanitized runtime and configuration metadata."""

        status = last_source_status["value"] or connector.describe()
        return {
            "application": "bilder",
            "version": __version__,
            "database": str(db_path),
            "base_path": effective_base_path or "/",
            "static_ui_enabled": resolved_static_dir is not None,
            "source": status.to_dict(),
        }

    if resolved_static_dir is not None:
        static_root = resolved_static_dir.resolve()
        assets_dir = static_root / "assets"
        if assets_dir.is_dir():
            application.mount(
                "/assets",
                StaticFiles(directory=assets_dir),
                name="assets",
            )

        index_file = static_root / "index.html"

        @application.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(index_file)

        @application.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")

            requested = (static_root / full_path).resolve()
            if (
                requested.is_relative_to(static_root)
                and requested.is_file()
            ):
                return FileResponse(requested)

            return FileResponse(index_file)

    return application


app = create_app()
