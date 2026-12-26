"""Phase 5 structured search, chronological timeline, tags, people, virtual collections, and previews.

Implements ADR 0004 strictly over the structured SQLite catalogue without
rescanning or modifying the filesystem.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .catalog import VALID_PHOTO_STATUSES, initialize_catalog, utc_now
from .metadata import set_manual_metadata
from .raw_preview import RAW_PREVIEW_EXTENSIONS
from .thumbnails import HEIF_EXTENSIONS, heif_supported

PREVIEWABLE_EXTENSIONS: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


class CollectionError(Exception):
    """Base error for Stage 5 search/collection operations."""


class CollectionNotFoundError(CollectionError):
    """Raised when a photo, collection, tag, or person does not exist."""


class CollectionValidationError(CollectionError):
    """Raised when an invalid filter, duplicate name, or bad input is supplied."""


class PreviewUnsupportedError(CollectionError):
    """Raised when a photo has no browser-renderable present file (e.g. RAW-only)."""


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x) for x in parsed]
    except json.JSONDecodeError:
        pass
    return []


def _file_extension(filename: str) -> str:
    return Path(filename).suffix.lower().lstrip(".")


def _hydrate_photo_cards(
    connection: sqlite3.Connection,
    rows: list[sqlite3.Row],
) -> list[dict[str, Any]]:
    photo_ids = [int(r["id"]) for r in rows]
    if not photo_ids:
        return []

    placeholders = ",".join("?" for _ in photo_ids)

    # Backing files per photo (for formats, previewability, primary path, source label)
    file_rows = connection.execute(
        f"""
        SELECT
            f.id,
            f.photo_id,
            f.scan_root_id,
            r.label AS scan_root_label,
            r.path AS scan_root_path,
            f.rel_path,
            f.filename,
            f.state
        FROM file f
        JOIN scan_root r ON r.id = f.scan_root_id
        WHERE f.photo_id IN ({placeholders})
        ORDER BY CASE WHEN f.state = 'present' THEN 0 ELSE 1 END, f.id ASC
        """,
        photo_ids,
    ).fetchall()

    files_by_photo: dict[int, list[sqlite3.Row]] = {}
    for fr in file_rows:
        files_by_photo.setdefault(int(fr["photo_id"]), []).append(fr)

    # Structured tags per photo
    tag_rows = connection.execute(
        f"""
        SELECT pt.photo_id, t.id AS tag_id, t.name
        FROM photo_tag pt
        JOIN tag t ON t.id = pt.tag_id
        WHERE pt.photo_id IN ({placeholders})
        ORDER BY t.name ASC
        """,
        photo_ids,
    ).fetchall()
    tags_by_photo: dict[int, list[str]] = {}
    for tr in tag_rows:
        tags_by_photo.setdefault(int(tr["photo_id"]), []).append(str(tr["name"]))

    # People per photo
    person_rows = connection.execute(
        f"""
        SELECT pp.photo_id, p.id AS person_id, p.name
        FROM photo_person pp
        JOIN person p ON p.id = pp.person_id
        WHERE pp.photo_id IN ({placeholders})
        ORDER BY p.name ASC
        """,
        photo_ids,
    ).fetchall()
    people_by_photo: dict[int, list[str]] = {}
    for pr in person_rows:
        people_by_photo.setdefault(int(pr["photo_id"]), []).append(str(pr["name"]))

    # Collections per photo
    col_rows = connection.execute(
        f"""
        SELECT cp.photo_id, c.id AS collection_id, c.name
        FROM collection_photo cp
        JOIN collection c ON c.id = cp.collection_id
        WHERE cp.photo_id IN ({placeholders})
        ORDER BY c.name ASC
        """,
        photo_ids,
    ).fetchall()
    collections_by_photo: dict[int, list[dict[str, Any]]] = {}
    for cr in col_rows:
        collections_by_photo.setdefault(int(cr["photo_id"]), []).append(
            {"id": int(cr["collection_id"]), "name": str(cr["name"])}
        )

    cards: list[dict[str, Any]] = []
    for r in rows:
        pid = int(r["id"])
        pfiles = files_by_photo.get(pid, [])
        primary = pfiles[0] if pfiles else None
        formats = sorted(
            {_file_extension(str(f["filename"])).upper() for f in pfiles if f["filename"]}
        )
        previewable = any(
            f["state"] == "present"
            and (
                Path(str(f["filename"])).suffix.lower() in PREVIEWABLE_EXTENSIONS
                or Path(str(f["filename"])).suffix.lower() in RAW_PREVIEW_EXTENSIONS
                or (
                    heif_supported()
                    and Path(str(f["filename"])).suffix.lower() in HEIF_EXTENSIONS
                )
            )
            for f in pfiles
        )
        xmp_keywords = _parse_json_list(r["keywords_json"])
        merged_tags = list(dict.fromkeys([*tags_by_photo.get(pid, []), *xmp_keywords]))

        cards.append(
            {
                "id": pid,
                "status": r["status"],
                "primary_rel_path": primary["rel_path"] if primary else None,
                "primary_filename": primary["filename"] if primary else None,
                "scan_root_id": int(primary["scan_root_id"]) if primary else None,
                "scan_root_label": primary["scan_root_label"] if primary else None,
                "file_count": len(pfiles),
                "formats": formats,
                "previewable": previewable,
                "captured_at": r["captured_at"],
                "width": r["width"],
                "height": r["height"],
                "camera_make": r["camera_make"],
                "camera_model": r["camera_model"],
                "lens_model": r["lens_model"],
                "title": r["title"],
                "description": r["description"],
                "rating": r["rating"],
                "has_gps": bool(r["has_gps"]),
                "gps_latitude": r["gps_latitude"],
                "gps_longitude": r["gps_longitude"],
                "tags": merged_tags,
                "manual_tags": tags_by_photo.get(pid, []),
                "people": people_by_photo.get(pid, []),
                "collections": collections_by_photo.get(pid, []),
            }
        )

    return cards


# ---------------------------------------------------------------------------
# 1. Structured Search & Facets
# ---------------------------------------------------------------------------


def search_photos(
    connection: sqlite3.Connection,
    *,
    q: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    year: str | None = None,
    month: str | None = None,
    undated: bool = False,
    camera: str | None = None,
    fmt: str | None = None,
    scan_root_id: int | None = None,
    collection_id: int | None = None,
    tag: str | None = None,
    person: str | None = None,
    state: str | None = None,
    has_gps: bool | None = None,
    min_rating: int | None = None,
    sort: str = "date_desc",
    limit: int = 60,
    offset: int = 0,
) -> dict[str, Any]:
    """Search cataloged Photos across all 8 Stage 5 dimensions without touching disk."""

    initialize_catalog(connection)

    if state and state not in VALID_PHOTO_STATUSES:
        raise CollectionValidationError(f"Invalid photo state: {state}")

    clauses: list[str] = []
    params: list[Any] = []

    if state:
        clauses.append("p.status = ?")
        params.append(state)

    if undated:
        clauses.append("(pm.captured_at IS NULL OR pm.captured_at = '')")
    else:
        if year and year.strip():
            y = year.strip()
            if month and month.strip():
                ym = f"{y}-{month.strip().zfill(2)}"
                clauses.append("pm.captured_at LIKE ?")
                params.append(f"{ym}%")
            else:
                clauses.append("pm.captured_at LIKE ?")
                params.append(f"{y}%")
        if date_from and date_from.strip():
            clauses.append("pm.captured_at >= ?")
            params.append(date_from.strip())
        if date_to and date_to.strip():
            to_val = date_to.strip()
            if len(to_val) == 10:
                to_val = f"{to_val}T23:59:59Z"
            clauses.append("pm.captured_at <= ?")
            params.append(to_val)

    if camera and camera.strip():
        clauses.append("pm.camera_model = ?")
        params.append(camera.strip())

    if has_gps is True:
        clauses.append("pm.has_gps = 1")
    elif has_gps is False:
        clauses.append("COALESCE(pm.has_gps, 0) = 0")

    if min_rating is not None:
        clauses.append("COALESCE(pm.rating, 0) >= ?")
        params.append(min_rating)

    if fmt and fmt.strip():
        ext = fmt.strip().lower().lstrip(".")
        clauses.append(
            "EXISTS (SELECT 1 FROM file f WHERE f.photo_id = p.id AND LOWER(f.filename) LIKE ?)"
        )
        params.append(f"%.{ext}")

    if scan_root_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM file f WHERE f.photo_id = p.id AND f.scan_root_id = ?)"
        )
        params.append(scan_root_id)

    if collection_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM collection_photo cp WHERE cp.photo_id = p.id AND cp.collection_id = ?)"
        )
        params.append(collection_id)

    if tag and tag.strip():
        t_clean = tag.strip()
        clauses.append(
            """(
                EXISTS (
                    SELECT 1 FROM photo_tag pt
                    JOIN tag t ON t.id = pt.tag_id
                    WHERE pt.photo_id = p.id AND LOWER(t.name) = LOWER(?)
                )
                OR COALESCE(pm.keywords_json, '') LIKE ?
            )"""
        )
        params.extend([t_clean, f'%"{t_clean}"%'])

    if person and person.strip():
        clauses.append(
            """EXISTS (
                SELECT 1 FROM photo_person pp
                JOIN person pe ON pe.id = pp.person_id
                WHERE pp.photo_id = p.id AND LOWER(pe.name) = LOWER(?)
            )"""
        )
        params.append(person.strip())

    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            """(
                COALESCE(pm.title, '') LIKE ?
                OR COALESCE(pm.description, '') LIKE ?
                OR COALESCE(pm.camera_make, '') LIKE ?
                OR COALESCE(pm.camera_model, '') LIKE ?
                OR COALESCE(pm.lens_model, '') LIKE ?
                OR COALESCE(pm.keywords_json, '') LIKE ?
                OR EXISTS (
                    SELECT 1 FROM file f
                    WHERE f.photo_id = p.id
                      AND (f.rel_path LIKE ? OR f.filename LIKE ?)
                )
                OR EXISTS (
                    SELECT 1 FROM photo_tag pt
                    JOIN tag t ON t.id = pt.tag_id
                    WHERE pt.photo_id = p.id AND t.name LIKE ?
                )
                OR EXISTS (
                    SELECT 1 FROM photo_person pp
                    JOIN person pe ON pe.id = pp.person_id
                    WHERE pp.photo_id = p.id AND pe.name LIKE ?
                )
            )"""
        )
        params.extend([like] * 10)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    order_map = {
        "date_desc": "CASE WHEN pm.captured_at IS NULL THEN 1 ELSE 0 END ASC, pm.captured_at DESC, p.id DESC",
        "date_asc": "CASE WHEN pm.captured_at IS NULL THEN 1 ELSE 0 END ASC, pm.captured_at ASC, p.id ASC",
        "id_desc": "p.id DESC",
        "id_asc": "p.id ASC",
        "rating_desc": "COALESCE(pm.rating, -1) DESC, pm.captured_at DESC, p.id DESC",
    }
    order_sql = order_map.get(sort, order_map["date_desc"])

    total = int(
        connection.execute(
            f"""
            SELECT COUNT(*) AS count
            FROM photo p
            LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
            {where_sql}
            """,
            params,
        ).fetchone()["count"]
    )

    rows = connection.execute(
        f"""
        SELECT
            p.id,
            p.status,
            pm.captured_at,
            pm.width,
            pm.height,
            pm.camera_make,
            pm.camera_model,
            pm.lens_model,
            pm.title,
            pm.description,
            pm.rating,
            pm.keywords_json,
            COALESCE(pm.has_gps, 0) AS has_gps,
            pm.gps_latitude,
            pm.gps_longitude
        FROM photo p
        LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
        {where_sql}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "photos": _hydrate_photo_cards(connection, rows),
    }


def get_search_facets(connection: sqlite3.Connection) -> dict[str, Any]:
    """Return available search facets computed directly from the SQLite catalogue."""

    initialize_catalog(connection)

    years = [
        {"year": str(r["yr"]), "count": int(r["count"])}
        for r in connection.execute(
            """
            SELECT SUBSTR(captured_at, 1, 4) AS yr, COUNT(*) AS count
            FROM photo_metadata
            WHERE captured_at IS NOT NULL AND LENGTH(captured_at) >= 4
            GROUP BY yr
            ORDER BY yr DESC
            """
        ).fetchall()
    ]

    cameras = [
        {"name": str(r["camera_model"]), "count": int(r["count"])}
        for r in connection.execute(
            """
            SELECT camera_model, COUNT(*) AS count
            FROM photo_metadata
            WHERE camera_model IS NOT NULL AND camera_model != ''
            GROUP BY camera_model
            ORDER BY count DESC, camera_model ASC
            """
        ).fetchall()
    ]

    # File extensions across cataloged files
    ext_counts: dict[str, int] = {}
    for r in connection.execute("SELECT filename FROM file").fetchall():
        ext = _file_extension(str(r["filename"]))
        if ext:
            ext_counts[ext] = ext_counts.get(ext, 0) + 1
    formats = [
        {"format": ext, "count": cnt}
        for ext, cnt in sorted(ext_counts.items(), key=lambda x: (-x[1], x[0]))
    ]

    sources = [
        {
            "id": int(r["id"]),
            "label": r["label"] or r["path"],
            "path": r["path"],
            "count": int(r["count"]),
        }
        for r in connection.execute(
            """
            SELECT
                r.id,
                r.label,
                r.path,
                COUNT(DISTINCT f.photo_id) AS count
            FROM scan_root r
            LEFT JOIN file f ON f.scan_root_id = r.id
            GROUP BY r.id
            ORDER BY r.id ASC
            """
        ).fetchall()
    ]

    # Combine structured tags + XMP keywords with exact distinct-photo counts
    tag_photo_ids: dict[str, set[int]] = {}
    tag_display_name: dict[str, str] = {}
    for r in connection.execute(
        """
        SELECT t.name, pt.photo_id
        FROM tag t
        LEFT JOIN photo_tag pt ON pt.tag_id = t.id
        ORDER BY t.name ASC
        """
    ).fetchall():
        name = str(r["name"])
        key = name.lower()
        tag_display_name.setdefault(key, name)
        tag_photo_ids.setdefault(key, set())
        if r["photo_id"] is not None:
            tag_photo_ids[key].add(int(r["photo_id"]))

    for r in connection.execute(
        "SELECT photo_id, keywords_json FROM photo_metadata WHERE keywords_json IS NOT NULL"
    ).fetchall():
        pid = int(r["photo_id"])
        for kw in _parse_json_list(r["keywords_json"]):
            key = kw.lower()
            tag_display_name.setdefault(key, kw)
            tag_photo_ids.setdefault(key, set()).add(pid)

    tags = [
        {"name": tag_display_name[key], "count": len(pids)}
        for key, pids in sorted(
            tag_photo_ids.items(),
            key=lambda x: (-len(x[1]), tag_display_name[x[0]].lower()),
        )
    ]

    people = list_people(connection)
    collections = list_collections(connection)

    return {
        "years": years,
        "cameras": cameras,
        "formats": formats,
        "sources": sources,
        "tags": tags,
        "people": people,
        "collections": collections,
    }


# ---------------------------------------------------------------------------
# 2. Chronological Timeline
# ---------------------------------------------------------------------------


def get_timeline_buckets(connection: sqlite3.Connection) -> dict[str, Any]:
    """Return Year -> Month chronological timeline counts from reconciled metadata."""

    initialize_catalog(connection)

    rows = connection.execute(
        """
        SELECT
            SUBSTR(pm.captured_at, 1, 4) AS year,
            SUBSTR(pm.captured_at, 6, 2) AS month,
            COUNT(*) AS count
        FROM photo p
        JOIN photo_metadata pm ON pm.photo_id = p.id
        WHERE pm.captured_at IS NOT NULL AND LENGTH(pm.captured_at) >= 7
        GROUP BY year, month
        ORDER BY year DESC, month DESC
        """
    ).fetchall()

    by_year: dict[str, dict[str, Any]] = {}
    for r in rows:
        yr = str(r["year"])
        mo = str(r["month"])
        cnt = int(r["count"])
        if yr not in by_year:
            by_year[yr] = {"year": yr, "count": 0, "months": []}
        by_year[yr]["count"] += cnt
        by_year[yr]["months"].append({"month": mo, "count": cnt})

    undated_count = int(
        connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM photo p
            LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
            WHERE pm.captured_at IS NULL OR pm.captured_at = ''
            """
        ).fetchone()["count"]
    )

    total_photos = int(
        connection.execute("SELECT COUNT(*) AS count FROM photo").fetchone()["count"]
    )

    return {
        "total_photos": total_photos,
        "undated_count": undated_count,
        "years": list(by_year.values()),
    }


# ---------------------------------------------------------------------------
# 3. Virtual Collections (Albums)
# ---------------------------------------------------------------------------


def list_collections(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    initialize_catalog(connection)
    rows = connection.execute(
        """
        SELECT
            c.id,
            c.name,
            c.description,
            c.cover_photo_id,
            c.created_at,
            c.updated_at,
            COUNT(cp.photo_id) AS photo_count,
            COALESCE(
                c.cover_photo_id,
                (SELECT cp2.photo_id FROM collection_photo cp2 WHERE cp2.collection_id = c.id ORDER BY cp2.added_at DESC LIMIT 1)
            ) AS effective_cover_photo_id
        FROM collection c
        LEFT JOIN collection_photo cp ON cp.collection_id = c.id
        GROUP BY c.id
        ORDER BY c.name ASC
        """
    ).fetchall()

    return [
        {
            "id": int(r["id"]),
            "name": r["name"],
            "description": r["description"],
            "cover_photo_id": (
                int(r["effective_cover_photo_id"])
                if r["effective_cover_photo_id"] is not None
                else None
            ),
            "photo_count": int(r["photo_count"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]


def create_collection(
    connection: sqlite3.Connection,
    *,
    name: str,
    description: str | None = None,
) -> dict[str, Any]:
    cleaned = name.strip()
    if not cleaned:
        raise CollectionValidationError("Collection name cannot be empty.")

    initialize_catalog(connection)
    now = utc_now()
    try:
        cursor = connection.execute(
            """
            INSERT INTO collection (name, description, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                cleaned,
                description.strip() if description and description.strip() else None,
                now,
                now,
            ),
        )
        connection.commit()
    except sqlite3.IntegrityError as exc:
        raise CollectionValidationError(
            f"Collection '{cleaned}' already exists."
        ) from exc

    col_id = int(cursor.lastrowid)
    return {
        "id": col_id,
        "name": cleaned,
        "description": description.strip() if description and description.strip() else None,
        "cover_photo_id": None,
        "photo_count": 0,
        "created_at": now,
        "updated_at": now,
    }


def update_collection(
    connection: sqlite3.Connection,
    collection_id: int,
    *,
    name: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    initialize_catalog(connection)
    row = connection.execute(
        "SELECT * FROM collection WHERE id = ?", (collection_id,)
    ).fetchone()
    if row is None:
        raise CollectionNotFoundError(f"Collection #{collection_id} not found.")

    new_name = name.strip() if name is not None else str(row["name"])
    if not new_name:
        raise CollectionValidationError("Collection name cannot be empty.")
    new_desc = (
        (description.strip() or None)
        if description is not None
        else row["description"]
    )
    now = utc_now()
    try:
        connection.execute(
            "UPDATE collection SET name = ?, description = ?, updated_at = ? WHERE id = ?",
            (new_name, new_desc, now, collection_id),
        )
        connection.commit()
    except sqlite3.IntegrityError as exc:
        raise CollectionValidationError(
            f"Collection '{new_name}' already exists."
        ) from exc

    return next(c for c in list_collections(connection) if c["id"] == collection_id)


def delete_collection(connection: sqlite3.Connection, collection_id: int) -> None:
    initialize_catalog(connection)
    cursor = connection.execute(
        "DELETE FROM collection WHERE id = ?", (collection_id,)
    )
    if cursor.rowcount == 0:
        raise CollectionNotFoundError(f"Collection #{collection_id} not found.")
    connection.commit()


def add_photos_to_collection(
    connection: sqlite3.Connection,
    collection_id: int,
    photo_ids: list[int],
) -> dict[str, Any]:
    initialize_catalog(connection)
    col = connection.execute(
        "SELECT id FROM collection WHERE id = ?", (collection_id,)
    ).fetchone()
    if col is None:
        raise CollectionNotFoundError(f"Collection #{collection_id} not found.")

    now = utc_now()
    added = 0
    for pid in photo_ids:
        exists = connection.execute(
            "SELECT id FROM photo WHERE id = ?", (pid,)
        ).fetchone()
        if exists is None:
            raise CollectionNotFoundError(f"Photo #{pid} not found.")
        cur = connection.execute(
            """
            INSERT OR IGNORE INTO collection_photo (collection_id, photo_id, added_at)
            VALUES (?, ?, ?)
            """,
            (collection_id, pid, now),
        )
        added += int(cur.rowcount)

    connection.execute(
        "UPDATE collection SET updated_at = ? WHERE id = ?", (now, collection_id)
    )
    connection.commit()
    return {"collection_id": collection_id, "added_count": added}


def remove_photo_from_collection(
    connection: sqlite3.Connection,
    collection_id: int,
    photo_id: int,
) -> dict[str, Any]:
    initialize_catalog(connection)
    cur = connection.execute(
        "DELETE FROM collection_photo WHERE collection_id = ? AND photo_id = ?",
        (collection_id, photo_id),
    )
    connection.execute(
        "UPDATE collection SET updated_at = ? WHERE id = ?", (utc_now(), collection_id)
    )
    connection.commit()
    return {"collection_id": collection_id, "photo_id": photo_id, "removed": cur.rowcount > 0}


# ---------------------------------------------------------------------------
# 4. Tags & People
# ---------------------------------------------------------------------------


def add_photo_tag(
    connection: sqlite3.Connection,
    photo_id: int,
    tag_name: str,
) -> dict[str, Any]:
    cleaned = tag_name.strip()
    if not cleaned:
        raise CollectionValidationError("Tag name cannot be empty.")
    initialize_catalog(connection)
    if connection.execute("SELECT id FROM photo WHERE id = ?", (photo_id,)).fetchone() is None:
        raise CollectionNotFoundError(f"Photo #{photo_id} not found.")

    row = connection.execute(
        "SELECT id, name FROM tag WHERE LOWER(name) = LOWER(?)", (cleaned,)
    ).fetchone()
    if row is None:
        cur = connection.execute(
            "INSERT INTO tag (name, created_at) VALUES (?, ?)",
            (cleaned, utc_now()),
        )
        tag_id = int(cur.lastrowid)
        stored_name = cleaned
    else:
        tag_id = int(row["id"])
        stored_name = str(row["name"])

    connection.execute(
        "INSERT OR IGNORE INTO photo_tag (photo_id, tag_id, source, added_at) VALUES (?, ?, 'manual', ?)",
        (photo_id, tag_id, utc_now()),
    )
    connection.commit()
    return {"photo_id": photo_id, "tag_id": tag_id, "name": stored_name}


def remove_photo_tag(
    connection: sqlite3.Connection,
    photo_id: int,
    tag_name: str,
) -> dict[str, Any]:
    initialize_catalog(connection)
    row = connection.execute(
        "SELECT id FROM tag WHERE LOWER(name) = LOWER(?)", (tag_name.strip(),)
    ).fetchone()
    removed = False
    if row is not None:
        cur = connection.execute(
            "DELETE FROM photo_tag WHERE photo_id = ? AND tag_id = ?",
            (photo_id, int(row["id"])),
        )
        removed = cur.rowcount > 0
        connection.commit()
    return {"photo_id": photo_id, "name": tag_name.strip(), "removed": removed}


def list_people(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    initialize_catalog(connection)
    rows = connection.execute(
        """
        SELECT p.id, p.name, p.notes, COUNT(pp.photo_id) AS photo_count
        FROM person p
        LEFT JOIN photo_person pp ON pp.person_id = p.id
        GROUP BY p.id
        ORDER BY photo_count DESC, p.name ASC
        """
    ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "name": r["name"],
            "notes": r["notes"],
            "photo_count": int(r["photo_count"]),
        }
        for r in rows
    ]


def add_photo_person(
    connection: sqlite3.Connection,
    photo_id: int,
    person_name: str,
) -> dict[str, Any]:
    cleaned = person_name.strip()
    if not cleaned:
        raise CollectionValidationError("Person name cannot be empty.")
    initialize_catalog(connection)
    if connection.execute("SELECT id FROM photo WHERE id = ?", (photo_id,)).fetchone() is None:
        raise CollectionNotFoundError(f"Photo #{photo_id} not found.")

    row = connection.execute(
        "SELECT id, name FROM person WHERE LOWER(name) = LOWER(?)", (cleaned,)
    ).fetchone()
    if row is None:
        cur = connection.execute(
            "INSERT INTO person (name, created_at) VALUES (?, ?)",
            (cleaned, utc_now()),
        )
        person_id = int(cur.lastrowid)
        stored_name = cleaned
    else:
        person_id = int(row["id"])
        stored_name = str(row["name"])

    connection.execute(
        "INSERT OR IGNORE INTO photo_person (photo_id, person_id, source, added_at) VALUES (?, ?, 'manual', ?)",
        (photo_id, person_id, utc_now()),
    )
    connection.commit()
    return {"photo_id": photo_id, "person_id": person_id, "name": stored_name}


def remove_photo_person(
    connection: sqlite3.Connection,
    photo_id: int,
    person_name: str,
) -> dict[str, Any]:
    initialize_catalog(connection)
    row = connection.execute(
        "SELECT id FROM person WHERE LOWER(name) = LOWER(?)", (person_name.strip(),)
    ).fetchone()
    removed = False
    if row is not None:
        cur = connection.execute(
            "DELETE FROM photo_person WHERE photo_id = ? AND person_id = ?",
            (photo_id, int(row["id"])),
        )
        removed = cur.rowcount > 0
        connection.commit()
    return {"photo_id": photo_id, "name": person_name.strip(), "removed": removed}


def bulk_add_tag(
    connection: sqlite3.Connection,
    photo_ids: list[int],
    tag_name: str,
) -> dict[str, Any]:
    cleaned = tag_name.strip()
    if not cleaned:
        raise CollectionValidationError("Tag name cannot be empty.")
    if not photo_ids:
        return {"name": cleaned, "added_count": 0}

    initialize_catalog(connection)
    row = connection.execute(
        "SELECT id, name FROM tag WHERE LOWER(name) = LOWER(?)", (cleaned,)
    ).fetchone()
    now = utc_now()
    if row is None:
        cur = connection.execute(
            "INSERT INTO tag (name, created_at) VALUES (?, ?)", (cleaned, now)
        )
        tag_id = int(cur.lastrowid)
        stored_name = cleaned
    else:
        tag_id = int(row["id"])
        stored_name = str(row["name"])

    added = 0
    for pid in sorted(set(photo_ids)):
        if connection.execute("SELECT id FROM photo WHERE id = ?", (pid,)).fetchone() is None:
            raise CollectionNotFoundError(f"Photo #{pid} not found.")
        cur = connection.execute(
            "INSERT OR IGNORE INTO photo_tag (photo_id, tag_id, source, added_at) VALUES (?, ?, 'manual', ?)",
            (pid, tag_id, now),
        )
        added += int(cur.rowcount)
    connection.commit()
    return {"tag_id": tag_id, "name": stored_name, "added_count": added}


def bulk_add_person(
    connection: sqlite3.Connection,
    photo_ids: list[int],
    person_name: str,
) -> dict[str, Any]:
    cleaned = person_name.strip()
    if not cleaned:
        raise CollectionValidationError("Person name cannot be empty.")
    if not photo_ids:
        return {"name": cleaned, "added_count": 0}

    initialize_catalog(connection)
    row = connection.execute(
        "SELECT id, name FROM person WHERE LOWER(name) = LOWER(?)", (cleaned,)
    ).fetchone()
    now = utc_now()
    if row is None:
        cur = connection.execute(
            "INSERT INTO person (name, created_at) VALUES (?, ?)", (cleaned, now)
        )
        person_id = int(cur.lastrowid)
        stored_name = cleaned
    else:
        person_id = int(row["id"])
        stored_name = str(row["name"])

    added = 0
    for pid in sorted(set(photo_ids)):
        if connection.execute("SELECT id FROM photo WHERE id = ?", (pid,)).fetchone() is None:
            raise CollectionNotFoundError(f"Photo #{pid} not found.")
        cur = connection.execute(
            "INSERT OR IGNORE INTO photo_person (photo_id, person_id, source, added_at) VALUES (?, ?, 'manual', ?)",
            (pid, person_id, now),
        )
        added += int(cur.rowcount)
    connection.commit()
    return {"person_id": person_id, "name": stored_name, "added_count": added}


def export_curation_snapshot(
    connection: sqlite3.Connection,
    *,
    bilder_version: str,
) -> dict[str, Any]:
    """Export all user-curated data (collections, tags, people, manual overrides, proposal decisions)."""

    initialize_catalog(connection)

    # Helper lookup: primary rel_path & latest sha256 per photo_id for rebuild recovery
    photo_refs: dict[int, dict[str, Any]] = {}
    for r in connection.execute(
        """
        SELECT
            f.photo_id,
            f.rel_path,
            fv.sha256
        FROM file f
        LEFT JOIN file_version fv ON fv.id = (
            SELECT MAX(fv2.id) FROM file_version fv2 WHERE fv2.file_id = f.id
        )
        ORDER BY CASE WHEN f.state = 'present' THEN 0 ELSE 1 END, f.id ASC
        """
    ).fetchall():
        pid = int(r["photo_id"])
        if pid not in photo_refs:
            photo_refs[pid] = {
                "photo_id": pid,
                "rel_path": r["rel_path"],
                "sha256": r["sha256"],
            }

    def _ref(pid: int) -> dict[str, Any]:
        return photo_refs.get(pid, {"photo_id": pid, "rel_path": None, "sha256": None})

    collections_out: list[dict[str, Any]] = []
    for c in connection.execute(
        "SELECT id, name, description, created_at, updated_at FROM collection ORDER BY name ASC"
    ).fetchall():
        cid = int(c["id"])
        members = [
            {**_ref(int(m["photo_id"])), "added_at": m["added_at"]}
            for m in connection.execute(
                "SELECT photo_id, added_at FROM collection_photo WHERE collection_id = ? ORDER BY photo_id ASC",
                (cid,),
            ).fetchall()
        ]
        collections_out.append(
            {
                "name": c["name"],
                "description": c["description"],
                "created_at": c["created_at"],
                "updated_at": c["updated_at"],
                "photos": members,
            }
        )

    manual_tags = [
        {
            **_ref(int(r["photo_id"])),
            "tag": r["name"],
            "source": r["source"],
            "added_at": r["added_at"],
        }
        for r in connection.execute(
            """
            SELECT pt.photo_id, t.name, pt.source, pt.added_at
            FROM photo_tag pt
            JOIN tag t ON t.id = pt.tag_id
            ORDER BY pt.photo_id ASC, t.name ASC
            """
        ).fetchall()
    ]

    people_links = [
        {
            **_ref(int(r["photo_id"])),
            "person": r["name"],
            "source": r["source"],
            "added_at": r["added_at"],
        }
        for r in connection.execute(
            """
            SELECT pp.photo_id, p.name, pp.source, pp.added_at
            FROM photo_person pp
            JOIN person p ON p.id = pp.person_id
            ORDER BY pp.photo_id ASC, p.name ASC
            """
        ).fetchall()
    ]

    manual_overrides = [
        {
            **_ref(int(r["photo_id"])),
            "field_name": r["field_name"],
            "value_text": r["value_text"],
            "observed_at": r["observed_at"],
            "evidence_json": r["evidence_json"],
        }
        for r in connection.execute(
            """
            SELECT photo_id, field_name, value_text, observed_at, evidence_json
            FROM metadata_observation
            WHERE source_type = 'manual'
              AND superseded_at IS NULL
            ORDER BY photo_id ASC, field_name ASC
            """
        ).fetchall()
    ]

    proposal_decisions = [
        {
            "dedupe_key": r["dedupe_key"],
            "proposal_type": r["proposal_type"],
            "status": r["status"],
            "photo_id": int(r["photo_id"]),
            "related_photo_id": r["related_photo_id"],
            "decided_at": r["decided_at"],
            "decided_by": r["decided_by"],
        }
        for r in connection.execute(
            """
            SELECT dedupe_key, proposal_type, status, photo_id, related_photo_id, decided_at, decided_by
            FROM analysis_proposal
            WHERE status IN ('accepted', 'dismissed')
            ORDER BY id ASC
            """
        ).fetchall()
    ]

    return {
        "schema_version": 1,
        "bilder_version": bilder_version,
        "exported_at": utc_now(),
        "counts": {
            "collections": len(collections_out),
            "manual_tags": len(manual_tags),
            "people_links": len(people_links),
            "manual_metadata_overrides": len(manual_overrides),
            "proposal_decisions": len(proposal_decisions),
        },
        "collections": collections_out,
        "manual_tags": manual_tags,
        "people": people_links,
        "manual_metadata_overrides": manual_overrides,
        "proposal_decisions": proposal_decisions,
    }


def import_curation_snapshot(
    connection: sqlite3.Connection,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Idempotently restore exported collections, tags, people, overrides, and proposal decisions.

    Matches photos robustly by exact sha256 first (survives total DB rebuilds),
    then falls back to rel_path, then original photo_id.
    """

    if not isinstance(payload, dict):
        raise CollectionValidationError("Curation snapshot must be a JSON object.")

    initialize_catalog(connection)

    # Preload resolution maps: sha256 -> photo_id, rel_path -> photo_id, valid photo_ids
    photo_by_sha: dict[str, int] = {}
    photo_by_rel: dict[str, int] = {}
    for r in connection.execute(
        """
        SELECT f.photo_id, f.rel_path, fv.sha256
        FROM file f
        LEFT JOIN file_version fv ON fv.id = (
            SELECT MAX(fv2.id) FROM file_version fv2 WHERE fv2.file_id = f.id
        )
        ORDER BY CASE WHEN f.state = 'present' THEN 0 ELSE 1 END, f.id ASC
        """
    ).fetchall():
        pid = int(r["photo_id"])
        if r["sha256"] and str(r["sha256"]) not in photo_by_sha:
            photo_by_sha[str(r["sha256"])] = pid
        if r["rel_path"] and str(r["rel_path"]) not in photo_by_rel:
            photo_by_rel[str(r["rel_path"])] = pid

    existing_photo_ids = {
        int(r["id"]) for r in connection.execute("SELECT id FROM photo").fetchall()
    }

    unmatched_refs = 0

    def _resolve_ref(ref: dict[str, Any]) -> int | None:
        nonlocal unmatched_refs
        sha = ref.get("sha256")
        if sha and str(sha) in photo_by_sha:
            return photo_by_sha[str(sha)]
        rel = ref.get("rel_path")
        if rel and str(rel) in photo_by_rel:
            return photo_by_rel[str(rel)]
        pid = ref.get("photo_id")
        if isinstance(pid, int) and pid in existing_photo_ids:
            return pid
        unmatched_refs += 1
        return None

    collections_restored = 0
    collection_links_added = 0
    existing_cols = {
        str(r["name"]).lower(): int(r["id"])
        for r in connection.execute("SELECT id, name FROM collection").fetchall()
    }
    for col in payload.get("collections") or []:
        if not isinstance(col, dict) or not col.get("name"):
            continue
        cname = str(col["name"]).strip()
        if not cname:
            continue
        col_id = existing_cols.get(cname.lower())
        if col_id is None:
            created = create_collection(
                connection,
                name=cname,
                description=col.get("description"),
            )
            col_id = int(created["id"])
            existing_cols[cname.lower()] = col_id
            collections_restored += 1
        matched_pids: list[int] = []
        for pref in col.get("photos") or []:
            if isinstance(pref, dict):
                resolved_pid = _resolve_ref(pref)
                if resolved_pid is not None:
                    matched_pids.append(resolved_pid)
        if matched_pids:
            added = add_photos_to_collection(connection, col_id, matched_pids)
            collection_links_added += int(added["added_count"])

    tags_added = 0
    for item in payload.get("manual_tags") or []:
        if not isinstance(item, dict) or not item.get("tag"):
            continue
        pid = _resolve_ref(item)
        if pid is None:
            continue
        res = bulk_add_tag(connection, [pid], str(item["tag"]))
        tags_added += int(res["added_count"])

    people_added = 0
    for item in payload.get("people") or []:
        if not isinstance(item, dict) or not item.get("person"):
            continue
        pid = _resolve_ref(item)
        if pid is None:
            continue
        res = bulk_add_person(connection, [pid], str(item["person"]))
        people_added += int(res["added_count"])

    overrides_applied = 0
    for item in payload.get("manual_metadata_overrides") or []:
        if (
            not isinstance(item, dict)
            or not item.get("field_name")
            or item.get("value_text") is None
        ):
            continue
        pid = _resolve_ref(item)
        if pid is None:
            continue
        try:
            set_manual_metadata(
                connection,
                photo_id=pid,
                field_name=str(item["field_name"]),
                value=str(item["value_text"]),
                note="Restored from curation JSON import",
            )
            overrides_applied += 1
        except Exception:
            continue

    proposals_updated = 0
    for item in payload.get("proposal_decisions") or []:
        if not isinstance(item, dict) or not item.get("dedupe_key"):
            continue
        status = str(item.get("status") or "")
        if status not in {"accepted", "dismissed"}:
            continue
        cur = connection.execute(
            """
            UPDATE analysis_proposal
            SET status = ?,
                decided_at = COALESCE(?, ?),
                decided_by = COALESCE(?, 'import')
            WHERE dedupe_key = ?
              AND status = 'pending'
            """,
            (
                status,
                item.get("decided_at"),
                utc_now(),
                item.get("decided_by"),
                str(item["dedupe_key"]),
            ),
        )
        proposals_updated += int(cur.rowcount)
    connection.commit()

    return {
        "collections_restored": collections_restored,
        "collection_links_added": collection_links_added,
        "tags_added": tags_added,
        "people_added": people_added,
        "overrides_applied": overrides_applied,
        "proposals_updated": proposals_updated,
        "unmatched_refs": unmatched_refs,
    }


# ---------------------------------------------------------------------------
# 5. GPS Spatial Clustering & Map Exploration
# ---------------------------------------------------------------------------

MAP_ZOOM_GRIDS: dict[str, float] = {
    "world": 8.0,
    "region": 2.0,
    "local": 0.25,
    "street": 0.02,
}


def get_map_clusters(
    connection: sqlite3.Connection,
    *,
    zoom: str = "world",
) -> dict[str, Any]:
    """Group GPS-tagged active Photos into spatial clusters without external services."""

    initialize_catalog(connection)
    grid = MAP_ZOOM_GRIDS.get(zoom)
    if grid is None:
        raise CollectionValidationError(
            "zoom must be 'world', 'region', 'local', or 'street'."
        )

    rows = connection.execute(
        """
        SELECT
            CAST(FLOOR(pm.gps_latitude / ?) AS INTEGER) AS lat_bucket,
            CAST(FLOOR(pm.gps_longitude / ?) AS INTEGER) AS lon_bucket,
            COUNT(*) AS count,
            AVG(pm.gps_latitude) AS center_lat,
            AVG(pm.gps_longitude) AS center_lon,
            MIN(pm.gps_latitude) AS min_lat,
            MAX(pm.gps_latitude) AS max_lat,
            MIN(pm.gps_longitude) AS min_lon,
            MAX(pm.gps_longitude) AS max_lon,
            MIN(pm.captured_at) AS min_date,
            MAX(pm.captured_at) AS max_date,
            MIN(p.id) AS representative_photo_id
        FROM photo p
        JOIN photo_metadata pm ON pm.photo_id = p.id
        WHERE p.status = 'active'
          AND pm.has_gps = 1
          AND pm.gps_latitude IS NOT NULL
          AND pm.gps_longitude IS NOT NULL
        GROUP BY lat_bucket, lon_bucket
        ORDER BY count DESC, center_lat ASC
        """,
        (grid, grid),
    ).fetchall()

    total_gps = sum(int(r["count"]) for r in rows)
    clusters = [
        {
            "id": f"{r['lat_bucket']}:{r['lon_bucket']}",
            "count": int(r["count"]),
            "lat": round(float(r["center_lat"]), 5),
            "lon": round(float(r["center_lon"]), 5),
            "bounds": {
                "lat_min": round(float(r["min_lat"]) - 0.0001, 5),
                "lat_max": round(float(r["max_lat"]) + 0.0001, 5),
                "lon_min": round(float(r["min_lon"]) - 0.0001, 5),
                "lon_max": round(float(r["max_lon"]) + 0.0001, 5),
            },
            "min_date": r["min_date"],
            "max_date": r["max_date"],
            "representative_photo_id": int(r["representative_photo_id"]),
        }
        for r in rows
    ]

    return {
        "zoom": zoom,
        "grid_degrees": grid,
        "total_gps_photos": total_gps,
        "cluster_count": len(clusters),
        "clusters": clusters,
    }


def get_map_photos(
    connection: sqlite3.Connection,
    *,
    lat_min: float,
    lat_max: float,
    lon_min: float,
    lon_max: float,
    limit: int = 48,
    offset: int = 0,
) -> dict[str, Any]:
    """Return paginated GPS-tagged active Photos inside a lat/lon bounding box."""

    initialize_catalog(connection)
    params: list[Any] = [lat_min, lat_max, lon_min, lon_max]
    total = int(
        connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM photo p
            JOIN photo_metadata pm ON pm.photo_id = p.id
            WHERE p.status = 'active'
              AND pm.has_gps = 1
              AND pm.gps_latitude BETWEEN ? AND ?
              AND pm.gps_longitude BETWEEN ? AND ?
            """,
            params,
        ).fetchone()["count"]
    )
    rows = connection.execute(
        """
        SELECT
            p.id,
            p.status,
            pm.captured_at,
            pm.width,
            pm.height,
            pm.camera_make,
            pm.camera_model,
            pm.lens_model,
            pm.title,
            pm.description,
            pm.rating,
            pm.keywords_json,
            COALESCE(pm.has_gps, 0) AS has_gps,
            pm.gps_latitude,
            pm.gps_longitude
        FROM photo p
        JOIN photo_metadata pm ON pm.photo_id = p.id
        WHERE p.status = 'active'
          AND pm.has_gps = 1
          AND pm.gps_latitude BETWEEN ? AND ?
          AND pm.gps_longitude BETWEEN ? AND ?
        ORDER BY CASE WHEN pm.captured_at IS NULL THEN 1 ELSE 0 END ASC, pm.captured_at DESC, p.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "photos": _hydrate_photo_cards(connection, rows),
    }


# ---------------------------------------------------------------------------
# 5. Safe Read-Only Image Preview Resolver
# ---------------------------------------------------------------------------


def resolve_photo_preview_target(
    connection: sqlite3.Connection,
    photo_id: int,
) -> tuple[Path, str, int | None]:
    """Return a validated, read-only (Path, media_type, file_version_id) for a Photo."""

    initialize_catalog(connection)
    photo = connection.execute(
        "SELECT id FROM photo WHERE id = ?", (photo_id,)
    ).fetchone()
    if photo is None:
        raise CollectionNotFoundError(f"Photo #{photo_id} not found.")

    rows = connection.execute(
        """
        SELECT
            f.rel_path,
            f.filename,
            r.path AS root_path,
            (
                SELECT MAX(fv.id)
                FROM file_version fv
                WHERE fv.file_id = f.id
            ) AS file_version_id
        FROM file f
        JOIN scan_root r ON r.id = f.scan_root_id
        LEFT JOIN scan_root_role rr ON rr.scan_root_id = r.id
        WHERE f.photo_id = ?
          AND f.state = 'present'
        ORDER BY
            CASE WHEN COALESCE(rr.role, 'canonical') = 'canonical' THEN 0 ELSE 1 END,
            f.id ASC
        """,
        (photo_id,),
    ).fetchall()

    if not rows:
        raise CollectionNotFoundError(f"Photo #{photo_id} has no present files on disk.")

    # Pass 1: prefer directly browser-renderable formats (JPEG/PNG/WebP/GIF)
    heif_fallback: tuple[Path, int | None] | None = None
    raw_fallback: tuple[Path, int | None] | None = None
    for row in rows:
        ext = Path(str(row["filename"])).suffix.lower()
        root_resolved = Path(str(row["root_path"])).resolve()
        candidate = (root_resolved / str(row["rel_path"])).resolve()
        if not (candidate.is_relative_to(root_resolved) and candidate.is_file()):
            continue
        fv_id = (
            int(row["file_version_id"])
            if row["file_version_id"] is not None
            else None
        )
        media_type = PREVIEWABLE_EXTENSIONS.get(ext)
        if media_type is not None:
            return candidate, media_type, fv_id
        if heif_supported() and ext in HEIF_EXTENSIONS and heif_fallback is None:
            heif_fallback = (candidate, fv_id)
        if ext in RAW_PREVIEW_EXTENSIONS and raw_fallback is None:
            raw_fallback = (candidate, fv_id)

    # Pass 2: HEIC/HEIF decoded via pillow-heif
    if heif_fallback is not None:
        return heif_fallback[0], "image/heif", heif_fallback[1]

    # Pass 3: camera RAW with embedded JPEG preview
    if raw_fallback is not None:
        return raw_fallback[0], "image/x-raw-embedded", raw_fallback[1]

    raise PreviewUnsupportedError(
        f"Photo #{photo_id} has no browser-renderable preview file (e.g. RAW-only or offline)."
    )


def resolve_photo_preview_file(
    connection: sqlite3.Connection,
    photo_id: int,
) -> tuple[Path, str]:
    """Return a validated, read-only browser-renderable (Path, media_type) for a Photo."""

    candidate, media_type, _ = resolve_photo_preview_target(connection, photo_id)
    return candidate, media_type


def get_overview_highlights(
    connection: sqlite3.Connection,
    *,
    catalog_database_path: Path | None = None,
    month_day: str | None = None,
    limit: int = 12,
) -> dict[str, Any]:
    """Return welcoming Overview highlights: On This Day, Recent, Rediscover, and Archive Health."""

    initialize_catalog(connection)
    now = datetime.now(timezone.utc)
    if month_day and len(month_day) == 5 and month_day[2] == "-":
        target_md = month_day
    else:
        target_md = now.strftime("%m-%d")

    select_cols = """
        SELECT
            p.id,
            p.status,
            p.created_at,
            pm.captured_at,
            pm.width,
            pm.height,
            pm.orientation,
            pm.camera_make,
            pm.camera_model,
            pm.lens_model,
            pm.focal_length_mm,
            pm.aperture_fnumber,
            pm.exposure_time,
            pm.iso,
            pm.gps_latitude,
            pm.gps_longitude,
            pm.title,
            pm.description,
            pm.rating,
            pm.keywords_json,
            COALESCE(pm.has_gps, 0) AS has_gps,
            COALESCE(pm.has_conflicts, 0) AS has_conflicts
        FROM photo p
        LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
    """

    # 1. On This Day (exact MM-DD first; if empty, widen to ±2 days)
    otd_window = "exact"
    otd_rows = connection.execute(
        f"""
        {select_cols}
        WHERE p.status = 'active'
          AND pm.captured_at IS NOT NULL
          AND SUBSTR(pm.captured_at, 6, 5) = ?
        ORDER BY pm.captured_at DESC
        LIMIT ?
        """,
        (target_md, limit),
    ).fetchall()

    if not otd_rows:
        otd_window = "nearby"
        try:
            ref_dt = datetime.strptime(f"2024-{target_md}", "%Y-%m-%d")
            nearby = [
                (ref_dt + timedelta(days=delta)).strftime("%m-%d")
                for delta in (-2, -1, 1, 2)
            ]
            ph = ",".join("?" for _ in nearby)
            otd_rows = connection.execute(
                f"""
                {select_cols}
                WHERE p.status = 'active'
                  AND pm.captured_at IS NOT NULL
                  AND SUBSTR(pm.captured_at, 6, 5) IN ({ph})
                ORDER BY pm.captured_at DESC
                LIMIT ?
                """,
                [*nearby, limit],
            ).fetchall()
        except ValueError:
            otd_rows = []

    # 2. Recently Captured
    recent_rows = connection.execute(
        f"""
        {select_cols}
        WHERE p.status = 'active'
          AND pm.captured_at IS NOT NULL
        ORDER BY pm.captured_at DESC, p.id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    if not recent_rows:
        recent_rows = connection.execute(
            f"""
            {select_cols}
            WHERE p.status = 'active'
            ORDER BY p.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    # 3. Rediscover (random sample from active archive)
    rediscover_rows = connection.execute(
        f"""
        {select_cols}
        WHERE p.status = 'active'
        ORDER BY RANDOM()
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    # 4. Lightweight Archive Health summary (fast indexed counts)
    active_photos = int(
        connection.execute("SELECT COUNT(*) FROM photo WHERE status = 'active'").fetchone()[0]
    )
    missing_photos = int(
        connection.execute("SELECT COUNT(*) FROM photo WHERE status = 'missing'").fetchone()[0]
    )
    present_files = int(
        connection.execute("SELECT COUNT(*) FROM file WHERE state = 'present'").fetchone()[0]
    )
    gps_photos = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM photo_metadata pm
            JOIN photo p ON p.id = pm.photo_id
            WHERE p.status = 'active' AND pm.has_gps = 1
            """
        ).fetchone()[0]
    )
    conflict_photos = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM photo_metadata pm
            JOIN photo p ON p.id = pm.photo_id
            WHERE p.status = 'active' AND pm.has_conflicts = 1
            """
        ).fetchone()[0]
    )
    fingerprinted = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM photo_visual_signature s
            JOIN photo p ON p.id = s.photo_id
            WHERE p.status = 'active'
            """
        ).fetchone()[0]
    )
    pending_proposals = int(
        connection.execute(
            "SELECT COUNT(*) FROM analysis_proposal WHERE status = 'pending'"
        ).fetchone()[0]
    )
    pending_preservation = int(
        connection.execute(
            "SELECT COUNT(*) FROM preservation_operation WHERE status IN ('recommended', 'approved')"
        ).fetchone()[0]
    )
    collections_count = int(
        connection.execute("SELECT COUNT(*) FROM collection").fetchone()[0]
    )
    tags_count = int(connection.execute("SELECT COUNT(*) FROM tag").fetchone()[0])
    people_count = int(connection.execute("SELECT COUNT(*) FROM person").fetchone()[0])
    bounds = connection.execute(
        """
        SELECT MIN(pm.captured_at) AS oldest, MAX(pm.captured_at) AS newest
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active' AND pm.captured_at IS NOT NULL AND pm.captured_at != ''
        """
    ).fetchone()
    db_size_bytes = (
        catalog_database_path.stat().st_size
        if catalog_database_path is not None and catalog_database_path.is_file()
        else 0
    )

    return {
        "month_day": target_md,
        "on_this_day_window": otd_window,
        "on_this_day": _hydrate_photo_cards(connection, otd_rows),
        "recent": _hydrate_photo_cards(connection, recent_rows),
        "rediscover": _hydrate_photo_cards(connection, rediscover_rows),
        "health": {
            "active_photos": active_photos,
            "missing_photos": missing_photos,
            "present_files": present_files,
            "gps_photos": gps_photos,
            "gps_percent": (
                round((gps_photos / active_photos) * 100.0, 1)
                if active_photos > 0
                else 0.0
            ),
            "conflict_photos": conflict_photos,
            "fingerprinted_photos": fingerprinted,
            "analysis_percent": (
                round((fingerprinted / active_photos) * 100.0, 1)
                if active_photos > 0
                else 0.0
            ),
            "pending_proposals": pending_proposals,
            "pending_preservation": pending_preservation,
            "collections": collections_count,
            "tags": tags_count,
            "people": people_count,
            "oldest_captured_at": bounds["oldest"] if bounds else None,
            "newest_captured_at": bounds["newest"] if bounds else None,
            "database_size_bytes": db_size_bytes,
        },
    }
