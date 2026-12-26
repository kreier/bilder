"""Rich aggregate statistics over the SQLite catalogue and thumbnail cache.

All queries run read-only against catalog.db without rescanning the photo archive,
and aggregate stats never leak private filenames, paths, or GPS coordinates.
"""

from __future__ import annotations

import json
import os
import platform
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .catalog import catalog_counts, initialize_catalog
from .perceptual import pillow_available
from .thumbnails import get_thumbnail_cache_stats, heif_supported

_BAD_CHAR_RE = re.compile(r"[\uFFFD\x00-\x1F\x7F]")
_WHITESPACE_RE = re.compile(r"\s+")
_DUP_BRAND_RE = re.compile(r"^([A-Za-z0-9-]+)\s+\1\b\s*", re.IGNORECASE)


def normalize_camera_name(raw_name: str) -> str:
    """Clean noisy EXIF camera strings (inspired by photo-gc) without losing model specificity."""

    s = str(raw_name or "")
    bad_match = _BAD_CHAR_RE.search(s)
    if bad_match:
        s = s[: bad_match.start()]
    s = _WHITESPACE_RE.sub(" ", s).strip()
    if not s:
        return "Unknown"

    s = re.sub(
        r"^CASIO\s+COMPUTER(?:\s+CO\.?,?\s*L(?:T(?:D\.?)?)?)?\s*",
        "CASIO ",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"^PENTAX\s+Corporation\s*", "PENTAX ", s, flags=re.IGNORECASE)
    s = re.sub(
        r"^OLYMPUS\s+(?:IMAGING\s+CORP\.?|OPTICAL\s+CO\.?,?\s*L(?:T(?:D\.?)?)?|CORPORATION)\s*",
        "OLYMPUS ",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"^EASTMAN\s+KODAK\s+COMPANY\s*", "KODAK ", s, flags=re.IGNORECASE
    )
    s = re.sub(r"^NIKON\s+CORPORATION\s*", "NIKON ", s, flags=re.IGNORECASE)
    s = re.sub(
        r"^SANYO\s+Electric\s+Co\.?,?\s*Ltd\.?\s*",
        "SANYO ",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"^samsung\b", "Samsung", s, flags=re.IGNORECASE)
    s = _WHITESPACE_RE.sub(" ", s).strip()
    s = _DUP_BRAND_RE.sub(r"\1 ", s)
    return _WHITESPACE_RE.sub(" ", s).strip() or "Unknown"


_PLACEHOLDER_LENS_VALUES = frozenset({"none", "n/a", "na", "unknown", "null"})


def _is_placeholder_lens(raw_name: str) -> bool:
    """Return True for EXIF placeholder lens strings such as '----' or punctuation-only values."""

    cleaned = raw_name.strip()
    if not cleaned:
        return True
    if cleaned.lower() in _PLACEHOLDER_LENS_VALUES:
        return True
    return not any(ch.isalnum() for ch in cleaned)


def _aggregate_normalized_models(
    rows: list[sqlite3.Row],
    col: str,
    *,
    normalize: bool,
    filter_placeholder_lens: bool = False,
) -> tuple[list[dict[str, Any]], int, int]:
    """Return (sorted_items, distinct_normalized_count, distinct_raw_count)."""

    filtered_rows = (
        [r for r in rows if not _is_placeholder_lens(str(r[col]))]
        if filter_placeholder_lens
        else rows
    )
    raw_distinct = len(filtered_rows)
    if not normalize:
        items = [
            {"name": str(r[col]).strip(), "count": int(r["count"]), "raw_names": [str(r[col])]}
            for r in filtered_rows
        ]
        items.sort(key=lambda item: (-item["count"], item["name"].lower()))
        return items, len(items), raw_distinct

    totals: dict[str, int] = {}
    display: dict[str, str] = {}
    raw_map: dict[str, list[str]] = {}
    for r in filtered_rows:
        raw_val = str(r[col])
        cnt = int(r["count"])
        cleaned = normalize_camera_name(raw_val)
        key = cleaned.lower()
        if key not in display:
            display[key] = cleaned
        totals[key] = totals.get(key, 0) + cnt
        bucket = raw_map.setdefault(key, [])
        if raw_val not in bucket:
            bucket.append(raw_val)

    items = [
        {
            "name": display[k],
            "count": totals[k],
            "raw_names": raw_map[k],
        }
        for k in totals
    ]
    items.sort(key=lambda item: (-item["count"], item["name"].lower()))
    return items, len(items), raw_distinct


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

    # Storage & format breakdown across latest FileVersion of every present File (single join)
    latest_files = connection.execute(
        """
        SELECT
            f.filename,
            f.photo_id,
            fv.size_bytes,
            fv.sha256
        FROM file f
        JOIN (
            SELECT file_id, MAX(id) AS max_id
            FROM file_version
            GROUP BY file_id
        ) lv ON lv.file_id = f.id
        JOIN file_version fv ON fv.id = lv.max_id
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

    # Top cameras & lenses (normalized with full distinct totals)
    camera_rows = connection.execute(
        """
        SELECT pm.camera_model, COUNT(*) AS count
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active'
          AND pm.camera_model IS NOT NULL
          AND pm.camera_model != ''
        GROUP BY pm.camera_model
        ORDER BY count DESC, pm.camera_model ASC
        """
    ).fetchall()
    cameras_all, cameras_total_distinct, cameras_total_raw_distinct = (
        _aggregate_normalized_models(camera_rows, "camera_model", normalize=True)
    )
    cameras = cameras_all[:25]

    lens_rows = connection.execute(
        """
        SELECT pm.lens_model, COUNT(*) AS count
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active'
          AND pm.lens_model IS NOT NULL
          AND pm.lens_model != ''
        GROUP BY pm.lens_model
        ORDER BY count DESC, pm.lens_model ASC
        """
    ).fetchall()
    lenses_all, lenses_total_distinct, _ = _aggregate_normalized_models(
        lens_rows,
        "lens_model",
        normalize=False,
        filter_placeholder_lens=True,
    )
    lenses = lenses_all[:20]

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

    # Date provenance breakdown computed directly in SQLite (avoids pulling 150MB+ JSON into Python)
    active_total = int(counts["photos"]["active"])
    date_src_row = connection.execute(
        """
        SELECT
            COALESCE(SUM(CASE
                WHEN pm.captured_at IS NULL OR pm.captured_at = '' THEN 1 ELSE 0
            END), 0) AS undated,
            COALESCE(SUM(CASE
                WHEN pm.captured_at IS NOT NULL AND pm.captured_at != ''
                 AND json_extract(pm.provenance_json, '$.captured_at.source_type') = 'filesystem'
                THEN 1 ELSE 0
            END), 0) AS filesystem_only,
            COALESCE(SUM(CASE
                WHEN pm.captured_at IS NOT NULL AND pm.captured_at != ''
                 AND COALESCE(json_extract(pm.provenance_json, '$.captured_at.source_type'), '') != 'filesystem'
                THEN 1 ELSE 0
            END), 0) AS camera_or_manual
        FROM photo p
        LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
        WHERE p.status = 'active'
        """
    ).fetchone()
    date_source_counts = {
        "camera_or_manual": int(date_src_row["camera_or_manual"] or 0),
        "filesystem_only": int(date_src_row["filesystem_only"] or 0),
        "undated": int(date_src_row["undated"] or 0),
    }

    # EXIF Exposure Distributions (single SQL aggregation pass over photo_metadata)
    exp_row = connection.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN pm.focal_length_mm > 0 AND pm.focal_length_mm < 24 THEN 1 ELSE 0 END), 0) AS fl_uw,
            COALESCE(SUM(CASE WHEN pm.focal_length_mm >= 24 AND pm.focal_length_mm <= 35 THEN 1 ELSE 0 END), 0) AS fl_w,
            COALESCE(SUM(CASE WHEN pm.focal_length_mm > 35 AND pm.focal_length_mm <= 70 THEN 1 ELSE 0 END), 0) AS fl_std,
            COALESCE(SUM(CASE WHEN pm.focal_length_mm > 70 AND pm.focal_length_mm <= 200 THEN 1 ELSE 0 END), 0) AS fl_tele,
            COALESCE(SUM(CASE WHEN pm.focal_length_mm > 200 THEN 1 ELSE 0 END), 0) AS fl_stele,
            COALESCE(SUM(CASE WHEN pm.iso > 0 AND pm.iso <= 200 THEN 1 ELSE 0 END), 0) AS iso_200,
            COALESCE(SUM(CASE WHEN pm.iso > 200 AND pm.iso <= 800 THEN 1 ELSE 0 END), 0) AS iso_800,
            COALESCE(SUM(CASE WHEN pm.iso > 800 AND pm.iso <= 3200 THEN 1 ELSE 0 END), 0) AS iso_3200,
            COALESCE(SUM(CASE WHEN pm.iso > 3200 THEN 1 ELSE 0 END), 0) AS iso_hi,
            COALESCE(SUM(CASE WHEN pm.aperture_fnumber > 0 AND pm.aperture_fnumber <= 2.8 THEN 1 ELSE 0 END), 0) AS ap_fast,
            COALESCE(SUM(CASE WHEN pm.aperture_fnumber > 2.8 AND pm.aperture_fnumber <= 5.6 THEN 1 ELSE 0 END), 0) AS ap_mid,
            COALESCE(SUM(CASE WHEN pm.aperture_fnumber > 5.6 AND pm.aperture_fnumber <= 11.0 THEN 1 ELSE 0 END), 0) AS ap_stop,
            COALESCE(SUM(CASE WHEN pm.aperture_fnumber > 11.0 THEN 1 ELSE 0 END), 0) AS ap_narrow
        FROM photo_metadata pm
        JOIN photo p ON p.id = pm.photo_id
        WHERE p.status = 'active'
        """
    ).fetchone()

    focal_buckets = [
        {"label": "Ultra-wide (<24mm)", "count": int(exp_row["fl_uw"])},
        {"label": "Wide (24–35mm)", "count": int(exp_row["fl_w"])},
        {"label": "Standard (36–70mm)", "count": int(exp_row["fl_std"])},
        {"label": "Telephoto (71–200mm)", "count": int(exp_row["fl_tele"])},
        {"label": "Super-tele (>200mm)", "count": int(exp_row["fl_stele"])},
    ]
    iso_buckets = [
        {"label": "ISO ≤ 200", "count": int(exp_row["iso_200"])},
        {"label": "ISO 201–800", "count": int(exp_row["iso_800"])},
        {"label": "ISO 801–3200", "count": int(exp_row["iso_3200"])},
        {"label": "ISO > 3200", "count": int(exp_row["iso_hi"])},
    ]
    aperture_buckets = [
        {"label": "Fast (≤ f/2.8)", "count": int(exp_row["ap_fast"])},
        {"label": "Mid (f/2.9–5.6)", "count": int(exp_row["ap_mid"])},
        {"label": "Stopped down (f/5.7–11)", "count": int(exp_row["ap_stop"])},
        {"label": "Narrow (> f/11)", "count": int(exp_row["ap_narrow"])},
    ]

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
        "cameras_all": cameras_all[:500],
        "cameras_total_distinct": cameras_total_distinct,
        "cameras_total_raw_distinct": cameras_total_raw_distinct,
        "lenses": lenses,
        "lenses_all": lenses_all[:500],
        "lenses_total_distinct": lenses_total_distinct,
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


def _collect_sqlite_structure(connection: sqlite3.Connection) -> dict[str, Any]:
    """Collect privacy-safe SQLite table row counts, page stats, and dbstat sizes."""

    sqlite_ver = str(connection.execute("SELECT sqlite_version()").fetchone()[0])
    page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
    page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
    journal_mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0])
    total_kb = round((page_size * page_count) / 1024, 1)

    table_names = [
        str(r["name"])
        for r in connection.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name ASC
            """
        ).fetchall()
    ]

    index_to_table: dict[str, str] = {}
    for r in connection.execute(
        """
        SELECT name, tbl_name FROM sqlite_master
        WHERE type = 'index' AND name NOT LIKE 'sqlite_%'
        """
    ).fetchall():
        index_to_table[str(r["name"])] = str(r["tbl_name"])

    dbstat_bytes: dict[str, int] = {}
    try:
        for r in connection.execute(
            "SELECT name, SUM(pgsize) AS bytes FROM dbstat GROUP BY name"
        ).fetchall():
            dbstat_bytes[str(r["name"])] = int(r["bytes"] or 0)
    except sqlite3.OperationalError:
        dbstat_bytes = {}

    tables: list[dict[str, Any]] = []
    for tbl in table_names:
        row_cnt = int(connection.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
        tbl_bytes = dbstat_bytes.get(tbl, 0)
        idx_bytes = sum(
            dbstat_bytes.get(idx_name, 0)
            for idx_name, owner in index_to_table.items()
            if owner == tbl
        )
        tot_bytes = tbl_bytes + idx_bytes
        tables.append(
            {
                "table": tbl,
                "rows": row_cnt,
                "table_kb": round(tbl_bytes / 1024, 1),
                "index_kb": round(idx_bytes / 1024, 1),
                "total_kb": round(tot_bytes / 1024, 1),
                "share_percent": (
                    round((tot_bytes / (page_size * page_count)) * 100.0, 1)
                    if page_size * page_count > 0
                    else 0.0
                ),
            }
        )
    tables.sort(key=lambda t: (-t["total_kb"], -t["rows"], t["table"]))

    return {
        "sqlite_version": sqlite_ver,
        "page_size_bytes": page_size,
        "page_count": page_count,
        "total_kb": total_kb,
        "journal_mode": journal_mode,
        "index_count": len(index_to_table),
        "tables": tables,
    }


def build_diagnostics_export(
    connection: sqlite3.Connection,
    *,
    catalog_database_path: Path,
    thumbnail_cache_dir: Path,
) -> dict[str, Any]:
    """Build a strictly privacy-safe diagnostic report (zero filenames, paths, or GPS)."""

    stats = get_archive_statistics(
        connection,
        catalog_database_path=catalog_database_path,
        thumbnail_cache_dir=thumbnail_cache_dir,
    )
    sqlite_struct = _collect_sqlite_structure(connection)

    pres_ops = {
        str(r["status"]): int(r["c"])
        for r in connection.execute(
            "SELECT status, COUNT(*) AS c FROM preservation_operation GROUP BY status"
        ).fetchall()
    }
    pres_types = {
        str(r["operation_type"]): int(r["c"])
        for r in connection.execute(
            "SELECT operation_type, COUNT(*) AS c FROM preservation_operation GROUP BY operation_type"
        ).fetchall()
    }

    # Sanitize thumbnail stats (omit filesystem path!)
    thumb_sanitized = {
        k: v for k, v in stats["thumbnails"].items() if k != "path"
    }

    return {
        "schema": "bilder-diagnostics-export/v1",
        "privacy_notice": (
            "Sanitized aggregate diagnostics only. Contains zero filenames, "
            "filesystem paths, GPS coordinates, or personal metadata."
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "runtime": {
            "bilder_version": __version__,
            "python_version": sys.version.split()[0],
            "platform_system": platform.system(),
            "platform_machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "pillow_available": pillow_available(),
            "heif_supported": heif_supported(),
        },
        "sqlite": sqlite_struct,
        "archive": stats["archive"],
        "thumbnails": thumb_sanitized,
        "metadata": stats["metadata"],
        "analysis": stats["analysis"],
        "curation": stats["curation"],
        "preservation": {
            "operations_by_status": pres_ops,
            "operations_by_type": pres_types,
        },
        "formats": stats["formats"],
        "findings_by_classification": stats["findings_by_classification"],
        "cameras_summary": {
            "distinct_normalized": stats["cameras_total_distinct"],
            "distinct_raw": stats["cameras_total_raw_distinct"],
            "top_15": [
                {"name": c["name"], "count": c["count"]}
                for c in stats["cameras"][:15]
            ],
        },
        "lenses_summary": {
            "distinct_total": stats["lenses_total_distinct"],
            "top_10": [
                {"name": l["name"], "count": l["count"]}
                for l in stats["lenses"][:10]
            ],
        },
        "years": stats["years"],
    }


def format_diagnostics_markdown(report: dict[str, Any]) -> str:
    """Format a sanitized diagnostics export as paste-ready Markdown."""

    rt = report["runtime"]
    sq = report["sqlite"]
    ar = report["archive"]
    md = report["metadata"]
    th = report["thumbnails"]
    an = report["analysis"]
    pr = report["preservation"]

    lines: list[str] = [
        f"# Bilder Diagnostics Export (`v{rt['bilder_version']}`)",
        "",
        f"- **Generated:** `{report['generated_at']}`",
        f"- **Runtime:** Python `{rt['python_version']}` · `{rt['platform_system']}/{rt['platform_machine']}` ({rt['cpu_count']} CPUs) · Pillow: `{rt['pillow_available']}` · HEIF: `{rt['heif_supported']}`",
        f"- **SQLite:** `{sq['sqlite_version']}` · `{sq['total_kb']:,.1f} KB` · journal: `{sq['journal_mode']}` · `{sq['index_count']}` indexes",
        "",
        "## Archive Summary",
        f"- **Photos (active / total):** {ar['photos_active']:,} / {ar['photos_total']:,}",
        f"- **Files (present / total):** {ar['files_present']:,} / {ar['files_total']:,} ({ar['exact_duplicate_files']:,} exact duplicate files)",
        f"- **Archive size:** {ar['total_archive_bytes'] / (1024**3):.2f} GB (avg {ar['avg_file_bytes'] / 1024:.0f} KB/file)",
        f"- **Capture span:** {ar['oldest_captured_at'][:10] if ar['oldest_captured_at'] else '—'} → {ar['newest_captured_at'][:10] if ar['newest_captured_at'] else '—'} ({ar['year_span_count']} years)",
        f"- **GPS geotagged:** {md['photos_with_gps']:,} ({md['gps_percent']}%) · Metadata conflicts: {md['photos_with_conflicts']:,}",
        f"- **Date provenance:** EXIF/XMP/Manual={md['date_sources']['camera_or_manual']:,} · Filesystem only={md['date_sources']['filesystem_only']:,} · Undated={md['date_sources']['undated']:,}",
        f"- **Cameras / Lenses:** {report['cameras_summary']['distinct_normalized']:,} camera models ({report['cameras_summary']['distinct_raw']:,} raw) · {report['lenses_summary']['distinct_total']:,} lenses",
        f"- **Thumbnails:** {th['grid_thumb_count']:,} grid thumbs ({th['coverage_percent']}%, {th['total_bytes'] / (1024**2):.1f} MB {th['format']})",
        f"- **Perceptual analysis:** {an['fingerprinted_photos']:,} fingerprinted ({an['coverage_percent']}%) · proposals: `{an['proposals_by_status']}`",
        f"- **Preservation operations:** `{pr['operations_by_status']}`",
        "",
        "## File Formats",
        "| Format | Count | Size (GB) |",
        "| --- | ---: | ---: |",
    ]
    for fmt in report["formats"]:
        lines.append(
            f"| {fmt['format']} | {fmt['count']:,} | {fmt['total_bytes'] / (1024**3):.2f} |"
        )

    lines.extend(
        [
            "",
            "## Top SQLite Tables (by Disk KB)",
            "| Table | Rows | Table KB | Index KB | Total KB | Share |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for t in sq["tables"][:12]:
        lines.append(
            f"| `{t['table']}` | {t['rows']:,} | {t['table_kb']:,.1f} | {t['index_kb']:,.1f} | {t['total_kb']:,.1f} | {t['share_percent']}% |"
        )

    return "\n".join(lines) + "\n"
