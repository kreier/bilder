"""Tests for the Phase 2C deterministic catalogue scanner (src/bilder/scanner_v2.py)."""

import json
import os
import threading

import pytest

from bilder.catalog import catalog_counts, connect_catalog
from bilder.scanner_v2 import Phase2ScanCancelledError, scan_catalog


def test_phase2c_discovery_duplicates_raw_jpeg_and_findings(tmp_path):
    root = tmp_path / "photos"
    (root / "2024" / "vacation").mkdir(parents=True)
    (root / "backup").mkdir()
    (root / "@eaDir").mkdir()

    # Standard photo
    (root / "2024" / "img_001.jpg").write_bytes(b"standard-photo-bytes")

    # Physical duplicate pair (identical bytes at two paths -> 1 Photo, 2 Files)
    dup_bytes = b"duplicate-photo-bytes"
    (root / "2024" / "dup.jpg").write_bytes(dup_bytes)
    (root / "backup" / "dup_copy.jpg").write_bytes(dup_bytes)

    # RAW + JPEG companion in same directory -> 1 Photo, 2 Files, distinct hashes
    (root / "2024" / "vacation" / "DSC_0100.NEF").write_bytes(b"raw-sensor-data")
    (root / "2024" / "vacation" / "DSC_0100.JPG").write_bytes(b"camera-jpeg-data")

    # Non-photo findings (video, sidecar, unsupported)
    (root / "2024" / "clip.mp4").write_bytes(b"video-data")
    (root / "2024" / "vacation" / "DSC_0100.xmp").write_text("<xmp/>", encoding="utf-8")
    (root / "2024" / "notes.txt").write_text("notes", encoding="utf-8")

    # Synology hidden metadata skipped by default
    (root / "@eaDir" / "thumb.jpg").write_bytes(b"ignore-me")

    db_path = tmp_path / "catalog.db"
    summary = scan_catalog(db_path, root, label="NAS Test")

    assert summary.status == "completed"
    assert summary.discovered == 5
    assert summary.findings == 3
    assert summary.errors == 0

    conn = connect_catalog(db_path)
    try:
        counts = catalog_counts(conn)
        assert counts["scan_roots"] == 1
        assert counts["scan_runs"]["completed"] == 1
        # 3 logical Photos: img_001, dup (2 copies), DSC_0100 (RAW+JPEG)
        assert counts["photos"]["total"] == 3
        assert counts["photos"]["active"] == 3
        assert counts["files"]["present"] == 5
        assert counts["file_versions"] == 5
        assert counts["findings"]["current"] == 3

        # Verify RAW+JPEG share one Photo ID with distinct hashes
        raw_jpg = conn.execute(
            """
            SELECT f.photo_id, f.filename, fv.sha256
            FROM file f
            JOIN file_version fv ON fv.file_id = f.id
            WHERE f.filename IN ('DSC_0100.JPG', 'DSC_0100.NEF')
            ORDER BY f.filename
            """
        ).fetchall()
        assert len(raw_jpg) == 2
        assert raw_jpg[0]["photo_id"] == raw_jpg[1]["photo_id"]
        assert raw_jpg[0]["sha256"] != raw_jpg[1]["sha256"]

        # Verify Finding classifications
        f_rows = conn.execute(
            "SELECT filename, classification FROM finding ORDER BY filename"
        ).fetchall()
        assert [(r["filename"], r["classification"]) for r in f_rows] == [
            ("DSC_0100.xmp", "sidecar"),
            ("clip.mp4", "video"),
            ("notes.txt", "unsupported_format"),
        ]
    finally:
        conn.close()

    # Incremental rescan with no changes -> 5 unchanged, 0 bytes hashed
    rescan = scan_catalog(db_path, root, label="NAS Test")
    assert rescan.status == "completed"
    assert rescan.unchanged == 5
    assert rescan.discovered == 0
    assert rescan.bytes_hashed == 0


def test_phase2c_inplace_edit_move_missing_and_restore(tmp_path):
    root = tmp_path / "photos"
    (root / "inbox").mkdir(parents=True)
    (root / "sorted").mkdir(parents=True)

    edit_file = root / "edit_me.jpg"
    edit_file.write_bytes(b"version-1-bytes")

    move_file = root / "inbox" / "temp.jpg"
    move_file.write_bytes(b"movable-photo-bytes")

    delete_file = root / "vanish.jpg"
    delete_file.write_bytes(b"will-be-deleted")

    db_path = tmp_path / "catalog.db"
    run1 = scan_catalog(db_path, root, label="Archive")
    assert run1.discovered == 3

    conn = connect_catalog(db_path)
    try:
        orig_edit_id = conn.execute(
            "SELECT id FROM file WHERE rel_path = 'edit_me.jpg'"
        ).fetchone()["id"]
        orig_move_id = conn.execute(
            "SELECT id, photo_id FROM file WHERE rel_path = 'inbox/temp.jpg'"
        ).fetchone()
    finally:
        conn.close()

    # 1. Edit in place (bump mtime & size)
    edit_file.write_bytes(b"version-2-bytes-with-exif")
    os.utime(edit_file, (edit_file.stat().st_atime, edit_file.stat().st_mtime + 10))

    # 2. Move / rename preserving bytes
    moved_target = root / "sorted" / "family.jpg"
    move_file.rename(moved_target)

    # 3. Delete file
    delete_file.unlink()

    run2 = scan_catalog(db_path, root, label="Archive")
    assert run2.status == "completed"
    assert run2.modified == 1
    assert run2.moved == 1
    assert run2.missing == 1
    assert run2.discovered == 0

    conn = connect_catalog(db_path)
    try:
        # In-place edit kept file_id and created 2nd FileVersion
        versions = conn.execute(
            "SELECT id, sha256 FROM file_version WHERE file_id = ? ORDER BY id",
            (orig_edit_id,),
        ).fetchall()
        assert len(versions) == 2
        assert versions[0]["sha256"] != versions[1]["sha256"]

        # Move kept file_id and photo_id, updated path, logged file_moved
        moved_row = conn.execute(
            "SELECT id, photo_id, rel_path, state FROM file WHERE id = ?",
            (orig_move_id["id"],),
        ).fetchone()
        assert moved_row["photo_id"] == orig_move_id["photo_id"]
        assert moved_row["rel_path"] == "sorted/family.jpg"
        assert moved_row["state"] == "present"

        move_ev = conn.execute(
            "SELECT details_json FROM scan_event WHERE entity_id = ? AND event_type = 'file_moved'",
            (orig_move_id["id"],),
        ).fetchone()
        assert json.loads(move_ev["details_json"])["old_path"] == "inbox/temp.jpg"

        # Deleted file & its Photo became missing
        vanished = conn.execute(
            """
            SELECT f.state AS file_state, p.status AS photo_status
            FROM file f JOIN photo p ON p.id = f.photo_id
            WHERE f.rel_path = 'vanish.jpg'
            """
        ).fetchone()
        assert vanished["file_state"] == "missing"
        assert vanished["photo_status"] == "missing"
    finally:
        conn.close()

    # 4. Restore deleted file -> returns to present / active
    delete_file.write_bytes(b"will-be-deleted")
    run3 = scan_catalog(db_path, root, label="Archive")
    assert run3.restored == 1

    conn = connect_catalog(db_path)
    try:
        restored = conn.execute(
            """
            SELECT f.state AS file_state, p.status AS photo_status
            FROM file f JOIN photo p ON p.id = f.photo_id
            WHERE f.rel_path = 'vanish.jpg'
            """
        ).fetchone()
        assert restored["file_state"] == "present"
        assert restored["photo_status"] == "active"
    finally:
        conn.close()


def test_phase2c_cancel_and_unavailable_root_preserve_present_files(tmp_path):
    root = tmp_path / "external_drive"
    root.mkdir()
    (root / "keep.jpg").write_bytes(b"precious-photo")

    db_path = tmp_path / "catalog.db"
    run1 = scan_catalog(db_path, root, label="External")
    assert run1.discovered == 1

    # Cancelled scan must not mark existing files missing
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Phase2ScanCancelledError):
        scan_catalog(db_path, root, label="External", cancel_event=cancel)

    # Simulate unmounted/offline drive
    (root / "keep.jpg").unlink()
    root.rmdir()

    run_offline = scan_catalog(db_path, root, label="External")
    assert run_offline.status == "failed"
    assert run_offline.errors == 1

    conn = connect_catalog(db_path)
    try:
        file_row = conn.execute(
            "SELECT state FROM file WHERE rel_path = 'keep.jpg'"
        ).fetchone()
        assert file_row["state"] == "present"

        runs = conn.execute(
            "SELECT status FROM scan_run ORDER BY id ASC"
        ).fetchall()
        assert [r["status"] for r in runs] == ["completed", "cancelled", "failed"]

        offline_event = conn.execute(
            "SELECT event_type FROM scan_event WHERE event_type = 'root_unavailable'"
        ).fetchone()
        assert offline_event is not None
    finally:
        conn.close()
