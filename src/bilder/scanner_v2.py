"""Phase 2C deterministic filesystem scanner for the ADR 0001 SQLite catalogue.

Implements the deterministic discovery, classification, content hashing,
identity association, move detection, incremental rescanning, safe missing
reconciliation, and append-only audit event pipeline defined in:
- docs/architecture.md
- docs/data-model.md
- docs/decisions/0001-phase-2-schema.md
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .catalog import (
    canonical_config_json,
    connect_catalog,
    create_file,
    create_file_version,
    create_finding,
    create_photo,
    create_scan_root,
    create_scan_run,
    finish_scan_run,
    initialize_catalog,
    move_file,
    record_scan_event,
    update_file_state,
    update_photo_status,
)
from .metadata import extract_and_record_file_metadata, record_extracted_observations
from .metadata_extract import extract_file_metadata
from .sources import is_hidden_entry

SCANNER_VERSION = __version__

IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".png",
        ".heic",
        ".heif",
        ".tif",
        ".tiff",
        ".webp",
        ".gif",
        ".bmp",
    }
)

RAW_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".dng",
        ".nef",
        ".cr2",
        ".cr3",
        ".arw",
        ".orf",
        ".rw2",
        ".raf",
        ".pef",
        ".srw",
    }
)

COMPANION_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".jpg", ".jpeg", ".heic", ".heif"}
)

SUPPORTED_PHOTO_EXTENSIONS: frozenset[str] = IMAGE_EXTENSIONS | RAW_EXTENSIONS

VIDEO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".3gp", ".mts", ".m2ts", ".wmv"}
)

SIDECAR_EXTENSIONS: frozenset[str] = frozenset(
    {".xmp", ".aae", ".thm", ".pp3", ".dop"}
)


class Phase2ScanCancelledError(Exception):
    """Raised when a Phase 2C scan is cancelled before completion."""


@dataclass
class ScanSummary:
    scan_run_id: int
    scan_root_id: int
    status: str
    discovered: int = 0
    unchanged: int = 0
    modified: int = 0
    moved: int = 0
    missing: int = 0
    restored: int = 0
    findings: int = 0
    findings_missing: int = 0
    conflicts: int = 0
    errors: int = 0
    bytes_hashed: int = 0
    metadata_observations: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "discovered": self.discovered,
            "unchanged": self.unchanged,
            "modified": self.modified,
            "moved": self.moved,
            "missing": self.missing,
            "restored": self.restored,
            "findings": self.findings,
            "findings_missing": self.findings_missing,
            "conflicts": self.conflicts,
            "errors": self.errors,
            "bytes_hashed": self.bytes_hashed,
            "metadata_observations": self.metadata_observations,
        }


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Calculate the SHA-256 hex digest of a file."""

    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def filesystem_timestamp(timestamp: float) -> str:
    """Convert a POSIX timestamp to an ISO-8601 UTC string."""

    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


def build_root_config(
    *,
    root_path: Path,
    include_hidden: bool = False,
    follow_symlinks: bool = False,
    supported_extensions: frozenset[str] = SUPPORTED_PHOTO_EXTENSIONS,
) -> dict[str, Any]:
    """Build the reproducible ScanRoot configuration snapshot."""

    return {
        "path": str(root_path),
        "recursive": True,
        "follow_symlinks": follow_symlinks,
        "include_hidden": include_hidden,
        "supported_extensions": sorted(supported_extensions),
        "exclude_patterns": (
            []
            if include_hidden
            else ["@eaDir/**", "#recycle/**", "**/.DS_Store", "**/Thumbs.db"]
        ),
        "retain_candidate_findings": True,
    }


def classify_non_photo(path: Path) -> str:
    """Classify a non-photo filesystem object for Finding tracking."""

    ext = path.suffix.lower()
    if ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in SIDECAR_EXTENSIONS:
        return "sidecar"
    return "unsupported_format"


def _get_or_create_scan_root(
    connection: sqlite3.Connection,
    *,
    path_str: str,
    label: str | None,
    config: dict[str, Any],
) -> int:
    row = connection.execute(
        "SELECT id, label, config_json FROM scan_root WHERE path = ?",
        (path_str,),
    ).fetchone()

    config_json = canonical_config_json(config)
    if row is not None:
        root_id = int(row["id"])
        updates: list[str] = []
        params: list[Any] = []
        if label and row["label"] != label:
            updates.append("label = ?")
            params.append(label)
        if row["config_json"] != config_json:
            updates.append("config_json = ?")
            params.append(config_json)
        if updates:
            params.append(root_id)
            connection.execute(
                f"UPDATE scan_root SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            connection.commit()
        return root_id

    return create_scan_root(
        connection,
        path=path_str,
        label=label,
        is_active=True,
        config=config,
    )


def _walk_deterministic(
    root: Path,
    *,
    include_hidden: bool,
    follow_symlinks: bool,
    cancel_event: threading.Event | None = None,
) -> list[tuple[str, Path]]:
    """Return regular files in deterministic sorted relative-path order."""

    discovered: list[tuple[str, Path]] = []

    for dirpath, dirnames, filenames in os.walk(root, followlinks=follow_symlinks):
        if cancel_event is not None and cancel_event.is_set():
            raise Phase2ScanCancelledError("Scan cancelled during discovery.")
        # Prune hidden/system directories and symlinks in deterministic order
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            if not include_hidden and is_hidden_entry(dname):
                continue
            full_dir = Path(dirpath) / dname
            if not follow_symlinks and full_dir.is_symlink():
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            if not include_hidden and is_hidden_entry(fname):
                continue
            full_file = Path(dirpath) / fname
            if not follow_symlinks and full_file.is_symlink():
                continue
            if not full_file.is_file():
                continue
            rel_path = full_file.relative_to(root).as_posix()
            discovered.append((rel_path, full_file))

    discovered.sort(key=lambda item: item[0])
    return discovered


def _find_exact_hash_photos(
    connection: sqlite3.Connection,
    sha256: str,
) -> list[int]:
    """Return distinct logical Photo IDs currently possessing a present File with sha256."""

    rows = connection.execute(
        """
        SELECT DISTINCT f.photo_id
        FROM file f
        JOIN file_version fv ON fv.file_id = f.id
        WHERE fv.id = (
            SELECT MAX(fv2.id) FROM file_version fv2 WHERE fv2.file_id = f.id
        )
          AND fv.sha256 = ?
          AND f.state = 'present'
        ORDER BY f.photo_id ASC
        """,
        (sha256,),
    ).fetchall()
    return [int(r["photo_id"]) for r in rows]


def _find_raw_jpeg_companion_photo(
    connection: sqlite3.Connection,
    *,
    scan_root_id: int,
    rel_path: str,
) -> int | None:
    """Return an existing Photo ID if rel_path is a RAW+JPEG companion in the same folder."""

    p = Path(rel_path)
    ext = p.suffix.lower()
    if ext in RAW_EXTENSIONS:
        target_exts = COMPANION_IMAGE_EXTENSIONS
    elif ext in COMPANION_IMAGE_EXTENSIONS:
        target_exts = RAW_EXTENSIONS
    else:
        return None

    parent_posix = "" if str(p.parent) == "." else p.parent.as_posix()
    stem_lower = p.stem.lower()

    if parent_posix:
        prefix = f"{parent_posix}/"
        rows = connection.execute(
            """
            SELECT id, photo_id, rel_path, filename
            FROM file
            WHERE scan_root_id = ?
              AND state = 'present'
              AND rel_path LIKE ?
            ORDER BY id ASC
            """,
            (scan_root_id, f"{prefix}%"),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT id, photo_id, rel_path, filename
            FROM file
            WHERE scan_root_id = ?
              AND state = 'present'
              AND rel_path NOT LIKE '%/%'
            ORDER BY id ASC
            """,
            (scan_root_id,),
        ).fetchall()

    for r in rows:
        candidate_rel = str(r["rel_path"])
        candidate_path = Path(candidate_rel)
        candidate_parent = (
            "" if str(candidate_path.parent) == "." else candidate_path.parent.as_posix()
        )
        if candidate_parent != parent_posix:
            continue
        if (
            candidate_path.stem.lower() == stem_lower
            and candidate_path.suffix.lower() in target_exts
        ):
            return int(r["photo_id"])
    return None


def scan_catalog(
    database_path: str | Path,
    source_path: str | Path,
    label: str | None = None,
    *,
    include_hidden: bool = False,
    follow_symlinks: bool = False,
    verify_hashes: bool = False,
    supported_extensions: frozenset[str] = SUPPORTED_PHOTO_EXTENSIONS,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> ScanSummary:
    """Scan a directory deterministically into the Phase 2 ADR 0001 SQLite catalogue."""

    root = Path(source_path).expanduser().resolve()
    root_str = str(root)
    effective_label = label or root.name or root_str
    config = build_root_config(
        root_path=root,
        include_hidden=include_hidden,
        follow_symlinks=follow_symlinks,
        supported_extensions=supported_extensions,
    )

    connection = connect_catalog(database_path)
    try:
        initialize_catalog(connection)
        # Give SQLite a 16 MB in-RAM page cache for fast bulk catalog updates on Pi 4
        connection.execute("PRAGMA cache_size = -16000")

        # Check availability BEFORE modifying existing state
        if not root.exists() or not root.is_dir():
            existing_root = connection.execute(
                "SELECT id FROM scan_root WHERE path = ?", (root_str,)
            ).fetchone()
            if existing_root is not None:
                root_id = int(existing_root["id"])
                run_id = create_scan_run(
                    connection,
                    scan_root_id=root_id,
                    scanner_version=SCANNER_VERSION,
                    config_snapshot=config,
                    status="running",
                )
                record_scan_event(
                    connection,
                    scan_run_id=run_id,
                    event_type="root_unavailable",
                    entity_type="scan_root",
                    entity_id=root_id,
                    rel_path="",
                    details={
                        "path": root_str,
                        "reason": "path_missing_or_not_directory",
                        "missing_detection_skipped": True,
                    },
                )
                summary = ScanSummary(
                    scan_run_id=run_id,
                    scan_root_id=root_id,
                    status="failed",
                    errors=1,
                )
                finish_scan_run(
                    connection,
                    run_id,
                    status="failed",
                    summary={**summary.to_dict(), "error_reason": "root_unavailable"},
                )
                return summary

            if not root.exists():
                raise FileNotFoundError(f"Source path does not exist: {root}")
            raise NotADirectoryError(f"Source path is not a directory: {root}")

        scan_root_id = _get_or_create_scan_root(
            connection,
            path_str=root_str,
            label=effective_label,
            config=config,
        )
        scan_run_id = create_scan_run(
            connection,
            scan_root_id=scan_root_id,
            scanner_version=SCANNER_VERSION,
            config_snapshot=config,
            status="running",
        )

        summary = ScanSummary(
            scan_run_id=scan_run_id,
            scan_root_id=scan_root_id,
            status="running",
        )
        files_processed = 0
        files_total = 0

        def emit_progress(
            current_file: str | None,
            *,
            phase: str = "hashing",
            phase_detail: str | None = None,
            phase_processed: int | None = None,
            phase_total: int | None = None,
        ) -> None:
            if progress_callback is not None:
                p_done = (
                    phase_processed
                    if phase_processed is not None
                    else files_processed
                )
                p_tot = (
                    phase_total
                    if phase_total is not None
                    else files_total
                )
                progress_callback(
                    {
                        "scan_run_id": scan_run_id,
                        "scan_session_id": scan_run_id,
                        "files_processed": files_processed,
                        "files_total": files_total,
                        "bytes_hashed": summary.bytes_hashed,
                        "current_file": current_file,
                        "phase": phase,
                        "phase_detail": phase_detail,
                        "phase_processed": p_done,
                        "phase_total": p_tot,
                    }
                )

        emit_progress(
            None,
            phase="discovering",
            phase_detail="Discovering files…",
        )

        try:
            # Load existing tracked Files for this root (with latest version)
            existing_file_rows = connection.execute(
                """
                SELECT
                    f.id,
                    f.photo_id,
                    f.rel_path,
                    f.filename,
                    f.state,
                    fv.id AS latest_version_id,
                    fv.sha256 AS latest_sha256,
                    fv.size_bytes AS latest_size_bytes,
                    fv.filesystem_mtime AS latest_mtime
                FROM file f
                LEFT JOIN file_version fv
                    ON fv.id = (
                        SELECT MAX(fv2.id)
                        FROM file_version fv2
                        WHERE fv2.file_id = f.id
                    )
                WHERE f.scan_root_id = ?
                ORDER BY f.id ASC
                """,
                (scan_root_id,),
            ).fetchall()
            existing_by_path: dict[str, dict[str, Any]] = {
                str(r["rel_path"]): dict(r) for r in existing_file_rows
            }

            # Load existing Findings for this root
            existing_finding_rows = connection.execute(
                """
                SELECT id, rel_path, state, classification, classified_file_id
                FROM finding
                WHERE scan_root_id = ?
                ORDER BY id ASC
                """,
                (scan_root_id,),
            ).fetchall()
            existing_findings_by_path: dict[str, dict[str, Any]] = {
                str(r["rel_path"]): dict(r) for r in existing_finding_rows
            }

            discovered_entries = _walk_deterministic(
                root,
                include_hidden=include_hidden,
                follow_symlinks=follow_symlinks,
                cancel_event=cancel_event,
            )
            files_total = len(discovered_entries)
            emit_progress(
                None,
                phase="hashing",
                phase_detail=f"Starting scan of {files_total:,} files…",
                phase_processed=0,
                phase_total=files_total,
            )

            # Pre-index all .xmp sidecars in memory so metadata extraction never runs NAS iterdir()/stat()
            known_xmp_by_dir: dict[Path, dict[str, Path]] = {}
            for _rel, full_file in discovered_entries:
                if full_file.suffix.lower() == ".xmp":
                    known_xmp_by_dir.setdefault(full_file.parent, {})[
                        full_file.name.lower()
                    ] = full_file

            # Pre-load file_version_ids that already have metadata so rescans skip per-file COUNT queries
            versions_with_metadata: set[int] = {
                int(r["file_version_id"])
                for r in connection.execute(
                    "SELECT DISTINCT file_version_id FROM metadata_observation WHERE file_version_id IS NOT NULL"
                ).fetchall()
            }

            seen_file_paths: set[str] = set()
            seen_finding_paths: set[str] = set()
            pending_new_photos: list[dict[str, Any]] = []

            # Pass 1: Observe every discovered regular file
            for rel_path, full_path in discovered_entries:
                if cancel_event is not None and cancel_event.is_set():
                    raise Phase2ScanCancelledError("Scan cancelled.")

                try:
                    stat = full_path.stat()
                except OSError as exc:
                    summary.errors += 1
                    record_scan_event(
                        connection,
                        scan_run_id=scan_run_id,
                        event_type="error",
                        entity_type="scan_root",
                        entity_id=scan_root_id,
                        rel_path=rel_path,
                        details={"stage": "stat", "error": str(exc)},
                    )
                    continue

                size_bytes = int(stat.st_size)
                mtime_iso = filesystem_timestamp(stat.st_mtime)
                ext = full_path.suffix.lower()

                if ext in supported_extensions:
                    existing = existing_by_path.get(rel_path)
                    if existing is not None:
                        seen_file_paths.add(rel_path)
                        file_id = int(existing["id"])
                        photo_id = int(existing["photo_id"])

                        if existing["state"] == "missing":
                            update_file_state(connection, file_id, "present", commit=False)
                            photo_row = connection.execute(
                                "SELECT status FROM photo WHERE id = ?",
                                (photo_id,),
                            ).fetchone()
                            if photo_row and photo_row["status"] == "missing":
                                update_photo_status(connection, photo_id, "active", commit=False)
                            record_scan_event(
                                connection,
                                scan_run_id=scan_run_id,
                                event_type="file_restored",
                                entity_type="file",
                                entity_id=file_id,
                                rel_path=rel_path,
                                details={"photo_id": photo_id},
                                commit=False,
                            )
                            summary.restored += 1

                        if (
                            not verify_hashes
                            and existing["latest_version_id"] is not None
                            and int(existing["latest_size_bytes"]) == size_bytes
                            and str(existing["latest_mtime"]) == mtime_iso
                        ):
                            # Backfill Phase 3 metadata on unchanged files scanned before Phase 3
                            latest_ver_id = int(existing["latest_version_id"])
                            if latest_ver_id not in versions_with_metadata:
                                summary.metadata_observations += (
                                    extract_and_record_file_metadata(
                                        connection,
                                        photo_id=photo_id,
                                        file_id=file_id,
                                        file_version_id=latest_ver_id,
                                        scan_run_id=scan_run_id,
                                        file_path=full_path,
                                        root_path=root,
                                        filesystem_mtime=mtime_iso,
                                        known_xmp_by_dir=known_xmp_by_dir,
                                        commit=False,
                                    )
                                )
                                versions_with_metadata.add(latest_ver_id)
                            summary.unchanged += 1
                            files_processed += 1
                            if files_processed % 250 == 0:
                                connection.commit()
                            emit_progress(rel_path)
                            continue

                        try:
                            digest = sha256_file(full_path)
                        except OSError as exc:
                            summary.errors += 1
                            record_scan_event(
                                connection,
                                scan_run_id=scan_run_id,
                                event_type="error",
                                entity_type="file",
                                entity_id=file_id,
                                rel_path=rel_path,
                                details={"stage": "hash", "error": str(exc)},
                            )
                            continue

                        summary.bytes_hashed += size_bytes

                        if existing["latest_sha256"] == digest:
                            summary.unchanged += 1
                        else:
                            new_ver_id = create_file_version(
                                connection,
                                file_id=file_id,
                                sha256=digest,
                                size_bytes=size_bytes,
                                filesystem_mtime=mtime_iso,
                                commit=False,
                            )
                            summary.metadata_observations += (
                                extract_and_record_file_metadata(
                                    connection,
                                    photo_id=photo_id,
                                    file_id=file_id,
                                    file_version_id=new_ver_id,
                                    scan_run_id=scan_run_id,
                                    file_path=full_path,
                                    root_path=root,
                                    filesystem_mtime=mtime_iso,
                                    known_xmp_by_dir=known_xmp_by_dir,
                                    commit=False,
                                )
                            )
                            record_scan_event(
                                connection,
                                scan_run_id=scan_run_id,
                                event_type="file_modified",
                                entity_type="file",
                                entity_id=file_id,
                                rel_path=rel_path,
                                details={
                                    "photo_id": photo_id,
                                    "previous_version_id": existing["latest_version_id"],
                                    "new_version_id": new_ver_id,
                                    "size_bytes": size_bytes,
                                },
                                commit=False,
                            )
                            summary.modified += 1

                        files_processed += 1
                        if files_processed % 100 == 0:
                            connection.commit()
                        emit_progress(rel_path)
                    else:
                        try:
                            digest = sha256_file(full_path)
                        except OSError as exc:
                            summary.errors += 1
                            record_scan_event(
                                connection,
                                scan_run_id=scan_run_id,
                                event_type="error",
                                entity_type="scan_root",
                                entity_id=scan_root_id,
                                rel_path=rel_path,
                                details={"stage": "hash", "error": str(exc)},
                            )
                            continue

                        summary.bytes_hashed += size_bytes
                        # Extract header metadata right now while file is hot in OS page cache
                        extracted_obs = extract_file_metadata(
                            full_path,
                            root_path=root,
                            filesystem_mtime=mtime_iso,
                            known_xmp_by_dir=known_xmp_by_dir,
                        )
                        pending_new_photos.append(
                            {
                                "rel_path": rel_path,
                                "full_path": full_path,
                                "filename": full_path.name,
                                "sha256": digest,
                                "size_bytes": size_bytes,
                                "filesystem_mtime": mtime_iso,
                                "extracted_obs": extracted_obs,
                            }
                        )
                        files_processed += 1
                        emit_progress(rel_path)
                else:
                    # Non-photo file -> persistent Finding
                    seen_finding_paths.add(rel_path)
                    existing_finding = existing_findings_by_path.get(rel_path)
                    if existing_finding is not None:
                        if existing_finding["state"] == "missing":
                            connection.execute(
                                "UPDATE finding SET state = 'current' WHERE id = ?",
                                (int(existing_finding["id"]),),
                            )
                            record_scan_event(
                                connection,
                                scan_run_id=scan_run_id,
                                event_type="finding_restored",
                                entity_type="finding",
                                entity_id=int(existing_finding["id"]),
                                rel_path=rel_path,
                                commit=False,
                            )
                    else:
                        classification = classify_non_photo(full_path)
                        mime_type, _ = mimetypes.guess_type(full_path.name)
                        finding_id = create_finding(
                            connection,
                            scan_run_id=scan_run_id,
                            scan_root_id=scan_root_id,
                            rel_path=rel_path,
                            filename=full_path.name,
                            state="current",
                            classification=classification,
                            evidence={
                                "extension": ext or None,
                                "mime_type": mime_type or "application/octet-stream",
                                "size_bytes": size_bytes,
                                "filesystem_mtime": mtime_iso,
                            },
                            commit=False,
                        )
                        record_scan_event(
                            connection,
                            scan_run_id=scan_run_id,
                            event_type="finding_discovered",
                            entity_type="finding",
                            entity_id=finding_id,
                            rel_path=rel_path,
                            details={
                                "classification": classification,
                                "size_bytes": size_bytes,
                            },
                            commit=False,
                        )
                        summary.findings += 1

                    files_processed += 1
                    if files_processed % 100 == 0:
                        connection.commit()
                    emit_progress(rel_path)

            connection.commit()

            # Pass 2: Move detection, Photo association, and Missing reconciliation
            total_pending = len(pending_new_photos)
            emit_progress(
                None,
                phase="finalizing",
                phase_detail=(
                    f"Finalizing catalogue… (0 / {total_pending:,})"
                    if total_pending > 0
                    else "Finalizing catalogue…"
                ),
                phase_processed=0,
                phase_total=total_pending,
            )

            disappeared_by_sha256: dict[str, list[dict[str, Any]]] = {}
            disappeared_files: list[dict[str, Any]] = []
            for rel_path, rec in existing_by_path.items():
                if rec["state"] == "present" and rel_path not in seen_file_paths:
                    disappeared_files.append(rec)
                    sha = rec.get("latest_sha256")
                    if sha:
                        disappeared_by_sha256.setdefault(str(sha), []).append(rec)

            # Pre-load O(1) in-memory indexes for Pass 2 (eliminates O(N^2) SQL scans across 74k+ files)
            present_photos_by_sha256: dict[str, set[int]] = {}
            for r in connection.execute(
                """
                SELECT f.photo_id, fv.sha256
                FROM file f
                JOIN file_version fv ON fv.file_id = f.id
                WHERE f.state = 'present'
                  AND fv.id = (
                      SELECT MAX(fv2.id) FROM file_version fv2 WHERE fv2.file_id = f.id
                  )
                """
            ).fetchall():
                present_photos_by_sha256.setdefault(str(r["sha256"]), set()).add(
                    int(r["photo_id"])
                )

            companion_index: dict[tuple[str, str], list[tuple[str, int]]] = {}

            def _index_companion(rel_path_str: str, pid: int) -> None:
                p = Path(rel_path_str)
                ext_l = p.suffix.lower()
                if ext_l in RAW_EXTENSIONS or ext_l in COMPANION_IMAGE_EXTENSIONS:
                    parent_p = "" if str(p.parent) == "." else p.parent.as_posix()
                    companion_index.setdefault((parent_p, p.stem.lower()), []).append(
                        (ext_l, pid)
                    )

            def _lookup_companion(rel_path_str: str) -> int | None:
                p = Path(rel_path_str)
                ext_l = p.suffix.lower()
                if ext_l in RAW_EXTENSIONS:
                    target_exts = COMPANION_IMAGE_EXTENSIONS
                elif ext_l in COMPANION_IMAGE_EXTENSIONS:
                    target_exts = RAW_EXTENSIONS
                else:
                    return None
                parent_p = "" if str(p.parent) == "." else p.parent.as_posix()
                for cand_ext, cand_pid in companion_index.get(
                    (parent_p, p.stem.lower()), ()
                ):
                    if cand_ext in target_exts:
                        return cand_pid
                return None

            for r in connection.execute(
                """
                SELECT photo_id, rel_path
                FROM file
                WHERE scan_root_id = ?
                  AND state = 'present'
                ORDER BY id ASC
                """,
                (scan_root_id,),
            ).fetchall():
                _index_companion(str(r["rel_path"]), int(r["photo_id"]))

            claimed_moved_file_ids: set[int] = set()

            for pending_idx, item in enumerate(pending_new_photos, start=1):
                if cancel_event is not None and cancel_event.is_set():
                    raise Phase2ScanCancelledError("Scan cancelled during finalization.")
                if (
                    pending_idx == 1
                    or pending_idx == total_pending
                    or pending_idx % 50 == 0
                ):
                    emit_progress(
                        None,
                        phase="finalizing",
                        phase_detail=f"Finalizing catalogue… ({pending_idx:,} / {total_pending:,})",
                        phase_processed=pending_idx,
                        phase_total=total_pending,
                    )
                rel_path = item["rel_path"]
                digest = item["sha256"]
                size_bytes = item["size_bytes"]
                mtime_iso = item["filesystem_mtime"]

                # 1. Check for same-root move/rename of an identical disappeared file
                candidates = disappeared_by_sha256.get(digest, [])
                moved_source = next(
                    (c for c in candidates if int(c["id"]) not in claimed_moved_file_ids),
                    None,
                )
                if moved_source is not None:
                    file_id = int(moved_source["id"])
                    photo_id = int(moved_source["photo_id"])
                    old_path = str(moved_source["rel_path"])
                    claimed_moved_file_ids.add(file_id)

                    move_file(
                        connection,
                        file_id,
                        new_rel_path=rel_path,
                        new_filename=item["filename"],
                        commit=False,
                    )
                    _index_companion(rel_path, photo_id)
                    record_scan_event(
                        connection,
                        scan_run_id=scan_run_id,
                        event_type="file_moved",
                        entity_type="file",
                        entity_id=file_id,
                        rel_path=rel_path,
                        details={
                            "old_path": old_path,
                            "new_path": rel_path,
                            "photo_id": photo_id,
                        },
                        commit=False,
                    )
                    summary.moved += 1
                    if pending_idx % 250 == 0:
                        connection.commit()
                    continue

                # 2. New physical File: determine conservative logical Photo association in O(1)
                match_reason = "new_photo"
                matching_photos = sorted(present_photos_by_sha256.get(digest, ()))
                if len(matching_photos) == 1:
                    photo_id = matching_photos[0]
                    match_reason = "exact_sha256"
                elif len(matching_photos) > 1:
                    # Conflicting Photos already share this hash: do NOT silently merge
                    photo_id = create_photo(connection, status="active", commit=False)
                    match_reason = "hash_conflict_new_photo"
                    summary.conflicts += 1
                    record_scan_event(
                        connection,
                        scan_run_id=scan_run_id,
                        event_type="hash_conflict",
                        entity_type="photo",
                        entity_id=photo_id,
                        rel_path=rel_path,
                        details={
                            "sha256": digest,
                            "conflicting_photo_ids": [*matching_photos, photo_id],
                            "action": "flagged_for_human_review",
                        },
                        commit=False,
                    )
                else:
                    companion_photo_id = _lookup_companion(rel_path)
                    if companion_photo_id is not None:
                        photo_id = companion_photo_id
                        match_reason = "raw_jpeg_companion"
                    else:
                        photo_id = create_photo(connection, status="active", commit=False)

                file_id = create_file(
                    connection,
                    photo_id=photo_id,
                    scan_root_id=scan_root_id,
                    rel_path=rel_path,
                    filename=item["filename"],
                    state="present",
                    commit=False,
                )
                version_id = create_file_version(
                    connection,
                    file_id=file_id,
                    sha256=digest,
                    size_bytes=size_bytes,
                    filesystem_mtime=mtime_iso,
                    commit=False,
                )
                present_photos_by_sha256.setdefault(digest, set()).add(photo_id)
                _index_companion(rel_path, photo_id)

                extracted_obs = item.get("extracted_obs")
                if extracted_obs:
                    summary.metadata_observations += record_extracted_observations(
                        connection,
                        photo_id=photo_id,
                        file_id=file_id,
                        file_version_id=version_id,
                        scan_run_id=scan_run_id,
                        observations=extracted_obs,
                        commit=False,
                    )
                record_scan_event(
                    connection,
                    scan_run_id=scan_run_id,
                    event_type="file_discovered",
                    entity_type="file",
                    entity_id=file_id,
                    rel_path=rel_path,
                    details={
                        "photo_id": photo_id,
                        "match_reason": match_reason,
                    },
                    commit=False,
                )
                record_scan_event(
                    connection,
                    scan_run_id=scan_run_id,
                    event_type="version_created",
                    entity_type="file_version",
                    entity_id=version_id,
                    rel_path=rel_path,
                    details={
                        "file_id": file_id,
                        "size_bytes": size_bytes,
                    },
                    commit=False,
                )
                summary.discovered += 1
                if pending_idx % 250 == 0:
                    connection.commit()

            connection.commit()

            # 3. Mark truly disappeared Files (and Photos with 0 present Files) missing
            if cancel_event is not None and cancel_event.is_set():
                raise Phase2ScanCancelledError("Scan cancelled during finalization.")
            emit_progress(
                None,
                phase="finalizing",
                phase_detail="Finalizing catalogue — reconciling missing files…",
                phase_processed=total_pending,
                phase_total=total_pending,
            )
            affected_photo_ids: set[int] = set()
            for rec in disappeared_files:
                file_id = int(rec["id"])
                if file_id in claimed_moved_file_ids:
                    continue
                photo_id = int(rec["photo_id"])
                rel_path = str(rec["rel_path"])
                update_file_state(connection, file_id, "missing", commit=False)
                record_scan_event(
                    connection,
                    scan_run_id=scan_run_id,
                    event_type="file_missing",
                    entity_type="file",
                    entity_id=file_id,
                    rel_path=rel_path,
                    details={"photo_id": photo_id},
                    commit=False,
                )
                affected_photo_ids.add(photo_id)
                summary.missing += 1

            for photo_id in sorted(affected_photo_ids):
                present_remaining = int(
                    connection.execute(
                        "SELECT COUNT(*) AS count FROM file WHERE photo_id = ? AND state = 'present'",
                        (photo_id,),
                    ).fetchone()["count"]
                )
                if present_remaining == 0:
                    update_photo_status(connection, photo_id, "missing", commit=False)
                    record_scan_event(
                        connection,
                        scan_run_id=scan_run_id,
                        event_type="photo_missing",
                        entity_type="photo",
                        entity_id=photo_id,
                        details={"reason": "no_present_files_remaining"},
                        commit=False,
                    )

            # 4. Mark disappeared unclassified Findings missing
            for rel_path, fn in existing_findings_by_path.items():
                if fn["state"] == "current" and rel_path not in seen_finding_paths:
                    connection.execute(
                        "UPDATE finding SET state = 'missing' WHERE id = ?",
                        (int(fn["id"]),),
                    )
                    record_scan_event(
                        connection,
                        scan_run_id=scan_run_id,
                        event_type="finding_missing",
                        entity_type="finding",
                        entity_id=int(fn["id"]),
                        rel_path=rel_path,
                        commit=False,
                    )
                    summary.findings_missing += 1

            connection.commit()

            summary.status = "completed"
            finish_scan_run(
                connection,
                scan_run_id,
                status="completed",
                summary=summary.to_dict(),
            )
            return summary

        except Phase2ScanCancelledError:
            summary.status = "cancelled"
            finish_scan_run(
                connection,
                scan_run_id,
                status="cancelled",
                summary={**summary.to_dict(), "missing_detection_skipped": True},
            )
            raise
        except Exception as exc:
            summary.status = "failed"
            summary.errors += 1
            record_scan_event(
                connection,
                scan_run_id=scan_run_id,
                event_type="error",
                entity_type="scan_root",
                entity_id=scan_root_id,
                details={"stage": "scan", "error": str(exc)},
            )
            finish_scan_run(
                connection,
                scan_run_id,
                status="failed",
                summary={**summary.to_dict(), "error": str(exc)},
            )
            raise

    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for the Phase 2C deterministic catalogue scanner."""

    import argparse
    import sys

    parser = argparse.ArgumentParser(
        prog="bilder",
        description="Bilder Phase 2C deterministic photo catalogue scanner",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser(
        "scan",
        help="Scan a directory into the Phase 2 SQLite catalogue",
    )
    scan_parser.add_argument("source", type=Path, help="Directory to scan")
    scan_parser.add_argument(
        "--database",
        type=Path,
        default=Path("catalog.db"),
        help="Phase 2 SQLite catalogue path (default: catalog.db)",
    )
    scan_parser.add_argument(
        "--source-name",
        help="Human-readable label for the ScanRoot",
    )
    scan_parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include hidden/system directories and files",
    )
    scan_parser.add_argument(
        "--verify-hashes",
        action="store_true",
        help="Re-hash every tracked file even if size and mtime are unchanged",
    )

    args = parser.parse_args(argv)
    if args.command == "scan":
        try:
            summary = scan_catalog(
                database_path=args.database,
                source_path=args.source,
                label=args.source_name,
                include_hidden=args.include_hidden,
                verify_hashes=args.verify_hashes,
            )
            print(
                f"ScanRun #{summary.scan_run_id} ({summary.status}): "
                f"discovered={summary.discovered} unchanged={summary.unchanged} "
                f"modified={summary.modified} moved={summary.moved} "
                f"missing={summary.missing} findings={summary.findings} "
                f"errors={summary.errors}"
            )
            print(f"Catalogue: {args.database}")
            return 0 if summary.status == "completed" else 1
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    parser.error("Unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
