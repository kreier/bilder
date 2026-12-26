"""Phase 6 Advanced Analysis: perceptual hashing, visual & event clustering, and non-authoritative proposals.

Implements ADR 0005 under the strict invariant:
    AI / probabilistic analysis can propose; the deterministic catalogue remains authoritative.

Analysis never deletes or moves files, never replaces photo_id or sha256, and never
silently mutates canonical metadata or Photo associations without explicit human acceptance.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .catalog import (
    VALID_ANALYSIS_CLUSTER_TYPES,
    VALID_ANALYSIS_PROPOSAL_STATUSES,
    VALID_ANALYSIS_PROPOSAL_TYPES,
    initialize_catalog,
    utc_now,
)
from .collections import (
    PREVIEWABLE_EXTENSIONS,
    add_photo_person,
    add_photos_to_collection,
    create_collection,
)
from .metadata import set_manual_metadata
from .perceptual import (
    ANALYZABLE_IMAGE_EXTENSIONS,
    combined_visual_similarity,
    compute_visual_signature,
    pillow_available,
)
from .raw_preview import RAW_PREVIEW_EXTENSIONS
from .thumbnails import HEIF_EXTENSIONS, get_or_create_thumbnail, heif_supported

ANALYZER_VERSION = f"bilder-phase6/{__version__}"


class AnalysisError(Exception):
    """Base error for Phase 6 analysis operations."""


class AnalysisNotFoundError(AnalysisError):
    """Raised when a requested photo, cluster, or proposal does not exist."""


class AnalysisValidationError(AnalysisError):
    """Raised on invalid analysis parameters or proposal state transitions."""


class AnalysisCancelledError(AnalysisError):
    """Raised when a background analysis job is cancelled cooperatively."""


# Regex patterns for high-confidence date/time extraction from filenames
_FILENAME_DATETIME_PATTERNS: tuple[re.Pattern[str], ...] = (
    # e.g. IMG_20240512_142200.jpg, PXL_20230815_091011.jpg, 20240512_142200
    re.compile(
        r"(?<!\d)(199\d|20[0-3]\d)[\-_]?(0[1-9]|1[0-2])[\-_]?(0[1-9]|[12]\d|3[01])"
        r"[T_\-\s](0\d|1\d|2[0-3])[:\-_]?([0-5]\d)[:\-_]?([0-5]\d)(?!\d)"
    ),
    # e.g. 2024-05-12_vacation.jpg, 2024_05_12_001.png
    re.compile(
        r"(?<!\d)(199\d|20[0-3]\d)[\-_](0[1-9]|1[0-2])[\-_](0[1-9]|[12]\d|3[01])(?!\d)"
    ),
    # e.g. IMG_20240512_0001.jpg, WA-20240512-WA0001.jpg
    re.compile(
        r"(?:IMG|PXL|DSC|VID|WA|PHOTO|SCREENSHOT)[_\-](199\d|20[0-3]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)",
        re.IGNORECASE,
    ),
)


def extract_date_from_filename(filename: str) -> tuple[str, float] | None:
    """Return (iso_timestamp, confidence) if filename encodes a valid calendar date."""

    stem = Path(filename).stem
    for idx, pat in enumerate(_FILENAME_DATETIME_PATTERNS):
        m = pat.search(stem)
        if not m:
            continue
        groups = m.groups()
        try:
            year, month, day = int(groups[0]), int(groups[1]), int(groups[2])
            if len(groups) == 6:
                hour, minute, second = int(groups[3]), int(groups[4]), int(groups[5])
                dt = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
                return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), 0.88
            dt = datetime(year, month, day, 12, 0, 0, tzinfo=timezone.utc)
            conf = 0.78 if idx == 1 else 0.74
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), conf
        except ValueError:
            continue
    return None


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _hydrate_photo_briefs(
    connection: sqlite3.Connection,
    photo_ids: list[int],
) -> dict[int, dict[str, Any]]:
    unique_ids = sorted(set(photo_ids))
    if not unique_ids:
        return {}

    placeholders = ",".join("?" for _ in unique_ids)
    photo_rows = connection.execute(
        f"""
        SELECT
            p.id,
            p.status,
            pm.captured_at,
            pm.width,
            pm.height,
            pm.camera_model,
            pm.title,
            COALESCE(pm.has_gps, 0) AS has_gps
        FROM photo p
        LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
        WHERE p.id IN ({placeholders})
        """,
        unique_ids,
    ).fetchall()

    file_rows = connection.execute(
        f"""
        SELECT f.photo_id, f.rel_path, f.filename, f.state, r.label AS root_label
        FROM file f
        JOIN scan_root r ON r.id = f.scan_root_id
        WHERE f.photo_id IN ({placeholders})
        ORDER BY CASE WHEN f.state = 'present' THEN 0 ELSE 1 END, f.id ASC
        """,
        unique_ids,
    ).fetchall()

    files_by_photo: dict[int, list[sqlite3.Row]] = {}
    for fr in file_rows:
        files_by_photo.setdefault(int(fr["photo_id"]), []).append(fr)

    result: dict[int, dict[str, Any]] = {}
    for pr in photo_rows:
        pid = int(pr["id"])
        pfiles = files_by_photo.get(pid, [])
        primary = pfiles[0] if pfiles else None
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
        result[pid] = {
            "id": pid,
            "status": pr["status"],
            "primary_rel_path": primary["rel_path"] if primary else None,
            "primary_filename": primary["filename"] if primary else None,
            "scan_root_label": primary["root_label"] if primary else None,
            "previewable": previewable,
            "captured_at": pr["captured_at"],
            "width": pr["width"],
            "height": pr["height"],
            "camera_model": pr["camera_model"],
            "title": pr["title"],
            "has_gps": bool(pr["has_gps"]),
        }
    return result


# ---------------------------------------------------------------------------
# 1. Main Analysis Pipeline: Fingerprinting -> Clustering -> Proposals
# ---------------------------------------------------------------------------


def _extract_16bit_bands(value: int) -> tuple[int, int, int, int]:
    return (
        (value >> 48) & 0xFFFF,
        (value >> 32) & 0xFFFF,
        (value >> 16) & 0xFFFF,
        value & 0xFFFF,
    )


def _find_similar_pairs(
    sigs: list[dict[str, Any]],
    *,
    max_hamming: int,
    mih_threshold: int = 3000,
    cancel_event: threading.Event | None = None,
) -> list[tuple[int, int, int, int, float]]:
    """Find visually similar Photo pairs.

    Uses exact all-pairs XOR for small collections (<= mih_threshold) and
    multi-index 4x16-bit band hashing (exact + 1-bit neighbor probes across
    both pHash and dHash) for large 70k+ photo archives.
    """

    n_sigs = len(sigs)
    if n_sigs < 2:
        return []

    similar_pairs: list[tuple[int, int, int, int, float]] = []
    d_thresh = max(0, max_hamming - 2)
    p_loose = max_hamming + 4

    def _evaluate_pair(i: int, j: int) -> None:
        a = sigs[i]
        b = sigs[j]
        p_dist = (a["phash_int"] ^ b["phash_int"]).bit_count()
        d_dist = (a["dhash_int"] ^ b["dhash_int"]).bit_count()
        if p_dist <= max_hamming or (d_dist <= d_thresh and p_dist <= p_loose):
            _, _, sim = combined_visual_similarity(
                phash_a=a["phash_hex"],
                dhash_a=a["dhash_hex"],
                hist_a=a["hist"],
                phash_b=b["phash_hex"],
                dhash_b=b["dhash_hex"],
                hist_b=b["hist"],
            )
            # Guard against visually flat/unrelated solid-color false positives
            if sim < 0.72:
                return
            similar_pairs.append((a["photo_id"], b["photo_id"], p_dist, d_dist, sim))

    if n_sigs <= mih_threshold:
        for i in range(n_sigs):
            if cancel_event is not None and cancel_event.is_set():
                raise AnalysisCancelledError(
                    "Analysis cancelled during visual similarity clustering."
                )
            for j in range(i + 1, n_sigs):
                _evaluate_pair(i, j)
        return similar_pairs

    # Multi-index hashing: 4 non-overlapping 16-bit bands on both pHash and dHash
    p_tables: list[dict[int, list[int]]] = [{}, {}, {}, {}]
    d_tables: list[dict[int, list[int]]] = [{}, {}, {}, {}]
    for idx, s in enumerate(sigs):
        for band, chunk in enumerate(_extract_16bit_bands(s["phash_int"])):
            p_tables[band].setdefault(chunk, []).append(idx)
        for band, chunk in enumerate(_extract_16bit_bands(s["dhash_int"])):
            d_tables[band].setdefault(chunk, []).append(idx)

    probe_flips = max_hamming >= 4
    bit_masks = tuple(1 << b for b in range(16))

    for i, s in enumerate(sigs):
        if cancel_event is not None and cancel_event.is_set():
            raise AnalysisCancelledError(
                "Analysis cancelled during visual similarity clustering."
            )
        candidates: set[int] = set()
        for tables, h_int in ((p_tables, s["phash_int"]), (d_tables, s["dhash_int"])):
            for band, chunk in enumerate(_extract_16bit_bands(h_int)):
                bucket = tables[band].get(chunk)
                if bucket:
                    for j in bucket:
                        if j > i:
                            candidates.add(j)
                if probe_flips:
                    for mask in bit_masks:
                        nb = tables[band].get(chunk ^ mask)
                        if nb:
                            for j in nb:
                                if j > i:
                                    candidates.add(j)
        for j in sorted(candidates):
            _evaluate_pair(i, j)

    return similar_pairs


def _select_analyzable_photo_files(
    connection: sqlite3.Connection,
    *,
    year: str | None = None,
    path_prefix: str | None = None,
) -> list[dict[str, Any]]:
    """Return one best present analyzable File + latest FileVersion per active Photo."""

    clauses = ["p.status = 'active'", "f.state = 'present'"]
    params: list[Any] = []
    if year and year.strip():
        clauses.append("SUBSTR(pm.captured_at, 1, 4) = ?")
        params.append(year.strip()[:4])
    if path_prefix and path_prefix.strip():
        cleaned = path_prefix.strip().strip("/")
        if cleaned:
            clauses.append("(f.rel_path = ? OR f.rel_path LIKE ?)")
            params.extend([cleaned, f"{cleaned}/%"])

    rows = connection.execute(
        f"""
        SELECT
            f.photo_id,
            f.id AS file_id,
            f.rel_path,
            f.filename,
            r.path AS root_path,
            fv.id AS file_version_id
        FROM file f
        JOIN photo p ON p.id = f.photo_id
        JOIN scan_root r ON r.id = f.scan_root_id
        LEFT JOIN scan_root_role rr ON rr.scan_root_id = r.id
        LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
        JOIN (
            SELECT file_id, MAX(id) AS max_id
            FROM file_version
            GROUP BY file_id
        ) lv ON lv.file_id = f.id
        JOIN file_version fv ON fv.id = lv.max_id
        WHERE {' AND '.join(clauses)}
        ORDER BY
            f.photo_id ASC,
            CASE WHEN COALESCE(rr.role, 'canonical') = 'canonical' THEN 0 ELSE 1 END,
            f.id ASC
        """,
        params,
    ).fetchall()

    selected: dict[int, dict[str, Any]] = {}
    for row in rows:
        pid = int(row["photo_id"])
        if pid in selected:
            continue
        ext = Path(str(row["filename"])).suffix.lower()
        if ext not in ANALYZABLE_IMAGE_EXTENSIONS:
            continue
        if ext in HEIF_EXTENSIONS and not heif_supported():
            continue
        root_resolved = Path(str(row["root_path"])).resolve()
        candidate = (root_resolved / str(row["rel_path"])).resolve()
        if not candidate.is_relative_to(root_resolved) or not candidate.is_file():
            continue
        selected[pid] = {
            "photo_id": pid,
            "file_id": int(row["file_id"]),
            "file_version_id": int(row["file_version_id"]),
            "rel_path": str(row["rel_path"]),
            "filename": str(row["filename"]),
            "full_path": candidate,
        }
    return list(selected.values())


def run_analysis(
    connection: sqlite3.Connection,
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
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Execute incremental perceptual fingerprinting, clustering, and proposal generation."""

    if not (0 <= max_hamming <= 32):
        raise AnalysisValidationError("max_hamming must be between 0 and 32.")

    effective_workers = max(1, min(4, int(workers)))
    initialize_catalog(connection)

    def emit(
        phase: str,
        detail: str,
        processed: int,
        total: int,
        current: str | None = None,
    ) -> None:
        if progress_callback is not None:
            progress_callback(
                {
                    "phase": phase,
                    "phase_detail": detail,
                    "photos_processed": processed,
                    "total_photos": total,
                    "current_photo": current,
                }
            )

    # ------------------------------------------------------------------
    # Stage A: Incremental Perceptual Fingerprinting (pHash / dHash / aHash)
    # ------------------------------------------------------------------
    candidates = _select_analyzable_photo_files(
        connection,
        year=year,
        path_prefix=path_prefix,
    )
    existing_sigs: dict[int, int] = {
        int(r["photo_id"]): int(r["file_version_id"])
        for r in connection.execute(
            "SELECT photo_id, file_version_id FROM photo_visual_signature"
        ).fetchall()
    }

    total_candidates = len(candidates)
    fingerprinted_new = 0
    fingerprinted_skipped = 0
    fingerprint_failed = 0
    thumbnails_warmed = 0

    scope_label = ""
    if year:
        scope_label = f" [year {year}]"
    elif path_prefix:
        scope_label = f" [{path_prefix}]"

    emit(
        "fingerprinting",
        f"Computing perceptual hashes{scope_label} (0 / {total_candidates:,})…",
        0,
        total_candidates,
    )

    now = utc_now()
    active_thumb_dir = thumbnail_cache_dir if warm_thumbnails else None

    def _process_one(item: dict[str, Any]) -> tuple[dict[str, Any], str, Any, bool]:
        pid = item["photo_id"]
        fv_id = item["file_version_id"]
        if not recompute_signatures and existing_sigs.get(pid) == fv_id:
            warmed = False
            if active_thumb_dir is not None:
                warmed = (
                    get_or_create_thumbnail(
                        item["full_path"],
                        cache_dir=active_thumb_dir,
                        file_version_id=fv_id,
                        size="thumb",
                    )
                    is not None
                )
            return item, "skipped", None, warmed

        sig = compute_visual_signature(
            item["full_path"],
            thumbnail_cache_dir=active_thumb_dir,
            file_version_id=fv_id if active_thumb_dir is not None else None,
        )
        if sig is None:
            return item, "failed", None, False
        return item, "computed", sig, active_thumb_dir is not None

    processed_idx = 0
    chunk_size = 32 if effective_workers > 1 else 1

    with ThreadPoolExecutor(max_workers=effective_workers) as pool:
        for chunk_start in range(0, total_candidates, chunk_size):
            if cancel_event is not None and cancel_event.is_set():
                connection.commit()
                raise AnalysisCancelledError("Analysis cancelled during fingerprinting.")

            chunk = candidates[chunk_start : chunk_start + chunk_size]
            if effective_workers > 1 and len(chunk) > 1:
                results = list(pool.map(_process_one, chunk))
            else:
                results = [_process_one(it) for it in chunk]

            for item, outcome, sig, warmed in results:
                processed_idx += 1
                if warmed:
                    thumbnails_warmed += 1
                if outcome == "skipped":
                    fingerprinted_skipped += 1
                elif outcome == "failed":
                    fingerprint_failed += 1
                else:
                    connection.execute(
                        """
                        INSERT INTO photo_visual_signature (
                            photo_id,
                            file_id,
                            file_version_id,
                            phash_64,
                            dhash_64,
                            ahash_64,
                            color_hist_json,
                            decoder,
                            analyzer_version,
                            computed_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(photo_id) DO UPDATE SET
                            file_id = excluded.file_id,
                            file_version_id = excluded.file_version_id,
                            phash_64 = excluded.phash_64,
                            dhash_64 = excluded.dhash_64,
                            ahash_64 = excluded.ahash_64,
                            color_hist_json = excluded.color_hist_json,
                            decoder = excluded.decoder,
                            analyzer_version = excluded.analyzer_version,
                            computed_at = excluded.computed_at
                        """,
                        (
                            item["photo_id"],
                            item["file_id"],
                            item["file_version_id"],
                            sig.phash_64,
                            sig.dhash_64,
                            sig.ahash_64,
                            json.dumps(sig.color_hist),
                            sig.decoder,
                            ANALYZER_VERSION,
                            now,
                        ),
                    )
                    fingerprinted_new += 1

                if processed_idx == 1 or processed_idx == total_candidates or processed_idx % 50 == 0:
                    connection.commit()
                if processed_idx == 1 or processed_idx == total_candidates or processed_idx % 10 == 0:
                    emit(
                        "fingerprinting",
                        f"Computing perceptual hashes{scope_label} ({processed_idx:,} / {total_candidates:,})…",
                        processed_idx,
                        total_candidates,
                        current=item["rel_path"],
                    )

    connection.commit()

    # ------------------------------------------------------------------
    # Stage B: Clustering (Visual Similarity + Chronological Bursts & Events)
    # ------------------------------------------------------------------
    if cancel_event is not None and cancel_event.is_set():
        raise AnalysisCancelledError("Analysis cancelled before clustering.")

    emit(
        "clustering",
        "Building visual similarity and chronological clusters…",
        total_candidates,
        total_candidates,
    )

    # Clear derived clusters while preserving proposal history (cluster_id ON DELETE SET NULL)
    connection.execute("DELETE FROM analysis_cluster")
    connection.commit()

    sig_rows = connection.execute(
        """
        SELECT
            s.photo_id,
            s.phash_64,
            s.dhash_64,
            s.ahash_64,
            s.color_hist_json
        FROM photo_visual_signature s
        JOIN photo p ON p.id = s.photo_id
        WHERE p.status = 'active'
        ORDER BY s.photo_id ASC
        """
    ).fetchall()

    sigs: list[dict[str, Any]] = []
    for r in sig_rows:
        hist = None
        if r["color_hist_json"]:
            try:
                hist = json.loads(r["color_hist_json"])
            except json.JSONDecodeError:
                hist = None
        sigs.append(
            {
                "photo_id": int(r["photo_id"]),
                "phash_hex": str(r["phash_64"]),
                "dhash_hex": str(r["dhash_64"]),
                "phash_int": int(str(r["phash_64"]), 16),
                "dhash_int": int(str(r["dhash_64"]), 16),
                "hist": hist,
            }
        )

    # Visual similarity pair detection (exact for <=3,000 photos; multi-index 16-bit bands for 70k+)
    similar_pairs = _find_similar_pairs(
        sigs,
        max_hamming=max_hamming,
        cancel_event=cancel_event,
    )
    adjacency: dict[int, list[tuple[int, int, float]]] = {}
    for pid_a, pid_b, p_dist, d_dist, sim in similar_pairs:
        eff_dist = min(p_dist, d_dist)
        adjacency.setdefault(pid_a, []).append((pid_b, eff_dist, sim))
        adjacency.setdefault(pid_b, []).append((pid_a, eff_dist, sim))

    # Connected components for visual similarity clusters
    visited: set[int] = set()
    visual_clusters_created = 0
    cluster_id_by_pair: dict[tuple[int, int], int] = {}

    for start_pid in sorted(adjacency.keys()):
        if start_pid in visited:
            continue
        comp: list[int] = []
        queue = [start_pid]
        visited.add(start_pid)
        while queue:
            cur = queue.pop(0)
            comp.append(cur)
            for nb, _, _ in adjacency.get(cur, []):
                if nb not in visited:
                    visited.add(nb)
                    queue.append(nb)
        if len(comp) < 2:
            continue

        comp.sort()
        rep_pid = comp[0]
        comp_set = set(comp)
        comp_edges = [
            e for e in similar_pairs if e[0] in comp_set and e[1] in comp_set
        ]
        avg_sim = (
            round(sum(e[4] for e in comp_edges) / len(comp_edges), 4)
            if comp_edges
            else 1.0
        )

        cur_cl = connection.execute(
            """
            INSERT INTO analysis_cluster (
                cluster_type,
                label,
                summary,
                representative_photo_id,
                avg_similarity,
                evidence_json,
                analyzer_version,
                created_at
            )
            VALUES ('visual_similarity', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"Visual group #{visual_clusters_created + 1} ({len(comp)} photos)",
                f"{len(comp)} visually similar photos (~{int(round(avg_sim * 100))}% average match)",
                rep_pid,
                avg_sim,
                json.dumps({"max_hamming": max_hamming, "pair_count": len(comp_edges)}),
                ANALYZER_VERSION,
                now,
            ),
        )
        cid = int(cur_cl.lastrowid)
        visual_clusters_created += 1

        # Distance relative to representative photo
        sig_by_id = {s["photo_id"]: s for s in sigs}
        rep_sig = sig_by_id[rep_pid]
        for pid in comp:
            if pid == rep_pid:
                dist_val, sim_val = 0, 1.0
            else:
                other_sig = sig_by_id[pid]
                p_d, d_d, sim_val = combined_visual_similarity(
                    phash_a=rep_sig["phash_hex"],
                    dhash_a=rep_sig["dhash_hex"],
                    hist_a=rep_sig["hist"],
                    phash_b=other_sig["phash_hex"],
                    dhash_b=other_sig["dhash_hex"],
                    hist_b=other_sig["hist"],
                )
                dist_val = min(p_d, d_d)
            connection.execute(
                """
                INSERT INTO analysis_cluster_member (cluster_id, photo_id, distance, similarity)
                VALUES (?, ?, ?, ?)
                """,
                (cid, pid, dist_val, sim_val),
            )

        for e in comp_edges:
            pair_key = (min(e[0], e[1]), max(e[0], e[1]))
            cluster_id_by_pair[pair_key] = cid

    # Chronological Burst & Event clustering from reconciled photo_metadata.captured_at
    timed_rows = connection.execute(
        """
        SELECT p.id AS photo_id, pm.captured_at, pm.camera_model
        FROM photo p
        JOIN photo_metadata pm ON pm.photo_id = p.id
        WHERE p.status = 'active'
          AND pm.captured_at IS NOT NULL
          AND pm.captured_at != ''
        ORDER BY pm.captured_at ASC, p.id ASC
        """
    ).fetchall()

    timed_items: list[tuple[int, datetime, str, str | None]] = []
    for r in timed_rows:
        dt = _parse_iso_dt(str(r["captured_at"]))
        if dt is not None:
            timed_items.append(
                (int(r["photo_id"]), dt, str(r["captured_at"]), r["camera_model"])
            )
    timed_items.sort(key=lambda item: (item[1], item[0]))

    burst_clusters_created = 0
    event_clusters_created = 0
    event_cluster_records: list[tuple[int, str, list[int], str, str]] = []

    def _build_time_clusters(
        items: list[tuple[int, datetime, str, str | None]],
        *,
        max_gap_seconds: float,
        require_same_camera: bool,
        min_size: int,
    ) -> list[list[tuple[int, datetime, str, str | None]]]:
        groups: list[list[tuple[int, datetime, str, str | None]]] = []
        current: list[tuple[int, datetime, str, str | None]] = []
        for item in items:
            if not current:
                current = [item]
                continue
            prev = current[-1]
            gap = (item[1] - prev[1]).total_seconds()
            same_cam = (not require_same_camera) or (
                item[3] is not None and item[3] == prev[3]
            )
            if gap <= max_gap_seconds and same_cam:
                current.append(item)
            else:
                if len(current) >= min_size:
                    groups.append(current)
                current = [item]
        if len(current) >= min_size:
            groups.append(current)
        return groups

    for burst in _build_time_clusters(
        timed_items,
        max_gap_seconds=float(burst_window_seconds),
        require_same_camera=True,
        min_size=3,
    ):
        start_iso = burst[0][2]
        end_iso = burst[-1][2]
        cam = burst[0][3] or "Camera"
        label = f"Burst — {start_iso[:16].replace('T', ' ')} ({len(burst)} shots)"
        cur_cl = connection.execute(
            """
            INSERT INTO analysis_cluster (
                cluster_type,
                label,
                summary,
                representative_photo_id,
                started_at,
                ended_at,
                evidence_json,
                analyzer_version,
                created_at
            )
            VALUES ('burst', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                label,
                f"{len(burst)} rapid shots from {cam} within {burst_window_seconds}s intervals",
                burst[0][0],
                start_iso,
                end_iso,
                json.dumps({"camera_model": cam, "window_seconds": burst_window_seconds}),
                ANALYZER_VERSION,
                now,
            ),
        )
        cid = int(cur_cl.lastrowid)
        for pid, _, _, _ in burst:
            connection.execute(
                "INSERT INTO analysis_cluster_member (cluster_id, photo_id) VALUES (?, ?)",
                (cid, pid),
            )
        burst_clusters_created += 1

    for ev in _build_time_clusters(
        timed_items,
        max_gap_seconds=float(event_window_hours * 3600),
        require_same_camera=False,
        min_size=4,
    ):
        start_iso = ev[0][2]
        end_iso = ev[-1][2]
        date_str = start_iso[:10]
        label = f"Event — {date_str} ({len(ev)} photos)"
        cur_cl = connection.execute(
            """
            INSERT INTO analysis_cluster (
                cluster_type,
                label,
                summary,
                representative_photo_id,
                started_at,
                ended_at,
                evidence_json,
                analyzer_version,
                created_at
            )
            VALUES ('event', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                label,
                f"{len(ev)} photos captured between {start_iso[:16].replace('T', ' ')} and {end_iso[:16].replace('T', ' ')}",
                ev[0][0],
                start_iso,
                end_iso,
                json.dumps({"window_hours": event_window_hours}),
                ANALYZER_VERSION,
                now,
            ),
        )
        cid = int(cur_cl.lastrowid)
        pids = [pid for pid, _, _, _ in ev]
        for pid in pids:
            connection.execute(
                "INSERT INTO analysis_cluster_member (cluster_id, photo_id) VALUES (?, ?)",
                (cid, pid),
            )
        event_clusters_created += 1
        event_cluster_records.append((cid, date_str, pids, start_iso, end_iso))

    connection.commit()

    # ------------------------------------------------------------------
    # Stage C: Non-Authoritative Proposals Generation
    # ------------------------------------------------------------------
    if cancel_event is not None and cancel_event.is_set():
        raise AnalysisCancelledError("Analysis cancelled before proposal generation.")

    emit(
        "proposing",
        "Generating non-authoritative visual, metadata, and album proposals…",
        total_candidates,
        total_candidates,
    )

    proposals_created = 0
    proposals_by_type: dict[str, int] = {t: 0 for t in VALID_ANALYSIS_PROPOSAL_TYPES}

    def _insert_proposal(
        *,
        proposal_type: str,
        dedupe_key: str,
        photo_id: int,
        related_photo_id: int | None = None,
        cluster_id: int | None = None,
        confidence: float,
        title: str,
        reason: str,
        payload: dict[str, Any],
    ) -> None:
        nonlocal proposals_created
        cur = connection.execute(
            """
            INSERT OR IGNORE INTO analysis_proposal (
                proposal_type,
                status,
                dedupe_key,
                photo_id,
                related_photo_id,
                cluster_id,
                confidence,
                title,
                reason,
                payload_json,
                analyzer_version,
                created_at
            )
            VALUES (?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                proposal_type,
                dedupe_key,
                photo_id,
                related_photo_id,
                cluster_id,
                max(0.0, min(1.0, round(confidence, 4))),
                title,
                reason,
                json.dumps(payload, sort_keys=True),
                ANALYZER_VERSION,
                now,
            ),
        )
        if cur.rowcount > 0:
            proposals_created += 1
            proposals_by_type[proposal_type] += 1

    # C1. Visual Duplicate / Variant proposals (skip pairs already linked in photo_derivation)
    existing_derivations: set[tuple[int, int]] = set()
    for dr in connection.execute(
        "SELECT derived_photo_id, source_photo_id FROM photo_derivation"
    ).fetchall():
        a_id, b_id = int(dr["derived_photo_id"]), int(dr["source_photo_id"])
        existing_derivations.add((min(a_id, b_id), max(a_id, b_id)))

    for pid_a, pid_b, p_dist, d_dist, sim in similar_pairs:
        pair = (min(pid_a, pid_b), max(pid_a, pid_b))
        if pair in existing_derivations:
            continue
        cid = cluster_id_by_pair.get(pair)
        _insert_proposal(
            proposal_type="visual_duplicate",
            dedupe_key=f"visual_duplicate:{pair[0]}:{pair[1]}",
            photo_id=pair[0],
            related_photo_id=pair[1],
            cluster_id=cid,
            confidence=sim,
            title=f"Visually similar photos (#{pair[0]} ↔ #{pair[1]}, {int(round(sim * 100))}% match)",
            reason=(
                f"Perceptual hash comparison detected a close visual match "
                f"(pHash distance {p_dist}/64, dHash distance {d_dist}/64). "
                f"Accepting records a non-destructive visual_variant relationship in photo_derivation."
            ),
            payload={
                "source_photo_id": pair[0],
                "derived_photo_id": pair[1],
                "phash_distance": p_dist,
                "dhash_distance": d_dist,
                "similarity": sim,
            },
        )

    # C2. Metadata correction proposals: filename-derived capture dates
    photo_meta_rows = connection.execute(
        """
        SELECT
            p.id AS photo_id,
            pm.captured_at,
            pm.provenance_json,
            pm.has_conflicts,
            (
                SELECT f.filename
                FROM file f
                WHERE f.photo_id = p.id
                ORDER BY CASE WHEN f.state = 'present' THEN 0 ELSE 1 END, f.id ASC
                LIMIT 1
            ) AS primary_filename
        FROM photo p
        LEFT JOIN photo_metadata pm ON pm.photo_id = p.id
        WHERE p.status = 'active'
        ORDER BY p.id ASC
        """
    ).fetchall()

    for row in photo_meta_rows:
        pid = int(row["photo_id"])
        fname = row["primary_filename"]
        provenance: dict[str, Any] = {}
        if row["provenance_json"]:
            try:
                provenance = json.loads(row["provenance_json"])
            except json.JSONDecodeError:
                provenance = {}

        cap_prov = provenance.get("captured_at") or {}
        cap_source = cap_prov.get("source_type")
        if fname and (row["captured_at"] is None or cap_source == "filesystem"):
            extracted = extract_date_from_filename(str(fname))
            if extracted is not None:
                proposed_iso, conf = extracted
                current_val = row["captured_at"]
                if current_val != proposed_iso:
                    _insert_proposal(
                        proposal_type="metadata_date_from_filename",
                        dedupe_key=f"metadata_date_from_filename:{pid}:{proposed_iso}",
                        photo_id=pid,
                        confidence=conf,
                        title=f"Set capture date from filename ({proposed_iso[:10]})",
                        reason=(
                            f"Photo #{pid} currently has "
                            f"{'only a filesystem mtime fallback' if cap_source == 'filesystem' else 'no capture timestamp'}, "
                            f"but filename '{fname}' encodes {proposed_iso}."
                        ),
                        payload={
                            "field_name": "captured_at",
                            "current_value": current_val,
                            "current_source": cap_source,
                            "proposed_value": proposed_iso,
                            "filename": str(fname),
                        },
                    )

        # C3. Metadata conflict resolution proposals (unresolved Phase 3 competing observations)
        if row["has_conflicts"]:
            for field_name, meta in provenance.items():
                if not isinstance(meta, dict) or not meta.get("has_conflict"):
                    continue
                # Skip if already resolved by a manual override
                if meta.get("source_type") == "manual":
                    continue
                competing_rows = connection.execute(
                    """
                    SELECT source_type, value_text, confidence
                    FROM metadata_observation
                    WHERE photo_id = ?
                      AND field_name = ?
                      AND superseded_at IS NULL
                      AND source_type IN ('xmp', 'exif', 'external')
                    ORDER BY
                        CASE source_type WHEN 'xmp' THEN 0 WHEN 'exif' THEN 1 ELSE 2 END,
                        id DESC
                    """,
                    (pid, field_name),
                ).fetchall()
                options: list[dict[str, Any]] = []
                seen_vals: set[str] = set()
                for cr in competing_rows:
                    vt = str(cr["value_text"]).strip()
                    if vt in seen_vals:
                        continue
                    seen_vals.add(vt)
                    options.append(
                        {
                            "source_type": str(cr["source_type"]),
                            "value": vt,
                            "confidence": float(cr["confidence"]),
                        }
                    )
                if len(options) >= 2:
                    recommended = options[0]
                    _insert_proposal(
                        proposal_type="metadata_conflict_resolution",
                        dedupe_key=f"metadata_conflict:{pid}:{field_name}:{recommended['value']}",
                        photo_id=pid,
                        confidence=0.82,
                        title=f"Resolve competing {field_name} observations on Photo #{pid}",
                        reason=(
                            f"{len(options)} distinct extracted values exist for '{field_name}' "
                            f"({', '.join(o['source_type'] + '=' + o['value'] for o in options)}). "
                            f"Accepting records your chosen canonical value as a reversible manual override."
                        ),
                        payload={
                            "field_name": field_name,
                            "proposed_value": recommended["value"],
                            "proposed_source": recommended["source_type"],
                            "options": options,
                        },
                    )

    # C4. Virtual Collection suggestions for multi-photo event clusters
    existing_collection_names = {
        str(r["name"]).lower()
        for r in connection.execute("SELECT name FROM collection").fetchall()
    }
    for cid, date_str, pids, start_iso, end_iso in event_cluster_records:
        suggested_name = f"Event — {date_str}"
        if suggested_name.lower() in existing_collection_names:
            continue
        _insert_proposal(
            proposal_type="collection_suggestion",
            dedupe_key=f"collection_suggestion:{date_str}:{pids[0]}:{len(pids)}",
            photo_id=pids[0],
            cluster_id=cid,
            confidence=0.76,
            title=f"Create virtual collection '{suggested_name}' ({len(pids)} photos)",
            reason=(
                f"Detected {len(pids)} photos captured together between "
                f"{start_iso[:16].replace('T', ' ')} and {end_iso[:16].replace('T', ' ')}. "
                f"Accepting creates a virtual SQLite collection without moving any files on disk."
            ),
            payload={
                "collection_name": suggested_name,
                "description": f"Suggested from chronological event cluster ({start_iso[:10]}).",
                "photo_ids": pids,
            },
        )

    connection.commit()

    return {
        "analyzer_version": ANALYZER_VERSION,
        "decoder": "pillow" if pillow_available() else "stdlib",
        "total_analyzable_photos": total_candidates,
        "fingerprinted_new": fingerprinted_new,
        "fingerprinted_skipped": fingerprinted_skipped,
        "fingerprint_failed": fingerprint_failed,
        "thumbnails_warmed": thumbnails_warmed,
        "visual_clusters": visual_clusters_created,
        "burst_clusters": burst_clusters_created,
        "event_clusters": event_clusters_created,
        "proposals_created": proposals_created,
        "proposals_by_type": proposals_by_type,
    }


# ---------------------------------------------------------------------------
# 2. Query & Review Helpers
# ---------------------------------------------------------------------------


def get_analysis_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    """Return Phase 6 analysis coverage, cluster totals, and proposal counts."""

    initialize_catalog(connection)

    total_active = int(
        connection.execute(
            "SELECT COUNT(*) AS count FROM photo WHERE status = 'active'"
        ).fetchone()["count"]
    )
    fingerprinted = int(
        connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM photo_visual_signature s
            JOIN photo p ON p.id = s.photo_id
            WHERE p.status = 'active'
            """
        ).fetchone()["count"]
    )
    last_computed = connection.execute(
        "SELECT MAX(computed_at) AS ts FROM photo_visual_signature"
    ).fetchone()["ts"]

    clusters_by_type = {t: 0 for t in VALID_ANALYSIS_CLUSTER_TYPES}
    for r in connection.execute(
        "SELECT cluster_type, COUNT(*) AS count FROM analysis_cluster GROUP BY cluster_type"
    ).fetchall():
        clusters_by_type[str(r["cluster_type"])] = int(r["count"])

    proposals_by_status = {s: 0 for s in VALID_ANALYSIS_PROPOSAL_STATUSES}
    for r in connection.execute(
        "SELECT status, COUNT(*) AS count FROM analysis_proposal GROUP BY status"
    ).fetchall():
        proposals_by_status[str(r["status"])] = int(r["count"])

    pending_by_type = {t: 0 for t in VALID_ANALYSIS_PROPOSAL_TYPES}
    for r in connection.execute(
        """
        SELECT proposal_type, COUNT(*) AS count
        FROM analysis_proposal
        WHERE status = 'pending'
        GROUP BY proposal_type
        """
    ).fetchall():
        pending_by_type[str(r["proposal_type"])] = int(r["count"])

    coverage_pct = (
        round((fingerprinted / total_active) * 100.0, 1) if total_active > 0 else 0.0
    )

    return {
        "analyzer_version": ANALYZER_VERSION,
        "decoder": "pillow" if pillow_available() else "stdlib",
        "pillow_available": pillow_available(),
        "total_active_photos": total_active,
        "fingerprinted_photos": fingerprinted,
        "coverage_percent": coverage_pct,
        "last_analyzed_at": last_computed,
        "clusters": {
            "total": sum(clusters_by_type.values()),
            "by_type": clusters_by_type,
        },
        "proposals": {
            "total": sum(proposals_by_status.values()),
            "by_status": proposals_by_status,
            "pending_by_type": pending_by_type,
        },
    }


def list_proposals(
    connection: sqlite3.Connection,
    *,
    status: str | None = None,
    proposal_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Return paginated proposals hydrated with primary and related photo previews."""

    initialize_catalog(connection)

    if status and status not in VALID_ANALYSIS_PROPOSAL_STATUSES:
        raise AnalysisValidationError(f"Invalid proposal status: {status}")
    if proposal_type and proposal_type not in VALID_ANALYSIS_PROPOSAL_TYPES:
        raise AnalysisValidationError(f"Invalid proposal type: {proposal_type}")

    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if proposal_type:
        clauses.append("proposal_type = ?")
        params.append(proposal_type)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    total = int(
        connection.execute(
            f"SELECT COUNT(*) AS count FROM analysis_proposal {where_sql}",
            params,
        ).fetchone()["count"]
    )

    rows = connection.execute(
        f"""
        SELECT *
        FROM analysis_proposal
        {where_sql}
        ORDER BY
            CASE status WHEN 'pending' THEN 0 WHEN 'accepted' THEN 1 ELSE 2 END,
            confidence DESC,
            id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    needed_photo_ids: list[int] = []
    for r in rows:
        needed_photo_ids.append(int(r["photo_id"]))
        if r["related_photo_id"] is not None:
            needed_photo_ids.append(int(r["related_photo_id"]))

    briefs = _hydrate_photo_briefs(connection, needed_photo_ids)

    items: list[dict[str, Any]] = []
    for r in rows:
        payload = {}
        try:
            payload = json.loads(r["payload_json"])
        except json.JSONDecodeError:
            payload = {}
        items.append(
            {
                "id": int(r["id"]),
                "proposal_type": r["proposal_type"],
                "status": r["status"],
                "photo_id": int(r["photo_id"]),
                "related_photo_id": (
                    int(r["related_photo_id"])
                    if r["related_photo_id"] is not None
                    else None
                ),
                "cluster_id": (
                    int(r["cluster_id"]) if r["cluster_id"] is not None else None
                ),
                "confidence": float(r["confidence"]),
                "title": r["title"],
                "reason": r["reason"],
                "payload": payload,
                "analyzer_version": r["analyzer_version"],
                "created_at": r["created_at"],
                "decided_at": r["decided_at"],
                "decided_by": r["decided_by"],
                "photo": briefs.get(int(r["photo_id"])),
                "related_photo": (
                    briefs.get(int(r["related_photo_id"]))
                    if r["related_photo_id"] is not None
                    else None
                ),
            }
        )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "proposals": items,
    }


def create_person_proposal(
    connection: sqlite3.Connection,
    *,
    photo_id: int,
    person_name: str,
    confidence: float = 0.75,
    reason: str | None = None,
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Submit a non-authoritative face/person tagging proposal for human review."""

    initialize_catalog(connection)
    cleaned = person_name.strip()
    if not cleaned:
        raise AnalysisValidationError("Person name cannot be empty.")
    if not (0.0 <= confidence <= 1.0):
        raise AnalysisValidationError("Confidence must be between 0.0 and 1.0.")
    if connection.execute("SELECT id FROM photo WHERE id = ?", (photo_id,)).fetchone() is None:
        raise AnalysisNotFoundError(f"Photo #{photo_id} not found.")

    dedupe_key = f"person_tag:{photo_id}:{cleaned.lower()}"
    now = utc_now()
    payload = {
        "person_name": cleaned,
        "evidence": evidence or {},
    }
    cur = connection.execute(
        """
        INSERT INTO analysis_proposal (
            proposal_type,
            status,
            dedupe_key,
            photo_id,
            confidence,
            title,
            reason,
            payload_json,
            analyzer_version,
            created_at
        )
        VALUES ('person_tag_suggestion', 'pending', ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(dedupe_key) DO UPDATE SET
            confidence = excluded.confidence,
            reason = excluded.reason,
            payload_json = excluded.payload_json
        """,
        (
            dedupe_key,
            photo_id,
            round(confidence, 4),
            f"Tag person '{cleaned}' on Photo #{photo_id}",
            reason
            or f"Face/person analysis proposed '{cleaned}' (confidence {int(round(confidence * 100))}%).",
            json.dumps(payload, sort_keys=True),
            ANALYZER_VERSION,
            now,
        ),
    )
    connection.commit()
    row = connection.execute(
        "SELECT id FROM analysis_proposal WHERE dedupe_key = ?", (dedupe_key,)
    ).fetchone()
    pid_prop = int(row["id"]) if row is not None else int(cur.lastrowid)
    return list_proposals(connection, limit=1, offset=0) | {"proposal_id": pid_prop}


def decide_proposal(
    connection: sqlite3.Connection,
    proposal_id: int,
    *,
    action: str,
    decided_by: str = "user",
    chosen_value: str | None = None,
) -> dict[str, Any]:
    """Explicitly accept or dismiss a non-authoritative proposal."""

    if action not in {"accept", "dismiss"}:
        raise AnalysisValidationError("action must be 'accept' or 'dismiss'.")

    initialize_catalog(connection)
    row = connection.execute(
        "SELECT * FROM analysis_proposal WHERE id = ?", (proposal_id,)
    ).fetchone()
    if row is None:
        raise AnalysisNotFoundError(f"Proposal #{proposal_id} not found.")
    if row["status"] != "pending":
        raise AnalysisValidationError(
            f"Proposal #{proposal_id} is already '{row['status']}'."
        )

    now = utc_now()
    actor = decided_by.strip() or "user"
    action_result: dict[str, Any] = {}

    if action == "dismiss":
        connection.execute(
            """
            UPDATE analysis_proposal
            SET status = 'dismissed', decided_at = ?, decided_by = ?
            WHERE id = ?
            """,
            (now, actor, proposal_id),
        )
        connection.commit()
        return {
            "proposal_id": proposal_id,
            "status": "dismissed",
            "decided_at": now,
            "decided_by": actor,
            "result": {"dismissed": True},
        }

    # Explicit ACCEPT -> execute safe, reversible catalogue-only action
    payload = json.loads(row["payload_json"])
    ptype = str(row["proposal_type"])
    photo_id = int(row["photo_id"])

    if ptype == "visual_duplicate":
        source_id = int(payload["source_photo_id"])
        derived_id = int(payload["derived_photo_id"])
        connection.execute(
            """
            INSERT OR IGNORE INTO photo_derivation (
                derived_photo_id,
                source_photo_id,
                derivation_type,
                evidence_json,
                created_at
            )
            VALUES (?, ?, 'visual_variant', ?, ?)
            """,
            (
                derived_id,
                source_id,
                json.dumps(
                    {
                        "proposal_id": proposal_id,
                        "phash_distance": payload.get("phash_distance"),
                        "dhash_distance": payload.get("dhash_distance"),
                        "similarity": payload.get("similarity"),
                        "accepted_by": actor,
                    },
                    sort_keys=True,
                ),
                now,
            ),
        )
        action_result = {
            "derivation_recorded": True,
            "source_photo_id": source_id,
            "derived_photo_id": derived_id,
            "derivation_type": "visual_variant",
        }

    elif ptype in {"metadata_date_from_filename", "metadata_conflict_resolution"}:
        field_name = str(payload["field_name"])
        value = (
            chosen_value.strip()
            if chosen_value is not None and chosen_value.strip()
            else str(payload["proposed_value"])
        )
        override = set_manual_metadata(
            connection,
            photo_id=photo_id,
            field_name=field_name,
            value=value,
            note=f"Accepted Phase 6 proposal #{proposal_id} ({ptype})",
        )
        action_result = {
            "metadata_updated": True,
            "field_name": field_name,
            "value": value,
            "observation_id": override["observation_id"],
        }

    elif ptype == "collection_suggestion":
        base_name = (
            chosen_value.strip()
            if chosen_value is not None and chosen_value.strip()
            else str(payload["collection_name"])
        )
        desc = payload.get("description")
        col = create_collection(connection, name=base_name, description=desc)
        photo_ids = [int(pid) for pid in payload.get("photo_ids", [])]
        added = add_photos_to_collection(connection, col["id"], photo_ids)
        action_result = {
            "collection_created": True,
            "collection_id": col["id"],
            "collection_name": col["name"],
            "added_count": added["added_count"],
        }

    elif ptype == "person_tag_suggestion":
        person_name = (
            chosen_value.strip()
            if chosen_value is not None and chosen_value.strip()
            else str(payload["person_name"])
        )
        res = add_photo_person(connection, photo_id, person_name)
        connection.execute(
            """
            UPDATE photo_person
            SET source = 'proposal_accepted'
            WHERE photo_id = ? AND person_id = ?
            """,
            (photo_id, res["person_id"]),
        )
        action_result = {
            "person_tagged": True,
            "photo_id": photo_id,
            "person_id": res["person_id"],
            "person_name": res["name"],
        }

    connection.execute(
        """
        UPDATE analysis_proposal
        SET status = 'accepted', decided_at = ?, decided_by = ?
        WHERE id = ?
        """,
        (now, actor, proposal_id),
    )
    connection.commit()

    return {
        "proposal_id": proposal_id,
        "status": "accepted",
        "decided_at": now,
        "decided_by": actor,
        "result": action_result,
    }


def bulk_decide_proposals(
    connection: sqlite3.Connection,
    *,
    action: str,
    proposal_ids: list[int] | None = None,
    proposal_type: str | None = None,
    max_phash_distance: int | None = None,
    decided_by: str = "user",
) -> dict[str, Any]:
    """Bulk accept or dismiss pending proposals either by explicit IDs or safe filter rules."""

    if action not in {"accept", "dismiss"}:
        raise AnalysisValidationError("action must be 'accept' or 'dismiss'.")
    if proposal_ids is None and proposal_type is None:
        raise AnalysisValidationError(
            "Provide either proposal_ids or proposal_type for bulk decision."
        )
    if proposal_type is not None and proposal_type not in VALID_ANALYSIS_PROPOSAL_TYPES:
        raise AnalysisValidationError(f"Invalid proposal_type: {proposal_type}")

    initialize_catalog(connection)

    target_ids: list[int] = []
    if proposal_ids is not None:
        unique_ids = sorted(set(proposal_ids))
        if unique_ids:
            placeholders = ",".join("?" for _ in unique_ids)
            rows = connection.execute(
                f"SELECT id FROM analysis_proposal WHERE status = 'pending' AND id IN ({placeholders}) ORDER BY id ASC",
                unique_ids,
            ).fetchall()
            target_ids = [int(r["id"]) for r in rows]
    else:
        rows = connection.execute(
            """
            SELECT id, payload_json
            FROM analysis_proposal
            WHERE status = 'pending'
              AND proposal_type = ?
            ORDER BY id ASC
            """,
            (proposal_type,),
        ).fetchall()
        for r in rows:
            if max_phash_distance is not None:
                try:
                    payload = json.loads(r["payload_json"])
                except json.JSONDecodeError:
                    continue
                p_dist = payload.get("phash_distance")
                if not isinstance(p_dist, int) or p_dist > max_phash_distance:
                    continue
            target_ids.append(int(r["id"]))

    decided = 0
    errors = 0
    for pid in target_ids:
        try:
            decide_proposal(
                connection,
                pid,
                action=action,
                decided_by=decided_by,
            )
            decided += 1
        except Exception:
            errors += 1

    return {
        "action": action,
        "matched_count": len(target_ids),
        "decided_count": decided,
        "error_count": errors,
    }


def list_clusters(
    connection: sqlite3.Connection,
    *,
    cluster_type: str | None = None,
    limit: int = 40,
    offset: int = 0,
) -> dict[str, Any]:
    """Return derived visual similarity, burst, and event clusters with member previews."""

    initialize_catalog(connection)
    if cluster_type and cluster_type not in VALID_ANALYSIS_CLUSTER_TYPES:
        raise AnalysisValidationError(f"Invalid cluster_type: {cluster_type}")

    where_sql = "WHERE cluster_type = ?" if cluster_type else ""
    params: list[Any] = [cluster_type] if cluster_type else []

    total = int(
        connection.execute(
            f"SELECT COUNT(*) AS count FROM analysis_cluster {where_sql}",
            params,
        ).fetchone()["count"]
    )

    cluster_rows = connection.execute(
        f"""
        SELECT *
        FROM analysis_cluster
        {where_sql}
        ORDER BY
            CASE cluster_type WHEN 'visual_similarity' THEN 0 WHEN 'burst' THEN 1 ELSE 2 END,
            id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    cluster_ids = [int(r["id"]) for r in cluster_rows]
    members_by_cluster: dict[int, list[sqlite3.Row]] = {}
    all_photo_ids: list[int] = []
    if cluster_ids:
        placeholders = ",".join("?" for _ in cluster_ids)
        mrows = connection.execute(
            f"""
            SELECT cluster_id, photo_id, distance, similarity
            FROM analysis_cluster_member
            WHERE cluster_id IN ({placeholders})
            ORDER BY COALESCE(distance, 0) ASC, photo_id ASC
            """,
            cluster_ids,
        ).fetchall()
        for mr in mrows:
            members_by_cluster.setdefault(int(mr["cluster_id"]), []).append(mr)
            all_photo_ids.append(int(mr["photo_id"]))

    briefs = _hydrate_photo_briefs(connection, all_photo_ids)

    items: list[dict[str, Any]] = []
    for cr in cluster_rows:
        cid = int(cr["id"])
        mems = members_by_cluster.get(cid, [])
        items.append(
            {
                "id": cid,
                "cluster_type": cr["cluster_type"],
                "label": cr["label"],
                "summary": cr["summary"],
                "representative_photo_id": cr["representative_photo_id"],
                "avg_similarity": cr["avg_similarity"],
                "started_at": cr["started_at"],
                "ended_at": cr["ended_at"],
                "member_count": len(mems),
                "members": [
                    {
                        "photo_id": int(m["photo_id"]),
                        "distance": m["distance"],
                        "similarity": m["similarity"],
                        "photo": briefs.get(int(m["photo_id"])),
                    }
                    for m in mems
                ],
            }
        )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "clusters": items,
    }


def find_similar_photos(
    connection: sqlite3.Connection,
    photo_id: int,
    *,
    max_distance: int = 16,
    limit: int = 24,
) -> dict[str, Any]:
    """Rank visually similar active Photos to photo_id by perceptual hash distance."""

    initialize_catalog(connection)
    target = connection.execute(
        """
        SELECT photo_id, phash_64, dhash_64, ahash_64, color_hist_json
        FROM photo_visual_signature
        WHERE photo_id = ?
        """,
        (photo_id,),
    ).fetchone()
    if target is None:
        exists = connection.execute(
            "SELECT id FROM photo WHERE id = ?", (photo_id,)
        ).fetchone()
        if exists is None:
            raise AnalysisNotFoundError(f"Photo #{photo_id} not found.")
        raise AnalysisValidationError(
            f"Photo #{photo_id} does not have a perceptual signature yet. Run Phase 6 analysis first."
        )

    target_hist = json.loads(target["color_hist_json"]) if target["color_hist_json"] else None
    others = connection.execute(
        """
        SELECT s.photo_id, s.phash_64, s.dhash_64, s.color_hist_json
        FROM photo_visual_signature s
        JOIN photo p ON p.id = s.photo_id
        WHERE p.status = 'active'
          AND s.photo_id != ?
        """,
        (photo_id,),
    ).fetchall()

    matches: list[dict[str, Any]] = []
    for o in others:
        o_hist = json.loads(o["color_hist_json"]) if o["color_hist_json"] else None
        p_dist, d_dist, sim = combined_visual_similarity(
            phash_a=str(target["phash_64"]),
            dhash_a=str(target["dhash_64"]),
            hist_a=target_hist,
            phash_b=str(o["phash_64"]),
            dhash_b=str(o["dhash_64"]),
            hist_b=o_hist,
        )
        eff_dist = min(p_dist, d_dist)
        if eff_dist <= max_distance:
            matches.append(
                {
                    "photo_id": int(o["photo_id"]),
                    "phash_distance": p_dist,
                    "dhash_distance": d_dist,
                    "effective_distance": eff_dist,
                    "similarity": sim,
                }
            )

    matches.sort(key=lambda m: (-m["similarity"], m["effective_distance"], m["photo_id"]))
    top = matches[:limit]
    briefs = _hydrate_photo_briefs(
        connection, [photo_id, *[m["photo_id"] for m in top]]
    )

    return {
        "photo_id": photo_id,
        "photo": briefs.get(photo_id),
        "phash_64": target["phash_64"],
        "dhash_64": target["dhash_64"],
        "total_matches": len(matches),
        "matches": [
            {**m, "photo": briefs.get(m["photo_id"])}
            for m in top
        ],
    }
