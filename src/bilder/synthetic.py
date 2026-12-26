"""Synthetic Phase 2 catalog generator covering all 11 scenarios in docs/test-scenarios.md.

Produces a deterministic, privacy-safe SQLite database for validating the
Phase 2B Data Inspector and Phase 2C Scanner without touching real photos.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

from .catalog import (
    classify_finding,
    connect_catalog,
    create_file,
    create_file_version,
    create_finding,
    create_photo,
    create_photo_derivation,
    create_scan_root,
    create_scan_run,
    finish_scan_run,
    initialize_catalog,
    move_file,
    record_metadata_observation,
    record_scan_event,
    update_file_state,
    update_photo_status,
)
from .metadata import reconcile_photo_metadata


SYNTHETIC_SCANNER_VERSION = "0.3.0-synthetic"


def _fake_sha256(seed: str) -> str:
    """Return a deterministic 64-char SHA-256 hex digest for a synthetic seed."""

    return hashlib.sha256(f"bilder-synthetic:{seed}".encode("utf-8")).hexdigest()


def generate_synthetic_catalog(
    database_path: str | Path,
    *,
    overwrite: bool = True,
) -> dict[str, Any]:
    """Build a deterministic SQLite catalog containing all 11 validation scenarios.

    Returns a dictionary of created entity IDs keyed by scenario for test assertions.
    """

    db_path = Path(database_path)
    if overwrite and db_path.exists():
        db_path.unlink()

    connection = connect_catalog(db_path)

    try:
        initialize_catalog(connection)

        nas_config = {
            "path": "/synthetic/nas/photos",
            "recursive": True,
            "follow_symlinks": False,
            "supported_extensions": [".jpg", ".jpeg", ".png", ".heic", ".nef", ".dng"],
            "include_patterns": ["**/*"],
            "exclude_patterns": ["@eaDir/**", "#recycle/**", "**/.DS_Store"],
            "retain_candidate_findings": True,
        }

        external_config = {
            "path": "/synthetic/mnt/external_disk",
            "recursive": True,
            "follow_symlinks": False,
            "supported_extensions": [".jpg", ".jpeg", ".nef"],
            "include_patterns": ["**/*"],
            "exclude_patterns": [],
            "retain_candidate_findings": True,
        }

        # ScanRoots
        root_nas_id = create_scan_root(
            connection,
            path="/synthetic/nas/photos",
            label="Synthetic NAS Archive",
            is_active=True,
            config=nas_config,
            created_at="2026-09-11T08:00:00+00:00",
        )
        root_external_id = create_scan_root(
            connection,
            path="/synthetic/mnt/external_disk",
            label="Offline External Disk",
            is_active=True,
            config=external_config,
            created_at="2026-09-11T08:05:00+00:00",
        )

        # ScanRun 1: initial full discovery of NAS root
        run1_id = create_scan_run(
            connection,
            scan_root_id=root_nas_id,
            scanner_version=SYNTHETIC_SCANNER_VERSION,
            config_snapshot=nas_config,
            status="running",
            started_at="2026-09-11T09:00:00+00:00",
        )

        # ScanRun 0 (historical completed scan of external disk before it went offline)
        run_ext_initial_id = create_scan_run(
            connection,
            scan_root_id=root_external_id,
            scanner_version=SYNTHETIC_SCANNER_VERSION,
            config_snapshot=external_config,
            status="completed",
            started_at="2026-09-11T08:30:00+00:00",
            completed_at="2026-09-11T08:31:00+00:00",
            summary={"discovered": 1, "unchanged": 0, "modified": 0, "missing": 0, "errors": 0},
        )

        ids: dict[str, Any] = {
            "roots": {"nas": root_nas_id, "external": root_external_id},
            "runs": {"ext_initial": run_ext_initial_id, "run1": run1_id},
            "scenarios": {},
        }

        # ------------------------------------------------------------------
        # Scenario 1: Standard Photograph
        # ------------------------------------------------------------------
        s1_photo = create_photo(connection, created_at="2026-09-11T09:00:01+00:00")
        s1_file = create_file(
            connection,
            photo_id=s1_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/05/img_001.jpg",
            created_at="2026-09-11T09:00:01+00:00",
        )
        s1_ver = create_file_version(
            connection,
            file_id=s1_file,
            sha256=_fake_sha256("scenario1:img_001.jpg"),
            size_bytes=1_245_184,
            filesystem_mtime="2024-05-12T14:22:00+00:00",
            observed_at="2026-09-11T09:00:01+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="file_discovered",
            entity_type="file",
            entity_id=s1_file,
            rel_path="2024/05/img_001.jpg",
            occurred_at="2026-09-11T09:00:01+00:00",
            details={"scenario": 1, "photo_id": s1_photo},
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="version_created",
            entity_type="file_version",
            entity_id=s1_ver,
            rel_path="2024/05/img_001.jpg",
            occurred_at="2026-09-11T09:00:01+00:00",
            details={"scenario": 1, "file_id": s1_file, "size_bytes": 1_245_184},
        )
        ids["scenarios"]["1_standard"] = {
            "photo_id": s1_photo,
            "file_id": s1_file,
            "version_id": s1_ver,
        }

        # ------------------------------------------------------------------
        # Scenario 2: Physical Duplicate Files (1 Photo, 2 Files, identical SHA-256)
        # ------------------------------------------------------------------
        s2_hash = _fake_sha256("scenario2:duplicate_bytes")
        s2_photo = create_photo(connection, created_at="2026-09-11T09:00:02+00:00")
        s2_file_a = create_file(
            connection,
            photo_id=s2_photo,
            scan_root_id=root_nas_id,
            rel_path="originals/2024/img_002.jpg",
            created_at="2026-09-11T09:00:02+00:00",
        )
        s2_file_b = create_file(
            connection,
            photo_id=s2_photo,
            scan_root_id=root_nas_id,
            rel_path="backup/2024/img_002_copy.jpg",
            created_at="2026-09-11T09:00:02+00:00",
        )
        s2_ver_a = create_file_version(
            connection,
            file_id=s2_file_a,
            sha256=s2_hash,
            size_bytes=2_048_000,
            filesystem_mtime="2024-06-01T10:00:00+00:00",
            observed_at="2026-09-11T09:00:02+00:00",
        )
        s2_ver_b = create_file_version(
            connection,
            file_id=s2_file_b,
            sha256=s2_hash,
            size_bytes=2_048_000,
            filesystem_mtime="2024-06-02T12:00:00+00:00",
            observed_at="2026-09-11T09:00:02+00:00",
        )
        for fid, rel in [
            (s2_file_a, "originals/2024/img_002.jpg"),
            (s2_file_b, "backup/2024/img_002_copy.jpg"),
        ]:
            record_scan_event(
                connection,
                scan_run_id=run1_id,
                event_type="file_discovered",
                entity_type="file",
                entity_id=fid,
                rel_path=rel,
                occurred_at="2026-09-11T09:00:02+00:00",
                details={"scenario": 2, "photo_id": s2_photo, "match_reason": "exact_sha256"},
            )
        ids["scenarios"]["2_duplicates"] = {
            "photo_id": s2_photo,
            "file_ids": [s2_file_a, s2_file_b],
            "version_ids": [s2_ver_a, s2_ver_b],
            "sha256": s2_hash,
        }

        # ------------------------------------------------------------------
        # Scenario 3: RAW + JPEG Companion Representation
        # ------------------------------------------------------------------
        s3_photo = create_photo(connection, created_at="2026-09-11T09:00:03+00:00")
        s3_raw_file = create_file(
            connection,
            photo_id=s3_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/vacation/DSC_0100.NEF",
            created_at="2026-09-11T09:00:03+00:00",
        )
        s3_jpg_file = create_file(
            connection,
            photo_id=s3_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/vacation/DSC_0100.JPG",
            created_at="2026-09-11T09:00:03+00:00",
        )
        s3_raw_ver = create_file_version(
            connection,
            file_id=s3_raw_file,
            sha256=_fake_sha256("scenario3:DSC_0100.NEF"),
            size_bytes=25_165_824,
            filesystem_mtime="2024-07-15T16:40:00+00:00",
            observed_at="2026-09-11T09:00:03+00:00",
        )
        s3_jpg_ver = create_file_version(
            connection,
            file_id=s3_jpg_file,
            sha256=_fake_sha256("scenario3:DSC_0100.JPG"),
            size_bytes=4_194_304,
            filesystem_mtime="2024-07-15T16:40:01+00:00",
            observed_at="2026-09-11T09:00:03+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="file_discovered",
            entity_type="file",
            entity_id=s3_raw_file,
            rel_path="2024/vacation/DSC_0100.NEF",
            occurred_at="2026-09-11T09:00:03+00:00",
            details={"scenario": 3, "representation": "raw_master", "photo_id": s3_photo},
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="file_discovered",
            entity_type="file",
            entity_id=s3_jpg_file,
            rel_path="2024/vacation/DSC_0100.JPG",
            occurred_at="2026-09-11T09:00:03+00:00",
            details={"scenario": 3, "representation": "jpeg_companion", "photo_id": s3_photo},
        )
        ids["scenarios"]["3_raw_jpeg"] = {
            "photo_id": s3_photo,
            "raw_file_id": s3_raw_file,
            "jpg_file_id": s3_jpg_file,
            "version_ids": [s3_raw_ver, s3_jpg_ver],
        }

        # ------------------------------------------------------------------
        # Scenario 4: In-Place File Modification (v1 in ScanRun 1, v2 in ScanRun 2)
        # ------------------------------------------------------------------
        s4_photo = create_photo(connection, created_at="2026-09-11T09:00:04+00:00")
        s4_file = create_file(
            connection,
            photo_id=s4_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/img_004.jpg",
            created_at="2026-09-11T09:00:04+00:00",
        )
        s4_ver_1 = create_file_version(
            connection,
            file_id=s4_file,
            sha256=_fake_sha256("scenario4:img_004.jpg:v1"),
            size_bytes=1_500_000,
            filesystem_mtime="2024-08-01T08:00:00+00:00",
            observed_at="2026-09-11T09:00:04+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="file_discovered",
            entity_type="file",
            entity_id=s4_file,
            rel_path="2024/img_004.jpg",
            occurred_at="2026-09-11T09:00:04+00:00",
            details={"scenario": 4, "version_id": s4_ver_1},
        )

        # ------------------------------------------------------------------
        # Scenario 5: File Move / Rename (initially in inbox/, moved in ScanRun 2)
        # ------------------------------------------------------------------
        s5_photo = create_photo(connection, created_at="2026-09-11T09:00:05+00:00")
        s5_file = create_file(
            connection,
            photo_id=s5_photo,
            scan_root_id=root_nas_id,
            rel_path="inbox/photo_temp.jpg",
            created_at="2026-09-11T09:00:05+00:00",
        )
        s5_ver = create_file_version(
            connection,
            file_id=s5_file,
            sha256=_fake_sha256("scenario5:photo_temp.jpg"),
            size_bytes=1_800_000,
            filesystem_mtime="2024-08-10T11:30:00+00:00",
            observed_at="2026-09-11T09:00:05+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="file_discovered",
            entity_type="file",
            entity_id=s5_file,
            rel_path="inbox/photo_temp.jpg",
            occurred_at="2026-09-11T09:00:05+00:00",
            details={"scenario": 5, "photo_id": s5_photo},
        )

        # ------------------------------------------------------------------
        # Scenario 6: Missing / Deleted File & Missing Photo (missing in ScanRun 2)
        # ------------------------------------------------------------------
        s6_photo = create_photo(connection, created_at="2026-09-11T09:00:06+00:00")
        s6_file = create_file(
            connection,
            photo_id=s6_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/img_006.jpg",
            created_at="2026-09-11T09:00:06+00:00",
        )
        s6_ver = create_file_version(
            connection,
            file_id=s6_file,
            sha256=_fake_sha256("scenario6:img_006.jpg"),
            size_bytes=980_000,
            filesystem_mtime="2024-08-12T15:00:00+00:00",
            observed_at="2026-09-11T09:00:06+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="file_discovered",
            entity_type="file",
            entity_id=s6_file,
            rel_path="2024/img_006.jpg",
            occurred_at="2026-09-11T09:00:06+00:00",
            details={"scenario": 6, "photo_id": s6_photo},
        )

        # ------------------------------------------------------------------
        # Scenario 7: Unassociated Finding Promoted to File (+ an active Finding)
        # ------------------------------------------------------------------
        s7_finding_promoted = create_finding(
            connection,
            scan_run_id=run1_id,
            scan_root_id=root_nas_id,
            rel_path="documents/unknown_file.bin",
            state="current",
            classification="unsupported_format",
            evidence={"scenario": 7, "detected_extension": ".bin", "size_bytes": 640_000},
            discovered_at="2026-09-11T09:00:07+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="finding_discovered",
            entity_type="finding",
            entity_id=s7_finding_promoted,
            rel_path="documents/unknown_file.bin",
            occurred_at="2026-09-11T09:00:07+00:00",
            details={"scenario": 7, "classification": "unsupported_format"},
        )

        s7_finding_unclassified = create_finding(
            connection,
            scan_run_id=run1_id,
            scan_root_id=root_nas_id,
            rel_path="inbox/corrupt_capture.raw",
            state="current",
            classification="corrupt",
            evidence={"scenario": 7, "reason": "truncated_header", "size_bytes": 12_288},
            discovered_at="2026-09-11T09:00:07+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="finding_discovered",
            entity_type="finding",
            entity_id=s7_finding_unclassified,
            rel_path="inbox/corrupt_capture.raw",
            occurred_at="2026-09-11T09:00:07+00:00",
            details={"scenario": 7, "classification": "corrupt"},
        )

        # ------------------------------------------------------------------
        # Scenario 8: Derived Photo (Crop)
        # ------------------------------------------------------------------
        s8_source_photo = create_photo(connection, created_at="2026-09-11T09:00:08+00:00")
        s8_source_file = create_file(
            connection,
            photo_id=s8_source_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/landscape.jpg",
            created_at="2026-09-11T09:00:08+00:00",
        )
        create_file_version(
            connection,
            file_id=s8_source_file,
            sha256=_fake_sha256("scenario8:landscape.jpg"),
            size_bytes=3_200_000,
            filesystem_mtime="2024-08-20T17:00:00+00:00",
            observed_at="2026-09-11T09:00:08+00:00",
        )

        s8_derived_photo = create_photo(connection, created_at="2026-09-11T09:00:08+00:00")
        s8_derived_file = create_file(
            connection,
            photo_id=s8_derived_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/landscape_cropped.jpg",
            created_at="2026-09-11T09:00:08+00:00",
        )
        create_file_version(
            connection,
            file_id=s8_derived_file,
            sha256=_fake_sha256("scenario8:landscape_cropped.jpg"),
            size_bytes=1_100_000,
            filesystem_mtime="2024-08-21T09:15:00+00:00",
            observed_at="2026-09-11T09:00:08+00:00",
        )
        s8_derivation = create_photo_derivation(
            connection,
            derived_photo_id=s8_derived_photo,
            source_photo_id=s8_source_photo,
            derivation_type="crop",
            evidence={"scenario": 8, "aspect_ratio": "16:9", "source_dimensions": "6000x4000"},
            created_at="2026-09-11T09:00:08+00:00",
        )
        ids["scenarios"]["8_derived_crop"] = {
            "source_photo_id": s8_source_photo,
            "derived_photo_id": s8_derived_photo,
            "derivation_id": s8_derivation,
        }

        # ------------------------------------------------------------------
        # Scenario 9: Multi-Parent Composite Derivation
        # ------------------------------------------------------------------
        s9_subject_photo = create_photo(connection, created_at="2026-09-11T09:00:09+00:00")
        s9_subject_file = create_file(
            connection,
            photo_id=s9_subject_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/portrait_subject.jpg",
            created_at="2026-09-11T09:00:09+00:00",
        )
        create_file_version(
            connection,
            file_id=s9_subject_file,
            sha256=_fake_sha256("scenario9:portrait_subject.jpg"),
            size_bytes=2_400_000,
            filesystem_mtime="2024-08-25T10:00:00+00:00",
            observed_at="2026-09-11T09:00:09+00:00",
        )

        s9_bg_photo = create_photo(connection, created_at="2026-09-11T09:00:09+00:00")
        s9_bg_file = create_file(
            connection,
            photo_id=s9_bg_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/background.jpg",
            created_at="2026-09-11T09:00:09+00:00",
        )
        create_file_version(
            connection,
            file_id=s9_bg_file,
            sha256=_fake_sha256("scenario9:background.jpg"),
            size_bytes=2_900_000,
            filesystem_mtime="2024-08-25T10:05:00+00:00",
            observed_at="2026-09-11T09:00:09+00:00",
        )

        s9_comp_photo = create_photo(connection, created_at="2026-09-11T09:00:09+00:00")
        s9_comp_file = create_file(
            connection,
            photo_id=s9_comp_photo,
            scan_root_id=root_nas_id,
            rel_path="2024/composite.jpg",
            created_at="2026-09-11T09:00:09+00:00",
        )
        create_file_version(
            connection,
            file_id=s9_comp_file,
            sha256=_fake_sha256("scenario9:composite.jpg"),
            size_bytes=3_500_000,
            filesystem_mtime="2024-08-26T14:00:00+00:00",
            observed_at="2026-09-11T09:00:09+00:00",
        )
        s9_deriv_a = create_photo_derivation(
            connection,
            derived_photo_id=s9_comp_photo,
            source_photo_id=s9_subject_photo,
            derivation_type="composite",
            evidence={"scenario": 9, "role": "foreground_subject"},
            created_at="2026-09-11T09:00:09+00:00",
        )
        s9_deriv_b = create_photo_derivation(
            connection,
            derived_photo_id=s9_comp_photo,
            source_photo_id=s9_bg_photo,
            derivation_type="composite",
            evidence={"scenario": 9, "role": "background_plate"},
            created_at="2026-09-11T09:00:09+00:00",
        )
        ids["scenarios"]["9_composite"] = {
            "source_photo_ids": [s9_subject_photo, s9_bg_photo],
            "composite_photo_id": s9_comp_photo,
            "derivation_ids": [s9_deriv_a, s9_deriv_b],
        }

        # ------------------------------------------------------------------
        # Scenario 10: Existing file on External Disk (before root goes offline)
        # ------------------------------------------------------------------
        s10_photo = create_photo(connection, created_at="2026-09-11T08:30:10+00:00")
        s10_file = create_file(
            connection,
            photo_id=s10_photo,
            scan_root_id=root_external_id,
            rel_path="2023/archive_disk_01.jpg",
            state="present",
            created_at="2026-09-11T08:30:10+00:00",
        )
        create_file_version(
            connection,
            file_id=s10_file,
            sha256=_fake_sha256("scenario10:archive_disk_01.jpg"),
            size_bytes=1_750_000,
            filesystem_mtime="2023-11-04T09:00:00+00:00",
            observed_at="2026-09-11T08:30:10+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run_ext_initial_id,
            event_type="file_discovered",
            entity_type="file",
            entity_id=s10_file,
            rel_path="2023/archive_disk_01.jpg",
            occurred_at="2026-09-11T08:30:10+00:00",
            details={"scenario": 10, "photo_id": s10_photo},
        )

        # ------------------------------------------------------------------
        # Scenario 11: Hash Conflict Across Conflicting Photos
        # ------------------------------------------------------------------
        s11_shared_hash = _fake_sha256("scenario11:conflicting_hash")
        s11_photo_a = create_photo(connection, created_at="2026-09-11T09:00:11+00:00")
        s11_file_a = create_file(
            connection,
            photo_id=s11_photo_a,
            scan_root_id=root_nas_id,
            rel_path="2024/conflict_a.jpg",
            created_at="2026-09-11T09:00:11+00:00",
        )
        create_file_version(
            connection,
            file_id=s11_file_a,
            sha256=s11_shared_hash,
            size_bytes=1_333_333,
            filesystem_mtime="2022-01-15T12:00:00+00:00",
            observed_at="2026-09-11T09:00:11+00:00",
        )

        s11_photo_b = create_photo(connection, created_at="2026-09-11T09:00:11+00:00")
        s11_file_b = create_file(
            connection,
            photo_id=s11_photo_b,
            scan_root_id=root_nas_id,
            rel_path="2024/conflict_b.jpg",
            created_at="2026-09-11T09:00:11+00:00",
        )
        create_file_version(
            connection,
            file_id=s11_file_b,
            sha256=s11_shared_hash,
            size_bytes=1_333_333,
            filesystem_mtime="2024-09-01T18:45:00+00:00",
            observed_at="2026-09-11T09:00:11+00:00",
        )
        s11_event = record_scan_event(
            connection,
            scan_run_id=run1_id,
            event_type="hash_conflict",
            entity_type="photo",
            entity_id=s11_photo_b,
            rel_path="2024/conflict_b.jpg",
            occurred_at="2026-09-11T09:00:11+00:00",
            details={
                "scenario": 11,
                "sha256": s11_shared_hash,
                "conflicting_photo_ids": [s11_photo_a, s11_photo_b],
                "reason": "identical_sha256_with_conflicting_capture_metadata",
                "action": "flagged_for_human_review",
            },
        )
        ids["scenarios"]["11_hash_conflict"] = {
            "photo_ids": [s11_photo_a, s11_photo_b],
            "file_ids": [s11_file_a, s11_file_b],
            "sha256": s11_shared_hash,
            "event_id": s11_event,
        }

        finish_scan_run(
            connection,
            run1_id,
            status="completed",
            completed_at="2026-09-11T09:01:00+00:00",
            summary={
                "discovered": 15,
                "unchanged": 0,
                "modified": 0,
                "missing": 0,
                "findings": 2,
                "conflicts": 1,
                "errors": 0,
            },
        )

        # ------------------------------------------------------------------
        # ScanRun 2: Follow-up scan observing Scenarios 4, 5, 6, 7 transitions
        # ------------------------------------------------------------------
        run2_id = create_scan_run(
            connection,
            scan_root_id=root_nas_id,
            scanner_version=SYNTHETIC_SCANNER_VERSION,
            config_snapshot=nas_config,
            status="running",
            started_at="2026-09-12T09:00:00+00:00",
        )
        ids["runs"]["run2"] = run2_id

        # Scenario 4 (Scan 2): in-place modification creates FileVersion 2
        s4_ver_2 = create_file_version(
            connection,
            file_id=s4_file,
            sha256=_fake_sha256("scenario4:img_004.jpg:v2"),
            size_bytes=1_512_400,
            filesystem_mtime="2026-09-12T08:15:00+00:00",
            observed_at="2026-09-12T09:00:04+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run2_id,
            event_type="file_modified",
            entity_type="file",
            entity_id=s4_file,
            rel_path="2024/img_004.jpg",
            occurred_at="2026-09-12T09:00:04+00:00",
            details={
                "scenario": 4,
                "previous_version_id": s4_ver_1,
                "new_version_id": s4_ver_2,
                "reason": "exif_metadata_updated_in_place",
            },
        )
        ids["scenarios"]["4_in_place_edit"] = {
            "photo_id": s4_photo,
            "file_id": s4_file,
            "version_ids": [s4_ver_1, s4_ver_2],
        }

        # Scenario 5 (Scan 2): file moved/renamed preserving file_id & photo_id
        move_file(
            connection,
            s5_file,
            new_rel_path="2024/sorted/family.jpg",
            updated_at="2026-09-12T09:00:05+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run2_id,
            event_type="file_moved",
            entity_type="file",
            entity_id=s5_file,
            rel_path="2024/sorted/family.jpg",
            occurred_at="2026-09-12T09:00:05+00:00",
            details={
                "scenario": 5,
                "old_path": "inbox/photo_temp.jpg",
                "new_path": "2024/sorted/family.jpg",
                "photo_id": s5_photo,
            },
        )
        ids["scenarios"]["5_move_rename"] = {
            "photo_id": s5_photo,
            "file_id": s5_file,
            "version_id": s5_ver,
        }

        # Scenario 6 (Scan 2): sole backing file disappears -> File & Photo become missing
        update_file_state(
            connection,
            s6_file,
            "missing",
            updated_at="2026-09-12T09:00:06+00:00",
        )
        update_photo_status(
            connection,
            s6_photo,
            "missing",
            updated_at="2026-09-12T09:00:06+00:00",
        )
        record_scan_event(
            connection,
            scan_run_id=run2_id,
            event_type="file_missing",
            entity_type="file",
            entity_id=s6_file,
            rel_path="2024/img_006.jpg",
            occurred_at="2026-09-12T09:00:06+00:00",
            details={"scenario": 6, "photo_id": s6_photo},
        )
        record_scan_event(
            connection,
            scan_run_id=run2_id,
            event_type="photo_missing",
            entity_type="photo",
            entity_id=s6_photo,
            rel_path="2024/img_006.jpg",
            occurred_at="2026-09-12T09:00:06+00:00",
            details={"scenario": 6, "reason": "no_present_files_remaining"},
        )
        ids["scenarios"]["6_missing"] = {
            "photo_id": s6_photo,
            "file_id": s6_file,
            "version_id": s6_ver,
        }

        # Scenario 7 (Scan 2): Finding promoted to cataloged File + Photo
        s7_photo = create_photo(connection, created_at="2026-09-12T09:00:07+00:00")
        s7_file = create_file(
            connection,
            photo_id=s7_photo,
            scan_root_id=root_nas_id,
            rel_path="documents/unknown_file.bin",
            created_at="2026-09-12T09:00:07+00:00",
        )
        s7_ver = create_file_version(
            connection,
            file_id=s7_file,
            sha256=_fake_sha256("scenario7:unknown_file.bin"),
            size_bytes=640_000,
            filesystem_mtime="2024-08-18T13:00:00+00:00",
            observed_at="2026-09-12T09:00:07+00:00",
        )
        classify_finding(
            connection,
            s7_finding_promoted,
            classified_file_id=s7_file,
            classification="manual_image_classification",
            evidence={
                "scenario": 7,
                "original_classification": "unsupported_format",
                "promoted_by": "human_review",
                "detected_mime": "image/jpeg",
            },
        )
        record_scan_event(
            connection,
            scan_run_id=run2_id,
            event_type="finding_classified",
            entity_type="finding",
            entity_id=s7_finding_promoted,
            rel_path="documents/unknown_file.bin",
            occurred_at="2026-09-12T09:00:07+00:00",
            details={
                "scenario": 7,
                "classified_file_id": s7_file,
                "photo_id": s7_photo,
                "version_id": s7_ver,
            },
        )
        ids["scenarios"]["7_finding_promoted"] = {
            "promoted_finding_id": s7_finding_promoted,
            "unclassified_finding_id": s7_finding_unclassified,
            "photo_id": s7_photo,
            "file_id": s7_file,
        }

        finish_scan_run(
            connection,
            run2_id,
            status="completed",
            completed_at="2026-09-12T09:01:00+00:00",
            summary={
                "discovered": 0,
                "unchanged": 12,
                "modified": 1,
                "moved": 1,
                "missing": 1,
                "findings_classified": 1,
                "errors": 0,
            },
        )

        # ------------------------------------------------------------------
        # Scenario 10 (Scan 3): External Disk unavailable -> failed run, file stays present
        # ------------------------------------------------------------------
        run3_id = create_scan_run(
            connection,
            scan_root_id=root_external_id,
            scanner_version=SYNTHETIC_SCANNER_VERSION,
            config_snapshot=external_config,
            status="failed",
            started_at="2026-09-13T09:00:00+00:00",
            completed_at="2026-09-13T09:00:01+00:00",
            summary={
                "discovered": 0,
                "unchanged": 0,
                "modified": 0,
                "missing": 0,
                "errors": 1,
                "error_reason": "root_unavailable",
            },
        )
        record_scan_event(
            connection,
            scan_run_id=run3_id,
            event_type="root_unavailable",
            entity_type="scan_root",
            entity_id=root_external_id,
            rel_path="",
            occurred_at="2026-09-13T09:00:01+00:00",
            details={
                "scenario": 10,
                "path": "/synthetic/mnt/external_disk",
                "reason": "mount_point_offline",
                "missing_detection_skipped": True,
            },
        )
        ids["runs"]["run3_failed"] = run3_id
        ids["scenarios"]["10_unavailable_root"] = {
            "scan_root_id": root_external_id,
            "failed_run_id": run3_id,
            "photo_id": s10_photo,
            "file_id": s10_file,
        }

        # ------------------------------------------------------------------
        # Phase 3 Metadata Observations (EXIF, XMP, filesystem, manual override, conflict)
        # ------------------------------------------------------------------
        # Scenario 1: Rich EXIF + GPS + filesystem fallback + manual title override
        for field_name, val_text, val_json, tag in [
            ("captured_at", "2024-05-12T14:22:00+02:00", "2024-05-12T14:22:00+02:00", "DateTimeOriginal"),
            ("camera_make", "Nikon", "Nikon", "Make"),
            ("camera_model", "Nikon Z6 II", "Nikon Z6 II", "Model"),
            ("lens_model", "NIKKOR Z 24-70mm f/4 S", "NIKKOR Z 24-70mm f/4 S", "LensModel"),
            ("focal_length_mm", "35.0", 35.0, "FocalLength"),
            ("aperture_fnumber", "4.0", 4.0, "FNumber"),
            ("exposure_time", "1/500", "1/500", "ExposureTime"),
            ("iso", "200", 200, "ISOSpeedRatings"),
            ("width", "6048", 6048, "PixelXDimension"),
            ("height", "4024", 4024, "PixelYDimension"),
            ("gps_latitude", "48.135125", 48.135125, "GPSLatitude"),
            ("gps_longitude", "11.581981", 11.581981, "GPSLongitude"),
        ]:
            record_metadata_observation(
                connection,
                photo_id=s1_photo,
                file_id=s1_file,
                file_version_id=s1_ver,
                scan_run_id=run1_id,
                source_type="exif",
                field_name=field_name,
                value_text=val_text,
                value_json=val_json,
                extractor_version="bilder-metadata/synthetic",
                evidence={"tag": tag, "scenario": 1},
                observed_at="2026-09-11T09:00:01+00:00",
                commit=False,
            )
        record_metadata_observation(
            connection,
            photo_id=s1_photo,
            file_id=s1_file,
            file_version_id=s1_ver,
            scan_run_id=run1_id,
            source_type="filesystem",
            field_name="captured_at",
            value_text="2024-05-12T14:22:00+00:00",
            value_json="2024-05-12T14:22:00+00:00",
            confidence=0.5,
            extractor_version="bilder-metadata/synthetic",
            evidence={"attribute": "filesystem_mtime"},
            observed_at="2026-09-11T09:00:01+00:00",
            commit=False,
        )
        record_metadata_observation(
            connection,
            photo_id=s1_photo,
            source_type="manual",
            field_name="title",
            value_text="Spring Walk (Synthetic Sample)",
            value_json="Spring Walk (Synthetic Sample)",
            confidence=1.0,
            extractor_version="manual",
            evidence={"actor": "manual", "note": "Synthetic manual title demonstration"},
            observed_at="2026-09-11T10:00:00+00:00",
            commit=False,
        )
        reconcile_photo_metadata(connection, s1_photo, commit=False)

        # Scenario 4: Competing EXIF vs XMP capture timestamps (conflict preserved, XMP wins)
        record_metadata_observation(
            connection,
            photo_id=s4_photo,
            file_id=s4_file,
            file_version_id=s4_ver_1,
            scan_run_id=run1_id,
            source_type="exif",
            field_name="captured_at",
            value_text="2024-08-01T08:00:00",
            value_json="2024-08-01T08:00:00",
            extractor_version="bilder-metadata/synthetic",
            evidence={"tag": "DateTimeOriginal", "scenario": 4},
            observed_at="2026-09-11T09:00:04+00:00",
            commit=False,
        )
        record_metadata_observation(
            connection,
            photo_id=s4_photo,
            file_id=s4_file,
            file_version_id=s4_ver_2,
            scan_run_id=run2_id,
            source_type="xmp",
            field_name="captured_at",
            value_text="2024-08-01T09:00:00+02:00",
            value_json="2024-08-01T09:00:00+02:00",
            extractor_version="bilder-metadata/synthetic",
            evidence={"property": "xmp:CreateDate", "scenario": 4},
            observed_at="2026-09-12T09:00:04+00:00",
            commit=False,
        )
        record_metadata_observation(
            connection,
            photo_id=s4_photo,
            file_id=s4_file,
            file_version_id=s4_ver_2,
            scan_run_id=run2_id,
            source_type="xmp",
            field_name="rating",
            value_text="5",
            value_json=5,
            extractor_version="bilder-metadata/synthetic",
            evidence={"property": "xmp:Rating", "scenario": 4},
            observed_at="2026-09-12T09:00:04+00:00",
            commit=False,
        )
        reconcile_photo_metadata(connection, s4_photo, commit=False)
        connection.commit()

        return ids

    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    """CLI entry point to build a synthetic Phase 2 SQLite catalog."""

    parser = argparse.ArgumentParser(
        description="Generate a synthetic Phase 2 Bilder SQLite catalog (11 scenarios)."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("/tmp/bilder-phase2-synthetic.db"),
        help="Output SQLite database path (default: /tmp/bilder-phase2-synthetic.db)",
    )
    args = parser.parse_args(argv)

    result = generate_synthetic_catalog(args.output, overwrite=True)
    print(f"Generated synthetic Phase 2 catalog at {args.output}")
    print(f"Scan roots: {len(result['roots'])}, Scan runs: {len(result['runs'])}, Scenarios: {len(result['scenarios'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
