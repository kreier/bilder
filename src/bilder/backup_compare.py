"""Read-only comparison engine between the live ADR 0001 catalogue and an older SQLite backup.

Designed for long-term archive preservation auditing:
- Detects newly added files and storage growth
- Distinguishes harmless moves / deduplication from genuinely lost content
- Flags silent byte / SHA-256 changes at the same path (potential bit-rot or in-place edits)
- Compares high-level archive & curation counters without mutating either database
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .catalog import (
    has_phase2_schema,
    has_phase3_schema,
    has_phase5_schema,
)
from .inspector import connect_readonly

SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"
MAX_MODIFIED_SAMPLES = 100
MAX_LOST_SAMPLES = 100
MAX_MOVED_SAMPLES = 100
MAX_ADDED_SAMPLES = 50


class BackupCompareError(Exception):
    """Raised when an uploaded backup file cannot be opened or compared."""


@dataclass(frozen=True)
class _FileEntry:
    root_path: str
    rel_path: str
    sha256: str
    size_bytes: int


def validate_sqlite_header(data: bytes) -> None:
    """Ensure raw uploaded bytes begin with the SQLite 3 magic header."""

    if len(data) < len(SQLITE_MAGIC_HEADER) or not data.startswith(SQLITE_MAGIC_HEADER):
        raise BackupCompareError(
            "Uploaded file is not a valid SQLite 3 database (.db)."
        )


def _scalar_int(conn: sqlite3.Connection, sql: str) -> int:
    row = conn.execute(sql).fetchone()
    if row is None or row[0] is None:
        return 0
    return int(row[0])


def _collect_snapshot_summary(
    conn: sqlite3.Connection,
    *,
    db_path: Path,
    label: str,
) -> dict[str, Any]:
    """Gather high-level read-only metrics from any Phase 2+ catalogue database."""

    size_bytes = db_path.stat().st_size if db_path.is_file() else 0
    photos_active = _scalar_int(
        conn, "SELECT COUNT(*) FROM photo WHERE status = 'active'"
    )
    photos_total = _scalar_int(conn, "SELECT COUNT(*) FROM photo")
    files_present = _scalar_int(
        conn, "SELECT COUNT(*) FROM file WHERE state = 'present'"
    )
    files_missing = _scalar_int(
        conn, "SELECT COUNT(*) FROM file WHERE state = 'missing'"
    )
    scan_roots = _scalar_int(conn, "SELECT COUNT(*) FROM scan_root")
    scan_runs = _scalar_int(conn, "SELECT COUNT(*) FROM scan_run")

    latest_scan_row = conn.execute(
        """
        SELECT COALESCE(completed_at, started_at) AS ts
        FROM scan_run
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    latest_scan_at = str(latest_scan_row["ts"]) if latest_scan_row and latest_scan_row["ts"] else None

    photos_with_gps = 0
    manual_overrides = 0
    if has_phase3_schema(conn):
        photos_with_gps = _scalar_int(
            conn,
            """
            SELECT COUNT(*)
            FROM photo_metadata pm
            JOIN photo p ON p.id = pm.photo_id
            WHERE p.status = 'active'
              AND pm.gps_latitude IS NOT NULL
              AND pm.gps_longitude IS NOT NULL
            """,
        )
        manual_overrides = _scalar_int(
            conn,
            """
            SELECT COUNT(*)
            FROM metadata_observation
            WHERE source_type = 'manual' AND superseded_at IS NULL
            """,
        )

    collections = 0
    tags = 0
    people = 0
    if has_phase5_schema(conn):
        collections = _scalar_int(conn, "SELECT COUNT(*) FROM collection")
        tags = _scalar_int(conn, "SELECT COUNT(*) FROM tag")
        people = _scalar_int(conn, "SELECT COUNT(*) FROM person")

    return {
        "label": label,
        "database_size_bytes": size_bytes,
        "photos_total": photos_total,
        "photos_active": photos_active,
        "files_present": files_present,
        "files_missing": files_missing,
        "scan_roots": scan_roots,
        "scan_runs": scan_runs,
        "latest_scan_at": latest_scan_at,
        "photos_with_gps": photos_with_gps,
        "manual_overrides": manual_overrides,
        "collections": collections,
        "tags": tags,
        "people": people,
    }


def _load_present_files(conn: sqlite3.Connection) -> list[_FileEntry]:
    """Load every present physical file with its latest observed SHA-256 and byte size."""

    rows = conn.execute(
        """
        WITH latest_fv AS (
            SELECT file_id, MAX(id) AS max_id
            FROM file_version
            GROUP BY file_id
        )
        SELECT
            sr.path AS root_path,
            f.rel_path AS rel_path,
            fv.sha256 AS sha256,
            fv.size_bytes AS size_bytes
        FROM file f
        JOIN scan_root sr ON sr.id = f.scan_root_id
        JOIN latest_fv lfv ON lfv.file_id = f.id
        JOIN file_version fv ON fv.id = lfv.max_id
        WHERE f.state = 'present'
        ORDER BY sr.path ASC, f.rel_path ASC
        """
    ).fetchall()

    return [
        _FileEntry(
            root_path=str(r["root_path"]),
            rel_path=str(r["rel_path"]),
            sha256=str(r["sha256"]),
            size_bytes=int(r["size_bytes"]),
        )
        for r in rows
    ]


def compare_catalog_databases(
    current_conn: sqlite3.Connection,
    backup_path: Path,
    *,
    current_db_path: Path,
    backup_label: str | None = None,
) -> dict[str, Any]:
    """Compare an older SQLite catalogue backup against the live catalogue (strictly read-only)."""

    try:
        header = backup_path.read_bytes()[: len(SQLITE_MAGIC_HEADER)]
    except OSError as exc:
        raise BackupCompareError(f"Could not read backup file: {exc}") from exc
    validate_sqlite_header(header)

    try:
        backup_conn = connect_readonly(backup_path)
    except (OSError, sqlite3.Error) as exc:
        raise BackupCompareError(
            f"Could not open uploaded SQLite database: {exc}"
        ) from exc

    try:
        if not has_phase2_schema(backup_conn):
            raise BackupCompareError(
                "Uploaded SQLite database does not contain a Bilder Phase 2+ (ADR 0001) catalogue schema."
            )

        backup_summary = _collect_snapshot_summary(
            backup_conn,
            db_path=backup_path,
            label=backup_label or backup_path.name,
        )
        current_summary = _collect_snapshot_summary(
            current_conn,
            db_path=current_db_path,
            label=current_db_path.name,
        )

        old_entries = _load_present_files(backup_conn)
        new_entries = _load_present_files(current_conn)
    except sqlite3.Error as exc:
        raise BackupCompareError(
            f"SQLite error while inspecting backup database: {exc}"
        ) from exc
    finally:
        backup_conn.close()

    old_total_bytes = sum(e.size_bytes for e in old_entries)
    new_total_bytes = sum(e.size_bytes for e in new_entries)
    backup_summary["total_bytes"] = old_total_bytes
    current_summary["total_bytes"] = new_total_bytes

    old_roots = {e.root_path for e in old_entries}
    new_roots = {e.root_path for e in new_entries}
    # If both archives have a single scan root whose mount path changed (e.g. Pi4 vs i7),
    # match by rel_path alone so paths align cleanly across machines.
    match_by_rel_only = (
        len(old_roots) == 1
        and len(new_roots) == 1
        and old_roots != new_roots
    )

    def _key(entry: _FileEntry) -> tuple[str, str]:
        return ("", entry.rel_path) if match_by_rel_only else (entry.root_path, entry.rel_path)

    old_by_key = {_key(e): e for e in old_entries}
    new_by_key = {_key(e): e for e in new_entries}

    # Index newly added keys by sha256 (for exact move detection) and all current keys by sha256
    added_keys_by_sha: dict[str, list[tuple[str, str]]] = {}
    all_new_by_sha: dict[str, list[_FileEntry]] = {}
    for k, entry in new_by_key.items():
        all_new_by_sha.setdefault(entry.sha256, []).append(entry)
        if k not in old_by_key:
            added_keys_by_sha.setdefault(entry.sha256, []).append(k)

    unchanged_count = 0
    unchanged_bytes = 0
    modified_samples: list[dict[str, Any]] = []
    modified_count = 0

    lost_samples: list[dict[str, Any]] = []
    lost_count = 0
    lost_bytes = 0

    moved_samples: list[dict[str, Any]] = []
    moved_count = 0
    retained_elsewhere_count = 0
    consumed_new_keys: set[tuple[str, str]] = set()

    for key, old_entry in old_by_key.items():
        new_entry = new_by_key.get(key)
        if new_entry is not None:
            if new_entry.sha256 == old_entry.sha256:
                unchanged_count += 1
                unchanged_bytes += new_entry.size_bytes
            else:
                modified_count += 1
                if len(modified_samples) < MAX_MODIFIED_SAMPLES:
                    modified_samples.append(
                        {
                            "rel_path": old_entry.rel_path,
                            "root_path": new_entry.root_path,
                            "old_sha256": old_entry.sha256,
                            "new_sha256": new_entry.sha256,
                            "old_size_bytes": old_entry.size_bytes,
                            "new_size_bytes": new_entry.size_bytes,
                        }
                    )
            continue

        # Path is no longer present — check if identical bytes still exist elsewhere
        added_candidates = added_keys_by_sha.get(old_entry.sha256)
        matched_added_key: tuple[str, str] | None = None
        if added_candidates:
            while added_candidates:
                cand = added_candidates.pop(0)
                if cand not in consumed_new_keys:
                    matched_added_key = cand
                    break

        if matched_added_key is not None:
            consumed_new_keys.add(matched_added_key)
            dest = new_by_key[matched_added_key]
            moved_count += 1
            if len(moved_samples) < MAX_MOVED_SAMPLES:
                moved_samples.append(
                    {
                        "old_path": old_entry.rel_path,
                        "new_path": dest.rel_path,
                        "sha256": old_entry.sha256,
                        "size_bytes": old_entry.size_bytes,
                        "kind": "moved",
                    }
                )
        elif old_entry.sha256 in all_new_by_sha:
            dest = all_new_by_sha[old_entry.sha256][0]
            retained_elsewhere_count += 1
            if len(moved_samples) < MAX_MOVED_SAMPLES:
                moved_samples.append(
                    {
                        "old_path": old_entry.rel_path,
                        "new_path": dest.rel_path,
                        "sha256": old_entry.sha256,
                        "size_bytes": old_entry.size_bytes,
                        "kind": "retained_elsewhere",
                    }
                )
        else:
            lost_count += 1
            lost_bytes += old_entry.size_bytes
            if len(lost_samples) < MAX_LOST_SAMPLES:
                lost_samples.append(
                    {
                        "rel_path": old_entry.rel_path,
                        "root_path": old_entry.root_path,
                        "sha256": old_entry.sha256,
                        "size_bytes": old_entry.size_bytes,
                    }
                )

    added_samples: list[dict[str, Any]] = []
    added_count = 0
    added_bytes = 0
    for key, new_entry in new_by_key.items():
        if key in old_by_key or key in consumed_new_keys:
            continue
        added_count += 1
        added_bytes += new_entry.size_bytes
        if len(added_samples) < MAX_ADDED_SAMPLES:
            added_samples.append(
                {
                    "rel_path": new_entry.rel_path,
                    "root_path": new_entry.root_path,
                    "sha256": new_entry.sha256,
                    "size_bytes": new_entry.size_bytes,
                }
            )

    delta = {
        "photos_active": current_summary["photos_active"] - backup_summary["photos_active"],
        "files_present": current_summary["files_present"] - backup_summary["files_present"],
        "total_bytes": new_total_bytes - old_total_bytes,
        "database_size_bytes": current_summary["database_size_bytes"]
        - backup_summary["database_size_bytes"],
        "photos_with_gps": current_summary["photos_with_gps"]
        - backup_summary["photos_with_gps"],
        "collections": current_summary["collections"] - backup_summary["collections"],
        "tags": current_summary["tags"] - backup_summary["tags"],
        "people": current_summary["people"] - backup_summary["people"],
        "manual_overrides": current_summary["manual_overrides"]
        - backup_summary["manual_overrides"],
    }

    return {
        "read_only": True,
        "root_path_remapped": match_by_rel_only,
        "backup": backup_summary,
        "current": current_summary,
        "delta": delta,
        "changes": {
            "unchanged_count": unchanged_count,
            "unchanged_bytes": unchanged_bytes,
            "added_count": added_count,
            "added_bytes": added_bytes,
            "added_samples": added_samples,
            "lost_count": lost_count,
            "lost_bytes": lost_bytes,
            "lost_samples": lost_samples,
            "moved_count": moved_count,
            "retained_elsewhere_count": retained_elsewhere_count,
            "moved_samples": moved_samples,
            "modified_sha256_count": modified_count,
            "modified_sha256_samples": modified_samples,
        },
    }
