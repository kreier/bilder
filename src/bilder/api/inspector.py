"""FastAPI router for the read-only Phase 2B Data Inspector."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from .. import __version__
from ..catalog import connect_catalog, initialize_catalog
from ..database import connect as connect_phase1, count_rows
from ..inspector import (
    InspectorNotFoundError,
    InspectorValidationError,
    connect_readonly,
    get_configuration_view,
    get_dashboard,
    get_file_detail,
    get_file_version_detail,
    get_finding_detail,
    get_photo_detail,
    get_scan_root_detail,
    get_scan_run_detail,
    is_phase2_database,
    list_file_versions,
    list_files,
    list_findings,
    list_photos,
    list_scan_events,
    list_scan_roots,
    list_scan_runs,
)
from ..synthetic import generate_synthetic_catalog


def _inspect_phase1_summary(database_path: Path) -> dict[str, Any] | None:
    """Return read-only Phase 1 table counts if database_path is a Phase 1 DB."""

    if not database_path.is_file() or is_phase2_database(database_path):
        return None

    try:
        conn = connect_phase1(database_path)
    except (OSError, sqlite3.Error):
        return None

    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        phase1_tables = {
            "source",
            "scan_session",
            "file_version",
            "source_copy",
            "file_observation",
        }
        if not phase1_tables.issubset(tables):
            return None

        return {
            "path": str(database_path),
            "counts": {
                "sources": count_rows(conn, "source"),
                "scan_sessions": count_rows(conn, "scan_session"),
                "file_versions": count_rows(conn, "file_version"),
                "source_copies": count_rows(conn, "source_copy"),
                "file_observations": count_rows(conn, "file_observation"),
            },
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def create_inspector_router(
    *,
    database_path: Path,
    catalog_database_path: Path | None = None,
    synthetic_database_path: Path | None = None,
) -> APIRouter:
    """Build the read-only /api/inspector FastAPI router."""

    router = APIRouter(prefix="/api/inspector", tags=["inspector"])
    catalog_lock = threading.Lock()
    synth_lock = threading.Lock()
    synth_path = (
        synthetic_database_path
        if synthetic_database_path is not None
        else Path(tempfile.gettempdir()) / f"bilder-phase2-synthetic-{__version__}.db"
    )

    def _resolve_configured_catalog() -> Path | None:
        if catalog_database_path is not None:
            if not is_phase2_database(catalog_database_path):
                with catalog_lock:
                    if not is_phase2_database(catalog_database_path):
                        conn = connect_catalog(catalog_database_path)
                        try:
                            initialize_catalog(conn)
                        finally:
                            conn.close()
            return catalog_database_path
        if is_phase2_database(database_path):
            return database_path
        return None

    def _ensure_synthetic_db() -> Path:
        if is_phase2_database(synth_path):
            return synth_path
        with synth_lock:
            if is_phase2_database(synth_path):
                return synth_path
            synth_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = synth_path.with_suffix(".tmp.db")
            generate_synthetic_catalog(tmp_path, overwrite=True)
            os.replace(tmp_path, synth_path)
            return synth_path

    def _open_dataset(dataset: str) -> tuple[str, Path, sqlite3.Connection]:
        normalized = (dataset or "auto").strip().lower()
        if normalized not in {"auto", "catalog", "synthetic"}:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown inspector dataset: {dataset}. Use 'auto', 'catalog', or 'synthetic'.",
            )

        configured = _resolve_configured_catalog()
        if normalized == "catalog":
            if configured is None:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        "No Phase 2 SQLite catalogue is configured yet. "
                        "Set BILDER_CATALOG_DATABASE to a Phase 2 database or inspect dataset='synthetic'."
                    ),
                )
            return "catalog", configured, connect_readonly(configured)

        if normalized == "auto" and configured is not None:
            return "catalog", configured, connect_readonly(configured)

        target = _ensure_synthetic_db()
        return "synthetic", target, connect_readonly(target)

    def _run_query(dataset: str, fn: Any) -> dict[str, Any]:
        active_dataset, target_path, conn = _open_dataset(dataset)
        try:
            payload = fn(conn)
        except InspectorNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InspectorValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

        size_bytes = target_path.stat().st_size if target_path.is_file() else None
        return {
            "dataset": active_dataset,
            "database": (
                "11-Scenario Synthetic Validation Catalogue (read-only)"
                if active_dataset == "synthetic"
                else str(target_path)
            ),
            "database_size_bytes": size_bytes,
            **payload,
        }

    @router.get("/meta")
    def inspector_meta() -> dict[str, Any]:
        configured = _resolve_configured_catalog()
        default_dataset = "catalog" if configured is not None else "synthetic"
        phase1_info = _inspect_phase1_summary(database_path)
        catalog_size = (
            configured.stat().st_size
            if configured is not None and configured.is_file()
            else None
        )
        synthetic_size = (
            synthetic_database_path.stat().st_size
            if synthetic_database_path is not None
            and synthetic_database_path.is_file()
            else None
        )
        enable_synthetic_demo = (
            os.environ.get("BILDER_ENABLE_SYNTHETIC_DEMO", "").strip().lower()
            in {"1", "true", "yes", "on"}
        )

        datasets: list[dict[str, Any]] = []
        if configured is not None:
            datasets.append(
                {
                    "id": "catalog",
                    "label": "Live Catalogue",
                    "description": (
                        f"Clean ADR 0001 SQLite catalogue ({configured}) populated by your scans."
                    ),
                    "available": True,
                    "path": str(configured),
                    "size_bytes": catalog_size,
                }
            )
        if configured is None or enable_synthetic_demo:
            datasets.append(
                {
                    "id": "synthetic",
                    "label": "Synthetic Test Fixture (11 Scenarios — Demo)",
                    "description": (
                        "Built-in synthetic demo dataset (test scenarios "
                        "from docs/test-scenarios.md — not your real photos)."
                    ),
                    "available": True,
                    "path": "built-in synthetic fixture",
                    "size_bytes": synthetic_size,
                }
            )

        return {
            "read_only": True,
            "schema": "ADR 0001 (Phase 2)",
            "default_dataset": default_dataset,
            "datasets": datasets,
            "phase1_database": phase1_info,
        }

    @router.get("/dashboard")
    def inspector_dashboard(
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(dataset, get_dashboard)

    @router.get("/photos")
    def inspector_photos(
        dataset: str = Query(default="auto"),
        status: str | None = Query(default=None),
        search: str | None = Query(default=None),
        camera: str | None = Query(default=None),
        has_gps: bool | None = Query(default=None),
        has_conflicts: bool | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run_query(
            dataset,
            lambda conn: list_photos(
                conn,
                status=status,
                search=search,
                camera=camera,
                has_gps=has_gps,
                has_conflicts=has_conflicts,
                limit=limit,
                offset=offset,
            ),
        )

    @router.get("/photos/{photo_id}")
    def inspector_photo_detail(
        photo_id: int,
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(dataset, lambda conn: get_photo_detail(conn, photo_id))

    @router.get("/files")
    def inspector_files(
        dataset: str = Query(default="auto"),
        state: str | None = Query(default=None),
        scan_root_id: int | None = Query(default=None),
        search: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run_query(
            dataset,
            lambda conn: list_files(
                conn,
                state=state,
                scan_root_id=scan_root_id,
                search=search,
                limit=limit,
                offset=offset,
            ),
        )

    @router.get("/files/{file_id}")
    def inspector_file_detail(
        file_id: int,
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(dataset, lambda conn: get_file_detail(conn, file_id))

    @router.get("/file-versions")
    def inspector_file_versions(
        dataset: str = Query(default="auto"),
        sha256: str | None = Query(default=None),
        search: str | None = Query(default=None),
        duplicates_only: bool = Query(default=False),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run_query(
            dataset,
            lambda conn: list_file_versions(
                conn,
                sha256=sha256,
                search=search,
                duplicates_only=duplicates_only,
                limit=limit,
                offset=offset,
            ),
        )

    @router.get("/file-versions/{version_id}")
    def inspector_file_version_detail(
        version_id: int,
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(
            dataset, lambda conn: get_file_version_detail(conn, version_id)
        )

    @router.get("/findings")
    def inspector_findings(
        dataset: str = Query(default="auto"),
        state: str | None = Query(default=None),
        classification: str | None = Query(default=None),
        scan_root_id: int | None = Query(default=None),
        search: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run_query(
            dataset,
            lambda conn: list_findings(
                conn,
                state=state,
                classification=classification,
                scan_root_id=scan_root_id,
                search=search,
                limit=limit,
                offset=offset,
            ),
        )

    @router.get("/findings/{finding_id}")
    def inspector_finding_detail(
        finding_id: int,
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(dataset, lambda conn: get_finding_detail(conn, finding_id))

    @router.get("/scan-roots")
    def inspector_scan_roots(
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(dataset, list_scan_roots)

    @router.get("/scan-roots/{root_id}")
    def inspector_scan_root_detail(
        root_id: int,
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(dataset, lambda conn: get_scan_root_detail(conn, root_id))

    @router.get("/scan-runs")
    def inspector_scan_runs(
        dataset: str = Query(default="auto"),
        status: str | None = Query(default=None),
        scan_root_id: int | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run_query(
            dataset,
            lambda conn: list_scan_runs(
                conn,
                status=status,
                scan_root_id=scan_root_id,
                limit=limit,
                offset=offset,
            ),
        )

    @router.get("/scan-runs/{run_id}")
    def inspector_scan_run_detail(
        run_id: int,
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(dataset, lambda conn: get_scan_run_detail(conn, run_id))

    @router.get("/events")
    def inspector_events(
        dataset: str = Query(default="auto"),
        scan_run_id: int | None = Query(default=None),
        scan_root_id: int | None = Query(default=None),
        event_type: str | None = Query(default=None),
        entity_type: str | None = Query(default=None),
        search: str | None = Query(default=None),
        since: str | None = Query(default=None),
        until: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run_query(
            dataset,
            lambda conn: list_scan_events(
                conn,
                scan_run_id=scan_run_id,
                scan_root_id=scan_root_id,
                event_type=event_type,
                entity_type=entity_type,
                search=search,
                since=since,
                until=until,
                limit=limit,
                offset=offset,
            ),
        )

    @router.get("/configuration")
    def inspector_configuration(
        dataset: str = Query(default="auto"),
    ) -> dict[str, Any]:
        return _run_query(dataset, get_configuration_view)

    return router
