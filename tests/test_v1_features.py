"""Tests for v1.0.0 improvements: HEIC/HEIF & XMP GPS, WAL mode, Preservation batching,
Statistics camera normalization, Privacy-safe Diagnostics export, Overview highlights,
Metadata backfill, and scoped multi-worker Analysis.

Strictly uses synthetic fixtures and temporary directories (no real photo archive).
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

from fastapi.testclient import TestClient

from bilder.analysis import run_analysis
from bilder.api.app import create_app
from bilder.catalog import (
    connect_catalog,
    create_file,
    create_file_version,
    create_photo,
    create_scan_root,
    initialize_catalog,
)
from bilder.metadata import backfill_catalog_metadata, set_manual_metadata
from bilder.metadata_extract import extract_file_metadata, parse_xmp_xml
from bilder.preservation import (
    analyze_preservation_recommendations,
    bulk_decide_operations,
)
from bilder.scanner_v2 import scan_catalog
from bilder.statistics import (
    build_diagnostics_export,
    format_diagnostics_markdown,
    get_archive_statistics,
    normalize_camera_name,
)


def _box(box_type: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), box_type) + payload


def _fullbox(box_type: bytes, version: int, flags: int, payload: bytes) -> bytes:
    vf = ((version & 0xFF) << 24) | (flags & 0xFFFFFF)
    return _box(box_type, struct.pack(">I", vf) + payload)


def _build_minimal_tiff_exif_with_gps() -> bytes:
    """Build a valid little-endian TIFF EXIF buffer with Make, Model, DateTimeOriginal, and GPS."""

    # IFD0 starts at offset 8: 4 entries (Make, Model, ExifIFD ptr, GPSInfo ptr)
    # 4 entries * 12 bytes + 2 count + 4 next = 54 bytes -> data starts at 62
    make_bytes = b"Apple\x00"
    model_bytes = b"iPhone 15 Pro\x00"
    dt_bytes = b"2024:08:15 14:30:00\x00"

    # Layout:
    # 0..8: TIFF header
    # 8..62: IFD0 (4 entries)
    # 62..68: make_bytes (6)
    # 68..82: model_bytes (14)
    # 82..96: ExifIFD (1 entry: DateTimeOriginal -> 2 + 12 + 4 = 18 bytes -> 82..100)
    # 100..120: dt_bytes (20)
    # 120..174: GPS IFD (4 entries: LatRef, Lat, LonRef, Lon -> 2 + 48 + 4 = 54 -> 120..174)
    # 174..198: Lat 3 rationals (24 bytes): 48/1, 51/1, 24/1 -> 48.856667 N
    # 198..222: Lon 3 rationals (24 bytes): 2/1, 21/1, 7/1 -> 2.351944 E
    buf = bytearray()
    buf += b"II" + struct.pack("<HI", 42, 8)

    # IFD0 (offset 8)
    buf += struct.pack("<H", 4)
    buf += struct.pack("<HHII", 0x010F, 2, len(make_bytes), 62)
    buf += struct.pack("<HHII", 0x0110, 2, len(model_bytes), 68)
    buf += struct.pack("<HHII", 0x8769, 4, 1, 82)
    buf += struct.pack("<HHII", 0x8825, 4, 1, 120)
    buf += struct.pack("<I", 0)

    assert len(buf) == 62
    buf += make_bytes
    assert len(buf) == 68
    buf += model_bytes
    assert len(buf) == 82

    # ExifIFD (offset 82)
    buf += struct.pack("<H", 1)
    buf += struct.pack("<HHII", 0x9003, 2, len(dt_bytes), 100)
    buf += struct.pack("<I", 0)
    assert len(buf) == 100
    buf += dt_bytes
    assert len(buf) == 120

    # GPS IFD (offset 120)
    buf += struct.pack("<H", 4)
    buf += struct.pack("<HHI4s", 0x0001, 2, 2, b"N\x00\x00\x00")
    buf += struct.pack("<HHII", 0x0002, 5, 3, 174)
    buf += struct.pack("<HHI4s", 0x0003, 2, 2, b"E\x00\x00\x00")
    buf += struct.pack("<HHII", 0x0004, 5, 3, 198)
    buf += struct.pack("<I", 0)
    assert len(buf) == 174

    buf += struct.pack("<IIIIII", 48, 1, 51, 1, 24, 1)
    buf += struct.pack("<IIIIII", 2, 1, 21, 1, 7, 1)
    return bytes(buf)


def _build_synthetic_heic_bytes() -> bytes:
    """Construct a valid minimal ISO-BMFF HEIC file carrying EXIF + GPS + ispe dimensions."""

    tiff = _build_minimal_tiff_exif_with_gps()
    # HEIF Exif item payload: 4-byte offset (6) + b"Exif\x00\x00" + tiff
    exif_item = struct.pack(">I", 6) + b"Exif\x00\x00" + tiff

    ftyp = _box(b"ftyp", b"heic" + struct.pack(">I", 0) + b"mif1heic")

    # Build meta with placeholder offset first to know exact file offset of mdat payload
    def _make_meta(exif_file_offset: int) -> bytes:
        infe = _fullbox(
            b"infe", 2, 0, struct.pack(">HH4s", 2, 0, b"Exif") + b"Exif\x00"
        )
        iinf = _fullbox(b"iinf", 0, 0, struct.pack(">H", 1) + infe)

        # iloc v0: offset_size=4, length_size=4, base_offset_size=0
        iloc_body = struct.pack(
            ">BBHHHHII",
            0x44,  # offset_size=4, length_size=4
            0x00,  # base_offset_size=0
            1,     # item_count
            2,     # item_id
            0,     # data_reference_index
            1,     # extent_count
            exif_file_offset,
            len(exif_item),
        )
        iloc = _fullbox(b"iloc", 0, 0, iloc_body)

        ispe = _fullbox(b"ispe", 0, 0, struct.pack(">II", 4032, 3024))
        ipco = _box(b"ipco", ispe)
        iprp = _box(b"iprp", ipco)

        return _fullbox(b"meta", 0, 0, iinf + iloc + iprp)

    dummy_meta = _make_meta(0)
    exif_offset = len(ftyp) + len(dummy_meta) + 8  # +8 for mdat box header
    meta = _make_meta(exif_offset)
    assert len(meta) == len(dummy_meta)
    mdat = _box(b"mdat", exif_item)
    return ftyp + meta + mdat


def test_heic_isobmff_exif_gps_and_dimensions_extraction(tmp_path: Path) -> None:
    heic_path = tmp_path / "synthetic_iphone.heic"
    heic_path.write_bytes(_build_synthetic_heic_bytes())

    obs = extract_file_metadata(heic_path)
    by_field = {o.field_name: o for o in obs}

    assert by_field["camera_make"].value_text == "Apple"
    assert by_field["camera_model"].value_text == "iPhone 15 Pro"
    assert by_field["captured_at"].value_text == "2024-08-15T14:30:00"
    assert by_field["width"].value_json == 4032
    assert by_field["height"].value_json == 3024
    assert abs(float(by_field["gps_latitude"].value_json) - 48.856667) < 1e-4
    assert abs(float(by_field["gps_longitude"].value_json) - 2.351944) < 1e-4


def test_xmp_gps_dms_and_altitude_extraction() -> None:
    xmp_xml = b"""
    <x:xmpmeta xmlns:x="adobe:ns:meta/">
      <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
        <rdf:Description
          xmlns:exif="http://ns.adobe.com/exif/1.0/"
          exif:GPSLatitude="33,52.128S"
          exif:GPSLongitude="151,12.558E"
          exif:GPSAltitude="42/1"
          exif:GPSAltitudeRef="0"
        />
      </rdf:RDF>
    </x:xmpmeta>
    """
    obs = parse_xmp_xml(xmp_xml)
    by_field = {o.field_name: o for o in obs}
    assert abs(float(by_field["gps_latitude"].value_json) - (-33.8688)) < 1e-3
    assert abs(float(by_field["gps_longitude"].value_json) - 151.2093) < 1e-3
    assert float(by_field["gps_altitude_m"].value_json) == 42.0


def test_sqlite_wal_mode_enabled(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.db"
    conn = connect_catalog(db_path)
    try:
        initialize_catalog(conn)
        mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        assert mode == "wal"
    finally:
        conn.close()


def test_camera_normalization_and_statistics_distinct_totals(tmp_path: Path) -> None:
    assert normalize_camera_name("PENTAX PENTAX Optio S") == "PENTAX Optio S"
    assert normalize_camera_name("OLYMPUS OPTICAL CO.,LT C4040Z") == "OLYMPUS C4040Z"
    assert normalize_camera_name("EASTMAN KODAK COMPANY KODAK DX6490") == "KODAK DX6490"
    assert normalize_camera_name("samsung SM-S928B") == "Samsung SM-S928B"
    assert normalize_camera_name("XIAOYI\x00garbage") == "XIAOYI"

    db_path = tmp_path / "catalog.db"
    conn = connect_catalog(db_path)
    try:
        initialize_catalog(conn)
        root_id = create_scan_root(conn, path=str(tmp_path), label="Synthetic")
        # Insert 30 distinct camera models including duplicates that normalize together
        models = [
            "samsung SM-S928B",
            "Samsung SM-S928B",
            "OLYMPUS OPTICAL CO.,LT E-M10",
            "OLYMPUS E-M10",
        ] + [f"CameraModel-{i:02d}" for i in range(28)]

        for idx, model in enumerate(models, start=1):
            pid = create_photo(conn, commit=False)
            fid = create_file(
                conn,
                photo_id=pid,
                scan_root_id=root_id,
                rel_path=f"img_{idx:03d}.jpg",
                filename=f"img_{idx:03d}.jpg",
                commit=False,
            )
            create_file_version(
                conn,
                file_id=fid,
                sha256=f"{idx:064x}",
                size_bytes=1024,
                filesystem_mtime="2024-01-01T00:00:00Z",
                commit=False,
            )
            set_manual_metadata(
                conn, photo_id=pid, field_name="camera_model", value=model
            )

        stats = get_archive_statistics(
            conn,
            catalog_database_path=db_path,
            thumbnail_cache_dir=tmp_path / "thumbs",
        )
        assert len(stats["cameras"]) == 25
        assert stats["cameras_total_distinct"] == 30
        assert stats["cameras_total_raw_distinct"] == 32
        assert len(stats["cameras_all"]) == 30
    finally:
        conn.close()


def test_diagnostics_export_is_strictly_privacy_safe(tmp_path: Path) -> None:
    db_path = tmp_path / "secret_personal_dir" / "catalog.db"
    photo_dir = tmp_path / "my_private_vacation_folder"
    photo_dir.mkdir(parents=True)
    secret_heic = photo_dir / "SECRET_FAMILY_PHOTO_999.heic"
    secret_heic.write_bytes(_build_synthetic_heic_bytes())

    scan_catalog(
        database_path=db_path,
        source_path=photo_dir,
        label="Private NAS",
    )

    conn = connect_catalog(db_path)
    try:
        report = build_diagnostics_export(
            conn,
            catalog_database_path=db_path,
            thumbnail_cache_dir=tmp_path / "thumbs",
        )
        md = format_diagnostics_markdown(report)
        dumped = json.dumps(report) + "\n" + md

        # Verify aggregate data is present
        assert report["archive"]["photos_active"] == 1
        assert report["metadata"]["photos_with_gps"] == 1
        assert report["sqlite"]["journal_mode"].lower() == "wal"

        # Verify NO private filenames, paths, or GPS coordinates leak
        assert "SECRET_FAMILY_PHOTO_999" not in dumped
        assert "my_private_vacation_folder" not in dumped
        assert "secret_personal_dir" not in dumped
        assert "48.856" not in dumped
        assert "2.351" not in dumped
    finally:
        conn.close()


def test_metadata_backfill_extracts_heic_gps_without_rehash(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.db"
    photo_dir = tmp_path / "photos"
    photo_dir.mkdir()
    heic_file = photo_dir / "IMG_1001.heic"
    heic_file.write_bytes(_build_synthetic_heic_bytes())

    # Simulate pre-v1.0.0 catalog entry with no EXIF/GPS observations yet
    conn = connect_catalog(db_path)
    try:
        initialize_catalog(conn)
        root_id = create_scan_root(conn, path=str(photo_dir), label="NAS")
        pid = create_photo(conn)
        fid = create_file(
            conn,
            photo_id=pid,
            scan_root_id=root_id,
            rel_path="IMG_1001.heic",
            filename="IMG_1001.heic",
        )
        create_file_version(
            conn,
            file_id=fid,
            sha256="a" * 64,
            size_bytes=heic_file.stat().st_size,
            filesystem_mtime="2024-08-15T14:30:00+00:00",
        )

        res = backfill_catalog_metadata(conn, scope="heif_only")
        assert res["files_processed"] == 1
        assert res["files_updated"] == 1
        assert res["gps_gained"] == 1
        assert res["observations_added"] >= 6

        pm = conn.execute(
            "SELECT camera_model, has_gps FROM photo_metadata WHERE photo_id = ?",
            (pid,),
        ).fetchone()
        assert pm["camera_model"] == "iPhone 15 Pro"
        assert pm["has_gps"] == 1
    finally:
        conn.close()


def test_preservation_batched_analysis_and_bulk_decide_and_highlights_api(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "catalog.db"
    photo_dir = tmp_path / "photos"
    photo_dir.mkdir()
    heic_bytes = _build_synthetic_heic_bytes()
    (photo_dir / "copy_a.heic").write_bytes(heic_bytes)
    (photo_dir / "copy_b.heic").write_bytes(heic_bytes)

    scan_catalog(database_path=db_path, source_path=photo_dir, label="NAS")

    conn = connect_catalog(db_path)
    try:
        res = analyze_preservation_recommendations(conn)
        assert res["created_count"] == 1
        assert res["photos_evaluated"] == 1
        assert isinstance(res["elapsed_ms"], int)

        bulk = bulk_decide_operations(
            conn,
            operation_ids=res["created_operation_ids"],
            action="approve",
        )
        assert bulk["updated_count"] == 1
    finally:
        conn.close()

    # Exercise API routes: highlights, diagnostics export, optimize, scoped analysis
    app = create_app(
        database_path=tmp_path / "legacy.db",
        catalog_database_path=db_path,
        base_path="",
    )
    client = TestClient(app)

    hl = client.get("/api/overview/highlights?month_day=08-15")
    assert hl.status_code == 200
    hl_data = hl.json()
    assert hl_data["on_this_day_window"] == "exact"
    assert len(hl_data["on_this_day"]) == 1
    assert hl_data["health"]["gps_photos"] == 1

    diag = client.get("/api/system/diagnostics-export?format=markdown")
    assert diag.status_code == 200
    assert "Bilder Diagnostics Export" in diag.json()["markdown"]
    assert "copy_a.heic" not in diag.json()["markdown"]

    opt = client.post("/api/system/maintenance/optimize")
    assert opt.status_code == 200
    assert opt.json()["optimized"] is True

    # Scoped multi-worker analysis runs cleanly without errors
    conn2 = connect_catalog(db_path)
    try:
        an_res = run_analysis(conn2, year="2024", workers=2)
        assert an_res["total_analyzable_photos"] >= 0
    finally:
        conn2.close()


def test_placeholder_lens_filtered_and_missing_or_heif_skips_non_gps_exif_jpg(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "catalog.db"
    photo_dir = tmp_path / "photos"
    photo_dir.mkdir()
    jpg_file = photo_dir / "old_camera.jpg"
    jpg_file.write_bytes(b"\xff\xd8\xff\xd9")
    heic_file = photo_dir / "new_iphone.heic"
    heic_file.write_bytes(_build_synthetic_heic_bytes())

    conn = connect_catalog(db_path)
    try:
        initialize_catalog(conn)
        root_id = create_scan_root(conn, path=str(photo_dir), label="NAS")

        # Photo 1: old non-GPS camera JPG with EXIF camera + captured_at + placeholder "----" lens
        p1 = create_photo(conn)
        f1 = create_file(
            conn,
            photo_id=p1,
            scan_root_id=root_id,
            rel_path="old_camera.jpg",
            filename="old_camera.jpg",
        )
        create_file_version(
            conn,
            file_id=f1,
            sha256="1" * 64,
            size_bytes=4,
            filesystem_mtime="2008-05-01T10:00:00Z",
        )
        set_manual_metadata(conn, photo_id=p1, field_name="camera_model", value="PENTAX Optio S")
        set_manual_metadata(conn, photo_id=p1, field_name="captured_at", value="2008-05-01T10:00:00")
        set_manual_metadata(conn, photo_id=p1, field_name="lens_model", value="----")

        # Photo 2: HEIC without EXIF yet
        p2 = create_photo(conn)
        f2 = create_file(
            conn,
            photo_id=p2,
            scan_root_id=root_id,
            rel_path="new_iphone.heic",
            filename="new_iphone.heic",
        )
        create_file_version(
            conn,
            file_id=f2,
            sha256="2" * 64,
            size_bytes=heic_file.stat().st_size,
            filesystem_mtime="2024-08-15T14:30:00Z",
        )

        stats = get_archive_statistics(
            conn,
            catalog_database_path=db_path,
            thumbnail_cache_dir=tmp_path / "thumbs",
        )
        assert stats["lenses_total_distinct"] == 0
        assert stats["lenses"] == []
        assert stats["metadata"]["date_sources"]["camera_or_manual"] == 1
        assert stats["metadata"]["date_sources"]["undated"] == 1

        # missing_or_heif should skip old_camera.jpg (already has EXIF camera/date) and only process new_iphone.heic
        bf = backfill_catalog_metadata(conn, scope="missing_or_heif")
        assert bf["total_candidates"] == 1
        assert bf["files_processed"] == 1
        assert bf["gps_gained"] == 1
    finally:
        conn.close()
