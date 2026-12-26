"""Rich aggregate statistics over the SQLite catalogue and thumbnail cache.

All queries run read-only against catalog.db without rescanning the photo archive,
and aggregate stats never leak private filenames, paths, or GPS coordinates.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from .catalog import catalog_counts, initialize_catalog
from .thumbnails import get_thumbnail_cache_stats


def get_archive_statistics(
    connection: sqlite3.Connection,
    *,
    catalog_database_path: Path,
    thumbnail_cache_dir: Path,
) -> dict[str, Any]:
    """Compute comprehensive archive, camera, format, metadata, analysis, and cache statistics."""

    initialize_catalog(connection)
    counts = catalog_counts(connection)

    db_size_bytes = (
        catalog_database_path.stat().st_size
        if catalog_database_path.is_file()
        else 0
    )
    thumb_stats = get_thumbnail_cache_stats(thumbnail_cache_dir)

    # Storage & format breakdown across latest FileVersion of every present File
    latest_files = connection.execute(
        """
        SELECT
            f.filename,
            f.photo_id,
            fv.size_bytes,
            fv.sha256
        FROM file f
        JOIN file_version fv ON fv.id = (
            SELECT MAX(fv2.id) FROM file_version fv2 WHERE fv2.file_id = f.id
        )
        WHERE f.state = 'present'
        """
    ).fetchall()

    total_archive_bytes = 0
    ext_counts: dict[str, int] = {}
    ext_bytes: dict[str, int] = {}
    sha_counts: dict[str, int] = {}
    photo_file_counts: dict[int, int] = {}

    for r in latest_files:
        sz = int(r["size_bytes"] or 0)
        total_archive_bytes += sz
        ext = Path(str(r["filename"])).suffix.lower().lstrip(".") or "other"
        ext_counts[ext] = ext_counts.get(ext, 0) + 1
        ext_bytes[ext] = ext_bytes.get(ext, 0) + sz
        sha = str(r["sha256"])
        sha_counts[sha] = sha_counts.get(sha, 0) + 1
        pid = int(r["photo_id"])
        photo_file_counts[pid] = photo_file_counts.get(pid, 0) + 1

    exact_duplicate_files = sum(cnt - 1 for cnt in sha_counts.values() if cnt > 1)
    multi_file_photos = sum(1 for cnt in photo_file_counts.values() if cnt > 1)
    avg_file_bytes = (
        int(round(total_archive_bytes / len(latest_files))) if latest_files else 0
    )

    formats = [
        {
            "format": ext.upper(),
            "count": ext_counts[ext],
            "total_bytes": ext_bytes[ext],
        }
        for ext in sorted(ext_counts.keys(), key=lambda k: (-ext_counts[k], k))
    ]

    # Findings breakdown
    findings_by_class = [
        {"classification": str(r["classification"] or "unclassified"), "count": int(r["count"])}
        for r in connection.execute(
            """
            SELECT classification, COUNT(*) AS count
            FROM finding
            WHERE state = 'current'
            GROUP BY classification
            ORDER BY count DESC
            """
        ).fetchall()
    ]

    # Top cameras & lenses
    cameras = [
        {"name": str(r["camera_model"]), "count": int(r["count"])}
        for r in connection.execute(
            """
            SELECT pm.camera_model, COUNT(*) AS count
            FROM photo_metadata pm
            JOIN photo p ON p.id = pm.photo_id
            WHERE p.status = 'active'
              AND pm.camera_model IS NOT NULL
              AND pm.camera_model != ''
            GROUP BY pm.camera_model
            ORDER BY count DESC, pm.camera_model ASC
            LIMIT 25
            """
        ).fetchall()
    ]

    lenses = [
        {"name": str(r["lens_model"]), "count": int(r["count"])}
        for r in connection.execute(
            """
            SELECT pm.lens_model, COUNT(*) AS count
            FROM photo_metadata pm
            JOIN photo p ON p.id = pm.photo_id
            WHERE p.status = 'active'
              AND pm.lens_model IS NOT NULL
              AND pm.lens_model != ''
            GROUP BY pm.lens_model
            ORDER BY count DESC, pm.lens_model ASC
            LIMIT 20
            """
        ).fetchall()
    ]

    # Years, date span, and Month-of-Year seasonality
    year_rows = connection.execute(
        """
        SELECT SUBSTR(pm.captured_at, 1, 4) AS yr, COUNT(*) AS count
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active'
          AND pm.captured_at IS NOT NULL
          AND LENGTH(pm.captured_at) >= 4
        GROUP BY yr
        ORDER BY yr ASC
        """
    ).fetchall()
    years = [{"year": str(r["yr"]), "count": int(r["count"])} for r in year_rows]

    month_rows = connection.execute(
        """
        SELECT SUBSTR(pm.captured_at, 6, 2) AS mo, COUNT(*) AS count
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active'
          AND pm.captured_at IS NOT NULL
          AND LENGTH(pm.captured_at) >= 7
        GROUP BY mo
        ORDER BY mo ASC
        """
    ).fetchall()
    month_map = {str(r["mo"]): int(r["count"]) for r in month_rows}
    months_seasonality = [
        {"month": f"{m:02d}", "count": month_map.get(f"{m:02d}", 0)}
        for m in range(1, 13)
    ]

    date_bounds = connection.execute(
        """
        SELECT MIN(pm.captured_at) AS oldest, MAX(pm.captured_at) AS newest
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active'
          AND pm.captured_at IS NOT NULL
          AND pm.captured_at != ''
        """
    ).fetchone()

    # Date provenance breakdown (EXIF/XMP/Manual vs Filesystem fallback vs Undated)
    date_source_counts = {"camera_or_manual": 0, "filesystem_only": 0, "undated": 0}
    active_total = int(counts["photos"]["active"])
    for r in connection.execute(
        """
        SELECT pm.captured_at, pm.provenance_json
        FROM photo p
        LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
        WHERE p.status = 'active'
        """
    ).fetchall():
        if not r["captured_at"]:
            date_source_counts["undated"] += 1
            continue
        src = None
        if r["provenance_json"]:
            try:
                prov = json.loads(r["provenance_json"])
                src = (prov.get("captured_at") or {}).get("source_type")
            except json.JSONDecodeError:
                src = None
        if src == "filesystem":
            date_source_counts["filesystem_only"] += 1
        else:
            date_source_counts["camera_or_manual"] += 1

    # EXIF Exposure Distributions (Focal length, ISO, Aperture)
    focal_buckets = [
        {"label": "Ultra-wide (<24mm)", "count": 0},
        {"label": "Wide (24–35mm)", "count": 0},
        {"label": "Standard (36–70mm)", "count": 0},
        {"label": "Telephoto (71–200mm)", "count": 0},
        {"label": "Super-tele (>200mm)", "count": 0},
    ]
    for r in connection.execute(
        """
        SELECT pm.focal_length_mm
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active' AND pm.focal_length_mm IS NOT NULL AND pm.focal_length_mm > 0
        """
    ).fetchall():
        fl = float(r["focal_length_mm"])
        if fl < 24:
            focal_buckets[0]["count"] += 1
        elif fl <= 35:
            focal_buckets[1]["count"] += 1
        elif fl <= 70:
            focal_buckets[2]["count"] += 1
        elif fl <= 200:
            focal_buckets[3]["count"] += 1
        else:
            focal_buckets[4]["count"] += 1

    iso_buckets = [
        {"label": "ISO ≤ 200", "count": 0},
        {"label": "ISO 201–800", "count": 0},
        {"label": "ISO 801–3200", "count": 0},
        {"label": "ISO > 3200", "count": 0},
    ]
    for r in connection.execute(
        """
        SELECT pm.iso
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active' AND pm.iso IS NOT NULL AND pm.iso > 0
        """
    ).fetchall():
        iso = int(r["iso"])
        if iso <= 200:
            iso_buckets[0]["count"] += 1
        elif iso <= 800:
            iso_buckets[1]["count"] += 1
        elif iso <= 3200:
            iso_buckets[2]["count"] += 1
        else:
            iso_buckets[3]["count"] += 1

    aperture_buckets = [
        {"label": "Fast (≤ f/2.8)", "count": 0},
        {"label": "Mid (f/2.9–5.6)", "count": 0},
        {"label": "Stopped down (f/5.7–11)", "count": 0},
        {"label": "Narrow (> f/11)", "count": 0},
    ]
    for r in connection.execute(
        """
        SELECT pm.aperture_fnumber
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active' AND pm.aperture_fnumber IS NOT NULL AND pm.aperture_fnumber > 0
        """
    ).fetchall():
        ap = float(r["aperture_fnumber"])
        if ap <= 2.8:
            aperture_buckets[0]["count"] += 1
        elif ap <= 5.6:
            aperture_buckets[1]["count"] += 1
        elif ap <= 11.0:
            aperture_buckets[2]["count"] += 1
        else:
            aperture_buckets[3]["count"] += 1

    # Curation & Analysis counts
    collections_count = int(connection.execute("SELECT COUNT(*) AS c FROM collection").fetchone()["c"])
    tags_count = int(connection.execute("SELECT COUNT(*) AS c FROM tag").fetchone()["c"])
    people_count = int(connection.execute("SELECT COUNT(*) AS c FROM person").fetchone()["c"])
    manual_overrides_count = int(
        connection.execute(
            "SELECT COUNT(*) AS c FROM metadata_observation WHERE source_type = 'manual' AND superseded_at IS NULL"
        ).fetchone()["c"]
    )
    fingerprinted_count = int(
        connection.execute(
            """
            SELECT COUNT(*) AS c
            FROM photo_visual_signature s
            JOIN photo p ON p.id = s.photo_id
            WHERE p.status = 'active'
            """
        ).fetchone()["c"]
    )
    proposals_by_status = {
        str(r["status"]): int(r["c"])
        for r in connection.execute(
            "SELECT status, COUNT(*) AS c FROM analysis_proposal GROUP BY status"
        ).fetchall()
    }
    clusters_by_type = {
        str(r["cluster_type"]): int(r["c"])
        for r in connection.execute(
            "SELECT cluster_type, COUNT(*) AS c FROM analysis_cluster GROUP BY cluster_type"
        ).fetchall()
    }

    # Count distinct cached 'thumb' files specifically for accurate thumbnail coverage %
    thumb_only_count = 0
    if thumbnail_cache_dir.is_dir():
        for _root, _dirs, files in os.walk(thumbnail_cache_dir):
            for fname in files:
                if "_thumb." in fname and not fname.startswith(".tmp_"):
                    thumb_only_count += 1

    gps_photos = int(counts["metadata"]["photos_with_gps"])
    conflict_photos = int(counts["metadata"]["photos_with_conflicts"])

    return {
        "archive": {
            "photos_total": counts["photos"]["total"],
            "photos_active": active_total,
            "photos_missing": counts["photos"]["missing"],
            "photos_quarantined": counts["photos"]["quarantined"],
            "files_total": counts["files"]["total"],
            "files_present": counts["files"]["present"],
            "files_missing": counts["files"]["missing"],
            "file_versions": counts["file_versions"],
            "exact_duplicate_files": exact_duplicate_files,
            "multi_file_photos": multi_file_photos,
            "total_archive_bytes": total_archive_bytes,
            "avg_file_bytes": avg_file_bytes,
            "database_size_bytes": db_size_bytes,
            "scan_roots": counts["scan_roots"],
            "scan_runs": counts["scan_runs"]["total"],
            "oldest_captured_at": date_bounds["oldest"] if date_bounds else None,
            "newest_captured_at": date_bounds["newest"] if date_bounds else None,
            "year_span_count": len(years),
        },
        "thumbnails": {
            **thumb_stats,
            "grid_thumb_count": thumb_only_count,
            "coverage_percent": (
                round(min(100.0, (thumb_only_count / active_total) * 100.0), 1)
                if active_total > 0
                else 0.0
            ),
        },
        "metadata": {
            "observations": counts["metadata"]["observations"],
            "photos_with_gps": gps_photos,
            "gps_percent": (
                round((gps_photos / active_total) * 100.0, 1)
                if active_total > 0
                else 0.0
            ),
            "photos_with_conflicts": conflict_photos,
            "date_sources": date_source_counts,
        },
        "curation": {
            "collections": collections_count,
            "tags": tags_count,
            "people": people_count,
            "manual_overrides": manual_overrides_count,
        },
        "analysis": {
            "fingerprinted_photos": fingerprinted_count,
            "coverage_percent": (
                round((fingerprinted_count / active_total) * 100.0, 1)
                if active_total > 0
                else 0.0
            ),
            "clusters_by_type": clusters_by_type,
            "proposals_by_status": proposals_by_status,
        },
        "cameras": cameras,
        "lenses": lenses,
        "formats": formats,
        "findings_by_classification": findings_by_class,
        "years": years,
        "months_seasonality": months_seasonality,
        "exposure": {
            "focal_length": focal_buckets,
            "iso": iso_buckets,
            "aperture": aperture_buckets,
        },
    }
