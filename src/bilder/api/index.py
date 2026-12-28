"""FastAPI router implementing the shared photo-diff Index API v1.

Contract source of truth: https://github.com/kreier/photo-diff
  - spec/openapi.yaml (GET /api/v1/index)
  - spec/index.schema.json (schema_version "1.0")
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import mimetypes
import os
import posixpath
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ..catalog import connect_catalog, initialize_catalog

SCHEMA_VERSION = "1.0"
SOURCE_ID = "bilder"
DEFAULT_LIMIT = 5000
MAX_LIMIT = 50000
STATUSES = ("active", "quarantined", "deleted", "missing")

_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")

_EXTRA_MIME_TYPES = {
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".cr3": "image/x-canon-cr3",
    ".cr2": "image/x-canon-cr2",
    ".dng": "image/x-adobe-dng",
    ".arw": "image/x-sony-arw",
    ".nef": "image/x-nikon-nef",
    ".raf": "image/x-fujifilm-raf",
    ".orf": "image/x-olympus-orf",
    ".rw2": "image/x-panasonic-rw2",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".mov": "video/quicktime",
    ".mp4": "video/mp4",
    ".m4v": "video/x-m4v",
}


def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _to_iso_utc(value: str | None) -> str | None:
    """Normalize a SQLite or ISO timestamp string to RFC 3339 UTC (`...Z`)."""

    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None

    candidate = raw
    if " " in candidate and "T" not in candidate:
        candidate = candidate.replace(" ", "T", 1)
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"

    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        return None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)

    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_since(raw_since: str | None) -> tuple[str | None, str | None]:
    """Return (iso_utc, sqlite_comparable) or raise ValueError."""

    if raw_since is None or not raw_since.strip():
        return None, None
    iso = _to_iso_utc(raw_since)
    if iso is None:
        raise ValueError(
            "Invalid 'since' parameter; expected ISO 8601 UTC timestamp "
            "(e.g. '2026-12-01T00:00:00Z')."
        )
    # Match SQLite CURRENT_TIMESTAMP style ('YYYY-MM-DD HH:MM:SS') or ISO for comparison.
    return iso, iso


def _normalize_path(raw_path: str | None) -> str | None:
    if not raw_path:
        return None
    normalized = unicodedata.normalize("NFC", raw_path).replace("\\", "/")
    normalized = normalized.lstrip("/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    normalized = posixpath.normpath(normalized)
    if normalized in {"", "."} or normalized.startswith("/") or normalized == ".." or normalized.startswith("../"):
        return None
    return normalized


def _normalize_sha256(value: str | None) -> str | None:
    if not value:
        return None
    lower = str(value).strip().lower()
    return lower if _SHA256_RE.match(lower) else None


def _guess_mime_type(path: str) -> str | None:
    suffix = posixpath.splitext(path)[1].lower()
    if suffix in _EXTRA_MIME_TYPES:
        return _EXTRA_MIME_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(path)
    return guessed


def _encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(token: str) -> dict[str, Any]:
    try:
        padded = token + "=" * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(decoded.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError("Invalid pagination cursor.") from exc
    if not isinstance(data, dict):
        raise ValueError("Invalid pagination cursor.")
    return data


def _extract_bearer_token(request: Request) -> str | None:
    header = request.headers.get("Authorization", "").strip()
    if not header:
        return None
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def _unauthorized_response(message: str) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={
            "error": "unauthorized",
            "message": message,
        },
        headers={"WWW-Authenticate": 'Bearer realm="photo-diff-index"'},
    )


def _error_response(status_code: int, error: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": error,
            "message": message,
        },
    )


# Base SQL selects one row per tracked physical file along with its latest
# file_version, latest quarantine_item, scan_root_role, and any matching
# deleted_content_fingerprint.
_BASE_ROWS_CTE = """
WITH latest_fv AS (
    SELECT fv1.file_id, fv1.sha256, fv1.size_bytes, fv1.observed_at
    FROM file_version fv1
    INNER JOIN (
        SELECT file_id, MAX(id) AS max_id
        FROM file_version
        GROUP BY file_id
    ) fv2 ON fv1.id = fv2.max_id
),
latest_qi AS (
    SELECT qi1.file_id, qi1.original_rel_path, qi1.state, qi1.notes,
           qi1.sha256, qi1.size_bytes, qi1.quarantined_at, qi1.restored_at, qi1.purged_at
    FROM quarantine_item qi1
    INNER JOIN (
        SELECT file_id, MAX(id) AS max_id
        FROM quarantine_item
        GROUP BY file_id
    ) qi2 ON qi1.id = qi2.max_id
),
index_rows AS (
    SELECT
        f.id AS file_id,
        f.photo_id AS photo_id,
        f.rel_path AS rel_path,
        f.state AS file_state,
        f.created_at AS file_created_at,
        f.updated_at AS file_updated_at,
        p.status AS photo_status,
        p.updated_at AS photo_updated_at,
        COALESCE(srr.role, 'canonical') AS root_role,
        COALESCE(fv.sha256, qi.sha256) AS sha256,
        COALESCE(fv.size_bytes, qi.size_bytes, 0) AS size_bytes,
        qi.original_rel_path AS qi_original_path,
        qi.state AS qi_state,
        qi.notes AS qi_notes,
        qi.quarantined_at AS qi_quarantined_at,
        qi.purged_at AS qi_purged_at,
        dcf.reason AS dcf_reason,
        dcf.deleted_at AS dcf_deleted_at
    FROM file f
    INNER JOIN photo p ON p.id = f.photo_id
    LEFT JOIN scan_root_role srr ON srr.scan_root_id = f.scan_root_id
    LEFT JOIN latest_fv fv ON fv.file_id = f.id
    LEFT JOIN latest_qi qi ON qi.file_id = f.id
    LEFT JOIN deleted_content_fingerprint dcf
        ON dcf.photo_id = f.photo_id
        AND (fv.sha256 IS NULL OR dcf.sha256 = fv.sha256)
    WHERE f.state != 'excluded' OR qi.state IN ('quarantined', 'purged')
)
"""


def _derive_row_fields(row: sqlite3.Row) -> dict[str, Any] | None:
    """Map one joined SQLite row to a photo-diff index entry dict."""

    norm_path = _normalize_path(row["rel_path"])
    if norm_path is None:
        return None

    file_id = int(row["file_id"])
    size_bytes = max(0, int(row["size_bytes"] or 0))
    sha256 = _normalize_sha256(row["sha256"])
    file_state = str(row["file_state"] or "")
    photo_status = str(row["photo_status"] or "")
    root_role = str(row["root_role"] or "canonical")
    qi_state = row["qi_state"]
    dcf_deleted_at = row["dcf_deleted_at"]

    original_path: str | None = None
    reason: str | None = None

    if qi_state == "purged":
        status = "deleted"
        reason = row["qi_notes"] or "purged_from_quarantine"
        original_path = _normalize_path(row["qi_original_path"])
    elif qi_state == "quarantined":
        status = "quarantined"
        reason = row["qi_notes"] or "quarantined"
        original_path = _normalize_path(row["qi_original_path"])
    elif photo_status == "quarantined":
        status = "quarantined"
        reason = "photo_quarantined"
    elif dcf_deleted_at is not None:
        status = "deleted"
        reason = row["dcf_reason"] or "marked_deleted"
    elif file_state == "missing" or photo_status == "missing":
        status = "missing"
        reason = "not_found_on_last_scan"
    else:
        status = "active"

    # Keep original_path only when it differs from current path.
    if original_path == norm_path:
        original_path = None

    # Compute the most recent update timestamp across involved records.
    timestamp_candidates = [
        _to_iso_utc(row["file_updated_at"]),
        _to_iso_utc(row["photo_updated_at"]),
        _to_iso_utc(row["qi_quarantined_at"]),
        _to_iso_utc(row["qi_purged_at"]),
        _to_iso_utc(dcf_deleted_at),
    ]
    valid_timestamps = [ts for ts in timestamp_candidates if ts is not None]
    updated_at = max(valid_timestamps) if valid_timestamps else None
    first_seen_at = _to_iso_utc(row["file_created_at"])

    return {
        "id": f"file-{file_id}",
        "path": norm_path,
        "original_path": original_path,
        "size_bytes": size_bytes,
        "sha256": sha256,
        "status": status,
        "is_canonical": status == "active" and root_role == "canonical",
        "reason": reason,
        "mime_type": _guess_mime_type(norm_path),
        "first_seen_at": first_seen_at,
        "updated_at": updated_at,
    }


def _compute_summary(
    conn: sqlite3.Connection,
    *,
    include_digest: bool = True,
) -> dict[str, Any]:
    by_status = {s: {"count": 0, "size_bytes": 0} for s in STATUSES}
    total_files = 0
    total_bytes = 0
    last_modified: str | None = None
    hasher = hashlib.sha256() if include_digest else None

    cursor = conn.execute(
        _BASE_ROWS_CTE
        + """
        SELECT *
        FROM index_rows
        ORDER BY rel_path ASC, file_id ASC
        """
    )

    for row in cursor:
        entry = _derive_row_fields(row)
        if entry is None:
            continue
        status = entry["status"]
        size = entry["size_bytes"]
        total_files += 1
        total_bytes += size
        by_status[status]["count"] += 1
        by_status[status]["size_bytes"] += size

        updated_at = entry["updated_at"]
        if updated_at and (last_modified is None or updated_at > last_modified):
            last_modified = updated_at

        if hasher is not None:
            digest_line = (
                f"{entry['id']}\t{entry['path']}\t{entry['status']}\t"
                f"{size}\t{entry['sha256'] or ''}\t{updated_at or ''}\n"
            )
            hasher.update(digest_line.encode("utf-8"))

    return {
        "total_files": total_files,
        "total_bytes": total_bytes,
        "last_modified": last_modified,
        "digest_sha256": hasher.hexdigest() if hasher is not None else None,
        "by_status": by_status,
    }


def _fetch_page(
    conn: sqlite3.Connection,
    *,
    since_iso: str | None,
    after_id: int | None,
    limit: int,
) -> tuple[list[dict[str, Any]], int | None, bool]:
    params: list[Any] = []
    where_clause = ""
    if after_id is not None:
        where_clause = "WHERE file_id > ?"
        params.append(after_id)

    sql = (
        _BASE_ROWS_CTE
        + f"""
        SELECT *
        FROM index_rows
        {where_clause}
        ORDER BY file_id ASC
        """
    )

    cursor = conn.execute(sql, params)
    entries: list[dict[str, Any]] = []
    last_file_id: int | None = None
    has_more = False

    for row in cursor:
        entry = _derive_row_fields(row)
        if entry is None:
            continue
        if since_iso is not None:
            entry_updated = entry["updated_at"]
            if entry_updated is None or entry_updated < since_iso:
                continue

        if len(entries) >= limit:
            has_more = True
            break

        entries.append(entry)
        last_file_id = int(row["file_id"])

    return entries, last_file_id, has_more


def create_index_router(
    *,
    catalog_database_path: Path,
    api_token: str | None = None,
) -> APIRouter:
    """Build the /api/v1/index router conforming to kreier/photo-diff."""

    router = APIRouter(prefix="/api/v1", tags=["photo-diff-index"])

    def _resolve_expected_token() -> str:
        if api_token is not None:
            return api_token.strip()
        return os.environ.get("BILDER_INDEX_API_TOKEN", "").strip()

    @router.get("/index")
    def get_index(
        request: Request,
        summary: bool = Query(default=False),
        since: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    ) -> JSONResponse:
        expected_token = _resolve_expected_token()
        if not expected_token:
            return _unauthorized_response(
                "Index API is disabled: configure BILDER_INDEX_API_TOKEN to enable Bearer authentication."
            )

        provided_token = _extract_bearer_token(request)
        if not provided_token or not hmac.compare_digest(provided_token, expected_token):
            return _unauthorized_response("Valid Bearer token required.")

        try:
            since_iso, _ = _parse_since(since)
        except ValueError as exc:
            return _error_response(400, "invalid_parameter", str(exc))

        after_id: int | None = None
        if cursor is not None and cursor.strip():
            try:
                cursor_data = _decode_cursor(cursor.strip())
                raw_after_id = cursor_data.get("after_id")
                if raw_after_id is not None:
                    after_id = int(raw_after_id)
                    if after_id < 0:
                        raise ValueError("negative cursor id")
            except ValueError as exc:
                return _error_response(400, "invalid_cursor", str(exc))

        conn = connect_catalog(catalog_database_path)
        try:
            initialize_catalog(conn)
            generated_at = _utc_now_iso()

            if summary:
                stats = _compute_summary(conn, include_digest=True)
                payload: dict[str, Any] = {
                    "schema_version": SCHEMA_VERSION,
                    "source": SOURCE_ID,
                    "generated_at": generated_at,
                    "mode": "summary",
                    "total_files": stats["total_files"],
                    "total_bytes": stats["total_bytes"],
                    "digest_sha256": stats["digest_sha256"],
                    "last_modified": stats["last_modified"],
                    "by_status": stats["by_status"],
                }
                return JSONResponse(content=payload)

            stats = _compute_summary(conn, include_digest=False)
            entries, last_file_id, has_more = _fetch_page(
                conn,
                since_iso=since_iso,
                after_id=after_id,
                limit=limit,
            )

            next_cursor = (
                _encode_cursor({"after_id": last_file_id})
                if has_more and last_file_id is not None
                else None
            )

            payload = {
                "schema_version": SCHEMA_VERSION,
                "source": SOURCE_ID,
                "generated_at": generated_at,
                "mode": "full",
                "total_files": stats["total_files"],
                "total_bytes": stats["total_bytes"],
                "digest_sha256": None,
                "since": since_iso,
                "last_modified": stats["last_modified"],
                "pagination": {
                    "cursor": cursor.strip() if cursor and cursor.strip() else None,
                    "next_cursor": next_cursor,
                    "has_more": has_more,
                    "limit": limit,
                    "returned": len(entries),
                },
                "entries": entries,
            }
            return JSONResponse(content=payload)
        finally:
            conn.close()

    return router
