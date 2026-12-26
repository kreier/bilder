"""Tests for Phase 3 Metadata extraction, provenance reconciliation, and overrides (ADR 0002)."""

import struct
from pathlib import Path

from fastapi.testclient import TestClient

from bilder.api.app import create_app
from bilder.catalog import connect_catalog, record_metadata_observation
from bilder.metadata import reconcile_photo_metadata
from bilder.metadata_extract import extract_file_metadata
from bilder.scanner_v2 import scan_catalog


def _build_tiff_exif(
    *,
    make: str = "Nikon",
    model: str = "Nikon Z6 II",
    dt_original: str = "2024:05:12 14:22:00",
    offset_original: str = "+02:00",
    lens: str = "NIKKOR Z 35mm f/1.8 S",
    focal: tuple[int, int] = (350, 10),
    fnumber: tuple[int, int] = (18, 10),
    exposure: tuple[int, int] = (1, 500),
    iso: int = 200,
    gps_lat: tuple[tuple[int, int], tuple[int, int], tuple[int, int]] | None = (
        (48, 1),
        (8, 1),
        (645, 100),
    ),
    gps_lat_ref: str = "N",
    gps_lon: tuple[tuple[int, int], tuple[int, int], tuple[int, int]] | None = (
        (11, 1),
        (34, 1),
        (5513, 100),
    ),
    gps_lon_ref: str = "E",
) -> bytes:
    """Build a valid little-endian TIFF EXIF payload with IFD0, ExifIFD, and GPSInfo."""

    # Dynamic builder tracking offsets from start of TIFF header
    header = bytearray(b"II\x2a\x00\x08\x00\x00\x00")

    def build_ifd(entries: list[tuple[int, int, int, bytes]], base_offset: int) -> bytes:
        # entries: (tag, typ, count, raw_bytes_of_value)
        count = len(entries)
        ifd_size = 2 + count * 12 + 4
        data_offset = base_offset + ifd_size
        table = bytearray(struct.pack("<H", count))
        extra = bytearray()
        for tag, typ, cnt, raw in sorted(entries, key=lambda e: e[0]):
            if len(raw) <= 4:
                padded = raw.ljust(4, b"\x00")
                table.extend(struct.pack("<HHI", tag, typ, cnt) + padded)
            else:
                table.extend(struct.pack("<HHII", tag, typ, cnt, data_offset + len(extra)))
                extra.extend(raw)
                if len(extra) % 2:
                    extra.append(0)
        table.extend(struct.pack("<I", 0))  # next IFD = 0
        return bytes(table + extra)

    def ascii_bytes(s: str) -> bytes:
        return s.encode("ascii") + b"\x00"

    # First reserve IFD0 size (5 entries: Make, Model, Orientation, ExifIFD, GPSIFD)
    ifd0_entry_count = 5 if (gps_lat and gps_lon) else 4
    ifd0_make = ascii_bytes(make)
    ifd0_model = ascii_bytes(model)
    ifd0_placeholder_entries = [
        (0x010F, 2, len(ifd0_make), ifd0_make),
        (0x0110, 2, len(ifd0_model), ifd0_model),
        (0x0112, 3, 1, struct.pack("<H", 1)),
        (0x8769, 4, 1, struct.pack("<I", 0)),
    ]
    if gps_lat and gps_lon:
        ifd0_placeholder_entries.append((0x8825, 4, 1, struct.pack("<I", 0)))
    assert len(ifd0_placeholder_entries) == ifd0_entry_count

    ifd0_size = len(build_ifd(ifd0_placeholder_entries, 8))
    exif_offset = 8 + ifd0_size

    dt_bytes = ascii_bytes(dt_original)
    off_bytes = ascii_bytes(offset_original)
    lens_bytes = ascii_bytes(lens)
    exif_entries = [
        (0x829A, 5, 1, struct.pack("<II", *exposure)),
        (0x829D, 5, 1, struct.pack("<II", *fnumber)),
        (0x8827, 3, 1, struct.pack("<H", iso)),
        (0x9003, 2, len(dt_bytes), dt_bytes),
        (0x9011, 2, len(off_bytes), off_bytes),
        (0x920A, 5, 1, struct.pack("<II", *focal)),
        (0xA002, 4, 1, struct.pack("<I", 6048)),
        (0xA003, 4, 1, struct.pack("<I", 4024)),
        (0xA434, 2, len(lens_bytes), lens_bytes),
    ]
    exif_bytes = build_ifd(exif_entries, exif_offset)
    gps_offset = exif_offset + len(exif_bytes)

    gps_bytes = b""
    if gps_lat and gps_lon:
        lat_raw = b"".join(struct.pack("<II", *pair) for pair in gps_lat)
        lon_raw = b"".join(struct.pack("<II", *pair) for pair in gps_lon)
        gps_entries = [
            (0x0001, 2, 2, ascii_bytes(gps_lat_ref)),
            (0x0002, 5, 3, lat_raw),
            (0x0003, 2, 2, ascii_bytes(gps_lon_ref)),
            (0x0004, 5, 3, lon_raw),
        ]
        gps_bytes = build_ifd(gps_entries, gps_offset)

    # Now rebuild IFD0 with exact Exif and GPS offsets
    final_ifd0_entries = [
        (0x010F, 2, len(ifd0_make), ifd0_make),
        (0x0110, 2, len(ifd0_model), ifd0_model),
        (0x0112, 3, 1, struct.pack("<H", 1)),
        (0x8769, 4, 1, struct.pack("<I", exif_offset)),
    ]
    if gps_lat and gps_lon:
        final_ifd0_entries.append((0x8825, 4, 1, struct.pack("<I", gps_offset)))
    ifd0_bytes = build_ifd(final_ifd0_entries, 8)
    assert len(ifd0_bytes) == ifd0_size

    return bytes(header) + ifd0_bytes + exif_bytes + gps_bytes


def _build_synthetic_jpeg(
    *,
    exif_bytes: bytes | None = None,
    xmp_xml: str | None = None,
    width: int = 1600,
    height: int = 1200,
) -> bytes:
    """Build a minimal valid JPEG containing APP1 EXIF, APP1 XMP, SOF0, and SOS."""

    buf = bytearray(b"\xff\xd8")
    if exif_bytes:
        payload = b"Exif\x00\x00" + exif_bytes
        buf.extend(b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload)
    if xmp_xml:
        payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp_xml.encode("utf-8")
        buf.extend(b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload)
    # SOF0 marker: precision(1) + height(2) + width(2) + components(1)
    sof = struct.pack(">BHHB", 8, height, width, 3)
    buf.extend(b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof)
    # Minimal SOS + EOI
    buf.extend(b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\xff\xd9")
    return bytes(buf)


def _build_synthetic_png(width: int = 800, height: int = 600) -> bytes:
    """Build a minimal valid PNG header with IHDR and IEND."""

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I4s", len(ihdr), b"IHDR")
        + ihdr
        + b"\x00\x00\x00\x00"
        + struct.pack(">I4s", 0, b"IEND")
        + b"\x00\x00\x00\x00"
    )


def test_extract_jpeg_exif_gps_xmp_and_png(tmp_path):
    xmp = """<x:xmpmeta xmlns:x="adobe:ns:meta/">
      <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
               xmlns:dc="http://purl.org/dc/elements/1.1/"
               xmlns:xmp="http://ns.adobe.com/xap/1.0/">
        <rdf:Description xmp:Rating="4">
          <dc:title><rdf:Alt><rdf:li xml:lang="x-default">Alpine Ridge</rdf:li></rdf:Alt></dc:title>
          <dc:subject><rdf:Bag><rdf:li>mountains</rdf:li><rdf:li>hiking</rdf:li></rdf:Bag></dc:subject>
        </rdf:Description>
      </rdf:RDF>
    </x:xmpmeta>"""

    jpg_path = tmp_path / "sample.jpg"
    jpg_path.write_bytes(_build_synthetic_jpeg(exif_bytes=_build_tiff_exif(), xmp_xml=xmp))

    obs = extract_file_metadata(jpg_path, filesystem_mtime="2024-06-01T00:00:00+00:00")
    by_key = {(o.source_type, o.field_name): o.value_text for o in obs}

    assert by_key[("exif", "camera_make")] == "Nikon"
    assert by_key[("exif", "camera_model")] == "Nikon Z6 II"
    assert by_key[("exif", "lens_model")] == "NIKKOR Z 35mm f/1.8 S"
    assert by_key[("exif", "captured_at")] == "2024-05-12T14:22:00+02:00"
    assert by_key[("exif", "focal_length_mm")] == "35.0"
    assert by_key[("exif", "aperture_fnumber")] == "1.8"
    assert by_key[("exif", "exposure_time")] == "1/500"
    assert by_key[("exif", "iso")] == "200"
    assert by_key[("exif", "width")] == "6048"
    assert by_key[("exif", "height")] == "4024"
    assert by_key[("exif", "gps_latitude")].startswith("48.135")
    assert by_key[("exif", "gps_longitude")].startswith("11.581")
    assert by_key[("xmp", "title")] == "Alpine Ridge"
    assert by_key[("xmp", "rating")] == "4"
    assert by_key[("xmp", "keywords")] == "mountains, hiking"
    assert by_key[("filesystem", "captured_at")] == "2024-06-01T00:00:00+00:00"

    png_path = tmp_path / "diagram.png"
    png_path.write_bytes(_build_synthetic_png(1024, 768))
    png_obs = extract_file_metadata(png_path)
    png_map = {o.field_name: o.value_text for o in png_obs}
    assert png_map["width"] == "1024"
    assert png_map["height"] == "768"


def test_phase3_scanner_reconciliation_conflicts_and_manual_overrides_api(tmp_path):
    photos_dir = tmp_path / "nas"
    photos_dir.mkdir()

    # Photo 1: JPEG with EXIF + GPS + competing XMP sidecar capture date
    jpg1 = photos_dir / "trip_001.jpg"
    jpg1.write_bytes(_build_synthetic_jpeg(exif_bytes=_build_tiff_exif()))
    sidecar1 = photos_dir / "trip_001.xmp"
    sidecar1.write_text(
        """<x:xmpmeta xmlns:x="adobe:ns:meta/">
          <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
                   xmlns:dc="http://purl.org/dc/elements/1.1/"
                   xmlns:xmp="http://ns.adobe.com/xap/1.0/">
            <rdf:Description xmp:CreateDate="2024-05-12T15:22:00+02:00" xmp:Rating="5">
              <dc:title><rdf:Alt><rdf:li xml:lang="x-default">Sidecar Title</rdf:li></rdf:Alt></dc:title>
            </rdf:Description>
          </rdf:RDF>
        </x:xmpmeta>""",
        encoding="utf-8",
    )

    # Photo 2: PNG with only dimensions + filesystem mtime fallback (no EXIF/GPS)
    png2 = photos_dir / "plain.png"
    png2.write_bytes(_build_synthetic_png(640, 480))

    catalog_db = tmp_path / "catalog.db"
    summary = scan_catalog(catalog_db, photos_dir, label="Test NAS")
    assert summary.status == "completed"
    assert summary.discovered == 2
    assert summary.findings == 1  # trip_001.xmp tracked as sidecar finding
    assert summary.metadata_observations > 10

    # Verify an unaccepted 'inferred' observation is NEVER auto-promoted
    conn = connect_catalog(catalog_db)
    try:
        photo1_id = int(
            conn.execute(
                "SELECT photo_id FROM file WHERE rel_path = 'trip_001.jpg'"
            ).fetchone()["photo_id"]
        )
        photo2_id = int(
            conn.execute(
                "SELECT photo_id FROM file WHERE rel_path = 'plain.png'"
            ).fetchone()["photo_id"]
        )
        record_metadata_observation(
            conn,
            photo_id=photo2_id,
            source_type="inferred",
            field_name="title",
            value_text="AI Guessed Title",
            confidence=0.95,
            extractor_version="ai-test/0.1",
        )
        reconciled_p2 = reconcile_photo_metadata(conn, photo2_id)
        assert reconciled_p2["title"] is None
        assert reconciled_p2["provenance"]["captured_at"]["source_type"] == "filesystem"
    finally:
        conn.close()

    # Exercise Phase 3 Inspector + Manual Override HTTP API
    app = create_app(
        database_path=tmp_path / "bilder.db",
        catalog_database_path=catalog_db,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )
    with TestClient(app) as client:
        # Filter by camera, GPS, and conflicts
        gps_list = client.get("/bilder/api/inspector/photos?has_gps=true").json()
        assert gps_list["total"] == 1
        assert gps_list["photos"][0]["id"] == photo1_id
        assert gps_list["available_cameras"] == ["Nikon Z6 II"]

        conflict_list = client.get(
            "/bilder/api/inspector/photos?has_conflicts=true"
        ).json()
        assert conflict_list["total"] == 1
        assert conflict_list["photos"][0]["id"] == photo1_id

        # Photo 1 detail: XMP beats EXIF for captured_at, conflict flagged, all observations kept
        detail = client.get(f"/bilder/api/inspector/photos/{photo1_id}").json()
        cm = detail["canonical_metadata"]
        assert cm["title"] == "Sidecar Title"
        assert cm["provenance"]["title"]["source_type"] == "xmp"
        assert cm["captured_at"] == "2024-05-12T15:22:00+02:00"
        assert cm["provenance"]["captured_at"]["source_type"] == "xmp"
        assert cm["provenance"]["captured_at"]["has_conflict"] is True
        assert cm["has_gps"] is True

        # Apply manual override -> manual beats XMP
        put_resp = client.put(
            f"/bilder/api/photos/{photo1_id}/metadata",
            json={"field_name": "title", "value": "Manual Curated Title", "note": "Human edit"},
        )
        assert put_resp.status_code == 200
        assert put_resp.json()["canonical_metadata"]["title"] == "Manual Curated Title"
        assert (
            put_resp.json()["canonical_metadata"]["provenance"]["title"]["source_type"]
            == "manual"
        )

        # Invalid rating rejected with 400
        bad_rating = client.put(
            f"/bilder/api/photos/{photo1_id}/metadata",
            json={"field_name": "rating", "value": "99"},
        )
        assert bad_rating.status_code == 400

        # Revert manual override -> XMP title restored, superseded manual observation preserved in history
        del_resp = client.delete(f"/bilder/api/photos/{photo1_id}/metadata/title")
        assert del_resp.status_code == 200
        assert del_resp.json()["reverted_count"] == 1
        assert del_resp.json()["canonical_metadata"]["title"] == "Sidecar Title"
        assert (
            del_resp.json()["canonical_metadata"]["provenance"]["title"]["source_type"]
            == "xmp"
        )

        detail_after = client.get(f"/bilder/api/inspector/photos/{photo1_id}").json()
        superseded_manuals = [
            o
            for o in detail_after["metadata_observations"]
            if o["source_type"] == "manual" and o["superseded_at"] is not None
        ]
        assert len(superseded_manuals) == 1
        assert superseded_manuals[0]["value_text"] == "Manual Curated Title"
