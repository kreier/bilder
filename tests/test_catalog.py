"""Tests for the Phase 2 relational SQLite catalogue (ADR 0001) and 11 synthetic scenarios."""

import json
import sqlite3

import pytest

from bilder.catalog import (
    catalog_counts,
    compute_config_hash,
    connect_catalog,
    create_file,
    create_photo,
    create_photo_derivation,
    create_scan_root,
    has_phase2_schema,
    initialize_catalog,
)
from tests.fixtures.generate_catalog import generate_synthetic_catalog


def test_phase2_schema_initialization_and_constraints(tmp_path):
    db_path = tmp_path / "phase2.db"
    conn = connect_catalog(db_path)

    try:
        assert has_phase2_schema(conn) is False
        initialize_catalog(conn)
        assert has_phase2_schema(conn) is True

        # Deterministic config hash regardless of dict insertion order
        hash_a = compute_config_hash({"b": 2, "a": 1})
        hash_b = compute_config_hash({"a": 1, "b": 2})
        assert hash_a == hash_b
        assert len(hash_a) == 64

        # Foreign key and self-derivation guards
        photo_id = create_photo(conn)
        root_id = create_scan_root(conn, path="/synthetic/root", label="Root")

        with pytest.raises(ValueError):
            create_photo_derivation(
                conn,
                derived_photo_id=photo_id,
                source_photo_id=photo_id,
                derivation_type="crop",
            )

        # Duplicate (scan_root_id, rel_path) rejected by UNIQUE constraint
        create_file(conn, photo_id=photo_id, scan_root_id=root_id, rel_path="a/img.jpg")
        with pytest.raises(sqlite3.IntegrityError):
            create_file(conn, photo_id=photo_id, scan_root_id=root_id, rel_path="a/img.jpg")

        # ON DELETE RESTRICT protects Photo referenced by File
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM photo WHERE id = ?", (photo_id,))

    finally:
        conn.close()


def test_synthetic_catalog_covers_all_11_scenarios(tmp_path):
    db_path = tmp_path / "synthetic.db"
    ids = generate_synthetic_catalog(db_path)

    assert len(ids["scenarios"]) == 11

    conn = connect_catalog(db_path)
    try:
        counts = catalog_counts(conn)

        # Overall counts check
        assert counts["scan_roots"] == 2
        assert counts["scan_runs"]["total"] == 4
        assert counts["scan_runs"]["completed"] == 3
        assert counts["scan_runs"]["failed"] == 1
        assert counts["photos"]["total"] == 15
        assert counts["photos"]["active"] == 14
        assert counts["photos"]["missing"] == 1
        assert counts["files"]["total"] == 17
        assert counts["files"]["present"] == 16
        assert counts["files"]["missing"] == 1
        assert counts["file_versions"] == 18  # Scenario 4 has 2 versions
        assert counts["photo_derivations"] == 3  # 1 crop + 2 composite parents
        assert counts["findings"]["total"] == 2
        assert counts["findings"]["current"] == 1
        assert counts["findings"]["classified"] == 1

        # Scenario 1: Standard Photograph
        s1 = ids["scenarios"]["1_standard"]
        row = conn.execute(
            "SELECT rel_path, state FROM file WHERE id = ?", (s1["file_id"],)
        ).fetchone()
        assert row["rel_path"] == "2024/05/img_001.jpg"
        assert row["state"] == "present"

        # Scenario 2: Physical Duplicate Files (1 Photo, 2 Files, identical SHA-256)
        s2 = ids["scenarios"]["2_duplicates"]
        dup_files = conn.execute(
            """
            SELECT file.id, file.rel_path, file_version.sha256
            FROM file
            JOIN file_version ON file_version.file_id = file.id
            WHERE file.photo_id = ?
            ORDER BY file.rel_path
            """,
            (s2["photo_id"],),
        ).fetchall()
        assert [r["rel_path"] for r in dup_files] == [
            "backup/2024/img_002_copy.jpg",
            "originals/2024/img_002.jpg",
        ]
        assert dup_files[0]["sha256"] == dup_files[1]["sha256"] == s2["sha256"]

        # Scenario 3: RAW + JPEG Companion (1 Photo, 2 Files, distinct SHA-256s)
        s3 = ids["scenarios"]["3_raw_jpeg"]
        pair = conn.execute(
            """
            SELECT file.filename, file_version.sha256, file_version.size_bytes
            FROM file
            JOIN file_version ON file_version.file_id = file.id
            WHERE file.photo_id = ?
            ORDER BY file.filename
            """,
            (s3["photo_id"],),
        ).fetchall()
        assert [r["filename"] for r in pair] == ["DSC_0100.JPG", "DSC_0100.NEF"]
        assert pair[0]["sha256"] != pair[1]["sha256"]

        # Scenario 4: In-Place Modification (stable file_id, 2 FileVersions)
        s4 = ids["scenarios"]["4_in_place_edit"]
        versions = conn.execute(
            "SELECT id, sha256 FROM file_version WHERE file_id = ? ORDER BY id",
            (s4["file_id"],),
        ).fetchall()
        assert len(versions) == 2
        assert versions[0]["sha256"] != versions[1]["sha256"]

        # Scenario 5: Move / Rename (same file_id, updated path, move event logged)
        s5 = ids["scenarios"]["5_move_rename"]
        moved_file = conn.execute(
            "SELECT rel_path, filename FROM file WHERE id = ?", (s5["file_id"],)
        ).fetchone()
        assert moved_file["rel_path"] == "2024/sorted/family.jpg"
        assert moved_file["filename"] == "family.jpg"
        move_event = conn.execute(
            "SELECT details_json FROM scan_event WHERE entity_id = ? AND event_type = 'file_moved'",
            (s5["file_id"],),
        ).fetchone()
        assert json.loads(move_event["details_json"])["old_path"] == "inbox/photo_temp.jpg"

        # Scenario 6: Missing File & Missing Photo (history retained)
        s6 = ids["scenarios"]["6_missing"]
        assert (
            conn.execute("SELECT state FROM file WHERE id = ?", (s6["file_id"],)).fetchone()["state"]
            == "missing"
        )
        assert (
            conn.execute("SELECT status FROM photo WHERE id = ?", (s6["photo_id"],)).fetchone()["status"]
            == "missing"
        )

        # Scenario 7: Finding promoted to File with provenance retained
        s7 = ids["scenarios"]["7_finding_promoted"]
        finding = conn.execute(
            "SELECT state, classified_file_id FROM finding WHERE id = ?",
            (s7["promoted_finding_id"],),
        ).fetchone()
        assert finding["state"] == "classified"
        assert finding["classified_file_id"] == s7["file_id"]

        # Scenario 8: Derived Photo (Crop)
        s8 = ids["scenarios"]["8_derived_crop"]
        deriv = conn.execute(
            "SELECT source_photo_id, derivation_type FROM photo_derivation WHERE derived_photo_id = ?",
            (s8["derived_photo_id"],),
        ).fetchone()
        assert deriv["source_photo_id"] == s8["source_photo_id"]
        assert deriv["derivation_type"] == "crop"

        # Scenario 9: Multi-Parent Composite Derivation
        s9 = ids["scenarios"]["9_composite"]
        parents = conn.execute(
            "SELECT source_photo_id FROM photo_derivation WHERE derived_photo_id = ? ORDER BY source_photo_id",
            (s9["composite_photo_id"],),
        ).fetchall()
        assert [r["source_photo_id"] for r in parents] == sorted(s9["source_photo_ids"])

        # Scenario 10: Unavailable Root -> failed ScanRun, existing file stays present
        s10 = ids["scenarios"]["10_unavailable_root"]
        assert (
            conn.execute("SELECT status FROM scan_run WHERE id = ?", (s10["failed_run_id"],)).fetchone()["status"]
            == "failed"
        )
        assert (
            conn.execute("SELECT state FROM file WHERE id = ?", (s10["file_id"],)).fetchone()["state"]
            == "present"
        )

        # Scenario 11: Hash Conflict Across Distinct Photos (not silently merged)
        s11 = ids["scenarios"]["11_hash_conflict"]
        assert s11["photo_ids"][0] != s11["photo_ids"][1]
        conflict_rows = conn.execute(
            """
            SELECT DISTINCT file.photo_id
            FROM file_version
            JOIN file ON file.id = file_version.file_id
            WHERE file_version.sha256 = ?
            ORDER BY file.photo_id
            """,
            (s11["sha256"],),
        ).fetchall()
        assert [r["photo_id"] for r in conflict_rows] == sorted(s11["photo_ids"])
        conflict_event = conn.execute(
            "SELECT event_type FROM scan_event WHERE id = ?", (s11["event_id"],)
        ).fetchone()
        assert conflict_event["event_type"] == "hash_conflict"

    finally:
        conn.close()
