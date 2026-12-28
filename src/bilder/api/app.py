"""FastAPI application for the Bilder web interface."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask
from starlette.types import ASGIApp, Receive, Scope, Send

from .. import __version__
from ..backup_compare import (
    BackupCompareError,
    compare_catalog_databases,
    validate_sqlite_header,
)
from ..catalog import catalog_counts, connect_catalog, initialize_catalog
from ..collections import (
    CollectionValidationError,
    export_curation_snapshot,
    import_curation_snapshot,
)
from ..database import connect, initialize_database
from ..inspector import is_phase2_database
from ..jobs import BackgroundJobManager, JobConflictError
from ..metadata import (
    MetadataNotFoundError,
    MetadataValidationError,
    clear_manual_metadata,
    set_manual_metadata,
)
from .analysis import create_analysis_router
from .collections import create_collections_router
from .index import create_index_router
from .inspector import create_inspector_router
from .preservation import create_preservation_router
from ..sources import (
    FilesystemSourceConnector,
    InvalidSourcePathError,
    SourceConnector,
    SourceError,
    SourceStatus,
    load_source_from_env,
)
from ..statistics import (
    build_diagnostics_export,
    format_diagnostics_markdown,
    get_archive_statistics,
)
from ..thumbnails import clear_thumbnail_cache, get_thumbnail_cache_stats, heif_supported
from ..updater import (
    UpdateAlreadyPendingError,
    UpdateManager,
    UpdateTriggerDisabledError,
)


class EstimateRequest(BaseModel):
    path: str = ""
    include_hidden: bool = False


class StartScanRequest(BaseModel):
    path: str = ""
    source_name: str | None = None
    include_hidden: bool = False


class UpdateTriggerRequest(BaseModel):
    target_version: str | None = None


class ManualMetadataRequest(BaseModel):
    field_name: str
    value: str
    note: str | None = None


class MetadataBackfillRequest(BaseModel):
    scope: str = "missing_or_heif"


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
    catalog_database_path: str | Path | None = None,
    synthetic_database_path: str | Path | None = None,
    update_manager: UpdateManager | None = None,
    quarantine_dir: str | Path | None = None,
    index_api_token: str | None = None,
) -> FastAPI:
    """Create and configure the Bilder FastAPI application."""

    db_path = Path(
        database_path
        if database_path is not None
        else os.environ.get("BILDER_DATABASE", "bilder.db")
    )

    env_catalog_db = os.environ.get("BILDER_CATALOG_DATABASE", "").strip()
    if catalog_database_path is not None:
        resolved_catalog_db = Path(catalog_database_path)
    elif env_catalog_db:
        resolved_catalog_db = Path(env_catalog_db)
    elif is_phase2_database(db_path):
        resolved_catalog_db = db_path
    else:
        resolved_catalog_db = db_path.parent / "catalog.db"

    resolved_synthetic_db: Path | None = (
        Path(synthetic_database_path)
        if synthetic_database_path is not None
        else None
    )
    env_quarantine = os.environ.get("BILDER_QUARANTINE_DIR", "").strip()
    resolved_quarantine_dir: Path | None = (
        Path(quarantine_dir)
        if quarantine_dir is not None
        else (Path(env_quarantine) if env_quarantine else None)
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
    jobs = BackgroundJobManager(
        database_path=db_path,
        catalog_database_path=resolved_catalog_db,
        source_connector=connector,
    )
    updater = (
        update_manager
        if update_manager is not None
        else UpdateManager(state_dir=resolved_catalog_db.parent)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        catalog_conn = connect_catalog(resolved_catalog_db)
        try:
            initialize_catalog(catalog_conn)
        finally:
            catalog_conn.close()

        if resolved_catalog_db.resolve() != db_path.resolve() and not is_phase2_database(db_path):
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
        """Return the current Phase 2 catalogue overview."""

        connection = connect_catalog(resolved_catalog_db)

        try:
            initialize_catalog(connection)
            p2 = catalog_counts(connection)

            counts = {
                "photos": p2["photos"]["total"],
                "photos_active": p2["photos"]["active"],
                "photos_missing": p2["photos"]["missing"],
                "files": p2["files"]["total"],
                "files_present": p2["files"]["present"],
                "files_missing": p2["files"]["missing"],
                "file_versions": p2["file_versions"],
                "findings": p2["findings"]["total"],
                "scan_roots": p2["scan_roots"],
                "scan_runs": p2["scan_runs"]["total"],
                "scan_events": p2["scan_events"],
                "metadata_observations": p2["metadata"]["observations"],
                "photos_with_metadata": p2["metadata"]["photos_with_metadata"],
                "photos_with_gps": p2["metadata"]["photos_with_gps"],
                # Compatibility aliases for existing clients
                "sources": p2["scan_roots"],
                "scan_sessions": p2["scan_runs"]["total"],
                "source_copies": p2["files"]["total"],
                "file_observations": p2["scan_events"],
            }

            latest_scan = connection.execute(
                """
                SELECT
                    sr.id,
                    sr.started_at,
                    sr.completed_at,
                    sr.status,
                    r.path AS scan_root,
                    sr.scanner_version,
                    COALESCE(r.label, r.path) AS source_name,
                    sr.scan_root_id,
                    sr.summary_json
                FROM scan_run sr
                JOIN scan_root r
                    ON r.id = sr.scan_root_id
                ORDER BY sr.id DESC
                LIMIT 1
                """
            ).fetchone()

            latest_dict: dict[str, Any] | None = None
            if latest_scan is not None:
                latest_dict = dict(latest_scan)
                raw_summary = latest_dict.pop("summary_json", None)
                latest_dict["summary"] = (
                    json.loads(raw_summary) if raw_summary else None
                )

            return {
                "schema": "phase2",
                "database": str(resolved_catalog_db),
                "counts": counts,
                "latest_scan": latest_dict,
            }

        finally:
            connection.close()

    @application.get("/api/scans")
    def list_scans(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        """Return recent Phase 2 ScanRuns from the SQLite catalogue."""

        connection = connect_catalog(resolved_catalog_db)

        try:
            initialize_catalog(connection)

            rows = connection.execute(
                """
                SELECT
                    sr.id,
                    sr.started_at,
                    sr.completed_at,
                    sr.status,
                    r.path AS scan_root,
                    sr.scanner_version,
                    COALESCE(r.label, r.path) AS source_name,
                    sr.scan_root_id,
                    sr.summary_json
                FROM scan_run sr
                JOIN scan_root r
                    ON r.id = sr.scan_root_id
                ORDER BY sr.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            scans: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                raw_summary = item.pop("summary_json", None)
                item["summary"] = json.loads(raw_summary) if raw_summary else None
                scans.append(item)

            return {
                "scans": scans,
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

    def _lookup_scanned_paths(
        target_paths: dict[str, str],
    ) -> dict[str, dict[str, Any]]:
        """Map relative paths to their latest completed ScanRun (direct or covering parent root)."""

        if not target_paths:
            return {}

        connection = connect_catalog(resolved_catalog_db)
        try:
            initialize_catalog(connection)
            rows = connection.execute(
                """
                SELECT
                    sr.id AS scan_session_id,
                    r.id AS scan_root_id,
                    r.path AS scan_root,
                    sr.status,
                    sr.completed_at,
                    sr.started_at,
                    (
                        SELECT COUNT(*)
                        FROM file f
                        WHERE f.scan_root_id = r.id
                          AND f.state = 'present'
                    ) AS present_files
                FROM scan_run sr
                JOIN scan_root r
                    ON r.id = sr.scan_root_id
                WHERE sr.status = 'completed'
                ORDER BY sr.id DESC
                """
            ).fetchall()

            latest_by_root: dict[str, dict[str, Any]] = {}
            for row in rows:
                scan_root = str(row["scan_root"])
                if scan_root not in latest_by_root:
                    latest_by_root[scan_root] = {
                        "scan_root_id": int(row["scan_root_id"]),
                        "scan_session_id": int(row["scan_session_id"]),
                        "status": str(row["status"]),
                        "completed_at": row["completed_at"] or row["started_at"],
                        "present_files": int(row["present_files"]),
                    }

            matched: dict[str, dict[str, Any]] = {}
            parent_queries_needed: dict[int, list[tuple[str, str, dict[str, Any]]]] = {}

            # Sort candidate parent roots by scan_session_id DESC so newest covering scan wins
            root_entries = sorted(
                ((Path(root_str), info) for root_str, info in latest_by_root.items()),
                key=lambda item: -int(item[1]["scan_session_id"]),
            )

            for rel_path, resolved_str in target_paths.items():
                direct = latest_by_root.get(resolved_str)
                target_p = Path(resolved_str)

                # Also check if a newer covering parent ScanRoot exists
                covering: tuple[Path, dict[str, Any]] | None = None
                for root_p, info in root_entries:
                    if str(root_p) == resolved_str:
                        continue
                    try:
                        target_p.relative_to(root_p)
                        covering = (root_p, info)
                        break
                    except ValueError:
                        continue

                if direct is not None and (
                    covering is None
                    or int(direct["scan_session_id"])
                    >= int(covering[1]["scan_session_id"])
                ):
                    matched[rel_path] = {
                        "scan_session_id": direct["scan_session_id"],
                        "status": direct["status"],
                        "completed_at": direct["completed_at"],
                        "present_files": direct["present_files"],
                    }
                elif covering is not None:
                    root_p, info = covering
                    sub_rel = target_p.relative_to(root_p).as_posix()
                    parent_queries_needed.setdefault(
                        int(info["scan_root_id"]), []
                    ).append((rel_path, sub_rel, info))

            # Single query per covering parent ScanRoot to count present files inside all requested subfolders
            for parent_root_id, targets in parent_queries_needed.items():
                file_rels = [
                    str(r["rel_path"])
                    for r in connection.execute(
                        "SELECT rel_path FROM file WHERE scan_root_id = ? AND state = 'present'",
                        (parent_root_id,),
                    ).fetchall()
                ]
                # Precompute directory prefix counts in O(files * depth)
                dir_counts: dict[str, int] = {}
                for frel in file_rels:
                    parts = frel.split("/")
                    for depth in range(1, len(parts)):
                        prefix = "/".join(parts[:depth])
                        dir_counts[prefix] = dir_counts.get(prefix, 0) + 1

                for rel_path, sub_rel, info in targets:
                    matched[rel_path] = {
                        "scan_session_id": info["scan_session_id"],
                        "status": info["status"],
                        "completed_at": info["completed_at"],
                        "present_files": dir_counts.get(sub_rel, 0),
                    }

            return matched
        finally:
            connection.close()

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

        scanned_map: dict[str, dict[str, Any]] = {}
        if isinstance(connector, FilesystemSourceConnector):
            try:
                root_resolved = connector.root_path.resolve()
                target_paths: dict[str, str] = {
                    listing.rel_path: str(
                        (root_resolved / listing.rel_path).resolve()
                        if listing.rel_path
                        else root_resolved
                    )
                }
                for folder in listing.folders:
                    target_paths[folder.rel_path] = str(
                        (root_resolved / folder.rel_path).resolve()
                    )
                scanned_map = _lookup_scanned_paths(target_paths)
            except OSError:
                scanned_map = {}

        listing_dict = listing.to_dict()
        for folder_dict in listing_dict["folders"]:
            folder_dict["last_scan"] = scanned_map.get(folder_dict["rel_path"])
        listing_dict["current_scan"] = scanned_map.get(listing.rel_path)

        return {
            "source": (last_source_status["value"] or connector.describe()).to_dict(),
            "listing": listing_dict,
        }

    @application.get("/api/source/estimate")
    def source_estimate_status(
        path: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """Return live progress or latest persisted result of the folder estimate."""

        try:
            return jobs.get_estimate_status(rel_path=path)
        except InvalidSourcePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/source/estimate")
    def source_estimate_start(payload: EstimateRequest | None = None) -> dict[str, Any]:
        """Start a read-only metadata-only size & folder count walk."""

        req = payload or EstimateRequest()
        try:
            return jobs.start_estimate(
                rel_path=req.path,
                include_hidden=req.include_hidden,
            )
        except InvalidSourcePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except JobConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except SourceError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @application.post("/api/source/estimate/cancel")
    def source_estimate_cancel() -> dict[str, Any]:
        """Cancel an in-flight folder estimate."""

        return jobs.cancel_estimate()

    @application.get("/api/scans/job")
    def scan_job_status() -> dict[str, Any]:
        """Return live progress or latest outcome of the background folder scanner."""

        return jobs.get_scan_status()

    @application.post("/api/scans/start")
    def scan_job_start(payload: StartScanRequest | None = None) -> dict[str, Any]:
        """Start a read-only content scan of a folder into the SQLite catalogue."""

        req = payload or StartScanRequest()
        try:
            return jobs.start_scan(
                rel_path=req.path,
                source_name=req.source_name,
                include_hidden=req.include_hidden,
            )
        except InvalidSourcePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except JobConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except SourceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/scans/job/cancel")
    def scan_job_cancel() -> dict[str, Any]:
        """Cancel an in-flight folder scan safely without marking missing files."""

        return jobs.cancel_scan()

    @application.put("/api/photos/{photo_id}/metadata")
    def update_photo_metadata(
        photo_id: int,
        payload: ManualMetadataRequest,
    ) -> dict[str, Any]:
        """Record a reversible manual/catalog metadata override on a Photo."""

        connection = connect_catalog(resolved_catalog_db)
        try:
            initialize_catalog(connection)
            return set_manual_metadata(
                connection,
                photo_id=photo_id,
                field_name=payload.field_name,
                value=payload.value,
                note=payload.note,
            )
        except MetadataNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MetadataValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            connection.close()

    @application.delete("/api/photos/{photo_id}/metadata/{field_name}")
    def revert_photo_metadata(
        photo_id: int,
        field_name: str,
    ) -> dict[str, Any]:
        """Revert manual metadata override(s) for field_name, restoring extracted metadata."""

        connection = connect_catalog(resolved_catalog_db)
        try:
            initialize_catalog(connection)
            return clear_manual_metadata(
                connection,
                photo_id=photo_id,
                field_name=field_name,
            )
        except MetadataNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MetadataValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            connection.close()

    application.include_router(
        create_inspector_router(
            database_path=db_path,
            catalog_database_path=resolved_catalog_db,
            synthetic_database_path=resolved_synthetic_db,
        )
    )
    source_root_str = (
        str(connector.root_path.resolve())
        if isinstance(connector, FilesystemSourceConnector)
        else None
    )
    application.include_router(
        create_preservation_router(
            catalog_database_path=resolved_catalog_db,
            quarantine_dir=resolved_quarantine_dir,
            source_root_path=source_root_str,
        )
    )
    resolved_thumb_env = os.environ.get("BILDER_THUMBNAIL_DIR")
    resolved_thumbnail_dir = (
        Path(resolved_thumb_env).expanduser()
        if resolved_thumb_env
        else resolved_catalog_db.parent / "thumbnails"
    )

    application.include_router(
        create_collections_router(
            catalog_database_path=resolved_catalog_db,
            thumbnail_cache_dir=resolved_thumbnail_dir,
        )
    )
    application.include_router(
        create_analysis_router(
            catalog_database_path=resolved_catalog_db,
            job_manager=jobs,
            thumbnail_cache_dir=resolved_thumbnail_dir,
        )
    )
    application.include_router(
        create_index_router(
            catalog_database_path=resolved_catalog_db,
            api_token=index_api_token,
        )
    )

    @application.get("/api/statistics")
    def archive_statistics() -> dict[str, Any]:
        """Return comprehensive read-only archive, camera, format, metadata, and cache statistics."""

        conn = connect_catalog(resolved_catalog_db)
        try:
            return get_archive_statistics(
                conn,
                catalog_database_path=resolved_catalog_db,
                thumbnail_cache_dir=resolved_thumbnail_dir,
            )
        finally:
            conn.close()

    @application.get("/api/system")
    def system_info() -> dict[str, Any]:
        """Return sanitized runtime and configuration metadata."""

        status = last_source_status["value"] or connector.describe()
        catalog_size = (
            resolved_catalog_db.stat().st_size
            if resolved_catalog_db.is_file()
            else None
        )
        return {
            "application": "bilder",
            "version": __version__,
            "database": str(resolved_catalog_db),
            "catalog_database": str(resolved_catalog_db),
            "catalog_database_size_bytes": catalog_size,
            "thumbnail_cache": get_thumbnail_cache_stats(resolved_thumbnail_dir),
            "heif_supported": heif_supported(),
            "base_path": effective_base_path or "/",
            "static_ui_enabled": resolved_static_dir is not None,
            "running_in_docker": updater.in_docker,
            "update_trigger_enabled": updater.trigger_enabled,
            "source": status.to_dict(),
        }

    @application.get("/api/system/backup/database")
    def download_database_backup() -> FileResponse:
        """Create an online crash-safe SQLite backup snapshot and stream it for download."""

        src_conn = connect_catalog(resolved_catalog_db)
        tmp_fd, tmp_name = tempfile.mkstemp(prefix="bilder-backup-", suffix=".db")
        os.close(tmp_fd)
        tmp_path = Path(tmp_name)
        try:
            initialize_catalog(src_conn)
            dst_conn = sqlite3.connect(tmp_path)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=500, detail=f"Could not create SQLite backup: {exc}"
            ) from exc
        finally:
            src_conn.close()

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return FileResponse(
            tmp_path,
            media_type="application/x-sqlite3",
            filename=f"bilder-catalog-{stamp}.db",
            background=BackgroundTask(tmp_path.unlink, missing_ok=True),
        )

    @application.get("/api/system/export/curation")
    def export_curation() -> JSONResponse:
        """Export portable JSON snapshot of virtual collections, tags, people, and manual overrides."""

        conn = connect_catalog(resolved_catalog_db)
        try:
            payload = export_curation_snapshot(conn, bilder_version=__version__)
        finally:
            conn.close()

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return JSONResponse(
            content=payload,
            headers={
                "Content-Disposition": f'attachment; filename="bilder-curation-{stamp}.json"'
            },
        )

    @application.post("/api/system/import/curation")
    def import_curation(payload: dict[str, Any]) -> dict[str, Any]:
        """Restore virtual collections, tags, people, overrides, and proposal decisions from JSON."""

        conn = connect_catalog(resolved_catalog_db)
        try:
            return import_curation_snapshot(conn, payload)
        except CollectionValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    @application.post("/api/system/compare-backup")
    async def compare_backup(request: Request) -> dict[str, Any]:
        """Compare an uploaded older SQLite catalog.db snapshot against the live catalogue (read-only)."""

        max_upload_bytes = 256 * 1024 * 1024  # 256 MB safety cap
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail="Uploaded backup exceeds the 256 MB comparison limit.",
            )

        raw_bytes = await request.body()
        if not raw_bytes:
            raise HTTPException(
                status_code=400,
                detail="No SQLite database bytes were uploaded.",
            )
        if len(raw_bytes) > max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail="Uploaded backup exceeds the 256 MB comparison limit.",
            )

        try:
            validate_sqlite_header(raw_bytes)
        except BackupCompareError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        raw_filename = (request.headers.get("x-filename") or "backup.db").strip()
        safe_label = Path(raw_filename).name or "backup.db"

        tmp_fd, tmp_name = tempfile.mkstemp(prefix="bilder-compare-", suffix=".db")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(tmp_fd, "wb") as handle:
                handle.write(raw_bytes)

            current_conn = connect_catalog(resolved_catalog_db)
            try:
                initialize_catalog(current_conn)
                return compare_catalog_databases(
                    current_conn,
                    tmp_path,
                    current_db_path=resolved_catalog_db,
                    backup_label=safe_label,
                )
            finally:
                current_conn.close()
        except BackupCompareError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    @application.post("/api/system/thumbnails/clear")
    def clear_thumbnails() -> dict[str, Any]:
        """Clear generated cached thumbnails (they regenerate lazily on demand)."""

        return clear_thumbnail_cache(resolved_thumbnail_dir)

    @application.get("/api/system/diagnostics-export")
    def system_diagnostics_export(
        format: str = Query(default="json"),
    ) -> Any:
        """Export strictly privacy-safe aggregate diagnostics & SQLite structure (JSON or Markdown)."""

        conn = connect_catalog(resolved_catalog_db)
        try:
            report = build_diagnostics_export(
                conn,
                catalog_database_path=resolved_catalog_db,
                thumbnail_cache_dir=resolved_thumbnail_dir,
            )
        finally:
            conn.close()

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        if format.lower() in {"md", "markdown"}:
            md_text = format_diagnostics_markdown(report)
            return JSONResponse(
                content={"markdown": md_text, "report": report},
            )
        return JSONResponse(
            content=report,
            headers={
                "Content-Disposition": f'attachment; filename="bilder-diagnostics-{stamp}.json"'
            },
        )

    @application.get("/api/system/backfill-metadata")
    def system_backfill_status() -> dict[str, Any]:
        """Return live status of the header-only metadata backfill job."""

        return jobs.get_backfill_status()

    @application.post("/api/system/backfill-metadata")
    def system_backfill_start(
        payload: MetadataBackfillRequest | None = None,
    ) -> dict[str, Any]:
        """Start header-only EXIF/XMP/GPS backfill (HEIC/HEIF/CR3/XMP) without re-hashing."""

        req = payload or MetadataBackfillRequest()
        if req.scope not in {"missing_or_heif", "heif_only", "all"}:
            raise HTTPException(
                status_code=400,
                detail="scope must be 'missing_or_heif', 'heif_only', or 'all'.",
            )
        try:
            return jobs.start_metadata_backfill(scope=req.scope)
        except JobConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @application.post("/api/system/backfill-metadata/cancel")
    def system_backfill_cancel() -> dict[str, Any]:
        """Cancel an in-flight metadata backfill job cooperatively."""

        return jobs.cancel_metadata_backfill()

    @application.post("/api/system/maintenance/optimize")
    def system_optimize_database() -> dict[str, Any]:
        """Run non-destructive SQLite PRAGMA optimize and WAL checkpoint."""

        conn = connect_catalog(resolved_catalog_db)
        try:
            initialize_catalog(conn)
            conn.execute("PRAGMA optimize")
            ckpt = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            journal = str(conn.execute("PRAGMA journal_mode").fetchone()[0])
            size_bytes = (
                resolved_catalog_db.stat().st_size
                if resolved_catalog_db.is_file()
                else 0
            )
            return {
                "optimized": True,
                "journal_mode": journal,
                "checkpoint": list(ckpt) if ckpt is not None else None,
                "database_size_bytes": size_bytes,
            }
        finally:
            conn.close()

    @application.get("/api/system/update")
    def system_update_status(
        refresh: bool = Query(default=False),
    ) -> dict[str, Any]:
        """Return cached or freshly checked release and host-update status."""

        return updater.check(force=refresh)

    @application.post("/api/system/update/check")
    def system_update_check() -> dict[str, Any]:
        """Force a live check against GitHub Releases for a newer version."""

        return updater.check(force=True)

    @application.post("/api/system/update/request")
    def system_update_request(
        payload: UpdateTriggerRequest | None = None,
    ) -> dict[str, Any]:
        """Request a host-side Docker container update via opt-in trigger file."""

        req = payload or UpdateTriggerRequest()
        try:
            return updater.request_update(target_version=req.target_version)
        except UpdateTriggerDisabledError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except UpdateAlreadyPendingError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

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
