"""Background job coordinator for read-only folder estimation and scanning."""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .analysis import AnalysisCancelledError, run_analysis
from .catalog import connect_catalog, initialize_catalog
from .database import connect
from .metadata import MetadataBackfillCancelledError, backfill_catalog_metadata
from .scanner_v2 import Phase2ScanCancelledError, scan_catalog
from .sources import (
    EstimateCancelledError,
    FilesystemSourceConnector,
    SourceConnector,
    SourceError,
    normalize_relative_path,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _RateTracker:
    """Sliding-window throughput & ETA estimator that resets automatically per phase."""

    def __init__(self, window_seconds: float = 30.0) -> None:
        self._window = window_seconds
        self._phase: str | None = None
        self._samples: deque[tuple[float, int]] = deque()

    def update(
        self,
        *,
        phase: str | None,
        processed: int,
        total: int,
    ) -> tuple[float | None, float | None, int | None]:
        """Return (progress_percent, items_per_second, eta_seconds)."""

        now = time.monotonic()
        if phase != self._phase:
            self._phase = phase
            self._samples.clear()

        if not self._samples or (now - self._samples[-1][0] >= 0.25) or processed != self._samples[-1][1]:
            self._samples.append((now, processed))
        while len(self._samples) > 2 and (now - self._samples[0][0]) > self._window:
            self._samples.popleft()

        progress_pct: float | None = None
        if total > 0:
            progress_pct = round(min(100.0, max(0.0, (processed / total) * 100.0)), 1)

        rate: float | None = None
        eta_seconds: int | None = None
        if len(self._samples) >= 2:
            t0, c0 = self._samples[0]
            t1, c1 = self._samples[-1]
            dt = t1 - t0
            dc = c1 - c0
            if dt >= 0.5 and dc > 0:
                rate = round(dc / dt, 1)
                if total > 0 and processed <= total:
                    eta_seconds = int(round((total - processed) / (dc / dt)))

        return progress_pct, rate, eta_seconds


ESTIMATE_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS folder_estimate_cache (
    rel_path        TEXT PRIMARY KEY,
    include_hidden  INTEGER NOT NULL DEFAULT 0,
    completed_at    TEXT NOT NULL,
    result_json     TEXT NOT NULL
);
"""


class JobConflictError(Exception):
    """Raised when attempting to start a job while one of the same type is running."""


class BackgroundJobManager:
    """Thread-safe manager for single-flight estimate and scan background jobs."""

    def __init__(
        self,
        *,
        database_path: Path,
        source_connector: SourceConnector,
        catalog_database_path: Path | None = None,
    ) -> None:
        self.database_path = database_path
        self.catalog_database_path = (
            catalog_database_path
            if catalog_database_path is not None
            else database_path.parent / "catalog.db"
        )
        self.source_connector = source_connector

        self._lock = threading.Lock()

        self._estimate_cancel = threading.Event()
        self._estimate_state: dict[str, Any] = {
            "status": "idle",
            "rel_path": "",
            "include_hidden": False,
            "folders_visited": 0,
            "files_counted": 0,
            "total_bytes": 0,
            "current_folder": None,
            "started_at": None,
            "completed_at": None,
            "error": None,
            "result": None,
        }

        self._scan_cancel = threading.Event()
        self._scan_state: dict[str, Any] = {
            "status": "idle",
            "rel_path": "",
            "source_name": None,
            "scan_session_id": None,
            "files_processed": 0,
            "files_total": 0,
            "phase_processed": 0,
            "phase_total": 0,
            "progress_percent": None,
            "items_per_second": None,
            "eta_seconds": None,
            "bytes_hashed": 0,
            "current_file": None,
            "phase": None,
            "phase_detail": None,
            "started_at": None,
            "completed_at": None,
            "error": None,
        }

        self._analysis_cancel = threading.Event()
        self._analysis_state: dict[str, Any] = {
            "status": "idle",
            "phase": None,
            "phase_detail": None,
            "photos_processed": 0,
            "total_photos": 0,
            "progress_percent": None,
            "items_per_second": None,
            "eta_seconds": None,
            "current_photo": None,
            "started_at": None,
            "completed_at": None,
            "error": None,
            "result": None,
        }

        self._backfill_cancel = threading.Event()
        self._backfill_state: dict[str, Any] = {
            "status": "idle",
            "scope": "missing_or_heif",
            "phase": None,
            "phase_detail": None,
            "files_processed": 0,
            "total_files": 0,
            "progress_percent": None,
            "items_per_second": None,
            "eta_seconds": None,
            "current_file": None,
            "observations_added": 0,
            "gps_gained": 0,
            "started_at": None,
            "completed_at": None,
            "error": None,
            "result": None,
        }

    def _save_estimate_cache(
        self,
        *,
        rel_path: str,
        include_hidden: bool,
        completed_at: str,
        result: dict[str, Any],
    ) -> None:
        connection = connect(self.database_path)
        try:
            connection.executescript(ESTIMATE_CACHE_SCHEMA)
            connection.execute(
                """
                INSERT INTO folder_estimate_cache (
                    rel_path,
                    include_hidden,
                    completed_at,
                    result_json
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    include_hidden = excluded.include_hidden,
                    completed_at = excluded.completed_at,
                    result_json = excluded.result_json
                """,
                (
                    rel_path,
                    1 if include_hidden else 0,
                    completed_at,
                    json.dumps(result),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def _load_estimate_cache(self, rel_path: str) -> dict[str, Any] | None:
        if not self.database_path.exists():
            return None

        connection = connect(self.database_path)
        try:
            connection.executescript(ESTIMATE_CACHE_SCHEMA)
            row = connection.execute(
                """
                SELECT rel_path, include_hidden, completed_at, result_json
                FROM folder_estimate_cache
                WHERE rel_path = ?
                """,
                (rel_path,),
            ).fetchone()
            if row is None:
                return None

            result = json.loads(row["result_json"])
            return {
                "status": "completed",
                "rel_path": row["rel_path"],
                "include_hidden": bool(row["include_hidden"]),
                "folders_visited": int(result.get("total_folders", 0)),
                "files_counted": int(result.get("total_files", 0)),
                "total_bytes": int(result.get("total_bytes", 0)),
                "current_folder": None,
                "started_at": None,
                "completed_at": row["completed_at"],
                "error": None,
                "result": result,
            }
        except Exception:
            return None
        finally:
            connection.close()

    # ------------------------------------------------------------------
    # Metadata-only tree estimate job
    # ------------------------------------------------------------------
    def get_estimate_status(self, rel_path: str | None = None) -> dict[str, Any]:
        with self._lock:
            current = dict(self._estimate_state)

        if current["status"] == "running":
            return current

        target_path = (
            normalize_relative_path(rel_path)
            if rel_path is not None
            else current["rel_path"]
        )

        if (
            current["status"] == "completed"
            and current["result"] is not None
            and current["rel_path"] == target_path
        ):
            return current

        cached = self._load_estimate_cache(target_path)
        if cached is not None:
            return cached

        return current

    def start_estimate(
        self,
        *,
        rel_path: str = "",
        include_hidden: bool = False,
    ) -> dict[str, Any]:
        normalized = normalize_relative_path(rel_path)

        with self._lock:
            if self._estimate_state["status"] == "running":
                raise JobConflictError("A folder estimate is already running.")

            self._estimate_cancel = threading.Event()
            cancel_event = self._estimate_cancel
            self._estimate_state = {
                "status": "running",
                "rel_path": normalized,
                "include_hidden": include_hidden,
                "folders_visited": 0,
                "files_counted": 0,
                "total_bytes": 0,
                "current_folder": normalized or "/",
                "started_at": _utc_now(),
                "completed_at": None,
                "error": None,
                "result": None,
            }
            snapshot = dict(self._estimate_state)

        def on_progress(progress: dict[str, Any]) -> None:
            with self._lock:
                self._estimate_state["folders_visited"] = progress["folders_visited"]
                self._estimate_state["files_counted"] = progress["files_counted"]
                self._estimate_state["total_bytes"] = progress["total_bytes"]
                self._estimate_state["current_folder"] = progress["current_folder"]

        def worker() -> None:
            try:
                estimate = self.source_connector.estimate_tree(
                    normalized,
                    include_hidden=include_hidden,
                    progress_callback=on_progress,
                    cancel_event=cancel_event,
                )
                completed_at = _utc_now()
                result_dict = estimate.to_dict()
                try:
                    self._save_estimate_cache(
                        rel_path=normalized,
                        include_hidden=include_hidden,
                        completed_at=completed_at,
                        result=result_dict,
                    )
                except Exception:
                    pass
                with self._lock:
                    self._estimate_state["status"] = "completed"
                    self._estimate_state["folders_visited"] = estimate.total_folders
                    self._estimate_state["files_counted"] = estimate.total_files
                    self._estimate_state["total_bytes"] = estimate.total_bytes
                    self._estimate_state["current_folder"] = None
                    self._estimate_state["completed_at"] = completed_at
                    self._estimate_state["result"] = result_dict
            except EstimateCancelledError as exc:
                with self._lock:
                    self._estimate_state["status"] = "cancelled"
                    self._estimate_state["current_folder"] = None
                    self._estimate_state["completed_at"] = _utc_now()
                    self._estimate_state["error"] = str(exc)
            except Exception as exc:
                with self._lock:
                    self._estimate_state["status"] = "failed"
                    self._estimate_state["current_folder"] = None
                    self._estimate_state["completed_at"] = _utc_now()
                    self._estimate_state["error"] = str(exc)

        thread = threading.Thread(
            target=worker,
            name="bilder-estimate-worker",
            daemon=True,
        )
        thread.start()
        return snapshot

    def cancel_estimate(self) -> dict[str, Any]:
        with self._lock:
            if self._estimate_state["status"] == "running":
                self._estimate_cancel.set()
            return dict(self._estimate_state)

    # ------------------------------------------------------------------
    # Read-only content scan job
    # ------------------------------------------------------------------
    def get_scan_status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._scan_state)

    def start_scan(
        self,
        *,
        rel_path: str = "",
        source_name: str | None = None,
        include_hidden: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(self.source_connector, FilesystemSourceConnector):
            raise SourceError(
                "UI folder scanning requires a mounted filesystem source "
                "(set BILDER_SOURCE_TYPE=filesystem and BILDER_SOURCE_PATH)."
            )

        normalized, target_dir = self.source_connector.resolve_host_directory(rel_path)
        effective_name = (
            source_name.strip()
            if source_name and source_name.strip()
            else (
                f"{self.source_connector.name} ({normalized})"
                if normalized
                else self.source_connector.name
            )
        )

        with self._lock:
            if self._scan_state["status"] == "running":
                raise JobConflictError("A folder scan is already running.")

            self._scan_cancel = threading.Event()
            cancel_event = self._scan_cancel
            self._scan_state = {
                "status": "running",
                "rel_path": normalized,
                "source_name": effective_name,
                "scan_session_id": None,
                "files_processed": 0,
                "files_total": 0,
                "phase_processed": 0,
                "phase_total": 0,
                "progress_percent": None,
                "items_per_second": None,
                "eta_seconds": None,
                "bytes_hashed": 0,
                "current_file": None,
                "phase": "discovering",
                "phase_detail": "Discovering files…",
                "started_at": _utc_now(),
                "completed_at": None,
                "error": None,
            }
            snapshot = dict(self._scan_state)

        scan_rate = _RateTracker(window_seconds=30.0)

        def on_progress(progress: dict[str, Any]) -> None:
            phase = progress.get("phase")
            p_done = int(progress.get("phase_processed", progress.get("files_processed", 0)))
            p_tot = int(progress.get("phase_total", progress.get("files_total", 0)))
            pct, rate, eta = scan_rate.update(
                phase=phase, processed=p_done, total=p_tot
            )
            with self._lock:
                self._scan_state["scan_session_id"] = progress["scan_session_id"]
                self._scan_state["files_processed"] = progress["files_processed"]
                self._scan_state["files_total"] = progress.get("files_total", 0)
                self._scan_state["phase_processed"] = p_done
                self._scan_state["phase_total"] = p_tot
                self._scan_state["progress_percent"] = pct
                self._scan_state["items_per_second"] = rate
                self._scan_state["eta_seconds"] = eta
                self._scan_state["bytes_hashed"] = progress["bytes_hashed"]
                self._scan_state["current_file"] = progress["current_file"]
                self._scan_state["phase"] = phase
                self._scan_state["phase_detail"] = progress.get("phase_detail")

        def worker() -> None:
            try:
                summary = scan_catalog(
                    database_path=self.catalog_database_path,
                    source_path=target_dir,
                    label=effective_name,
                    include_hidden=include_hidden,
                    progress_callback=on_progress,
                    cancel_event=cancel_event,
                )
                with self._lock:
                    self._scan_state["status"] = summary.status
                    self._scan_state["scan_session_id"] = summary.scan_run_id
                    self._scan_state["current_file"] = None
                    self._scan_state["phase"] = None
                    self._scan_state["phase_detail"] = None
                    self._scan_state["progress_percent"] = 100.0
                    self._scan_state["eta_seconds"] = 0
                    self._scan_state["completed_at"] = _utc_now()
            except Phase2ScanCancelledError as exc:
                with self._lock:
                    self._scan_state["status"] = "cancelled"
                    self._scan_state["current_file"] = None
                    self._scan_state["phase"] = None
                    self._scan_state["phase_detail"] = None
                    self._scan_state["eta_seconds"] = None
                    self._scan_state["completed_at"] = _utc_now()
                    self._scan_state["error"] = str(exc)
            except Exception as exc:
                with self._lock:
                    self._scan_state["status"] = "failed"
                    self._scan_state["current_file"] = None
                    self._scan_state["phase"] = None
                    self._scan_state["phase_detail"] = None
                    self._scan_state["eta_seconds"] = None
                    self._scan_state["completed_at"] = _utc_now()
                    self._scan_state["error"] = str(exc)

        thread = threading.Thread(
            target=worker,
            name="bilder-scan-worker",
            daemon=True,
        )
        thread.start()
        return snapshot

    def cancel_scan(self) -> dict[str, Any]:
        with self._lock:
            if self._scan_state["status"] == "running":
                self._scan_cancel.set()
            return dict(self._scan_state)

    # ------------------------------------------------------------------
    # Phase 6 perceptual hashing, clustering & proposal generation job
    # ------------------------------------------------------------------
    def get_analysis_status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._analysis_state)

    def start_analysis(
        self,
        *,
        max_hamming: int = 10,
        burst_window_seconds: int = 10,
        event_window_hours: int = 3,
        recompute_signatures: bool = False,
        warm_thumbnails: bool = False,
        thumbnail_cache_dir: Path | None = None,
        year: str | None = None,
        path_prefix: str | None = None,
        workers: int = 2,
    ) -> dict[str, Any]:
        with self._lock:
            if self._analysis_state["status"] == "running":
                raise JobConflictError("An analysis job is already running.")

            self._analysis_cancel = threading.Event()
            cancel_event = self._analysis_cancel
            self._analysis_state = {
                "status": "running",
                "phase": "fingerprinting",
                "phase_detail": "Starting analysis…",
                "photos_processed": 0,
                "total_photos": 0,
                "progress_percent": None,
                "items_per_second": None,
                "eta_seconds": None,
                "current_photo": None,
                "started_at": _utc_now(),
                "completed_at": None,
                "error": None,
                "result": None,
            }
            snapshot = dict(self._analysis_state)

        analysis_rate = _RateTracker(window_seconds=30.0)

        def on_progress(progress: dict[str, Any]) -> None:
            phase = progress.get("phase")
            done = int(progress.get("photos_processed", 0))
            tot = int(progress.get("total_photos", 0))
            pct, rate, eta = analysis_rate.update(
                phase=phase, processed=done, total=tot
            )
            with self._lock:
                self._analysis_state["phase"] = phase
                self._analysis_state["phase_detail"] = progress.get("phase_detail")
                self._analysis_state["photos_processed"] = done
                self._analysis_state["total_photos"] = tot
                self._analysis_state["progress_percent"] = pct
                self._analysis_state["items_per_second"] = rate
                self._analysis_state["eta_seconds"] = eta
                self._analysis_state["current_photo"] = progress.get("current_photo")

        def worker() -> None:
            conn = connect_catalog(self.catalog_database_path)
            try:
                initialize_catalog(conn)
                result = run_analysis(
                    conn,
                    max_hamming=max_hamming,
                    burst_window_seconds=burst_window_seconds,
                    event_window_hours=event_window_hours,
                    recompute_signatures=recompute_signatures,
                    warm_thumbnails=warm_thumbnails,
                    thumbnail_cache_dir=thumbnail_cache_dir,
                    year=year,
                    path_prefix=path_prefix,
                    workers=workers,
                    progress_callback=on_progress,
                    cancel_event=cancel_event,
                )
                with self._lock:
                    self._analysis_state["status"] = "completed"
                    self._analysis_state["phase"] = None
                    self._analysis_state["phase_detail"] = None
                    self._analysis_state["current_photo"] = None
                    self._analysis_state["progress_percent"] = 100.0
                    self._analysis_state["eta_seconds"] = 0
                    self._analysis_state["completed_at"] = _utc_now()
                    self._analysis_state["result"] = result
            except AnalysisCancelledError as exc:
                with self._lock:
                    self._analysis_state["status"] = "cancelled"
                    self._analysis_state["phase"] = None
                    self._analysis_state["phase_detail"] = None
                    self._analysis_state["current_photo"] = None
                    self._analysis_state["eta_seconds"] = None
                    self._analysis_state["completed_at"] = _utc_now()
                    self._analysis_state["error"] = str(exc)
            except Exception as exc:
                with self._lock:
                    self._analysis_state["status"] = "failed"
                    self._analysis_state["phase"] = None
                    self._analysis_state["phase_detail"] = None
                    self._analysis_state["current_photo"] = None
                    self._analysis_state["eta_seconds"] = None
                    self._analysis_state["completed_at"] = _utc_now()
                    self._analysis_state["error"] = str(exc)
            finally:
                conn.close()

        thread = threading.Thread(
            target=worker,
            name="bilder-analysis-worker",
            daemon=True,
        )
        thread.start()
        return snapshot

    def cancel_analysis(self) -> dict[str, Any]:
        with self._lock:
            if self._analysis_state["status"] == "running":
                self._analysis_cancel.set()
            return dict(self._analysis_state)

    # ------------------------------------------------------------------
    # Header-only Metadata Backfill job (HEIC/HEIF/CR3/XMP without re-hash)
    # ------------------------------------------------------------------
    def get_backfill_status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._backfill_state)

    def start_metadata_backfill(
        self,
        *,
        scope: str = "missing_or_heif",
    ) -> dict[str, Any]:
        with self._lock:
            if self._backfill_state["status"] == "running":
                raise JobConflictError("A metadata backfill job is already running.")

            self._backfill_cancel = threading.Event()
            cancel_event = self._backfill_cancel
            self._backfill_state = {
                "status": "running",
                "scope": scope,
                "phase": "backfilling",
                "phase_detail": "Scanning catalogue for header backfill candidates…",
                "files_processed": 0,
                "total_files": 0,
                "progress_percent": None,
                "items_per_second": None,
                "eta_seconds": None,
                "current_file": None,
                "observations_added": 0,
                "gps_gained": 0,
                "started_at": _utc_now(),
                "completed_at": None,
                "error": None,
                "result": None,
            }
            snapshot = dict(self._backfill_state)

        rate_tracker = _RateTracker(window_seconds=20.0)

        def on_progress(progress: dict[str, Any]) -> None:
            done = int(progress.get("files_processed", 0))
            tot = int(progress.get("total_files", 0))
            pct, rate, eta = rate_tracker.update(
                phase="backfilling", processed=done, total=tot
            )
            with self._lock:
                self._backfill_state["phase_detail"] = progress.get("phase_detail")
                self._backfill_state["files_processed"] = done
                self._backfill_state["total_files"] = tot
                self._backfill_state["progress_percent"] = pct
                self._backfill_state["items_per_second"] = rate
                self._backfill_state["eta_seconds"] = eta
                self._backfill_state["current_file"] = progress.get("current_file")
                self._backfill_state["observations_added"] = int(
                    progress.get("observations_added", 0)
                )
                self._backfill_state["gps_gained"] = int(
                    progress.get("gps_gained", 0)
                )

        def worker() -> None:
            conn = connect_catalog(self.catalog_database_path)
            try:
                initialize_catalog(conn)
                result = backfill_catalog_metadata(
                    conn,
                    scope=scope,
                    progress_callback=on_progress,
                    cancel_event=cancel_event,
                )
                with self._lock:
                    self._backfill_state["status"] = "completed"
                    self._backfill_state["phase"] = None
                    self._backfill_state["phase_detail"] = None
                    self._backfill_state["current_file"] = None
                    self._backfill_state["files_processed"] = result["files_processed"]
                    self._backfill_state["total_files"] = result["total_candidates"]
                    self._backfill_state["observations_added"] = result["observations_added"]
                    self._backfill_state["gps_gained"] = result["gps_gained"]
                    self._backfill_state["progress_percent"] = 100.0
                    self._backfill_state["eta_seconds"] = 0
                    self._backfill_state["completed_at"] = _utc_now()
                    self._backfill_state["result"] = result
            except MetadataBackfillCancelledError as exc:
                with self._lock:
                    self._backfill_state["status"] = "cancelled"
                    self._backfill_state["phase"] = None
                    self._backfill_state["phase_detail"] = None
                    self._backfill_state["current_file"] = None
                    self._backfill_state["eta_seconds"] = None
                    self._backfill_state["completed_at"] = _utc_now()
                    self._backfill_state["error"] = str(exc)
            except Exception as exc:
                with self._lock:
                    self._backfill_state["status"] = "failed"
                    self._backfill_state["phase"] = None
                    self._backfill_state["phase_detail"] = None
                    self._backfill_state["current_file"] = None
                    self._backfill_state["eta_seconds"] = None
                    self._backfill_state["completed_at"] = _utc_now()
                    self._backfill_state["error"] = str(exc)
            finally:
                conn.close()

        thread = threading.Thread(
            target=worker,
            name="bilder-backfill-worker",
            daemon=True,
        )
        thread.start()
        return snapshot

    def cancel_metadata_backfill(self) -> dict[str, Any]:
        with self._lock:
            if self._backfill_state["status"] == "running":
                self._backfill_cancel.set()
            return dict(self._backfill_state)
