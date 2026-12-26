"""Phase 4 Preservation engine: classification, approval-gated operations, quarantine, and restore.

Implements ADR 0003 and the AGENTS.md 7-step safety workflow:
  1. Discover
  2. Compare
  3. Recommend
  4. Obtain explicit user approval
  5. Quarantine / Execute (with dry-run default)
  6. Verify (SHA-256 before and after every write)
  7. Never perform automatic permanent deletion
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

from .catalog import (
    VALID_PRESERVATION_OP_STATUSES,
    VALID_PRESERVATION_OP_TYPES,
    VALID_SCAN_ROOT_ROLES,
    create_file,
    create_file_version,
    initialize_catalog,
    update_file_state,
    update_photo_status,
    utc_now,
)
from .scanner_v2 import filesystem_timestamp, sha256_file

VALID_PRESERVATION_STATES = frozenset(
    {"preserved", "new", "missing", "deleted", "quarantined", "restorable"}
)


class PreservationError(Exception):
    """Base error for Phase 4 preservation workflows."""


class PreservationNotFoundError(PreservationError):
    """Raised when a target entity or operation does not exist."""


class PreservationValidationError(PreservationError):
    """Raised when inputs or preconditions are invalid."""


class PreservationApprovalError(PreservationError):
    """Raised when attempting to execute an operation without explicit approval."""


def _parse_json(raw: str | None) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _resolve_quarantine_dir(
    connection: sqlite3.Connection,
    *,
    explicit_dir: Path | None = None,
    scan_root_id: int | None = None,
) -> Path | None:
    if explicit_dir is not None:
        return explicit_dir.expanduser()

    if scan_root_id is not None:
        row = connection.execute(
            "SELECT quarantine_path FROM scan_root_role WHERE scan_root_id = ?",
            (scan_root_id,),
        ).fetchone()
        if row and row["quarantine_path"]:
            return Path(str(row["quarantine_path"])).expanduser()

    env_dir = os.environ.get("BILDER_QUARANTINE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return None


def _is_dir_writable(path: Path) -> bool:
    check = path
    while not check.exists() and check != check.parent:
        check = check.parent
    return check.exists() and os.access(check, os.W_OK)


# ---------------------------------------------------------------------------
# 1. ScanRoot Role Policies (Canonical NAS Archive vs. External Source)
# ---------------------------------------------------------------------------


def list_scan_root_roles(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return every ScanRoot along with its canonical/external preservation role."""

    initialize_catalog(connection)
    rows = connection.execute(
        """
        SELECT
            r.id,
            r.path,
            r.label,
            r.is_active,
            COALESCE(rr.role, 'canonical') AS role,
            rr.quarantine_path,
            rr.updated_at AS role_updated_at,
            (SELECT COUNT(*) FROM file f WHERE f.scan_root_id = r.id AND f.state = 'present') AS present_files,
            (SELECT COUNT(*) FROM file f WHERE f.scan_root_id = r.id AND f.state = 'missing') AS missing_files
        FROM scan_root r
        LEFT JOIN scan_root_role rr ON rr.scan_root_id = r.id
        ORDER BY r.id ASC
        """
    ).fetchall()
    return [
        {
            "scan_root_id": int(r["id"]),
            "path": r["path"],
            "label": r["label"],
            "is_active": bool(r["is_active"]),
            "role": str(r["role"]),
            "quarantine_path": r["quarantine_path"],
            "role_updated_at": r["role_updated_at"],
            "present_files": int(r["present_files"]),
            "missing_files": int(r["missing_files"]),
        }
        for r in rows
    ]


def set_scan_root_role(
    connection: sqlite3.Connection,
    scan_root_id: int,
    *,
    role: str,
    quarantine_path: str | None = None,
) -> dict[str, Any]:
    """Designate a ScanRoot as 'canonical' (NAS archive) or 'external'."""

    if role not in VALID_SCAN_ROOT_ROLES:
        raise PreservationValidationError(
            f"Invalid scan root role '{role}'. Use 'canonical' or 'external'."
        )

    initialize_catalog(connection)
    root = connection.execute(
        "SELECT id, path, label FROM scan_root WHERE id = ?",
        (scan_root_id,),
    ).fetchone()
    if root is None:
        raise PreservationNotFoundError(f"ScanRoot #{scan_root_id} not found.")

    now = utc_now()
    cleaned_qpath = (
        quarantine_path.strip()
        if isinstance(quarantine_path, str) and quarantine_path.strip()
        else None
    )
    connection.execute(
        """
        INSERT INTO scan_root_role (scan_root_id, role, quarantine_path, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(scan_root_id) DO UPDATE SET
            role = excluded.role,
            quarantine_path = COALESCE(excluded.quarantine_path, scan_root_role.quarantine_path),
            updated_at = excluded.updated_at
        """,
        (scan_root_id, role, cleaned_qpath, now),
    )
    connection.commit()

    return {
        "scan_root_id": int(root["id"]),
        "path": root["path"],
        "label": root["label"],
        "role": role,
        "quarantine_path": cleaned_qpath,
        "updated_at": now,
    }


# ---------------------------------------------------------------------------
# 2. Deterministic Six-State Classification & Previously-Deleted Detection
# ---------------------------------------------------------------------------


def classify_all_photos(
    connection: sqlite3.Connection,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically classify every Photo into its preservation state.

    Returns (classified_photos, previously_deleted_matches).
    """

    initialize_catalog(connection)

    role_by_root: dict[int, str] = {
        r["scan_root_id"]: r["role"] for r in list_scan_root_roles(connection)
    }

    deleted_rows = connection.execute(
        "SELECT photo_id, sha256, reason, deleted_at FROM deleted_content_fingerprint"
    ).fetchall()
    deleted_photo_ids: set[int] = {int(r["photo_id"]) for r in deleted_rows}
    deleted_by_sha256: dict[str, list[dict[str, Any]]] = {}
    for dr in deleted_rows:
        deleted_by_sha256.setdefault(str(dr["sha256"]), []).append(
            {
                "deleted_photo_id": int(dr["photo_id"]),
                "reason": dr["reason"],
                "deleted_at": dr["deleted_at"],
            }
        )

    active_quarantine_rows = connection.execute(
        """
        SELECT id, photo_id, file_id, original_root_id, original_rel_path, quarantine_path, sha256, size_bytes, quarantined_at
        FROM quarantine_item
        WHERE state = 'quarantined'
        ORDER BY id ASC
        """
    ).fetchall()
    quarantine_by_photo: dict[int, list[dict[str, Any]]] = {}
    for qr in active_quarantine_rows:
        quarantine_by_photo.setdefault(int(qr["photo_id"]), []).append(dict(qr))

    photo_rows = connection.execute(
        "SELECT id, status, created_at, updated_at FROM photo ORDER BY id ASC"
    ).fetchall()

    file_rows = connection.execute(
        """
        SELECT
            f.id,
            f.photo_id,
            f.scan_root_id,
            r.path AS scan_root_path,
            r.label AS scan_root_label,
            f.rel_path,
            f.filename,
            f.state,
            fv.sha256 AS latest_sha256,
            fv.size_bytes AS latest_size_bytes
        FROM file f
        JOIN scan_root r ON r.id = f.scan_root_id
        LEFT JOIN (
            SELECT file_id, MAX(id) AS max_id
            FROM file_version
            GROUP BY file_id
        ) lv ON lv.file_id = f.id
        LEFT JOIN file_version fv ON fv.id = lv.max_id
        ORDER BY f.id ASC
        """
    ).fetchall()

    files_by_photo: dict[int, list[dict[str, Any]]] = {}
    for fr in file_rows:
        entry = dict(fr)
        entry["root_role"] = role_by_root.get(int(fr["scan_root_id"]), "canonical")
        files_by_photo.setdefault(int(fr["photo_id"]), []).append(entry)

    classified: list[dict[str, Any]] = []
    reappearances: list[dict[str, Any]] = []

    for prow in photo_rows:
        pid = int(prow["id"])
        pfiles = files_by_photo.get(pid, [])
        q_items = quarantine_by_photo.get(pid, [])

        canonical_present = [
            f for f in pfiles if f["root_role"] == "canonical" and f["state"] == "present"
        ]
        canonical_missing = [
            f for f in pfiles if f["root_role"] == "canonical" and f["state"] == "missing"
        ]
        external_present = [
            f for f in pfiles if f["root_role"] == "external" and f["state"] == "present"
        ]

        # Check previously-deleted reappearance on present files
        matched_deleted: list[dict[str, Any]] = []
        for f in [*canonical_present, *external_present]:
            sha = f.get("latest_sha256")
            if sha and sha in deleted_by_sha256:
                for match in deleted_by_sha256[sha]:
                    if match["deleted_photo_id"] != pid or pid in deleted_photo_ids:
                        matched_deleted.append(
                            {
                                "photo_id": pid,
                                "file_id": int(f["id"]),
                                "rel_path": f["rel_path"],
                                "sha256": sha,
                                **match,
                            }
                        )
        if matched_deleted:
            reappearances.extend(matched_deleted)

        # Six-state classification per docs/current_plan.md & ADR 0003
        is_restorable = False
        if pid in deleted_photo_ids and not canonical_present and not external_present:
            pstate = "deleted"
        elif canonical_present:
            pstate = "preserved"
        elif q_items:
            pstate = "quarantined"
            is_restorable = True
        elif canonical_missing and external_present:
            pstate = "restorable"
            is_restorable = True
        elif external_present:
            pstate = "new"
        else:
            pstate = "missing"

        classified.append(
            {
                "photo_id": pid,
                "photo_status": prow["status"],
                "preservation_state": pstate,
                "is_restorable": is_restorable,
                "previously_deleted_match": len(matched_deleted) > 0,
                "canonical_present_count": len(canonical_present),
                "canonical_missing_count": len(canonical_missing),
                "external_present_count": len(external_present),
                "quarantined_count": len(q_items),
                "primary_rel_path": pfiles[0]["rel_path"] if pfiles else None,
                "files": [
                    {
                        "id": int(f["id"]),
                        "scan_root_id": int(f["scan_root_id"]),
                        "scan_root_label": f["scan_root_label"],
                        "root_role": f["root_role"],
                        "rel_path": f["rel_path"],
                        "state": f["state"],
                        "sha256": f["latest_sha256"],
                        "size_bytes": f["latest_size_bytes"],
                    }
                    for f in pfiles
                ],
                "quarantine_items": q_items,
            }
        )

    return classified, reappearances


def get_preservation_summary(
    connection: sqlite3.Connection,
    *,
    quarantine_dir: Path | None = None,
) -> dict[str, Any]:
    """Return counts across all 6 preservation states, root roles, and pending operations."""

    classified, reappearances = classify_all_photos(connection)
    counts = {state: 0 for state in sorted(VALID_PRESERVATION_STATES)}
    for item in classified:
        counts[item["preservation_state"]] += 1
        # Also count quarantined items in restorable metric if helpful
    restorable_total = sum(1 for item in classified if item["is_restorable"])

    op_rows = connection.execute(
        "SELECT status, COUNT(*) AS count FROM preservation_operation GROUP BY status"
    ).fetchall()
    ops_by_status = {str(r["status"]): int(r["count"]) for r in op_rows}

    q_dir = _resolve_quarantine_dir(connection, explicit_dir=quarantine_dir)

    return {
        "counts": {
            "total_photos": len(classified),
            "preserved": counts["preserved"],
            "new": counts["new"],
            "missing": counts["missing"],
            "deleted": counts["deleted"],
            "quarantined": counts["quarantined"],
            "restorable": restorable_total,
            "previously_deleted_matches": len(reappearances),
        },
        "operations": {
            "recommended": ops_by_status.get("recommended", 0),
            "approved": ops_by_status.get("approved", 0),
            "verified": ops_by_status.get("verified", 0),
            "rejected": ops_by_status.get("rejected", 0),
            "failed": ops_by_status.get("failed", 0),
        },
        "scan_roots": list_scan_root_roles(connection),
        "quarantine": {
            "configured": q_dir is not None,
            "path": str(q_dir) if q_dir is not None else None,
            "writable": _is_dir_writable(q_dir) if q_dir is not None else False,
        },
        "previously_deleted_reappearances": reappearances,
    }


def list_preservation_photos(
    connection: sqlite3.Connection,
    *,
    state: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List Photos filtered by Phase 4 preservation state."""

    if state and state not in VALID_PRESERVATION_STATES:
        raise PreservationValidationError(f"Invalid preservation state: {state}")

    classified, _ = classify_all_photos(connection)
    if state == "restorable":
        filtered = [c for c in classified if c["is_restorable"]]
    elif state:
        filtered = [c for c in classified if c["preservation_state"] == state]
    else:
        filtered = classified

    return {
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "photos": filtered[offset : offset + limit],
    }


# ---------------------------------------------------------------------------
# 3. Recommendation Discovery (Discover → Compare → Recommend)
# ---------------------------------------------------------------------------


def _has_open_operation(
    connection: sqlite3.Connection,
    *,
    operation_type: str,
    photo_id: int,
    file_id: int | None,
) -> bool:
    if file_id is None:
        row = connection.execute(
            """
            SELECT id FROM preservation_operation
            WHERE operation_type = ? AND photo_id = ? AND file_id IS NULL
              AND status IN ('recommended', 'approved')
            LIMIT 1
            """,
            (operation_type, photo_id),
        ).fetchone()
    else:
        row = connection.execute(
            """
            SELECT id FROM preservation_operation
            WHERE operation_type = ? AND photo_id = ? AND file_id = ?
              AND status IN ('recommended', 'approved')
            LIMIT 1
            """,
            (operation_type, photo_id, file_id),
        ).fetchone()
    return row is not None


def recommend_operation(
    connection: sqlite3.Connection,
    *,
    operation_type: str,
    photo_id: int,
    file_id: int | None = None,
    source_path: str | None = None,
    target_path: str | None = None,
    sha256_before: str | None = None,
    reason: str,
    details: dict[str, Any] | None = None,
    commit: bool = True,
    validate_photo: bool = True,
) -> int:
    """Insert a new 'recommended' preservation operation (never auto-approved)."""

    if operation_type not in VALID_PRESERVATION_OP_TYPES:
        raise PreservationValidationError(f"Invalid operation_type: {operation_type}")

    if validate_photo:
        initialize_catalog(connection)
        photo = connection.execute(
            "SELECT id FROM photo WHERE id = ?", (photo_id,)
        ).fetchone()
        if photo is None:
            raise PreservationNotFoundError(f"Photo #{photo_id} not found.")

    now = utc_now()
    cursor = connection.execute(
        """
        INSERT INTO preservation_operation (
            operation_type,
            status,
            photo_id,
            file_id,
            source_path,
            target_path,
            sha256_before,
            reason,
            dry_run,
            details_json,
            created_at,
            updated_at
        )
        VALUES (?, 'recommended', ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
        """,
        (
            operation_type,
            photo_id,
            file_id,
            source_path,
            target_path,
            sha256_before,
            reason,
            json.dumps(details, sort_keys=True) if details is not None else None,
            now,
            now,
        ),
    )
    if commit:
        connection.commit()
    return int(cursor.lastrowid)


def analyze_preservation_recommendations(
    connection: sqlite3.Connection,
    *,
    quarantine_dir: Path | None = None,
) -> dict[str, Any]:
    """Compare catalog state and create 'recommended' preservation operations (read-only on disk)."""

    t0 = time.perf_counter()
    initialize_catalog(connection)
    roots = list_scan_root_roles(connection)
    canonical_roots = [r for r in roots if r["role"] == "canonical" and r["is_active"]]
    root_path_by_id = {r["scan_root_id"]: r["path"] for r in roots}

    classified, reappearances = classify_all_photos(connection)
    q_dir = _resolve_quarantine_dir(connection, explicit_dir=quarantine_dir)

    # Preload open operations in one query to avoid per-candidate SQL lookups
    open_ops: set[tuple[str, int, int | None]] = {
        (
            str(r["operation_type"]),
            int(r["photo_id"]),
            int(r["file_id"]) if r["file_id"] is not None else None,
        )
        for r in connection.execute(
            """
            SELECT operation_type, photo_id, file_id
            FROM preservation_operation
            WHERE status IN ('recommended', 'approved')
            """
        ).fetchall()
    }

    created_ids: list[int] = []
    counts = {"preserve_to_nas": 0, "quarantine_file": 0, "restore_file": 0}

    for item in classified:
        pid = item["photo_id"]
        pstate = item["preservation_state"]

        # 1. External-only 'new' photo -> recommend Preserve to NAS (skip previously-deleted matches!)
        if pstate == "new" and not item["previously_deleted_match"] and canonical_roots:
            ext_files = [
                f for f in item["files"] if f["root_role"] == "external" and f["state"] == "present"
            ]
            if ext_files:
                src = ext_files[0]
                op_key = ("preserve_to_nas", pid, int(src["id"]))
                if op_key not in open_ops:
                    open_ops.add(op_key)
                    src_root = root_path_by_id[src["scan_root_id"]]
                    canonical_root = canonical_roots[0]
                    src_abs = str(Path(src_root) / src["rel_path"])
                    target_abs = str(
                        Path(canonical_root["path"]) / "preserved" / src["rel_path"]
                    )
                    op_id = recommend_operation(
                        connection,
                        operation_type="preserve_to_nas",
                        photo_id=pid,
                        file_id=src["id"],
                        source_path=src_abs,
                        target_path=target_abs,
                        sha256_before=src["sha256"],
                        reason=(
                            f"Photo #{pid} exists only on external source "
                            f"({src['scan_root_label'] or src['scan_root_id']}); "
                            "preserve a verified copy onto the canonical NAS archive."
                        ),
                        details={
                            "target_scan_root_id": canonical_root["scan_root_id"],
                            "target_rel_path": f"preserved/{src['rel_path']}",
                        },
                        commit=False,
                        validate_photo=False,
                    )
                    created_ids.append(op_id)
                    counts["preserve_to_nas"] += 1

        # 2. Preserved Photo with exact-SHA-256 physical duplicates -> recommend quarantining extra copy
        if pstate == "preserved":
            present_files = [f for f in item["files"] if f["state"] == "present" and f["sha256"]]
            by_hash: dict[str, list[dict[str, Any]]] = {}
            for pf in present_files:
                by_hash.setdefault(str(pf["sha256"]), []).append(pf)

            for sha, copies in by_hash.items():
                if len(copies) < 2:
                    continue
                # Keep canonical copy first (lowest file_id); recommend quarantining extra copies
                copies.sort(key=lambda c: (0 if c["root_role"] == "canonical" else 1, c["id"]))
                kept = copies[0]
                if kept["root_role"] != "canonical":
                    continue
                for redundant in copies[1:]:
                    op_key = ("quarantine_file", pid, int(redundant["id"]))
                    if op_key in open_ops:
                        continue
                    open_ops.add(op_key)
                    src_root = root_path_by_id[redundant["scan_root_id"]]
                    kept_root = root_path_by_id[kept["scan_root_id"]]
                    src_abs = str(Path(src_root) / redundant["rel_path"])
                    kept_abs = str(Path(kept_root) / kept["rel_path"])
                    q_target = (
                        str(q_dir / Path(redundant["rel_path"]).name)
                        if q_dir is not None
                        else None
                    )
                    op_id = recommend_operation(
                        connection,
                        operation_type="quarantine_file",
                        photo_id=pid,
                        file_id=redundant["id"],
                        source_path=src_abs,
                        target_path=q_target,
                        sha256_before=sha,
                        reason=(
                            f"Exact SHA-256 duplicate of preserved canonical File #{kept['id']} "
                            f"({kept['rel_path']}); recommend quarantine (never automatic deletion)."
                        ),
                        details={
                            "kept_file_id": kept["id"],
                            "kept_scan_root_id": kept["scan_root_id"],
                            "kept_scan_root_label": kept["scan_root_label"],
                            "kept_rel_path": kept["rel_path"],
                            "kept_path": kept_abs,
                            "scan_root_id": redundant["scan_root_id"],
                            "scan_root_label": redundant["scan_root_label"],
                            "rel_path": redundant["rel_path"],
                        },
                        commit=False,
                        validate_photo=False,
                    )
                    created_ids.append(op_id)
                    counts["quarantine_file"] += 1

        # 3. Restorable missing canonical file with present external backup -> recommend restore
        if pstate == "restorable":
            missing_canon = [
                f for f in item["files"] if f["root_role"] == "canonical" and f["state"] == "missing"
            ]
            ext_present = [
                f for f in item["files"] if f["root_role"] == "external" and f["state"] == "present"
            ]
            if missing_canon and ext_present:
                target_file = missing_canon[0]
                backup_file = ext_present[0]
                op_key = ("restore_file", pid, int(target_file["id"]))
                if op_key not in open_ops:
                    open_ops.add(op_key)
                    src_abs = str(
                        Path(root_path_by_id[backup_file["scan_root_id"]]) / backup_file["rel_path"]
                    )
                    dst_abs = str(
                        Path(root_path_by_id[target_file["scan_root_id"]]) / target_file["rel_path"]
                    )
                    op_id = recommend_operation(
                        connection,
                        operation_type="restore_file",
                        photo_id=pid,
                        file_id=target_file["id"],
                        source_path=src_abs,
                        target_path=dst_abs,
                        sha256_before=backup_file["sha256"],
                        reason=(
                            f"Canonical File #{target_file['id']} ({target_file['rel_path']}) is missing "
                            f"but a verified copy exists on external source File #{backup_file['id']}."
                        ),
                        details={"backup_file_id": backup_file["id"]},
                        commit=False,
                        validate_photo=False,
                    )
                    created_ids.append(op_id)
                    counts["restore_file"] += 1

    if created_ids:
        connection.commit()

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    return {
        "created_count": len(created_ids),
        "created_operation_ids": created_ids,
        "by_type": counts,
        "previously_deleted_reappearances": len(reappearances),
        "photos_evaluated": len(classified),
        "elapsed_ms": elapsed_ms,
    }


def bulk_decide_operations(
    connection: sqlite3.Connection,
    *,
    operation_ids: list[int],
    action: str,
    approved_by: str = "user",
    note: str | None = None,
) -> dict[str, Any]:
    """Explicitly approve or reject multiple recommended preservation operations (never auto-executes)."""

    if action not in {"approve", "reject"}:
        raise PreservationValidationError("action must be 'approve' or 'reject'.")
    unique_ids = sorted({int(i) for i in operation_ids if int(i) > 0})
    if not unique_ids:
        return {"action": action, "updated_count": 0, "skipped_count": 0}

    initialize_catalog(connection)
    now = utc_now()
    actor = approved_by.strip() or "user"
    updated = 0
    skipped = 0

    for op_id in unique_ids:
        row = connection.execute(
            "SELECT id, status, details_json FROM preservation_operation WHERE id = ?",
            (op_id,),
        ).fetchone()
        if row is None or row["status"] != "recommended":
            skipped += 1
            continue
        if action == "approve":
            connection.execute(
                """
                UPDATE preservation_operation
                SET status = 'approved',
                    approved_by = ?,
                    approved_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (actor, now, now, op_id),
            )
        else:
            details = _parse_json(row["details_json"])
            if not isinstance(details, dict):
                details = {}
            if note and note.strip():
                details["rejection_note"] = note.strip()
            connection.execute(
                """
                UPDATE preservation_operation
                SET status = 'rejected',
                    details_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(details, sort_keys=True), now, op_id),
            )
        updated += 1

    if updated:
        connection.commit()

    return {
        "action": action,
        "updated_count": updated,
        "skipped_count": skipped,
    }


# ---------------------------------------------------------------------------
# 4. Operation Ledger, Explicit Approval Gate & Verified Execution
# ---------------------------------------------------------------------------


def _format_operation_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "operation_type": row["operation_type"],
        "status": row["status"],
        "photo_id": int(row["photo_id"]),
        "file_id": int(row["file_id"]) if row["file_id"] is not None else None,
        "source_path": row["source_path"],
        "target_path": row["target_path"],
        "sha256_before": row["sha256_before"],
        "sha256_after": row["sha256_after"],
        "reason": row["reason"],
        "dry_run": bool(row["dry_run"]),
        "approved_by": row["approved_by"],
        "approved_at": row["approved_at"],
        "executed_at": row["executed_at"],
        "verified_at": row["verified_at"],
        "details": _parse_json(row["details_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _enrich_operation_details(
    connection: sqlite3.Connection,
    formatted: dict[str, Any],
) -> dict[str, Any]:
    """Ensure duplicate quarantine operations expose both full paths (kept + candidate)."""

    details = formatted.get("details")
    if (
        formatted["operation_type"] == "quarantine_file"
        and isinstance(details, dict)
        and details.get("kept_file_id") is not None
        and not details.get("kept_path")
    ):
        kept_row = connection.execute(
            """
            SELECT f.id, f.scan_root_id, f.rel_path, r.path AS root_path, r.label AS root_label
            FROM file f
            JOIN scan_root r ON r.id = f.scan_root_id
            WHERE f.id = ?
            """,
            (int(details["kept_file_id"]),),
        ).fetchone()
        if kept_row is not None:
            details = dict(details)
            details["kept_scan_root_id"] = int(kept_row["scan_root_id"])
            details["kept_scan_root_label"] = kept_row["root_label"]
            details["kept_rel_path"] = kept_row["rel_path"]
            details["kept_path"] = str(
                Path(str(kept_row["root_path"])) / str(kept_row["rel_path"])
            )
            formatted["details"] = details
    return formatted


def list_operations(
    connection: sqlite3.Connection,
    *,
    status: str | None = None,
    operation_type: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List preservation operations in reverse chronological order."""

    initialize_catalog(connection)
    if status and status not in VALID_PRESERVATION_OP_STATUSES:
        raise PreservationValidationError(f"Invalid operation status: {status}")
    if operation_type and operation_type not in VALID_PRESERVATION_OP_TYPES:
        raise PreservationValidationError(f"Invalid operation type: {operation_type}")

    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if operation_type:
        clauses.append("operation_type = ?")
        params.append(operation_type)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        connection.execute(
            f"SELECT COUNT(*) AS count FROM preservation_operation {where_sql}",
            params,
        ).fetchone()["count"]
    )
    rows = connection.execute(
        f"""
        SELECT *
        FROM preservation_operation
        {where_sql}
        ORDER BY id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "operations": [
            _enrich_operation_details(connection, _format_operation_row(r))
            for r in rows
        ],
    }


def swap_duplicate_operation(
    connection: sqlite3.Connection,
    operation_id: int,
    *,
    quarantine_dir: Path | None = None,
) -> dict[str, Any]:
    """Swap which copy is kept vs. proposed for quarantine on a recommended duplicate op."""

    initialize_catalog(connection)
    row = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?",
        (operation_id,),
    ).fetchone()
    if row is None:
        raise PreservationNotFoundError(f"Preservation operation #{operation_id} not found.")
    if row["operation_type"] != "quarantine_file":
        raise PreservationValidationError(
            "Only 'quarantine_file' duplicate operations can swap kept/quarantined copies."
        )
    if row["status"] != "recommended":
        raise PreservationValidationError(
            f"Operation #{operation_id} must be in status 'recommended' to swap (current: '{row['status']}')."
        )

    details = _parse_json(row["details_json"])
    if not isinstance(details, dict) or details.get("kept_file_id") is None:
        raise PreservationValidationError(
            f"Operation #{operation_id} has no paired kept duplicate file to swap with."
        )
    if row["file_id"] is None:
        raise PreservationValidationError(
            f"Operation #{operation_id} has no candidate file_id."
        )

    old_cand_id = int(row["file_id"])
    old_kept_id = int(details["kept_file_id"])

    def _load_file_with_root(fid: int) -> sqlite3.Row:
        frow = connection.execute(
            """
            SELECT
                f.id,
                f.photo_id,
                f.scan_root_id,
                f.rel_path,
                f.filename,
                f.state,
                r.path AS root_path,
                r.label AS root_label
            FROM file f
            JOIN scan_root r ON r.id = f.scan_root_id
            WHERE f.id = ?
            """,
            (fid,),
        ).fetchone()
        if frow is None:
            raise PreservationNotFoundError(f"File #{fid} not found.")
        return frow

    new_kept = _load_file_with_root(old_cand_id)
    new_cand = _load_file_with_root(old_kept_id)

    new_kept_abs = str(Path(str(new_kept["root_path"])) / str(new_kept["rel_path"]))
    new_cand_abs = str(Path(str(new_cand["root_path"])) / str(new_cand["rel_path"]))

    q_dir = _resolve_quarantine_dir(
        connection,
        explicit_dir=quarantine_dir,
        scan_root_id=int(new_cand["scan_root_id"]),
    )
    new_target = str(q_dir / str(new_cand["filename"])) if q_dir is not None else None

    new_details = dict(details)
    new_details.update(
        {
            "kept_file_id": int(new_kept["id"]),
            "kept_scan_root_id": int(new_kept["scan_root_id"]),
            "kept_scan_root_label": new_kept["root_label"],
            "kept_rel_path": new_kept["rel_path"],
            "kept_path": new_kept_abs,
            "scan_root_id": int(new_cand["scan_root_id"]),
            "scan_root_label": new_cand["root_label"],
            "rel_path": new_cand["rel_path"],
        }
    )
    new_reason = (
        f"Exact SHA-256 duplicate of preserved File #{new_kept['id']} "
        f"({new_kept['rel_path']}); recommend quarantine (never automatic deletion)."
    )
    now = utc_now()
    connection.execute(
        """
        UPDATE preservation_operation
        SET file_id = ?,
            source_path = ?,
            target_path = ?,
            reason = ?,
            details_json = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (
            int(new_cand["id"]),
            new_cand_abs,
            new_target,
            new_reason,
            json.dumps(new_details, sort_keys=True),
            now,
            operation_id,
        ),
    )
    connection.commit()
    updated = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?",
        (operation_id,),
    ).fetchone()
    return _enrich_operation_details(connection, _format_operation_row(updated))


def approve_operation(
    connection: sqlite3.Connection,
    operation_id: int,
    *,
    approved_by: str = "user",
) -> dict[str, Any]:
    """Explicitly approve a 'recommended' preservation operation."""

    initialize_catalog(connection)
    row = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?",
        (operation_id,),
    ).fetchone()
    if row is None:
        raise PreservationNotFoundError(f"Preservation operation #{operation_id} not found.")
    if row["status"] != "recommended":
        raise PreservationValidationError(
            f"Operation #{operation_id} cannot be approved from status '{row['status']}'."
        )

    now = utc_now()
    connection.execute(
        """
        UPDATE preservation_operation
        SET status = 'approved',
            approved_by = ?,
            approved_at = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (approved_by.strip() or "user", now, now, operation_id),
    )
    connection.commit()
    updated = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?",
        (operation_id,),
    ).fetchone()
    return _format_operation_row(updated)


def reject_operation(
    connection: sqlite3.Connection,
    operation_id: int,
    *,
    note: str | None = None,
) -> dict[str, Any]:
    """Explicitly reject a 'recommended' or 'approved' preservation operation."""

    initialize_catalog(connection)
    row = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?",
        (operation_id,),
    ).fetchone()
    if row is None:
        raise PreservationNotFoundError(f"Preservation operation #{operation_id} not found.")
    if row["status"] not in {"recommended", "approved"}:
        raise PreservationValidationError(
            f"Operation #{operation_id} cannot be rejected from status '{row['status']}'."
        )

    details = _parse_json(row["details_json"])
    if not isinstance(details, dict):
        details = {}
    if note and note.strip():
        details["rejection_note"] = note.strip()

    now = utc_now()
    connection.execute(
        """
        UPDATE preservation_operation
        SET status = 'rejected',
            details_json = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (json.dumps(details, sort_keys=True), now, operation_id),
    )
    connection.commit()
    updated = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?",
        (operation_id,),
    ).fetchone()
    return _format_operation_row(updated)


def _copy_and_verify(src: Path, dst: Path, expected_sha256: str) -> str:
    """Copy src -> temp file -> verify SHA-256 -> atomic move to dst (no clobber)."""

    if dst.exists():
        raise PreservationValidationError(
            f"Refusing to overwrite existing destination file: {dst}"
        )
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst.with_name(f".{dst.name}.bilder-tmp")
    try:
        shutil.copy2(src, tmp_dst)
        actual_sha256 = sha256_file(tmp_dst)
        if actual_sha256 != expected_sha256:
            raise PreservationError(
                f"Post-write SHA-256 verification failed: expected {expected_sha256}, got {actual_sha256}"
            )
        os.replace(tmp_dst, dst)
        return actual_sha256
    except Exception:
        if tmp_dst.exists():
            tmp_dst.unlink(missing_ok=True)
        raise


def execute_operation(
    connection: sqlite3.Connection,
    operation_id: int,
    *,
    dry_run: bool = True,
    confirm: bool = False,
    quarantine_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute an explicitly APPROVED preservation operation (dry-run by default)."""

    initialize_catalog(connection)
    row = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?",
        (operation_id,),
    ).fetchone()
    if row is None:
        raise PreservationNotFoundError(f"Preservation operation #{operation_id} not found.")

    if row["status"] != "approved":
        raise PreservationApprovalError(
            f"Operation #{operation_id} must be explicitly approved before execution "
            f"(current status: '{row['status']}')."
        )

    if not dry_run and not confirm:
        raise PreservationValidationError(
            "Real filesystem execution requires both dry_run=False and confirm=True."
        )

    op_type = str(row["operation_type"])
    photo_id = int(row["photo_id"])
    file_id = int(row["file_id"]) if row["file_id"] is not None else None
    details = _parse_json(row["details_json"])
    if not isinstance(details, dict):
        details = {}

    if op_type == "mark_deleted":
        fp_rows = connection.execute(
            """
            SELECT DISTINCT fv.sha256
            FROM file f
            JOIN file_version fv ON fv.file_id = f.id
            WHERE f.photo_id = ?
            """,
            (photo_id,),
        ).fetchall()
        digests = [str(r["sha256"]) for r in fp_rows]

        if dry_run:
            return {
                "dry_run": True,
                "verified": False,
                "plan": {
                    "operation_id": operation_id,
                    "operation_type": op_type,
                    "photo_id": photo_id,
                    "fingerprints_to_record": len(digests),
                    "disk_modified": False,
                },
                "operation": _format_operation_row(row),
            }

        now = utc_now()
        for sha in digests:
            connection.execute(
                """
                INSERT OR IGNORE INTO deleted_content_fingerprint (
                    photo_id, sha256, operation_id, reason, deleted_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (photo_id, sha, operation_id, row["reason"], now),
            )
        update_photo_status(connection, photo_id, "missing", updated_at=now)
        connection.execute(
            """
            UPDATE preservation_operation
            SET status = 'verified',
                dry_run = 0,
                executed_at = ?,
                verified_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (now, now, now, operation_id),
        )
        connection.commit()
        updated = connection.execute(
            "SELECT * FROM preservation_operation WHERE id = ?", (operation_id,)
        ).fetchone()
        return {
            "dry_run": False,
            "verified": True,
            "fingerprints_recorded": len(digests),
            "operation": _format_operation_row(updated),
        }

    # Filesystem-backed operations: preserve_to_nas, quarantine_file, restore_file
    src_path_str = row["source_path"]
    if not src_path_str:
        raise PreservationValidationError(f"Operation #{operation_id} has no source_path.")
    src_path = Path(src_path_str)
    if not src_path.is_file():
        raise PreservationValidationError(f"Source file not found on disk: {src_path}")

    live_sha256 = sha256_file(src_path)
    expected_before = row["sha256_before"]
    if expected_before and live_sha256 != expected_before:
        raise PreservationError(
            f"Source file SHA-256 changed since recommendation "
            f"(expected {expected_before}, live {live_sha256}). Aborting safely."
        )

    if op_type == "quarantine_file":
        scan_root_id = details.get("scan_root_id")
        if scan_root_id is None and file_id is not None:
            frow = connection.execute(
                "SELECT scan_root_id, rel_path FROM file WHERE id = ?", (file_id,)
            ).fetchone()
            if frow is not None:
                scan_root_id = int(frow["scan_root_id"])
                details.setdefault("rel_path", frow["rel_path"])

        q_base = _resolve_quarantine_dir(
            connection,
            explicit_dir=quarantine_dir,
            scan_root_id=scan_root_id,
        )
        if q_base is None:
            raise PreservationValidationError(
                "No quarantine directory is configured. Set BILDER_QUARANTINE_DIR "
                "or a per-root quarantine_path before executing quarantine operations."
            )
        dst_path = q_base / f"op-{operation_id}" / src_path.name
    else:
        if not row["target_path"]:
            raise PreservationValidationError(f"Operation #{operation_id} has no target_path.")
        dst_path = Path(str(row["target_path"]))

    if dry_run:
        return {
            "dry_run": True,
            "verified": False,
            "plan": {
                "operation_id": operation_id,
                "operation_type": op_type,
                "photo_id": photo_id,
                "file_id": file_id,
                "source_path": str(src_path),
                "target_path": str(dst_path),
                "size_bytes": src_path.stat().st_size,
                "sha256_before": live_sha256,
                "target_writable": _is_dir_writable(dst_path.parent),
                "target_already_exists": dst_path.exists(),
            },
            "operation": _format_operation_row(row),
        }

    # Real verified execution
    now = utc_now()
    try:
        size_bytes = src_path.stat().st_size
        mtime_iso = filesystem_timestamp(src_path.stat().st_mtime)
        verified_sha = _copy_and_verify(src_path, dst_path, live_sha256)

        if op_type == "quarantine_file":
            # Only remove original source AFTER verified quarantine copy exists!
            src_path.unlink()
            if file_id is not None:
                frow = connection.execute(
                    "SELECT scan_root_id, rel_path FROM file WHERE id = ?", (file_id,)
                ).fetchone()
                orig_root_id = int(frow["scan_root_id"]) if frow else int(details["scan_root_id"])
                orig_rel = str(frow["rel_path"]) if frow else str(details.get("rel_path", src_path.name))
                connection.execute(
                    """
                    INSERT INTO quarantine_item (
                        photo_id, file_id, operation_id, original_root_id,
                        original_rel_path, quarantine_path, sha256, size_bytes,
                        state, quarantined_at, notes
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'quarantined', ?, ?)
                    """,
                    (
                        photo_id,
                        file_id,
                        operation_id,
                        orig_root_id,
                        orig_rel,
                        str(dst_path),
                        verified_sha,
                        size_bytes,
                        now,
                        row["reason"],
                    ),
                )
                update_file_state(connection, file_id, "excluded", updated_at=now)

            present_remaining = int(
                connection.execute(
                    "SELECT COUNT(*) AS count FROM file WHERE photo_id = ? AND state = 'present'",
                    (photo_id,),
                ).fetchone()["count"]
            )
            if present_remaining == 0:
                update_photo_status(connection, photo_id, "quarantined", updated_at=now)

        elif op_type == "preserve_to_nas":
            target_root_id = details.get("target_scan_root_id")
            target_rel = details.get("target_rel_path")
            if target_root_id is not None and target_rel:
                new_fid = create_file(
                    connection,
                    photo_id=photo_id,
                    scan_root_id=int(target_root_id),
                    rel_path=str(target_rel),
                    filename=dst_path.name,
                    state="present",
                )
                create_file_version(
                    connection,
                    file_id=new_fid,
                    sha256=verified_sha,
                    size_bytes=size_bytes,
                    filesystem_mtime=mtime_iso,
                )
                details["created_file_id"] = new_fid

        elif op_type == "restore_file":
            q_item_id = details.get("quarantine_item_id")
            if q_item_id is not None:
                connection.execute(
                    """
                    UPDATE quarantine_item
                    SET state = 'restored', restored_at = ?
                    WHERE id = ?
                    """,
                    (now, int(q_item_id)),
                )
            if file_id is not None:
                update_file_state(connection, file_id, "present", updated_at=now)
            update_photo_status(connection, photo_id, "active", updated_at=now)

        connection.execute(
            """
            UPDATE preservation_operation
            SET status = 'verified',
                target_path = ?,
                sha256_before = ?,
                sha256_after = ?,
                dry_run = 0,
                executed_at = ?,
                verified_at = ?,
                details_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                str(dst_path),
                live_sha256,
                verified_sha,
                now,
                now,
                json.dumps(details, sort_keys=True),
                now,
                operation_id,
            ),
        )
        connection.commit()

    except Exception as exc:
        details["error"] = str(exc)
        connection.execute(
            """
            UPDATE preservation_operation
            SET status = 'failed',
                dry_run = 0,
                details_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(details, sort_keys=True), utc_now(), operation_id),
        )
        connection.commit()
        raise

    updated = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?", (operation_id,)
    ).fetchone()
    return {
        "dry_run": False,
        "verified": True,
        "operation": _format_operation_row(updated),
    }


# ---------------------------------------------------------------------------
# 5. Quarantine Inventory & Restore Request
# ---------------------------------------------------------------------------


def list_quarantine_items(
    connection: sqlite3.Connection,
    *,
    state: str | None = None,
) -> list[dict[str, Any]]:
    """Return quarantined/restored/purged items with original root metadata."""

    initialize_catalog(connection)
    clauses: list[str] = []
    params: list[Any] = []
    if state:
        clauses.append("q.state = ?")
        params.append(state)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    rows = connection.execute(
        f"""
        SELECT
            q.*,
            r.path AS original_root_path,
            r.label AS original_root_label
        FROM quarantine_item q
        JOIN scan_root r ON r.id = q.original_root_id
        {where_sql}
        ORDER BY q.id DESC
        """,
        params,
    ).fetchall()

    return [
        {
            "id": int(r["id"]),
            "photo_id": int(r["photo_id"]),
            "file_id": int(r["file_id"]),
            "operation_id": int(r["operation_id"]),
            "original_root_id": int(r["original_root_id"]),
            "original_root_path": r["original_root_path"],
            "original_root_label": r["original_root_label"],
            "original_rel_path": r["original_rel_path"],
            "quarantine_path": r["quarantine_path"],
            "sha256": r["sha256"],
            "size_bytes": int(r["size_bytes"]),
            "state": r["state"],
            "quarantined_at": r["quarantined_at"],
            "restored_at": r["restored_at"],
            "purged_at": r["purged_at"],
            "notes": r["notes"],
        }
        for r in rows
    ]


def request_restore_for_quarantine_item(
    connection: sqlite3.Connection,
    item_id: int,
) -> dict[str, Any]:
    """Create a 'recommended' restore_file operation for a quarantined item."""

    initialize_catalog(connection)
    row = connection.execute(
        """
        SELECT q.*, r.path AS original_root_path
        FROM quarantine_item q
        JOIN scan_root r ON r.id = q.original_root_id
        WHERE q.id = ?
        """,
        (item_id,),
    ).fetchone()
    if row is None:
        raise PreservationNotFoundError(f"Quarantine item #{item_id} not found.")
    if row["state"] != "quarantined":
        raise PreservationValidationError(
            f"Quarantine item #{item_id} is in state '{row['state']}', not 'quarantined'."
        )

    restore_target = str(Path(str(row["original_root_path"])) / str(row["original_rel_path"]))
    op_id = recommend_operation(
        connection,
        operation_type="restore_file",
        photo_id=int(row["photo_id"]),
        file_id=int(row["file_id"]),
        source_path=str(row["quarantine_path"]),
        target_path=restore_target,
        sha256_before=str(row["sha256"]),
        reason=f"Restore quarantined item #{item_id} back to {row['original_rel_path']}.",
        details={"quarantine_item_id": item_id},
    )
    op_row = connection.execute(
        "SELECT * FROM preservation_operation WHERE id = ?", (op_id,)
    ).fetchone()
    return _format_operation_row(op_row)
