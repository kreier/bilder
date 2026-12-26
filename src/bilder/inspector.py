"""Read-only Phase 2B Data Inspector query layer for ADR 0001 SQLite catalogues.

Provides structured, read-only database inspection across all Phase 2 entities
(Photo, File, FileVersion, PhotoDerivation, Finding, ScanRoot, ScanRun,
ScanEvent, Configuration) without duplicating domain logic or mutating data.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .catalog import (
    VALID_FILE_STATES,
    VALID_FINDING_STATES,
    VALID_PHOTO_STATUSES,
    VALID_SCAN_RUN_STATUSES,
    catalog_counts,
    compute_config_hash,
    has_phase2_schema,
    has_phase3_schema,
)


class InspectorError(Exception):
    """Base error raised by the Phase 2B Data Inspector."""


class InspectorNotFoundError(InspectorError):
    """Raised when a requested catalogue entity does not exist."""


class InspectorValidationError(InspectorError):
    """Raised when an invalid filter or parameter is provided."""


def connect_readonly(database_path: str | Path) -> sqlite3.Connection:
    """Open an existing SQLite catalogue strictly in read-only mode."""

    resolved = Path(database_path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Catalogue database not found: {resolved}")

    uri_path = quote(resolved.as_posix(), safe="/:")
    connection = sqlite3.connect(f"file:{uri_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def is_phase2_database(database_path: str | Path) -> bool:
    """Return True if database_path exists and implements the Phase 2 schema."""

    resolved = Path(database_path).expanduser()
    if not resolved.is_file():
        return False

    try:
        conn = connect_readonly(resolved)
    except (OSError, sqlite3.Error):
        return False

    try:
        return has_phase2_schema(conn)
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _parse_json(raw: str | None) -> Any:
    if raw is None or raw == "":
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _duration_seconds(
    started_at: str | None,
    completed_at: str | None,
) -> float | None:
    if not started_at or not completed_at:
        return None
    try:
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        end = datetime.fromisoformat(completed_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0.0, round((end - start).total_seconds(), 3))


def _parse_numeric_id_query(search: str | None) -> int | None:
    if not search:
        return None
    cleaned = search.strip()
    if cleaned.startswith("#"):
        cleaned = cleaned[1:].strip()
    if cleaned.isdigit():
        return int(cleaned)
    return None


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "scan_run_id": int(row["scan_run_id"]),
        "scan_root_id": int(row["scan_root_id"]),
        "scan_root_label": row["scan_root_label"],
        "scan_root_path": row["scan_root_path"],
        "scan_run_status": row["scan_run_status"],
        "event_type": row["event_type"],
        "entity_type": row["entity_type"],
        "entity_id": int(row["entity_id"]) if row["entity_id"] is not None else None,
        "rel_path": row["rel_path"],
        "occurred_at": row["occurred_at"],
        "details": _parse_json(row["details_json"]),
    }


def _hash_stats_by_sha256(
    connection: sqlite3.Connection,
) -> dict[str, dict[str, int]]:
    rows = connection.execute(
        """
        SELECT
            fv.sha256,
            COUNT(DISTINCT fv.file_id) AS file_count,
            COUNT(DISTINCT f.photo_id) AS photo_count
        FROM file_version fv
        JOIN file f ON f.id = fv.file_id
        GROUP BY fv.sha256
        """
    ).fetchall()
    return {
        str(r["sha256"]): {
            "file_count": int(r["file_count"]),
            "photo_count": int(r["photo_count"]),
        }
        for r in rows
    }


# ---------------------------------------------------------------------------
# 1. Dashboard
# ---------------------------------------------------------------------------


def get_dashboard(connection: sqlite3.Connection) -> dict[str, Any]:
    """Return high-level Phase 2B catalogue health, latest run, anomalies, and recent events."""

    counts = catalog_counts(connection)

    latest_run_row = connection.execute(
        """
        SELECT
            sr.id,
            sr.scan_root_id,
            r.path AS scan_root_path,
            r.label AS scan_root_label,
            sr.status,
            sr.scanner_version,
            sr.config_hash,
            sr.started_at,
            sr.completed_at,
            sr.summary_json
        FROM scan_run sr
        JOIN scan_root r ON r.id = sr.scan_root_id
        ORDER BY sr.started_at DESC, sr.id DESC
        LIMIT 1
        """
    ).fetchone()

    latest_scan_run = None
    if latest_run_row is not None:
        latest_scan_run = {
            "id": int(latest_run_row["id"]),
            "scan_root_id": int(latest_run_row["scan_root_id"]),
            "scan_root_path": latest_run_row["scan_root_path"],
            "scan_root_label": latest_run_row["scan_root_label"],
            "status": latest_run_row["status"],
            "scanner_version": latest_run_row["scanner_version"],
            "config_hash": latest_run_row["config_hash"],
            "started_at": latest_run_row["started_at"],
            "completed_at": latest_run_row["completed_at"],
            "duration_seconds": _duration_seconds(
                latest_run_row["started_at"], latest_run_row["completed_at"]
            ),
            "summary": _parse_json(latest_run_row["summary_json"]),
        }

    recent_event_rows = connection.execute(
        """
        SELECT
            e.id,
            e.scan_run_id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status AS scan_run_status,
            e.event_type,
            e.entity_type,
            e.entity_id,
            e.rel_path,
            e.occurred_at,
            e.details_json
        FROM scan_event e
        JOIN scan_run sr ON sr.id = e.scan_run_id
        JOIN scan_root r ON r.id = sr.scan_root_id
        ORDER BY e.occurred_at DESC, e.id DESC
        LIMIT 15
        """
    ).fetchall()

    hash_stats = _hash_stats_by_sha256(connection)
    duplicate_hashes = sum(
        1 for stats in hash_stats.values() if stats["file_count"] > 1 and stats["photo_count"] == 1
    )
    hash_conflicts = sum(
        1 for stats in hash_stats.values() if stats["photo_count"] > 1
    )

    # Identify photos with >1 file representation (duplicates or RAW+JPEG companions)
    multi_file_photos = int(
        connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM (
                SELECT photo_id
                FROM file
                GROUP BY photo_id
                HAVING COUNT(*) > 1
            )
            """
        ).fetchone()["count"]
    )

    # Identify files with version history (>1 observed FileVersion)
    multi_version_files = int(
        connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM (
                SELECT file_id
                FROM file_version
                GROUP BY file_id
                HAVING COUNT(*) > 1
            )
            """
        ).fetchone()["count"]
    )

    return {
        "counts": counts,
        "latest_scan_run": latest_scan_run,
        "recent_events": [_row_to_event(r) for r in recent_event_rows],
        "highlights": {
            "missing_photos": counts["photos"]["missing"],
            "missing_files": counts["files"]["missing"],
            "unclassified_findings": counts["findings"]["current"],
            "failed_scan_runs": counts["scan_runs"]["failed"],
            "duplicate_hashes": duplicate_hashes,
            "hash_conflicts": hash_conflicts,
            "multi_file_photos": multi_file_photos,
            "multi_version_files": multi_version_files,
            "photos_with_metadata": counts["metadata"]["photos_with_metadata"],
            "photos_with_gps": counts["metadata"]["photos_with_gps"],
            "metadata_conflicts": counts["metadata"]["photos_with_conflicts"],
            "metadata_observations": counts["metadata"]["observations"],
        },
    }


# ---------------------------------------------------------------------------
# 2. Photos
# ---------------------------------------------------------------------------


def list_photos(
    connection: sqlite3.Connection,
    *,
    status: str | None = None,
    search: str | None = None,
    camera: str | None = None,
    has_gps: bool | None = None,
    has_conflicts: bool | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List logical Photos with file/derivation/conflict and canonical metadata summaries."""

    if status is not None and status != "" and status not in VALID_PHOTO_STATUSES:
        raise InspectorValidationError(f"Invalid photo status filter: {status}")

    phase3 = has_phase3_schema(connection)
    meta_join = "LEFT JOIN photo_metadata pm ON pm.photo_id = p.id" if phase3 else ""

    where_clauses: list[str] = []
    params: list[Any] = []

    if status:
        where_clauses.append("p.status = ?")
        params.append(status)

    if phase3:
        if camera and camera.strip():
            where_clauses.append("pm.camera_model = ?")
            params.append(camera.strip())
        if has_gps is True:
            where_clauses.append("pm.has_gps = 1")
        elif has_gps is False:
            where_clauses.append("COALESCE(pm.has_gps, 0) = 0")
        if has_conflicts is True:
            where_clauses.append("pm.has_conflicts = 1")

    if search and search.strip():
        needle = search.strip()
        like = f"%{needle}%"
        numeric_id = _parse_numeric_id_query(needle)
        meta_search = (
            "OR COALESCE(pm.camera_make, '') LIKE ? "
            "OR COALESCE(pm.camera_model, '') LIKE ? "
            "OR COALESCE(pm.lens_model, '') LIKE ? "
            "OR COALESCE(pm.title, '') LIKE ? "
            "OR COALESCE(pm.description, '') LIKE ? "
            "OR COALESCE(pm.keywords_json, '') LIKE ?"
            if phase3
            else ""
        )
        if numeric_id is not None:
            where_clauses.append(
                f"""(
                    p.id = ?
                    OR EXISTS (
                        SELECT 1 FROM file f
                        WHERE f.photo_id = p.id
                          AND (f.rel_path LIKE ? OR f.filename LIKE ?)
                    )
                    {meta_search}
                )"""
            )
            params.extend([numeric_id, like, like])
            if phase3:
                params.extend([like, like, like, like, like, like])
        else:
            where_clauses.append(
                f"""(
                    EXISTS (
                        SELECT 1 FROM file f
                        LEFT JOIN file_version fv ON fv.file_id = f.id
                        WHERE f.photo_id = p.id
                          AND (
                              f.rel_path LIKE ?
                              OR f.filename LIKE ?
                              OR fv.sha256 LIKE ?
                          )
                    )
                    {meta_search}
                )"""
            )
            params.extend([like, like, like])
            if phase3:
                params.extend([like, like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    total = int(
        connection.execute(
            f"SELECT COUNT(*) AS count FROM photo p {meta_join} {where_sql}",
            params,
        ).fetchone()["count"]
    )

    meta_select = (
        """,
            pm.captured_at,
            pm.width,
            pm.height,
            pm.camera_make,
            pm.camera_model,
            pm.title,
            pm.rating,
            COALESCE(pm.has_gps, 0) AS has_gps,
            COALESCE(pm.has_conflicts, 0) AS has_metadata_conflicts"""
        if phase3
        else ""
    )

    rows = connection.execute(
        f"""
        SELECT
            p.id,
            p.status,
            p.created_at,
            p.updated_at,
            (SELECT COUNT(*) FROM file f WHERE f.photo_id = p.id) AS file_count,
            (SELECT COUNT(*) FROM file f WHERE f.photo_id = p.id AND f.state = 'present') AS present_file_count,
            (SELECT COUNT(*) FROM file f WHERE f.photo_id = p.id AND f.state = 'missing') AS missing_file_count,
            (SELECT COUNT(*) FROM photo_derivation d WHERE d.derived_photo_id = p.id) AS source_count,
            (SELECT COUNT(*) FROM photo_derivation d WHERE d.source_photo_id = p.id) AS derivative_count,
            (
                SELECT f.rel_path
                FROM file f
                WHERE f.photo_id = p.id
                ORDER BY CASE WHEN f.state = 'present' THEN 0 ELSE 1 END, f.id ASC
                LIMIT 1
            ) AS primary_rel_path,
            (
                SELECT f.filename
                FROM file f
                WHERE f.photo_id = p.id
                ORDER BY CASE WHEN f.state = 'present' THEN 0 ELSE 1 END, f.id ASC
                LIMIT 1
            ) AS primary_filename
            {meta_select}
        FROM photo p
        {meta_join}
        {where_sql}
        ORDER BY p.id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    available_cameras: list[str] = []
    if phase3:
        cam_rows = connection.execute(
            """
            SELECT DISTINCT camera_model
            FROM photo_metadata
            WHERE camera_model IS NOT NULL AND camera_model != ''
            ORDER BY camera_model ASC
            """
        ).fetchall()
        available_cameras = [str(cr["camera_model"]) for cr in cam_rows]

    # Determine per-photo hash conflicts & duplicate hashes cleanly in one query
    photo_ids = [int(r["id"]) for r in rows]
    conflict_photos: set[int] = set()
    duplicate_photos: set[int] = set()
    if photo_ids:
        placeholders = ",".join("?" for _ in photo_ids)
        hash_rows = connection.execute(
            f"""
            SELECT
                f.photo_id,
                fv.sha256,
                COUNT(DISTINCT fv.file_id) AS photo_files_with_hash
            FROM file f
            JOIN file_version fv ON fv.file_id = f.id
            WHERE f.photo_id IN ({placeholders})
            GROUP BY f.photo_id, fv.sha256
            """,
            photo_ids,
        ).fetchall()
        global_stats = _hash_stats_by_sha256(connection)
        for hr in hash_rows:
            pid = int(hr["photo_id"])
            sha = str(hr["sha256"])
            if int(hr["photo_files_with_hash"]) > 1:
                duplicate_photos.add(pid)
            if global_stats.get(sha, {}).get("photo_count", 0) > 1:
                conflict_photos.add(pid)

    photos = [
        {
            "id": int(r["id"]),
            "status": r["status"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "file_count": int(r["file_count"]),
            "present_file_count": int(r["present_file_count"]),
            "missing_file_count": int(r["missing_file_count"]),
            "source_count": int(r["source_count"]),
            "derivative_count": int(r["derivative_count"]),
            "primary_rel_path": r["primary_rel_path"],
            "primary_filename": r["primary_filename"],
            "has_duplicates": int(r["id"]) in duplicate_photos,
            "has_hash_conflict": int(r["id"]) in conflict_photos,
            "captured_at": r["captured_at"] if phase3 else None,
            "width": r["width"] if phase3 else None,
            "height": r["height"] if phase3 else None,
            "camera_make": r["camera_make"] if phase3 else None,
            "camera_model": r["camera_model"] if phase3 else None,
            "title": r["title"] if phase3 else None,
            "rating": r["rating"] if phase3 else None,
            "has_gps": bool(r["has_gps"]) if phase3 else False,
            "has_metadata_conflicts": bool(r["has_metadata_conflicts"]) if phase3 else False,
        }
        for r in rows
    ]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "available_cameras": available_cameras,
        "photos": photos,
    }


def get_photo_detail(
    connection: sqlite3.Connection,
    photo_id: int,
) -> dict[str, Any]:
    """Return full provenance, backing files, derivations, conflicts, and events for a Photo."""

    photo_row = connection.execute(
        "SELECT id, status, created_at, updated_at FROM photo WHERE id = ?",
        (photo_id,),
    ).fetchone()
    if photo_row is None:
        raise InspectorNotFoundError(f"Photo #{photo_id} not found.")

    file_rows = connection.execute(
        """
        SELECT
            f.id,
            f.photo_id,
            f.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            f.rel_path,
            f.filename,
            f.state,
            f.created_at,
            f.updated_at,
            (SELECT COUNT(*) FROM file_version fv WHERE fv.file_id = f.id) AS version_count
        FROM file f
        JOIN scan_root r ON r.id = f.scan_root_id
        WHERE f.photo_id = ?
        ORDER BY f.id ASC
        """,
        (photo_id,),
    ).fetchall()

    files: list[dict[str, Any]] = []
    file_ids: list[int] = []
    version_ids: list[int] = []
    photo_sha256s: set[str] = set()

    for fr in file_rows:
        fid = int(fr["id"])
        file_ids.append(fid)
        ver_rows = connection.execute(
            """
            SELECT id, sha256, size_bytes, filesystem_mtime, observed_at
            FROM file_version
            WHERE file_id = ?
            ORDER BY id DESC
            """,
            (fid,),
        ).fetchall()
        for vr in ver_rows:
            version_ids.append(int(vr["id"]))
            photo_sha256s.add(str(vr["sha256"]))

        current_ver = None
        if ver_rows:
            latest = ver_rows[0]
            current_ver = {
                "id": int(latest["id"]),
                "sha256": latest["sha256"],
                "size_bytes": int(latest["size_bytes"]),
                "filesystem_mtime": latest["filesystem_mtime"],
                "observed_at": latest["observed_at"],
            }

        files.append(
            {
                "id": fid,
                "scan_root_id": int(fr["scan_root_id"]),
                "scan_root_label": fr["scan_root_label"],
                "scan_root_path": fr["scan_root_path"],
                "rel_path": fr["rel_path"],
                "filename": fr["filename"],
                "state": fr["state"],
                "created_at": fr["created_at"],
                "updated_at": fr["updated_at"],
                "version_count": int(fr["version_count"]),
                "current_version": current_ver,
            }
        )

    # Derivations: source Photos that produced this Photo
    source_rows = connection.execute(
        """
        SELECT
            d.id,
            d.source_photo_id AS photo_id,
            p.status AS photo_status,
            d.derivation_type,
            d.evidence_json,
            d.created_at,
            (
                SELECT f.rel_path FROM file f
                WHERE f.photo_id = p.id
                ORDER BY f.id ASC LIMIT 1
            ) AS primary_rel_path
        FROM photo_derivation d
        JOIN photo p ON p.id = d.source_photo_id
        WHERE d.derived_photo_id = ?
        ORDER BY d.id ASC
        """,
        (photo_id,),
    ).fetchall()

    # Derivations: derived Photos created from this Photo
    derived_rows = connection.execute(
        """
        SELECT
            d.id,
            d.derived_photo_id AS photo_id,
            p.status AS photo_status,
            d.derivation_type,
            d.evidence_json,
            d.created_at,
            (
                SELECT f.rel_path FROM file f
                WHERE f.photo_id = p.id
                ORDER BY f.id ASC LIMIT 1
            ) AS primary_rel_path
        FROM photo_derivation d
        JOIN photo p ON p.id = d.derived_photo_id
        WHERE d.source_photo_id = ?
        ORDER BY d.id ASC
        """,
        (photo_id,),
    ).fetchall()

    def _fmt_deriv(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "photo_id": int(row["photo_id"]),
            "photo_status": row["photo_status"],
            "primary_rel_path": row["primary_rel_path"],
            "derivation_type": row["derivation_type"],
            "evidence": _parse_json(row["evidence_json"]),
            "created_at": row["created_at"],
        }

    # Hash conflicts: distinct Photos sharing any SHA-256 with this Photo
    hash_conflicts: list[dict[str, Any]] = []
    if photo_sha256s:
        sha_placeholders = ",".join("?" for _ in photo_sha256s)
        conflict_rows = connection.execute(
            f"""
            SELECT
                fv.id AS file_version_id,
                fv.sha256,
                fv.size_bytes,
                f.id AS file_id,
                f.rel_path,
                f.state AS file_state,
                f.photo_id,
                p.status AS photo_status
            FROM file_version fv
            JOIN file f ON f.id = fv.file_id
            JOIN photo p ON p.id = f.photo_id
            WHERE fv.sha256 IN ({sha_placeholders})
              AND f.photo_id != ?
            ORDER BY f.photo_id ASC, f.id ASC
            """,
            [*sorted(photo_sha256s), photo_id],
        ).fetchall()
        hash_conflicts = [
            {
                "file_version_id": int(r["file_version_id"]),
                "sha256": r["sha256"],
                "size_bytes": int(r["size_bytes"]),
                "file_id": int(r["file_id"]),
                "rel_path": r["rel_path"],
                "file_state": r["file_state"],
                "photo_id": int(r["photo_id"]),
                "photo_status": r["photo_status"],
            }
            for r in conflict_rows
        ]

    # Findings promoted into any of this Photo's files
    promoted_findings: list[dict[str, Any]] = []
    finding_ids: list[int] = []
    if file_ids:
        f_placeholders = ",".join("?" for _ in file_ids)
        finding_rows = connection.execute(
            f"""
            SELECT id, rel_path, state, classification, classified_file_id, scan_run_id, discovered_at
            FROM finding
            WHERE classified_file_id IN ({f_placeholders})
            ORDER BY id ASC
            """,
            file_ids,
        ).fetchall()
        for fr in finding_rows:
            finding_ids.append(int(fr["id"]))
            promoted_findings.append(
                {
                    "id": int(fr["id"]),
                    "rel_path": fr["rel_path"],
                    "state": fr["state"],
                    "classification": fr["classification"],
                    "classified_file_id": int(fr["classified_file_id"]),
                    "scan_run_id": int(fr["scan_run_id"]),
                    "discovered_at": fr["discovered_at"],
                }
            )

    # Collect chronological ScanEvents related to this Photo, its Files, Versions, or Findings
    event_clauses = ["(e.entity_type = 'photo' AND e.entity_id = ?)"]
    event_params: list[Any] = [photo_id]

    if file_ids:
        placeholders = ",".join("?" for _ in file_ids)
        event_clauses.append(f"(e.entity_type = 'file' AND e.entity_id IN ({placeholders}))")
        event_params.extend(file_ids)
    if version_ids:
        placeholders = ",".join("?" for _ in version_ids)
        event_clauses.append(
            f"(e.entity_type = 'file_version' AND e.entity_id IN ({placeholders}))"
        )
        event_params.extend(version_ids)
    if finding_ids:
        placeholders = ",".join("?" for _ in finding_ids)
        event_clauses.append(f"(e.entity_type = 'finding' AND e.entity_id IN ({placeholders}))")
        event_params.extend(finding_ids)

    event_rows = connection.execute(
        f"""
        SELECT
            e.id,
            e.scan_run_id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status AS scan_run_status,
            e.event_type,
            e.entity_type,
            e.entity_id,
            e.rel_path,
            e.occurred_at,
            e.details_json
        FROM scan_event e
        JOIN scan_run sr ON sr.id = e.scan_run_id
        JOIN scan_root r ON r.id = sr.scan_root_id
        WHERE {' OR '.join(event_clauses)}
        ORDER BY e.occurred_at ASC, e.id ASC
        """,
        event_params,
    ).fetchall()

    events_by_id = {int(r["id"]): _row_to_event(r) for r in event_rows}

    # Also include hash_conflict events referencing this photo_id in details_json
    conflict_event_rows = connection.execute(
        """
        SELECT
            e.id,
            e.scan_run_id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status AS scan_run_status,
            e.event_type,
            e.entity_type,
            e.entity_id,
            e.rel_path,
            e.occurred_at,
            e.details_json
        FROM scan_event e
        JOIN scan_run sr ON sr.id = e.scan_run_id
        JOIN scan_root r ON r.id = sr.scan_root_id
        WHERE e.event_type = 'hash_conflict'
        ORDER BY e.occurred_at ASC, e.id ASC
        """
    ).fetchall()
    for cer in conflict_event_rows:
        parsed = _parse_json(cer["details_json"])
        if isinstance(parsed, dict):
            conflicting = parsed.get("conflicting_photo_ids")
            if isinstance(conflicting, list) and photo_id in conflicting:
                events_by_id[int(cer["id"])] = _row_to_event(cer)

    events = sorted(
        events_by_id.values(),
        key=lambda ev: (ev["occurred_at"], ev["id"]),
    )

    present_count = sum(1 for f in files if f["state"] == "present")
    missing_count = sum(1 for f in files if f["state"] == "missing")
    summary_notes: list[str] = []
    if photo_row["status"] == "missing":
        summary_notes.append(
            f"Photo is marked missing because 0 of {len(files)} tracked backing file(s) are currently present ({missing_count} missing). Historical identity and file versions are retained."
        )
    elif len(files) > 1:
        distinct_hashes = {
            f["current_version"]["sha256"]
            for f in files
            if f["current_version"] is not None
        }
        if len(distinct_hashes) == 1:
            summary_notes.append(
                f"Backed by {len(files)} physical duplicate files sharing identical SHA-256 bytes ({present_count} present)."
            )
        else:
            summary_notes.append(
                f"Backed by {len(files)} distinct file representations (e.g. RAW + JPEG companions) under one logical Photo ({present_count} present)."
            )
    elif len(files) == 1:
        summary_notes.append(
            f"Backed by 1 tracked file ({files[0]['rel_path']}, state: {files[0]['state']})."
        )
    else:
        summary_notes.append("No physical files are currently linked to this Photo.")

    if source_rows:
        src_list = ", ".join(f"Photo #{r['photo_id']} ({r['derivation_type']})" for r in source_rows)
        summary_notes.append(f"Derived from: {src_list}.")
    if derived_rows:
        der_list = ", ".join(f"Photo #{r['photo_id']} ({r['derivation_type']})" for r in derived_rows)
        summary_notes.append(f"Source for derived photo(s): {der_list}.")
    if promoted_findings:
        summary_notes.append(
            f"Originates from promoted Finding #{promoted_findings[0]['id']}."
        )
    if hash_conflicts:
        conflict_ids = sorted({c["photo_id"] for c in hash_conflicts})
        summary_notes.append(
            f"Hash conflict flagged: shares SHA-256 content with distinct Photo(s) {', '.join(f'#{cid}' for cid in conflict_ids)} (not auto-merged)."
        )

    canonical_metadata: dict[str, Any] | None = None
    metadata_observations: list[dict[str, Any]] = []
    if has_phase3_schema(connection):
        pm_row = connection.execute(
            "SELECT * FROM photo_metadata WHERE photo_id = ?",
            (photo_id,),
        ).fetchone()
        if pm_row is not None:
            canonical_metadata = {
                "photo_id": int(pm_row["photo_id"]),
                "captured_at": pm_row["captured_at"],
                "width": pm_row["width"],
                "height": pm_row["height"],
                "orientation": pm_row["orientation"],
                "camera_make": pm_row["camera_make"],
                "camera_model": pm_row["camera_model"],
                "lens_model": pm_row["lens_model"],
                "focal_length_mm": pm_row["focal_length_mm"],
                "aperture_fnumber": pm_row["aperture_fnumber"],
                "exposure_time": pm_row["exposure_time"],
                "iso": pm_row["iso"],
                "gps_latitude": pm_row["gps_latitude"],
                "gps_longitude": pm_row["gps_longitude"],
                "gps_altitude_m": pm_row["gps_altitude_m"],
                "title": pm_row["title"],
                "description": pm_row["description"],
                "rating": pm_row["rating"],
                "keywords": _parse_json(pm_row["keywords_json"]),
                "has_gps": bool(pm_row["has_gps"]),
                "has_conflicts": bool(pm_row["has_conflicts"]),
                "provenance": _parse_json(pm_row["provenance_json"]) or {},
                "reconciled_at": pm_row["reconciled_at"],
            }

        obs_rows = connection.execute(
            """
            SELECT
                id,
                photo_id,
                file_id,
                file_version_id,
                scan_run_id,
                source_type,
                field_name,
                value_text,
                value_json,
                confidence,
                extractor_version,
                evidence_json,
                observed_at,
                superseded_at
            FROM metadata_observation
            WHERE photo_id = ?
            ORDER BY field_name ASC, superseded_at IS NOT NULL ASC, observed_at DESC, id DESC
            """,
            (photo_id,),
        ).fetchall()
        metadata_observations = [
            {
                "id": int(orow["id"]),
                "photo_id": int(orow["photo_id"]),
                "file_id": int(orow["file_id"]) if orow["file_id"] is not None else None,
                "file_version_id": (
                    int(orow["file_version_id"])
                    if orow["file_version_id"] is not None
                    else None
                ),
                "scan_run_id": (
                    int(orow["scan_run_id"])
                    if orow["scan_run_id"] is not None
                    else None
                ),
                "source_type": orow["source_type"],
                "field_name": orow["field_name"],
                "value_text": orow["value_text"],
                "value_json": _parse_json(orow["value_json"]),
                "confidence": float(orow["confidence"]),
                "extractor_version": orow["extractor_version"],
                "evidence": _parse_json(orow["evidence_json"]),
                "observed_at": orow["observed_at"],
                "superseded_at": orow["superseded_at"],
            }
            for orow in obs_rows
        ]

    return {
        "photo": {
            "id": int(photo_row["id"]),
            "status": photo_row["status"],
            "created_at": photo_row["created_at"],
            "updated_at": photo_row["updated_at"],
        },
        "summary_notes": summary_notes,
        "canonical_metadata": canonical_metadata,
        "metadata_observations": metadata_observations,
        "files": files,
        "derivations": {
            "sources": [_fmt_deriv(r) for r in source_rows],
            "derivatives": [_fmt_deriv(r) for r in derived_rows],
        },
        "promoted_findings": promoted_findings,
        "hash_conflicts": hash_conflicts,
        "events": events,
    }


# ---------------------------------------------------------------------------
# 3. Files
# ---------------------------------------------------------------------------


def list_files(
    connection: sqlite3.Connection,
    *,
    state: str | None = None,
    scan_root_id: int | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List physical cataloged Files with current FileVersion summary."""

    if state is not None and state != "" and state not in VALID_FILE_STATES:
        raise InspectorValidationError(f"Invalid file state filter: {state}")

    where_clauses: list[str] = []
    params: list[Any] = []

    if state:
        where_clauses.append("f.state = ?")
        params.append(state)
    if scan_root_id is not None:
        where_clauses.append("f.scan_root_id = ?")
        params.append(scan_root_id)
    if search and search.strip():
        needle = search.strip()
        like = f"%{needle}%"
        numeric_id = _parse_numeric_id_query(needle)
        if numeric_id is not None:
            where_clauses.append(
                "(f.id = ? OR f.photo_id = ? OR f.rel_path LIKE ? OR f.filename LIKE ?)"
            )
            params.extend([numeric_id, numeric_id, like, like])
        else:
            where_clauses.append(
                """(
                    f.rel_path LIKE ?
                    OR f.filename LIKE ?
                    OR EXISTS (
                        SELECT 1 FROM file_version fv
                        WHERE fv.file_id = f.id AND fv.sha256 LIKE ?
                    )
                )"""
            )
            params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    total = int(
        connection.execute(
            f"SELECT COUNT(*) AS count FROM file f {where_sql}",
            params,
        ).fetchone()["count"]
    )

    rows = connection.execute(
        f"""
        SELECT
            f.id,
            f.photo_id,
            p.status AS photo_status,
            f.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            f.rel_path,
            f.filename,
            f.state,
            f.created_at,
            f.updated_at,
            (SELECT COUNT(*) FROM file_version fv WHERE fv.file_id = f.id) AS version_count,
            (SELECT fv.id FROM file_version fv WHERE fv.file_id = f.id ORDER BY fv.id DESC LIMIT 1) AS current_version_id,
            (SELECT fv.sha256 FROM file_version fv WHERE fv.file_id = f.id ORDER BY fv.id DESC LIMIT 1) AS current_sha256,
            (SELECT fv.size_bytes FROM file_version fv WHERE fv.file_id = f.id ORDER BY fv.id DESC LIMIT 1) AS current_size_bytes,
            (SELECT fv.filesystem_mtime FROM file_version fv WHERE fv.file_id = f.id ORDER BY fv.id DESC LIMIT 1) AS current_mtime
        FROM file f
        JOIN photo p ON p.id = f.photo_id
        JOIN scan_root r ON r.id = f.scan_root_id
        {where_sql}
        ORDER BY f.id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    files = [
        {
            "id": int(r["id"]),
            "photo_id": int(r["photo_id"]),
            "photo_status": r["photo_status"],
            "scan_root_id": int(r["scan_root_id"]),
            "scan_root_label": r["scan_root_label"],
            "scan_root_path": r["scan_root_path"],
            "rel_path": r["rel_path"],
            "filename": r["filename"],
            "state": r["state"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "version_count": int(r["version_count"]),
            "current_version": (
                {
                    "id": int(r["current_version_id"]),
                    "sha256": r["current_sha256"],
                    "size_bytes": int(r["current_size_bytes"]),
                    "filesystem_mtime": r["current_mtime"],
                }
                if r["current_version_id"] is not None
                else None
            ),
        }
        for r in rows
    ]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "files": files,
    }


def get_file_detail(
    connection: sqlite3.Connection,
    file_id: int,
) -> dict[str, Any]:
    """Return tracked path, parent Photo, FileVersion history, sibling Files, and events."""

    row = connection.execute(
        """
        SELECT
            f.id,
            f.photo_id,
            p.status AS photo_status,
            f.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            f.rel_path,
            f.filename,
            f.state,
            f.created_at,
            f.updated_at
        FROM file f
        JOIN photo p ON p.id = f.photo_id
        JOIN scan_root r ON r.id = f.scan_root_id
        WHERE f.id = ?
        """,
        (file_id,),
    ).fetchone()
    if row is None:
        raise InspectorNotFoundError(f"File #{file_id} not found.")

    ver_rows_asc = connection.execute(
        """
        SELECT id, file_id, sha256, size_bytes, filesystem_mtime, observed_at
        FROM file_version
        WHERE file_id = ?
        ORDER BY id ASC
        """,
        (file_id,),
    ).fetchall()

    versions_chronological: list[dict[str, Any]] = []
    prev_size: int | None = None
    total_versions = len(ver_rows_asc)
    for idx, vr in enumerate(ver_rows_asc, start=1):
        size_bytes = int(vr["size_bytes"])
        size_delta = size_bytes - prev_size if prev_size is not None else None
        prev_size = size_bytes
        versions_chronological.append(
            {
                "id": int(vr["id"]),
                "version_number": idx,
                "is_current": idx == total_versions,
                "sha256": vr["sha256"],
                "size_bytes": size_bytes,
                "size_delta_bytes": size_delta,
                "filesystem_mtime": vr["filesystem_mtime"],
                "observed_at": vr["observed_at"],
            }
        )

    # Display newest first
    versions = list(reversed(versions_chronological))
    version_ids = [v["id"] for v in versions]

    sibling_rows = connection.execute(
        """
        SELECT
            f.id,
            f.rel_path,
            f.filename,
            f.state,
            r.label AS scan_root_label,
            (SELECT fv.sha256 FROM file_version fv WHERE fv.file_id = f.id ORDER BY fv.id DESC LIMIT 1) AS current_sha256,
            (SELECT fv.size_bytes FROM file_version fv WHERE fv.file_id = f.id ORDER BY fv.id DESC LIMIT 1) AS current_size_bytes
        FROM file f
        JOIN scan_root r ON r.id = f.scan_root_id
        WHERE f.photo_id = ? AND f.id != ?
        ORDER BY f.id ASC
        """,
        (int(row["photo_id"]), file_id),
    ).fetchall()

    promoted_finding_row = connection.execute(
        """
        SELECT id, scan_run_id, rel_path, state, classification, evidence_json, discovered_at
        FROM finding
        WHERE classified_file_id = ?
        LIMIT 1
        """,
        (file_id,),
    ).fetchone()

    event_clauses = ["(e.entity_type = 'file' AND e.entity_id = ?)"]
    event_params: list[Any] = [file_id]
    if version_ids:
        placeholders = ",".join("?" for _ in version_ids)
        event_clauses.append(
            f"(e.entity_type = 'file_version' AND e.entity_id IN ({placeholders}))"
        )
        event_params.extend(version_ids)
    if promoted_finding_row is not None:
        event_clauses.append("(e.entity_type = 'finding' AND e.entity_id = ?)")
        event_params.append(int(promoted_finding_row["id"]))

    event_rows = connection.execute(
        f"""
        SELECT
            e.id,
            e.scan_run_id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status AS scan_run_status,
            e.event_type,
            e.entity_type,
            e.entity_id,
            e.rel_path,
            e.occurred_at,
            e.details_json
        FROM scan_event e
        JOIN scan_run sr ON sr.id = e.scan_run_id
        JOIN scan_root r ON r.id = sr.scan_root_id
        WHERE {' OR '.join(event_clauses)}
        ORDER BY e.occurred_at ASC, e.id ASC
        """,
        event_params,
    ).fetchall()

    return {
        "file": {
            "id": int(row["id"]),
            "photo_id": int(row["photo_id"]),
            "photo_status": row["photo_status"],
            "scan_root_id": int(row["scan_root_id"]),
            "scan_root_label": row["scan_root_label"],
            "scan_root_path": row["scan_root_path"],
            "rel_path": row["rel_path"],
            "filename": row["filename"],
            "state": row["state"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        },
        "current_version": versions[0] if versions else None,
        "versions": versions,
        "sibling_files": [
            {
                "id": int(sr["id"]),
                "rel_path": sr["rel_path"],
                "filename": sr["filename"],
                "state": sr["state"],
                "scan_root_label": sr["scan_root_label"],
                "current_sha256": sr["current_sha256"],
                "current_size_bytes": (
                    int(sr["current_size_bytes"])
                    if sr["current_size_bytes"] is not None
                    else None
                ),
            }
            for sr in sibling_rows
        ],
        "promoted_from_finding": (
            {
                "id": int(promoted_finding_row["id"]),
                "scan_run_id": int(promoted_finding_row["scan_run_id"]),
                "rel_path": promoted_finding_row["rel_path"],
                "state": promoted_finding_row["state"],
                "classification": promoted_finding_row["classification"],
                "evidence": _parse_json(promoted_finding_row["evidence_json"]),
                "discovered_at": promoted_finding_row["discovered_at"],
            }
            if promoted_finding_row is not None
            else None
        ),
        "events": [_row_to_event(er) for er in event_rows],
    }


# ---------------------------------------------------------------------------
# 4. FileVersions
# ---------------------------------------------------------------------------


def list_file_versions(
    connection: sqlite3.Connection,
    *,
    sha256: str | None = None,
    search: str | None = None,
    duplicates_only: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List observed FileVersions with SHA-256 sharing and conflict indicators."""

    where_clauses: list[str] = []
    params: list[Any] = []

    if sha256 and sha256.strip():
        where_clauses.append("fv.sha256 LIKE ?")
        params.append(f"%{sha256.strip()}%")

    if search and search.strip():
        needle = search.strip()
        like = f"%{needle}%"
        numeric_id = _parse_numeric_id_query(needle)
        if numeric_id is not None:
            where_clauses.append(
                "(fv.id = ? OR fv.file_id = ? OR f.photo_id = ? OR fv.sha256 LIKE ? OR f.rel_path LIKE ?)"
            )
            params.extend([numeric_id, numeric_id, numeric_id, like, like])
        else:
            where_clauses.append(
                "(fv.sha256 LIKE ? OR f.rel_path LIKE ? OR f.filename LIKE ?)"
            )
            params.extend([like, like, like])

    if duplicates_only:
        where_clauses.append(
            """fv.sha256 IN (
                SELECT sha256
                FROM file_version
                GROUP BY sha256
                HAVING COUNT(DISTINCT file_id) > 1
            )"""
        )

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    total = int(
        connection.execute(
            f"""
            SELECT COUNT(*) AS count
            FROM file_version fv
            JOIN file f ON f.id = fv.file_id
            {where_sql}
            """,
            params,
        ).fetchone()["count"]
    )

    rows = connection.execute(
        f"""
        SELECT
            fv.id,
            fv.file_id,
            f.photo_id,
            p.status AS photo_status,
            f.scan_root_id,
            r.label AS scan_root_label,
            f.rel_path,
            f.filename,
            f.state AS file_state,
            fv.sha256,
            fv.size_bytes,
            fv.filesystem_mtime,
            fv.observed_at,
            (
                SELECT MAX(fv2.id)
                FROM file_version fv2
                WHERE fv2.file_id = fv.file_id
            ) AS latest_version_id
        FROM file_version fv
        JOIN file f ON f.id = fv.file_id
        JOIN photo p ON p.id = f.photo_id
        JOIN scan_root r ON r.id = f.scan_root_id
        {where_sql}
        ORDER BY fv.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    hash_stats = _hash_stats_by_sha256(connection)

    versions = []
    for r in rows:
        stats = hash_stats.get(str(r["sha256"]), {"file_count": 1, "photo_count": 1})
        versions.append(
            {
                "id": int(r["id"]),
                "file_id": int(r["file_id"]),
                "photo_id": int(r["photo_id"]),
                "photo_status": r["photo_status"],
                "scan_root_id": int(r["scan_root_id"]),
                "scan_root_label": r["scan_root_label"],
                "rel_path": r["rel_path"],
                "filename": r["filename"],
                "file_state": r["file_state"],
                "sha256": r["sha256"],
                "size_bytes": int(r["size_bytes"]),
                "filesystem_mtime": r["filesystem_mtime"],
                "observed_at": r["observed_at"],
                "is_current_for_file": int(r["id"]) == int(r["latest_version_id"]),
                "same_hash_file_count": stats["file_count"],
                "same_hash_photo_count": stats["photo_count"],
                "has_cross_photo_conflict": stats["photo_count"] > 1,
            }
        )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "file_versions": versions,
    }


def get_file_version_detail(
    connection: sqlite3.Connection,
    version_id: int,
) -> dict[str, Any]:
    """Return byte-state details, all Files/Photos sharing this SHA-256, and events."""

    row = connection.execute(
        """
        SELECT
            fv.id,
            fv.file_id,
            f.photo_id,
            p.status AS photo_status,
            f.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            f.rel_path,
            f.filename,
            f.state AS file_state,
            fv.sha256,
            fv.size_bytes,
            fv.filesystem_mtime,
            fv.observed_at,
            (
                SELECT MAX(fv2.id)
                FROM file_version fv2
                WHERE fv2.file_id = fv.file_id
            ) AS latest_version_id
        FROM file_version fv
        JOIN file f ON f.id = fv.file_id
        JOIN photo p ON p.id = f.photo_id
        JOIN scan_root r ON r.id = f.scan_root_id
        WHERE fv.id = ?
        """,
        (version_id,),
    ).fetchone()
    if row is None:
        raise InspectorNotFoundError(f"FileVersion #{version_id} not found.")

    same_hash_rows = connection.execute(
        """
        SELECT
            fv.id,
            fv.file_id,
            f.photo_id,
            p.status AS photo_status,
            f.scan_root_id,
            r.label AS scan_root_label,
            f.rel_path,
            f.filename,
            f.state AS file_state,
            fv.size_bytes,
            fv.filesystem_mtime,
            fv.observed_at
        FROM file_version fv
        JOIN file f ON f.id = fv.file_id
        JOIN photo p ON p.id = f.photo_id
        JOIN scan_root r ON r.id = f.scan_root_id
        WHERE fv.sha256 = ?
        ORDER BY f.photo_id ASC, fv.id ASC
        """,
        (row["sha256"],),
    ).fetchall()

    distinct_photos = {int(r["photo_id"]) for r in same_hash_rows}

    file_history_rows = connection.execute(
        """
        SELECT id, sha256, size_bytes, filesystem_mtime, observed_at
        FROM file_version
        WHERE file_id = ?
        ORDER BY id DESC
        """,
        (int(row["file_id"]),),
    ).fetchall()

    event_rows = connection.execute(
        """
        SELECT
            e.id,
            e.scan_run_id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status AS scan_run_status,
            e.event_type,
            e.entity_type,
            e.entity_id,
            e.rel_path,
            e.occurred_at,
            e.details_json
        FROM scan_event e
        JOIN scan_run sr ON sr.id = e.scan_run_id
        JOIN scan_root r ON r.id = sr.scan_root_id
        WHERE (e.entity_type = 'file_version' AND e.entity_id = ?)
           OR (e.entity_type = 'file' AND e.entity_id = ?)
        ORDER BY e.occurred_at ASC, e.id ASC
        """,
        (version_id, int(row["file_id"])),
    ).fetchall()

    fv_metadata_observations: list[dict[str, Any]] = []
    if has_phase3_schema(connection):
        fv_obs_rows = connection.execute(
            """
            SELECT
                id,
                source_type,
                field_name,
                value_text,
                confidence,
                extractor_version,
                evidence_json,
                observed_at,
                superseded_at
            FROM metadata_observation
            WHERE file_version_id = ?
            ORDER BY field_name ASC, id ASC
            """,
            (version_id,),
        ).fetchall()
        fv_metadata_observations = [
            {
                "id": int(orow["id"]),
                "source_type": orow["source_type"],
                "field_name": orow["field_name"],
                "value_text": orow["value_text"],
                "confidence": float(orow["confidence"]),
                "extractor_version": orow["extractor_version"],
                "evidence": _parse_json(orow["evidence_json"]),
                "observed_at": orow["observed_at"],
                "superseded_at": orow["superseded_at"],
            }
            for orow in fv_obs_rows
        ]

    return {
        "file_version": {
            "id": int(row["id"]),
            "file_id": int(row["file_id"]),
            "photo_id": int(row["photo_id"]),
            "photo_status": row["photo_status"],
            "scan_root_id": int(row["scan_root_id"]),
            "scan_root_label": row["scan_root_label"],
            "scan_root_path": row["scan_root_path"],
            "rel_path": row["rel_path"],
            "filename": row["filename"],
            "file_state": row["file_state"],
            "sha256": row["sha256"],
            "size_bytes": int(row["size_bytes"]),
            "filesystem_mtime": row["filesystem_mtime"],
            "observed_at": row["observed_at"],
            "is_current_for_file": int(row["id"]) == int(row["latest_version_id"]),
        },
        "has_cross_photo_conflict": len(distinct_photos) > 1,
        "distinct_photo_count": len(distinct_photos),
        "same_sha256_versions": [
            {
                "id": int(r["id"]),
                "file_id": int(r["file_id"]),
                "photo_id": int(r["photo_id"]),
                "photo_status": r["photo_status"],
                "scan_root_id": int(r["scan_root_id"]),
                "scan_root_label": r["scan_root_label"],
                "rel_path": r["rel_path"],
                "filename": r["filename"],
                "file_state": r["file_state"],
                "size_bytes": int(r["size_bytes"]),
                "filesystem_mtime": r["filesystem_mtime"],
                "observed_at": r["observed_at"],
                "is_selected": int(r["id"]) == version_id,
            }
            for r in same_hash_rows
        ],
        "file_version_history": [
            {
                "id": int(r["id"]),
                "sha256": r["sha256"],
                "size_bytes": int(r["size_bytes"]),
                "filesystem_mtime": r["filesystem_mtime"],
                "observed_at": r["observed_at"],
                "is_current": int(r["id"]) == int(row["latest_version_id"]),
                "is_selected": int(r["id"]) == version_id,
            }
            for r in file_history_rows
        ],
        "metadata_observations": fv_metadata_observations,
        "events": [_row_to_event(er) for er in event_rows],
    }


# ---------------------------------------------------------------------------
# 5. Findings
# ---------------------------------------------------------------------------


def list_findings(
    connection: sqlite3.Connection,
    *,
    state: str | None = None,
    classification: str | None = None,
    scan_root_id: int | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List unclassified, missing, or promoted Findings."""

    if state is not None and state != "" and state not in VALID_FINDING_STATES:
        raise InspectorValidationError(f"Invalid finding state filter: {state}")

    where_clauses: list[str] = []
    params: list[Any] = []

    if state:
        where_clauses.append("fn.state = ?")
        params.append(state)
    if classification:
        where_clauses.append("fn.classification = ?")
        params.append(classification)
    if scan_root_id is not None:
        where_clauses.append("fn.scan_root_id = ?")
        params.append(scan_root_id)
    if search and search.strip():
        needle = search.strip()
        like = f"%{needle}%"
        numeric_id = _parse_numeric_id_query(needle)
        if numeric_id is not None:
            where_clauses.append(
                "(fn.id = ? OR fn.rel_path LIKE ? OR fn.filename LIKE ?)"
            )
            params.extend([numeric_id, like, like])
        else:
            where_clauses.append(
                "(fn.rel_path LIKE ? OR fn.filename LIKE ? OR COALESCE(fn.classification, '') LIKE ?)"
            )
            params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    total = int(
        connection.execute(
            f"SELECT COUNT(*) AS count FROM finding fn {where_sql}",
            params,
        ).fetchone()["count"]
    )

    rows = connection.execute(
        f"""
        SELECT
            fn.id,
            fn.scan_run_id,
            sr.status AS scan_run_status,
            fn.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            fn.rel_path,
            fn.filename,
            fn.state,
            fn.classification,
            fn.classified_file_id,
            f.photo_id AS classified_photo_id,
            f.rel_path AS classified_file_rel_path,
            fn.evidence_json,
            fn.discovered_at
        FROM finding fn
        JOIN scan_run sr ON sr.id = fn.scan_run_id
        JOIN scan_root r ON r.id = fn.scan_root_id
        LEFT JOIN file f ON f.id = fn.classified_file_id
        {where_sql}
        ORDER BY fn.id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    classification_rows = connection.execute(
        """
        SELECT DISTINCT classification
        FROM finding
        WHERE classification IS NOT NULL
        ORDER BY classification ASC
        """
    ).fetchall()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "available_classifications": [str(r["classification"]) for r in classification_rows],
        "findings": [
            {
                "id": int(r["id"]),
                "scan_run_id": int(r["scan_run_id"]),
                "scan_run_status": r["scan_run_status"],
                "scan_root_id": int(r["scan_root_id"]),
                "scan_root_label": r["scan_root_label"],
                "scan_root_path": r["scan_root_path"],
                "rel_path": r["rel_path"],
                "filename": r["filename"],
                "state": r["state"],
                "classification": r["classification"],
                "classified_file_id": (
                    int(r["classified_file_id"])
                    if r["classified_file_id"] is not None
                    else None
                ),
                "classified_photo_id": (
                    int(r["classified_photo_id"])
                    if r["classified_photo_id"] is not None
                    else None
                ),
                "classified_file_rel_path": r["classified_file_rel_path"],
                "evidence": _parse_json(r["evidence_json"]),
                "discovered_at": r["discovered_at"],
            }
            for r in rows
        ],
    }


def get_finding_detail(
    connection: sqlite3.Connection,
    finding_id: int,
) -> dict[str, Any]:
    """Return full provenance, evidence, promoted File link, and events for a Finding."""

    row = connection.execute(
        """
        SELECT
            fn.id,
            fn.scan_run_id,
            sr.status AS scan_run_status,
            sr.started_at AS scan_run_started_at,
            fn.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            fn.rel_path,
            fn.filename,
            fn.state,
            fn.classification,
            fn.classified_file_id,
            f.photo_id AS classified_photo_id,
            f.rel_path AS classified_file_rel_path,
            f.state AS classified_file_state,
            p.status AS classified_photo_status,
            fn.evidence_json,
            fn.discovered_at
        FROM finding fn
        JOIN scan_run sr ON sr.id = fn.scan_run_id
        JOIN scan_root r ON r.id = fn.scan_root_id
        LEFT JOIN file f ON f.id = fn.classified_file_id
        LEFT JOIN photo p ON p.id = f.photo_id
        WHERE fn.id = ?
        """,
        (finding_id,),
    ).fetchone()
    if row is None:
        raise InspectorNotFoundError(f"Finding #{finding_id} not found.")

    event_clauses = ["(e.entity_type = 'finding' AND e.entity_id = ?)"]
    event_params: list[Any] = [finding_id]
    if row["classified_file_id"] is not None:
        event_clauses.append("(e.entity_type = 'file' AND e.entity_id = ?)")
        event_params.append(int(row["classified_file_id"]))

    event_rows = connection.execute(
        f"""
        SELECT
            e.id,
            e.scan_run_id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status AS scan_run_status,
            e.event_type,
            e.entity_type,
            e.entity_id,
            e.rel_path,
            e.occurred_at,
            e.details_json
        FROM scan_event e
        JOIN scan_run sr ON sr.id = e.scan_run_id
        JOIN scan_root r ON r.id = sr.scan_root_id
        WHERE {' OR '.join(event_clauses)}
        ORDER BY e.occurred_at ASC, e.id ASC
        """,
        event_params,
    ).fetchall()

    promoted_file = None
    if row["classified_file_id"] is not None:
        promoted_file = {
            "id": int(row["classified_file_id"]),
            "rel_path": row["classified_file_rel_path"],
            "state": row["classified_file_state"],
            "photo_id": int(row["classified_photo_id"]),
            "photo_status": row["classified_photo_status"],
        }

    return {
        "finding": {
            "id": int(row["id"]),
            "scan_run_id": int(row["scan_run_id"]),
            "scan_run_status": row["scan_run_status"],
            "scan_run_started_at": row["scan_run_started_at"],
            "scan_root_id": int(row["scan_root_id"]),
            "scan_root_label": row["scan_root_label"],
            "scan_root_path": row["scan_root_path"],
            "rel_path": row["rel_path"],
            "filename": row["filename"],
            "state": row["state"],
            "classification": row["classification"],
            "evidence": _parse_json(row["evidence_json"]),
            "discovered_at": row["discovered_at"],
        },
        "promoted_file": promoted_file,
        "events": [_row_to_event(er) for er in event_rows],
    }


# ---------------------------------------------------------------------------
# 6. Scan Roots
# ---------------------------------------------------------------------------


def list_scan_roots(connection: sqlite3.Connection) -> dict[str, Any]:
    """List configured ScanRoots with file, finding, and latest run summaries."""

    rows = connection.execute(
        """
        SELECT
            r.id,
            r.path,
            r.label,
            r.is_active,
            r.config_json,
            r.created_at,
            r.retired_at,
            (SELECT COUNT(*) FROM file f WHERE f.scan_root_id = r.id) AS file_count,
            (SELECT COUNT(*) FROM file f WHERE f.scan_root_id = r.id AND f.state = 'present') AS present_file_count,
            (SELECT COUNT(*) FROM file f WHERE f.scan_root_id = r.id AND f.state = 'missing') AS missing_file_count,
            (SELECT COUNT(*) FROM finding fn WHERE fn.scan_root_id = r.id) AS finding_count,
            (SELECT COUNT(*) FROM scan_run sr WHERE sr.scan_root_id = r.id) AS run_count
        FROM scan_root r
        ORDER BY r.id ASC
        """
    ).fetchall()

    roots: list[dict[str, Any]] = []
    for r in rows:
        latest_run = connection.execute(
            """
            SELECT id, status, scanner_version, started_at, completed_at
            FROM scan_run
            WHERE scan_root_id = ?
            ORDER BY started_at DESC, id DESC
            LIMIT 1
            """,
            (int(r["id"]),),
        ).fetchone()
        parsed_config = _parse_json(r["config_json"])
        config_hash = (
            compute_config_hash(parsed_config)
            if isinstance(parsed_config, dict)
            else (compute_config_hash(r["config_json"]) if r["config_json"] else None)
        )
        roots.append(
            {
                "id": int(r["id"]),
                "path": r["path"],
                "label": r["label"],
                "is_active": bool(r["is_active"]),
                "config": parsed_config,
                "config_hash": config_hash,
                "created_at": r["created_at"],
                "retired_at": r["retired_at"],
                "file_count": int(r["file_count"]),
                "present_file_count": int(r["present_file_count"]),
                "missing_file_count": int(r["missing_file_count"]),
                "finding_count": int(r["finding_count"]),
                "run_count": int(r["run_count"]),
                "latest_run": (
                    {
                        "id": int(latest_run["id"]),
                        "status": latest_run["status"],
                        "scanner_version": latest_run["scanner_version"],
                        "started_at": latest_run["started_at"],
                        "completed_at": latest_run["completed_at"],
                    }
                    if latest_run is not None
                    else None
                ),
            }
        )

    return {
        "total": len(roots),
        "scan_roots": roots,
    }


def get_scan_root_detail(
    connection: sqlite3.Connection,
    root_id: int,
) -> dict[str, Any]:
    """Return configuration, counts, and full ScanRun history for a ScanRoot."""

    row = connection.execute(
        """
        SELECT id, path, label, is_active, config_json, created_at, retired_at
        FROM scan_root
        WHERE id = ?
        """,
        (root_id,),
    ).fetchone()
    if row is None:
        raise InspectorNotFoundError(f"ScanRoot #{root_id} not found.")

    file_state_rows = connection.execute(
        "SELECT state, COUNT(*) AS count FROM file WHERE scan_root_id = ? GROUP BY state",
        (root_id,),
    ).fetchall()
    files_by_state = {str(r["state"]): int(r["count"]) for r in file_state_rows}

    finding_state_rows = connection.execute(
        "SELECT state, COUNT(*) AS count FROM finding WHERE scan_root_id = ? GROUP BY state",
        (root_id,),
    ).fetchall()
    findings_by_state = {str(r["state"]): int(r["count"]) for r in finding_state_rows}

    run_rows = connection.execute(
        """
        SELECT
            sr.id,
            sr.status,
            sr.scanner_version,
            sr.config_hash,
            sr.started_at,
            sr.completed_at,
            sr.summary_json,
            (SELECT COUNT(*) FROM scan_event e WHERE e.scan_run_id = sr.id) AS event_count
        FROM scan_run sr
        WHERE sr.scan_root_id = ?
        ORDER BY sr.started_at DESC, sr.id DESC
        """,
        (root_id,),
    ).fetchall()

    parsed_config = _parse_json(row["config_json"])
    config_hash = (
        compute_config_hash(parsed_config)
        if isinstance(parsed_config, dict)
        else (compute_config_hash(row["config_json"]) if row["config_json"] else None)
    )

    return {
        "scan_root": {
            "id": int(row["id"]),
            "path": row["path"],
            "label": row["label"],
            "is_active": bool(row["is_active"]),
            "config": parsed_config,
            "config_hash": config_hash,
            "created_at": row["created_at"],
            "retired_at": row["retired_at"],
        },
        "counts": {
            "files": {
                "total": sum(files_by_state.values()),
                "present": files_by_state.get("present", 0),
                "missing": files_by_state.get("missing", 0),
                "excluded": files_by_state.get("excluded", 0),
            },
            "findings": {
                "total": sum(findings_by_state.values()),
                "current": findings_by_state.get("current", 0),
                "missing": findings_by_state.get("missing", 0),
                "classified": findings_by_state.get("classified", 0),
            },
        },
        "scan_runs": [
            {
                "id": int(rr["id"]),
                "status": rr["status"],
                "scanner_version": rr["scanner_version"],
                "config_hash": rr["config_hash"],
                "started_at": rr["started_at"],
                "completed_at": rr["completed_at"],
                "duration_seconds": _duration_seconds(
                    rr["started_at"], rr["completed_at"]
                ),
                "summary": _parse_json(rr["summary_json"]),
                "event_count": int(rr["event_count"]),
            }
            for rr in run_rows
        ],
    }


# ---------------------------------------------------------------------------
# 7. Scan Runs
# ---------------------------------------------------------------------------


def list_scan_runs(
    connection: sqlite3.Connection,
    *,
    status: str | None = None,
    scan_root_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List ScanRuns with root info, duration, summary, and event counts."""

    if status is not None and status != "" and status not in VALID_SCAN_RUN_STATUSES:
        raise InspectorValidationError(f"Invalid scan_run status filter: {status}")

    where_clauses: list[str] = []
    params: list[Any] = []

    if status:
        where_clauses.append("sr.status = ?")
        params.append(status)
    if scan_root_id is not None:
        where_clauses.append("sr.scan_root_id = ?")
        params.append(scan_root_id)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    total = int(
        connection.execute(
            f"SELECT COUNT(*) AS count FROM scan_run sr {where_sql}",
            params,
        ).fetchone()["count"]
    )

    rows = connection.execute(
        f"""
        SELECT
            sr.id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status,
            sr.scanner_version,
            sr.config_hash,
            sr.started_at,
            sr.completed_at,
            sr.summary_json,
            (SELECT COUNT(*) FROM scan_event e WHERE e.scan_run_id = sr.id) AS event_count,
            (
                SELECT COUNT(*)
                FROM scan_event e
                WHERE e.scan_run_id = sr.id
                  AND e.event_type IN ('error', 'root_unavailable', 'hash_conflict')
            ) AS issue_event_count
        FROM scan_run sr
        JOIN scan_root r ON r.id = sr.scan_root_id
        {where_sql}
        ORDER BY sr.started_at DESC, sr.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "scan_runs": [
            {
                "id": int(r["id"]),
                "scan_root_id": int(r["scan_root_id"]),
                "scan_root_label": r["scan_root_label"],
                "scan_root_path": r["scan_root_path"],
                "status": r["status"],
                "scanner_version": r["scanner_version"],
                "config_hash": r["config_hash"],
                "started_at": r["started_at"],
                "completed_at": r["completed_at"],
                "duration_seconds": _duration_seconds(
                    r["started_at"], r["completed_at"]
                ),
                "summary": _parse_json(r["summary_json"]),
                "event_count": int(r["event_count"]),
                "issue_event_count": int(r["issue_event_count"]),
            }
            for r in rows
        ],
    }


def get_scan_run_detail(
    connection: sqlite3.Connection,
    run_id: int,
) -> dict[str, Any]:
    """Return full details, configuration snapshot, findings, and audit events for a ScanRun."""

    row = connection.execute(
        """
        SELECT
            sr.id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status,
            sr.scanner_version,
            sr.config_snapshot,
            sr.config_hash,
            sr.started_at,
            sr.completed_at,
            sr.summary_json
        FROM scan_run sr
        JOIN scan_root r ON r.id = sr.scan_root_id
        WHERE sr.id = ?
        """,
        (run_id,),
    ).fetchone()
    if row is None:
        raise InspectorNotFoundError(f"ScanRun #{run_id} not found.")

    event_type_rows = connection.execute(
        """
        SELECT event_type, COUNT(*) AS count
        FROM scan_event
        WHERE scan_run_id = ?
        GROUP BY event_type
        ORDER BY count DESC, event_type ASC
        """,
        (run_id,),
    ).fetchall()

    event_rows = connection.execute(
        """
        SELECT
            e.id,
            e.scan_run_id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status AS scan_run_status,
            e.event_type,
            e.entity_type,
            e.entity_id,
            e.rel_path,
            e.occurred_at,
            e.details_json
        FROM scan_event e
        JOIN scan_run sr ON sr.id = e.scan_run_id
        JOIN scan_root r ON r.id = sr.scan_root_id
        WHERE e.scan_run_id = ?
        ORDER BY e.occurred_at ASC, e.id ASC
        """,
        (run_id,),
    ).fetchall()

    finding_rows = connection.execute(
        """
        SELECT id, rel_path, filename, state, classification, classified_file_id, discovered_at
        FROM finding
        WHERE scan_run_id = ?
        ORDER BY id ASC
        """,
        (run_id,),
    ).fetchall()

    return {
        "scan_run": {
            "id": int(row["id"]),
            "scan_root_id": int(row["scan_root_id"]),
            "scan_root_label": row["scan_root_label"],
            "scan_root_path": row["scan_root_path"],
            "status": row["status"],
            "scanner_version": row["scanner_version"],
            "config_snapshot": _parse_json(row["config_snapshot"]),
            "config_hash": row["config_hash"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "duration_seconds": _duration_seconds(
                row["started_at"], row["completed_at"]
            ),
            "summary": _parse_json(row["summary_json"]),
        },
        "event_counts_by_type": {
            str(r["event_type"]): int(r["count"]) for r in event_type_rows
        },
        "findings": [
            {
                "id": int(fr["id"]),
                "rel_path": fr["rel_path"],
                "filename": fr["filename"],
                "state": fr["state"],
                "classification": fr["classification"],
                "classified_file_id": (
                    int(fr["classified_file_id"])
                    if fr["classified_file_id"] is not None
                    else None
                ),
                "discovered_at": fr["discovered_at"],
            }
            for fr in finding_rows
        ],
        "events": [_row_to_event(er) for er in event_rows],
    }


# ---------------------------------------------------------------------------
# 8. Events
# ---------------------------------------------------------------------------


def list_scan_events(
    connection: sqlite3.Connection,
    *,
    scan_run_id: int | None = None,
    scan_root_id: int | None = None,
    event_type: str | None = None,
    entity_type: str | None = None,
    search: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Query the append-only ScanEvent audit stream with multi-dimensional filters."""

    where_clauses: list[str] = []
    params: list[Any] = []

    if scan_run_id is not None:
        where_clauses.append("e.scan_run_id = ?")
        params.append(scan_run_id)
    if scan_root_id is not None:
        where_clauses.append("sr.scan_root_id = ?")
        params.append(scan_root_id)
    if event_type:
        where_clauses.append("e.event_type = ?")
        params.append(event_type)
    if entity_type:
        where_clauses.append("e.entity_type = ?")
        params.append(entity_type)
    if since:
        where_clauses.append("e.occurred_at >= ?")
        params.append(since)
    if until:
        where_clauses.append("e.occurred_at <= ?")
        params.append(until)
    if search and search.strip():
        like = f"%{search.strip()}%"
        where_clauses.append(
            "(COALESCE(e.rel_path, '') LIKE ? OR e.event_type LIKE ? OR COALESCE(e.details_json, '') LIKE ?)"
        )
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    total = int(
        connection.execute(
            f"""
            SELECT COUNT(*) AS count
            FROM scan_event e
            JOIN scan_run sr ON sr.id = e.scan_run_id
            {where_sql}
            """,
            params,
        ).fetchone()["count"]
    )

    rows = connection.execute(
        f"""
        SELECT
            e.id,
            e.scan_run_id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status AS scan_run_status,
            e.event_type,
            e.entity_type,
            e.entity_id,
            e.rel_path,
            e.occurred_at,
            e.details_json
        FROM scan_event e
        JOIN scan_run sr ON sr.id = e.scan_run_id
        JOIN scan_root r ON r.id = sr.scan_root_id
        {where_sql}
        ORDER BY e.occurred_at DESC, e.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    event_types = [
        str(r["event_type"])
        for r in connection.execute(
            "SELECT DISTINCT event_type FROM scan_event ORDER BY event_type ASC"
        ).fetchall()
    ]
    entity_types = [
        str(r["entity_type"])
        for r in connection.execute(
            "SELECT DISTINCT entity_type FROM scan_event WHERE entity_type IS NOT NULL ORDER BY entity_type ASC"
        ).fetchall()
    ]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "available_event_types": event_types,
        "available_entity_types": entity_types,
        "events": [_row_to_event(r) for r in rows],
    }


# ---------------------------------------------------------------------------
# 9. Configuration
# ---------------------------------------------------------------------------


def _inspect_database_structure(connection: sqlite3.Connection) -> dict[str, Any]:
    """Return SQLite engine stats and per-table row/index/byte breakdown."""

    page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
    page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
    freelist_count = int(connection.execute("PRAGMA freelist_count").fetchone()[0])
    journal_mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0])

    # Optional per-object byte sizes via SQLite's built-in dbstat virtual table
    dbstat_bytes: dict[str, int] = {}
    dbstat_available = False
    try:
        for r in connection.execute(
            "SELECT name, SUM(pgsize) AS bytes FROM dbstat GROUP BY name"
        ).fetchall():
            dbstat_bytes[str(r["name"])] = int(r["bytes"] or 0)
        dbstat_available = True
    except sqlite3.OperationalError:
        dbstat_available = False

    table_rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
          AND name NOT LIKE 'sqlite_%'
        ORDER BY name ASC
        """
    ).fetchall()

    indexes_by_table: dict[str, list[str]] = {}
    for ir in connection.execute(
        """
        SELECT name, tbl_name
        FROM sqlite_master
        WHERE type = 'index'
          AND tbl_name NOT LIKE 'sqlite_%'
        ORDER BY name ASC
        """
    ).fetchall():
        indexes_by_table.setdefault(str(ir["tbl_name"]), []).append(str(ir["name"]))

    tables: list[dict[str, Any]] = []
    total_rows = 0
    total_indexes = 0

    for tr in table_rows:
        tname = str(tr["name"])
        quoted = '"' + tname.replace('"', '""') + '"'
        row_count = int(
            connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
        )
        total_rows += row_count

        cols = [
            str(cr["name"])
            for cr in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
        ]
        idx_names = indexes_by_table.get(tname, [])
        total_indexes += len(idx_names)

        if dbstat_available:
            t_bytes = dbstat_bytes.get(tname, 0)
            i_bytes = sum(dbstat_bytes.get(ix, 0) for ix in idx_names)
            tot_bytes: int | None = t_bytes + i_bytes
        else:
            t_bytes = None
            i_bytes = None
            tot_bytes = None

        tables.append(
            {
                "name": tname,
                "row_count": row_count,
                "column_count": len(cols),
                "columns": cols,
                "index_count": len(idx_names),
                "table_bytes": t_bytes,
                "index_bytes": i_bytes,
                "total_bytes": tot_bytes,
            }
        )

    tables.sort(
        key=lambda t: (
            -(t["total_bytes"] or 0),
            -t["row_count"],
            t["name"],
        )
    )

    return {
        "sqlite_version": sqlite3.sqlite_version,
        "page_size": page_size,
        "page_count": page_count,
        "freelist_count": freelist_count,
        "allocated_bytes": page_size * page_count,
        "journal_mode": journal_mode,
        "dbstat_available": dbstat_available,
        "table_count": len(tables),
        "index_count": total_indexes,
        "total_rows": total_rows,
        "tables": tables,
    }


def get_configuration_view(connection: sqlite3.Connection) -> dict[str, Any]:
    """Return current ScanRoot configurations, historical snapshots, and SQLite schema structure."""

    root_rows = connection.execute(
        """
        SELECT id, path, label, is_active, config_json, created_at, retired_at
        FROM scan_root
        ORDER BY id ASC
        """
    ).fetchall()

    roots = []
    for r in root_rows:
        parsed = _parse_json(r["config_json"])
        config_hash = (
            compute_config_hash(parsed)
            if isinstance(parsed, dict)
            else (compute_config_hash(r["config_json"]) if r["config_json"] else None)
        )
        roots.append(
            {
                "id": int(r["id"]),
                "path": r["path"],
                "label": r["label"],
                "is_active": bool(r["is_active"]),
                "config": parsed,
                "config_hash": config_hash,
                "created_at": r["created_at"],
                "retired_at": r["retired_at"],
            }
        )

    run_rows = connection.execute(
        """
        SELECT
            sr.id,
            sr.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            sr.status,
            sr.scanner_version,
            sr.config_hash,
            sr.config_snapshot,
            sr.started_at,
            sr.completed_at
        FROM scan_run sr
        JOIN scan_root r ON r.id = sr.scan_root_id
        ORDER BY sr.started_at DESC, sr.id DESC
        """
    ).fetchall()

    snapshots_by_hash: dict[str, dict[str, Any]] = {}
    for rr in run_rows:
        chash = str(rr["config_hash"])
        if chash not in snapshots_by_hash:
            snapshots_by_hash[chash] = {
                "config_hash": chash,
                "config_snapshot": _parse_json(rr["config_snapshot"]),
                "scan_runs": [],
            }
        snapshots_by_hash[chash]["scan_runs"].append(
            {
                "id": int(rr["id"]),
                "scan_root_id": int(rr["scan_root_id"]),
                "scan_root_label": rr["scan_root_label"],
                "scan_root_path": rr["scan_root_path"],
                "status": rr["status"],
                "scanner_version": rr["scanner_version"],
                "started_at": rr["started_at"],
                "completed_at": rr["completed_at"],
            }
        )

    return {
        "scan_roots": roots,
        "historical_snapshots": list(snapshots_by_hash.values()),
        "database_structure": _inspect_database_structure(connection),
    }
