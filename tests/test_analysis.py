"""Tests for Phase 6 Advanced Analysis: pHash/dHash, visual & event clustering, proposals, and scanner finalizing phase."""

import struct
import threading
import zlib

from fastapi.testclient import TestClient

from bilder.api.app import create_app
from bilder.catalog import connect_catalog, initialize_catalog
from bilder.perceptual import compute_visual_signature, hamming_distance_hex
from bilder.scanner_v2 import Phase2ScanCancelledError, scan_catalog
from tests.test_metadata import _build_synthetic_jpeg, _build_tiff_exif


def _make_png(width: int, height: int, pixel_fn) -> bytes:
    """Build a valid 8-bit RGB PNG using only Python stdlib (zlib + struct)."""

    raw = bytearray()
    for y in range(height):
        raw.append(0)  # Filter type 0 (None)
        for x in range(width):
            r, g, b = pixel_fn(x, y, width, height)
            raw.extend((max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b)))))

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _landscape_scene(x: int, y: int, w: int, h: int, brightness_shift: int = 0):
    """Smooth horizon + diagonal mountain silhouette with rich low-frequency structure."""

    nx = x / max(1, w - 1)
    ny = y / max(1, h - 1)
    horizon = 0.45 + 0.25 * nx
    if ny < horizon:
        # Sky gradient
        return (80 + 110 * nx + brightness_shift, 140 + 70 * (1 - ny) + brightness_shift, 230 + brightness_shift)
    # Dark mountain / foreground gradient
    return (30 + 60 * ny + brightness_shift, 55 + 80 * (1 - nx) + brightness_shift, 40 + 30 * ny + brightness_shift)


def _distinct_checker_scene(x: int, y: int, w: int, h: int):
    """High-contrast inverted vertical bars + diagonal stripes — visually distinct from landscape."""

    nx = x / max(1, w - 1)
    ny = y / max(1, h - 1)
    if (int(nx * 4) + int(ny * 4)) % 2 == 0:
        return (235, 35, 45)
    return (20, 210, 195)


def test_perceptual_hash_invariance_under_resize_and_brightness(tmp_path):
    img_a = tmp_path / "scene_full.png"
    img_b = tmp_path / "scene_resized_bright.png"
    img_c = tmp_path / "completely_different.png"

    img_a.write_bytes(_make_png(64, 64, lambda x, y, w, h: _landscape_scene(x, y, w, h, 0)))
    img_b.write_bytes(_make_png(32, 32, lambda x, y, w, h: _landscape_scene(x, y, w, h, 10)))
    img_c.write_bytes(_make_png(64, 64, _distinct_checker_scene))

    sig_a = compute_visual_signature(img_a)
    sig_b = compute_visual_signature(img_b)
    sig_c = compute_visual_signature(img_c)

    assert sig_a is not None
    assert sig_b is not None
    assert sig_c is not None
    assert len(sig_a.phash_64) == 16
    assert len(sig_a.dhash_64) == 16

    # Resized + brightened variant has very small perceptual distance
    assert hamming_distance_hex(sig_a.phash_64, sig_b.phash_64) <= 6
    assert hamming_distance_hex(sig_a.dhash_64, sig_b.dhash_64) <= 6
    # Unrelated image is far away
    assert hamming_distance_hex(sig_a.phash_64, sig_c.phash_64) >= 16


def test_phase6_analysis_clusters_proposals_acceptance_and_dismissal(tmp_path):
    photos_dir = tmp_path / "archive"
    photos_dir.mkdir()

    # 1. Visual duplicate pair (different SHA-256 via resize + brightness shift)
    (photos_dir / "IMG_20220819_153000.png").write_bytes(
        _make_png(64, 64, lambda x, y, w, h: _landscape_scene(x, y, w, h, 0))
    )
    (photos_dir / "scene_web_export.png").write_bytes(
        _make_png(32, 32, lambda x, y, w, h: _landscape_scene(x, y, w, h, 8))
    )

    # 2. Visually unrelated image
    (photos_dir / "abstract_pattern.png").write_bytes(
        _make_png(64, 64, _distinct_checker_scene)
    )

    # 3. Burst + Event cluster: 4 timestamped JPEGs 2 seconds apart from same camera
    #    Plus a competing XMP sidecar on burst_1.jpg to trigger metadata_conflict_resolution
    for idx in range(1, 5):
        jpg_bytes = _build_synthetic_jpeg(
            exif_bytes=_build_tiff_exif(
                make="Nikon",
                model="Nikon Z6 II",
                dt_original=f"2024:06:10 10:00:0{idx * 2}",
            ),
            width=1600 + idx,
            height=1200,
        )
        (photos_dir / f"burst_{idx}.jpg").write_bytes(jpg_bytes)

    (photos_dir / "burst_1.xmp").write_text(
        """<x:xmpmeta xmlns:x="adobe:ns:meta/">
          <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
                   xmlns:xmp="http://ns.adobe.com/xap/1.0/">
            <rdf:Description xmp:CreateDate="2024-06-10T11:00:02+02:00" />
          </rdf:RDF>
        </x:xmpmeta>""",
        encoding="utf-8",
    )

    catalog_db = tmp_path / "catalog.db"
    scan_summary = scan_catalog(catalog_db, photos_dir, label="Test Archive")
    assert scan_summary.status == "completed"

    conn = connect_catalog(catalog_db)
    try:
        photo_by_name = {
            str(r["filename"]): int(r["photo_id"])
            for r in conn.execute("SELECT filename, photo_id FROM file").fetchall()
        }
    finally:
        conn.close()

    scene_a_id = photo_by_name["IMG_20220819_153000.png"]
    scene_b_id = photo_by_name["scene_web_export.png"]
    abstract_id = photo_by_name["abstract_pattern.png"]
    burst_1_id = photo_by_name["burst_1.jpg"]

    app = create_app(
        database_path=tmp_path / "bilder.db",
        catalog_database_path=catalog_db,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )

    with TestClient(app) as client:
        # Run Phase 6 analysis synchronously
        run_resp = client.post(
            "/bilder/api/analysis/run",
            json={"max_hamming": 10, "sync": True},
        )
        assert run_resp.status_code == 200
        res = run_resp.json()["result"]
        assert res["fingerprinted_new"] >= 3
        assert res["visual_clusters"] >= 1
        assert res["burst_clusters"] >= 1
        assert res["event_clusters"] >= 1
        assert res["proposals_created"] >= 4

        # Summary reflects fingerprints, clusters, and pending proposals
        summary = client.get("/bilder/api/analysis/summary").json()
        assert summary["fingerprinted_photos"] >= 3
        assert summary["proposals"]["by_status"]["pending"] >= 4

        # Visual similarity lookup ranks scene_b_id as match for scene_a_id, not abstract_id
        sim_resp = client.get(
            f"/bilder/api/analysis/photos/{scene_a_id}/similar?max_distance=10"
        )
        assert sim_resp.status_code == 200
        sim_ids = [m["photo_id"] for m in sim_resp.json()["matches"]]
        assert scene_b_id in sim_ids
        assert abstract_id not in sim_ids

        # Fetch all pending proposals and verify each type
        proposals = client.get(
            "/bilder/api/analysis/proposals?status=pending"
        ).json()["proposals"]
        by_type: dict[str, list[dict]] = {}
        for p in proposals:
            by_type.setdefault(p["proposal_type"], []).append(p)

        assert "visual_duplicate" in by_type
        assert "metadata_date_from_filename" in by_type
        assert "metadata_conflict_resolution" in by_type
        assert "collection_suggestion" in by_type

        # 1. Accept visual_duplicate -> records photo_derivation (never modifies files)
        vis_prop = next(
            p
            for p in by_type["visual_duplicate"]
            if {p["photo_id"], p["related_photo_id"]} == {scene_a_id, scene_b_id}
        )
        acc_vis = client.post(
            f"/bilder/api/analysis/proposals/{vis_prop['id']}/decide",
            json={"action": "accept"},
        )
        assert acc_vis.status_code == 200
        assert acc_vis.json()["result"]["derivation_recorded"] is True
        assert (photos_dir / "scene_web_export.png").exists()

        # 2. Accept metadata_date_from_filename -> sets Phase 3 manual override
        fn_prop = next(
            p
            for p in by_type["metadata_date_from_filename"]
            if p["photo_id"] == scene_a_id
        )
        acc_fn = client.post(
            f"/bilder/api/analysis/proposals/{fn_prop['id']}/decide",
            json={"action": "accept"},
        )
        assert acc_fn.status_code == 200
        assert acc_fn.json()["result"]["value"] == "2022-08-19T15:30:00Z"

        # 3. Dismiss metadata_conflict_resolution -> re-running analysis MUST NOT recreate it
        conf_prop = next(
            p
            for p in by_type["metadata_conflict_resolution"]
            if p["photo_id"] == burst_1_id
        )
        dis_conf = client.post(
            f"/bilder/api/analysis/proposals/{conf_prop['id']}/decide",
            json={"action": "dismiss"},
        )
        assert dis_conf.status_code == 200
        assert dis_conf.json()["status"] == "dismissed"

        # 4. Accept collection_suggestion -> creates virtual Phase 5 collection
        col_prop = by_type["collection_suggestion"][0]
        acc_col = client.post(
            f"/bilder/api/analysis/proposals/{col_prop['id']}/decide",
            json={"action": "accept"},
        )
        assert acc_col.status_code == 200
        assert acc_col.json()["result"]["collection_created"] is True
        assert acc_col.json()["result"]["added_count"] >= 4

        # 5. Submit & accept an extensible person_tag_suggestion proposal
        person_prop = client.post(
            "/bilder/api/analysis/proposals/person",
            json={
                "photo_id": scene_a_id,
                "person_name": "Elena",
                "confidence": 0.91,
            },
        )
        assert person_prop.status_code == 200
        person_prop_id = person_prop.json()["proposal_id"]
        acc_person = client.post(
            f"/bilder/api/analysis/proposals/{person_prop_id}/decide",
            json={"action": "accept"},
        )
        assert acc_person.status_code == 200
        assert acc_person.json()["result"]["person_name"] == "Elena"

        # Re-run analysis: cached fingerprints skipped, dismissed proposal NOT recreated
        run2 = client.post(
            "/bilder/api/analysis/run",
            json={"max_hamming": 10, "sync": True},
        ).json()["result"]
        assert run2["fingerprinted_new"] == 0
        assert run2["fingerprinted_skipped"] >= 3
        pending_after = client.get(
            "/bilder/api/analysis/proposals?status=pending&proposal_type=metadata_conflict_resolution"
        ).json()["proposals"]
        assert all(p["photo_id"] != burst_1_id for p in pending_after)


def test_scanner_emits_finalizing_phase_and_honors_cancel_in_pass2(tmp_path):
    photos_dir = tmp_path / "batch"
    photos_dir.mkdir()
    for i in range(5):
        (photos_dir / f"img_{i:02d}.png").write_bytes(
            _make_png(16, 16, lambda x, y, w, h, k=i: (k * 40, x * 10, y * 10))
        )

    phases_seen: list[str] = []
    details_seen: list[str] = []

    def on_progress(prog):
        if prog.get("phase"):
            phases_seen.append(str(prog["phase"]))
        if prog.get("phase_detail"):
            details_seen.append(str(prog["phase_detail"]))

    catalog_db = tmp_path / "catalog.db"
    summary = scan_catalog(
        catalog_db,
        photos_dir,
        label="Batch",
        progress_callback=on_progress,
    )
    assert summary.status == "completed"
    assert "discovering" in phases_seen
    assert "hashing" in phases_seen
    assert "finalizing" in phases_seen
    assert any("Finalizing catalogue" in d for d in details_seen)

    # Trigger cancellation as soon as Pass 2 ("finalizing") begins
    photos_dir2 = tmp_path / "batch2"
    photos_dir2.mkdir()
    for i in range(5):
        (photos_dir2 / f"cancel_{i:02d}.png").write_bytes(
            _make_png(16, 16, lambda x, y, w, h, k=i: (200 - k * 30, x * 8, y * 8))
        )

    cancel_ev = threading.Event()

    def cancel_on_finalize(prog):
        if prog.get("phase") == "finalizing":
            cancel_ev.set()

    cancelled = False
    try:
        scan_catalog(
            catalog_db,
            photos_dir2,
            label="Batch2",
            progress_callback=cancel_on_finalize,
            cancel_event=cancel_ev,
        )
    except Phase2ScanCancelledError:
        cancelled = True
    assert cancelled is True


def test_multi_index_hashing_matches_bruteforce_and_backup_export_db_size_bulk_apis(tmp_path):
    import sqlite3
    from bilder.analysis import _find_similar_pairs

    # 1. Verify multi-index 4x16-bit band bucketing matches exact brute force
    sigs = [
        {
            "photo_id": 1,
            "phash_hex": "0f0f0f0f0f0f0f0f",
            "dhash_hex": "1111222233334444",
            "phash_int": 0x0F0F0F0F0F0F0F0F,
            "dhash_int": 0x1111222233334444,
            "hist": [0.25] * 12,
        },
        {
            "photo_id": 2,
            # 3 bits different from photo 1
            "phash_hex": "0f0f0f0e0f0f0f0c",
            "dhash_hex": "1111222233334445",
            "phash_int": 0x0F0F0F0E0F0F0F0C,
            "dhash_int": 0x1111222233334445,
            "hist": [0.25] * 12,
        },
        {
            "photo_id": 3,
            # Completely unrelated hash
            "phash_hex": "f0f0f0f0f0f0f0f0",
            "dhash_hex": "eeeeccccbbbb9999",
            "phash_int": 0xF0F0F0F0F0F0F0F0,
            "dhash_int": 0xEEEECCCCBBBB9999,
            "hist": [0.25] * 12,
        },
    ]
    exact = _find_similar_pairs(sigs, max_hamming=10, mih_threshold=100)
    mih = _find_similar_pairs(sigs, max_hamming=10, mih_threshold=0)
    assert exact == mih
    assert len(mih) == 1
    assert (mih[0][0], mih[0][1]) == (1, 2)

    # 2. Verify bulk tags/people, DB size reporting, online SQLite backup, and curation JSON export
    photos_dir = tmp_path / "bulk_photos"
    photos_dir.mkdir()
    for i in range(3):
        (photos_dir / f"shot_{i}.png").write_bytes(
            _make_png(24, 24, lambda x, y, w, h, k=i: (40 + k * 50, x * 8, y * 8))
        )

    catalog_db = tmp_path / "catalog.db"
    scan_catalog(catalog_db, photos_dir, label="Bulk Test")

    app = create_app(
        database_path=tmp_path / "bilder.db",
        catalog_database_path=catalog_db,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )

    with TestClient(app) as client:
        photos = client.get("/bilder/api/search").json()["photos"]
        pids = [p["id"] for p in photos]
        assert len(pids) == 3

        # Bulk tag & bulk person
        bt = client.post(
            "/bilder/api/photos/bulk/tags",
            json={"photo_ids": pids, "name": "summer"},
        )
        assert bt.status_code == 200
        assert bt.json()["added_count"] == 3

        bp = client.post(
            "/bilder/api/photos/bulk/people",
            json={"photo_ids": pids[:2], "name": "Martin"},
        )
        assert bp.status_code == 200
        assert bp.json()["added_count"] == 2

        # Create a virtual collection and add photos
        col = client.post(
            "/bilder/api/collections", json={"name": "Backup Album"}
        ).json()
        client.post(
            f"/bilder/api/collections/{col['id']}/photos",
            json={"photo_ids": pids},
        )

        # DB size reported by Inspector Meta, Inspector Dashboard, and System
        meta = client.get("/bilder/api/inspector/meta").json()
        live_ds = next(d for d in meta["datasets"] if d["id"] == "catalog")
        assert isinstance(live_ds["size_bytes"], int) and live_ds["size_bytes"] > 0

        dash = client.get("/bilder/api/inspector/dashboard?dataset=catalog").json()
        assert isinstance(dash["database_size_bytes"], int) and dash["database_size_bytes"] > 0

        sys_info = client.get("/bilder/api/system").json()
        assert (
            isinstance(sys_info["catalog_database_size_bytes"], int)
            and sys_info["catalog_database_size_bytes"] > 0
        )

        # Safe online SQLite backup downloads a valid readable SQLite database
        bak_resp = client.get("/bilder/api/system/backup/database")
        assert bak_resp.status_code == 200
        assert bak_resp.content.startswith(b"SQLite format 3\x00")
        bak_file = tmp_path / "downloaded_backup.db"
        bak_file.write_bytes(bak_resp.content)
        bak_conn = sqlite3.connect(bak_file)
        try:
            count = bak_conn.execute("SELECT COUNT(*) FROM photo").fetchone()[0]
            assert count == 3
        finally:
            bak_conn.close()

        # Portable curation JSON export contains collections, tags, and people with sha256 refs
        exp_resp = client.get("/bilder/api/system/export/curation")
        assert exp_resp.status_code == 200
        exp = exp_resp.json()
        assert exp["counts"]["collections"] == 1
        assert exp["counts"]["manual_tags"] == 3
        assert exp["counts"]["people_links"] == 2
        assert exp["collections"][0]["name"] == "Backup Album"
        assert len(exp["collections"][0]["photos"]) == 3
        assert exp["collections"][0]["photos"][0]["sha256"] is not None

        # Lazy cached thumbnails: size=thumb generates cached WebP/JPEG on disk, reports stats, and clears cleanly
        thumb_resp = client.get(f"/bilder/api/photos/{pids[0]}/preview?size=thumb")
        assert thumb_resp.status_code == 200
        assert thumb_resp.headers["content-type"].startswith(("image/webp", "image/jpeg"))

        med_resp = client.get(f"/bilder/api/photos/{pids[0]}/preview?size=medium")
        assert med_resp.status_code == 200

        bad_size = client.get(f"/bilder/api/photos/{pids[0]}/preview?size=giant")
        assert bad_size.status_code == 400

        sys_after_thumb = client.get("/bilder/api/system").json()
        assert sys_after_thumb["thumbnail_cache"]["file_count"] >= 2
        assert sys_after_thumb["thumbnail_cache"]["total_bytes"] > 0

        cleared = client.post("/bilder/api/system/thumbnails/clear").json()
        assert cleared["removed_files"] >= 2
        assert cleared["cache"]["file_count"] == 0


def test_scanner_v2_in_memory_xmp_and_o1_finalization_no_iterdir_storm(tmp_path, monkeypatch):
    """Verify Pass 1/2 scanner uses in-memory XMP + companion/sha256 indexes with zero Path.iterdir calls."""

    from pathlib import Path as _Path

    photos_dir = tmp_path / "large_folder"
    photos_dir.mkdir()

    # Create 40 photos + 1 RAW+JPEG pair + 1 XMP sidecar
    for i in range(40):
        (photos_dir / f"IMG_{i:04d}.jpg").write_bytes(
            _build_synthetic_jpeg(
                exif_bytes=_build_tiff_exif(dt_original=f"2024:07:01 12:00:{i % 60:02d}"),
                width=1200 + i,
                height=900,
            )
        )
    (photos_dir / "IMG_0000.nef").write_bytes(b"raw-companion-bytes")
    (photos_dir / "IMG_0001.xmp").write_text(
        """<x:xmpmeta xmlns:x="adobe:ns:meta/">
          <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
                   xmlns:dc="http://purl.org/dc/elements/1.1/">
            <rdf:Description>
              <dc:title><rdf:Alt><rdf:li xml:lang="x-default">Sidecar Checked</rdf:li></rdf:Alt></dc:title>
            </rdf:Description>
          </rdf:RDF>
        </x:xmpmeta>""",
        encoding="utf-8",
    )

    def _forbid_iterdir(self):
        raise AssertionError("Path.iterdir() should not be called during scan_catalog!")

    monkeypatch.setattr(_Path, "iterdir", _forbid_iterdir)

    catalog_db = tmp_path / "catalog.db"
    summary = scan_catalog(catalog_db, photos_dir, label="Fast Archive")
    assert summary.status == "completed"
    assert summary.discovered == 41  # 40 JPG + 1 NEF

    conn = connect_catalog(catalog_db)
    try:
        # RAW+JPEG companion grouped under one logical Photo -> 40 distinct Photos
        photo_count = conn.execute("SELECT COUNT(*) FROM photo").fetchone()[0]
        assert photo_count == 40
        # Sidecar XMP title was still extracted via in-memory known_xmp_by_dir
        titled = conn.execute(
            "SELECT title FROM photo_metadata WHERE title = 'Sidecar Checked'"
        ).fetchall()
        assert len(titled) == 1
    finally:
        conn.close()


def _build_synthetic_raw_with_embedded_jpeg() -> bytes:
    """Create a minimal valid TIFF/NEF container embedding a real 64x64 Pillow JPEG."""

    import io
    from PIL import Image

    buf = io.BytesIO()
    img = Image.new("RGB", (128, 96), color=(60, 140, 210))
    # Add non-uniform gradient so compressed JPEG is > 2 KB
    px = img.load()
    for y in range(96):
        for x in range(128):
            px[x, y] = ((x * 5 + y * 3) % 256, (x * 2 + y * 7) % 256, (255 - x) % 256)
    img.save(buf, format="JPEG", quality=95)
    jpeg_bytes = buf.getvalue()
    assert len(jpeg_bytes) >= 2048

    # TIFF little-endian header (8 bytes) + IFD0 (2 + 2*12 + 4 = 30 bytes) + embedded JPEG at offset 38
    jpeg_offset = 8 + 2 + 2 * 12 + 4
    header = b"II\x2a\x00" + struct.pack("<I", 8)
    ifd = (
        struct.pack("<H", 2)
        + struct.pack("<HHII", 0x0201, 4, 1, jpeg_offset)
        + struct.pack("<HHII", 0x0202, 4, 1, len(jpeg_bytes))
        + struct.pack("<I", 0)
    )
    return header + ifd + jpeg_bytes


def test_v090_raw_preview_warm_thumbs_bulk_proposals_curation_import_and_gps_map(tmp_path):
    photos_dir = tmp_path / "v090_archive"
    photos_dir.mkdir()

    # 1. Two visually identical PNGs (pHash d=0) -> triggers exact visual_duplicate proposal
    img_bytes_a = _make_png(64, 64, lambda x, y, w, h: _landscape_scene(x, y, w, h, 0))
    img_bytes_b = _make_png(64, 64, lambda x, y, w, h: _landscape_scene(x, y, w, h, 1))
    (photos_dir / "exact_a.png").write_bytes(img_bytes_a)
    (photos_dir / "exact_b.png").write_bytes(img_bytes_b)

    # 2. RAW-only .nef file with a real embedded JPEG preview
    (photos_dir / "raw_with_preview.nef").write_bytes(
        _build_synthetic_raw_with_embedded_jpeg()
    )

    # 3. Two GPS-tagged JPEGs in distant regions (Munich & Tokyo)
    (photos_dir / "munich.jpg").write_bytes(
        _build_synthetic_jpeg(
            exif_bytes=_build_tiff_exif(
                dt_original="2023:06:15 10:00:00",
                gps_lat=((48, 1), (8, 1), (0, 1)),
                gps_lat_ref="N",
                gps_lon=((11, 1), (34, 1), (0, 1)),
                gps_lon_ref="E",
            )
        )
    )
    (photos_dir / "tokyo.jpg").write_bytes(
        _build_synthetic_jpeg(
            exif_bytes=_build_tiff_exif(
                dt_original="2024:04:02 16:00:00",
                gps_lat=((35, 1), (41, 1), (0, 1)),
                gps_lat_ref="N",
                gps_lon=((139, 1), (41, 1), (0, 1)),
                gps_lon_ref="E",
            )
        )
    )

    catalog_db1 = tmp_path / "catalog1.db"
    scan_catalog(catalog_db1, photos_dir, label="Primary Archive")

    conn1 = connect_catalog(catalog_db1)
    try:
        by_name = {
            str(r["filename"]): int(r["photo_id"])
            for r in conn1.execute("SELECT filename, photo_id FROM file").fetchall()
        }
    finally:
        conn1.close()

    raw_pid = by_name["raw_with_preview.nef"]
    munich_pid = by_name["munich.jpg"]

    app1 = create_app(
        database_path=tmp_path / "bilder1.db",
        catalog_database_path=catalog_db1,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )

    with TestClient(app1) as client:
        # A. Embedded RAW JPEG preview works for both thumb and full
        raw_thumb = client.get(f"/bilder/api/photos/{raw_pid}/preview?size=thumb")
        assert raw_thumb.status_code == 200
        assert raw_thumb.headers["content-type"].startswith(("image/webp", "image/jpeg"))

        raw_full = client.get(f"/bilder/api/photos/{raw_pid}/preview?size=full")
        assert raw_full.status_code == 200
        assert raw_full.headers["content-type"].startswith("image/jpeg")

        # B. Analysis with warm_thumbnails=True populates thumbnail cache during single decode
        run_res = client.post(
            "/bilder/api/analysis/run",
            json={"max_hamming": 10, "warm_thumbnails": True, "sync": True},
        ).json()["result"]
        assert run_res["thumbnails_warmed"] >= 2

        # C. Bulk accept exact visual matches (pHash d=0)
        bulk_res = client.post(
            "/bilder/api/analysis/proposals/bulk-decide",
            json={
                "action": "accept",
                "proposal_type": "visual_duplicate",
                "max_phash_distance": 0,
            },
        )
        assert bulk_res.status_code == 200
        assert bulk_res.json()["decided_count"] >= 1

        # D. GPS Map spatial clustering (world + street) & bounding-box photo lookup
        clusters_resp = client.get("/bilder/api/map/clusters?zoom=world").json()
        assert clusters_resp["total_gps_photos"] == 2
        assert clusters_resp["cluster_count"] == 2
        street_resp = client.get("/bilder/api/map/clusters?zoom=street").json()
        assert street_resp["grid_degrees"] == 0.02
        assert street_resp["cluster_count"] == 2
        first_cluster = clusters_resp["clusters"][0]
        b = first_cluster["bounds"]
        box_photos = client.get(
            f"/bilder/api/map/photos?lat_min={b['lat_min']}&lat_max={b['lat_max']}&lon_min={b['lon_min']}&lon_max={b['lon_max']}"
        ).json()
        assert box_photos["total"] == 1

        # E. Curate in DB 1, export JSON, rebuild fresh DB 2, and import JSON back!
        col = client.post("/bilder/api/collections", json={"name": "World Travels"}).json()
        client.post(
            f"/bilder/api/collections/{col['id']}/photos",
            json={"photo_ids": [munich_pid]},
        )
        client.post(f"/bilder/api/photos/{munich_pid}/tags", json={"name": "europe"})
        client.post(f"/bilder/api/photos/{munich_pid}/people", json={"name": "Lukas"})
        client.put(
            f"/bilder/api/photos/{munich_pid}/metadata",
            json={"field_name": "title", "value": "Marienplatz Morning"},
        )
        exported_json = client.get("/bilder/api/system/export/curation").json()

    # Rebuild completely separate SQLite DB 2 from the same photos and import JSON
    catalog_db2 = tmp_path / "catalog2.db"
    scan_catalog(catalog_db2, photos_dir, label="Rebuilt Archive")
    app2 = create_app(
        database_path=tmp_path / "bilder2.db",
        catalog_database_path=catalog_db2,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )
    with TestClient(app2) as client2:
        imp = client2.post("/bilder/api/system/import/curation", json=exported_json)
        assert imp.status_code == 200
        imp_data = imp.json()
        assert imp_data["collections_restored"] == 1
        assert imp_data["collection_links_added"] == 1
        assert imp_data["tags_added"] == 1
        assert imp_data["people_added"] == 1
        assert imp_data["overrides_applied"] == 1
        assert imp_data["unmatched_refs"] == 0

        # Verify restored data is searchable immediately in the rebuilt catalogue
        found = client2.get("/bilder/api/search?q=Marienplatz&tag=europe&person=Lukas").json()
        assert found["total"] == 1
        assert found["photos"][0]["collections"][0]["name"] == "World Travels"


def test_browse_inherits_parent_root_scanned_badge_and_statistics_endpoint(tmp_path):
    from bilder.sources import FilesystemSourceConnector

    archive = tmp_path / "nas_root"
    (archive / "2023" / "summer").mkdir(parents=True)
    (archive / "2024").mkdir(parents=True)
    (archive / "empty_folder").mkdir(parents=True)

    (archive / "2023" / "summer" / "a.jpg").write_bytes(
        _build_synthetic_jpeg(
            exif_bytes=_build_tiff_exif(
                model="Nikon Z6 II",
                lens="NIKKOR Z 35mm f/1.8 S",
                dt_original="2023:07:10 14:00:00",
            )
        )
    )
    (archive / "2024" / "b.jpg").write_bytes(
        _build_synthetic_jpeg(
            exif_bytes=_build_tiff_exif(
                model="Fujifilm X-T5",
                lens="XF 23mm f/2",
                dt_original="2024:03:05 09:30:00",
                gps_lat=None,
                gps_lon=None,
            )
        )
    )

    catalog_db = tmp_path / "catalog.db"
    # Scan ONLY the root directory (not individual subfolders)
    scan_catalog(catalog_db, archive, label="Full NAS Root")

    connector = FilesystemSourceConnector(name="NAS", root_path=archive)
    app = create_app(
        database_path=tmp_path / "bilder.db",
        catalog_database_path=catalog_db,
        source_connector=connector,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )

    with TestClient(app) as client:
        # 1. Browse root listing: every subfolder inherits the completed root scan with exact file counts!
        folders_resp = client.get("/bilder/api/source/folders").json()
        by_name = {f["name"]: f for f in folders_resp["listing"]["folders"]}
        assert by_name["2023"]["last_scan"] is not None
        assert by_name["2023"]["last_scan"]["present_files"] == 1
        assert by_name["2024"]["last_scan"] is not None
        assert by_name["2024"]["last_scan"]["present_files"] == 1
        assert by_name["empty_folder"]["last_scan"] is not None
        assert by_name["empty_folder"]["last_scan"]["present_files"] == 0

        # Nested subfolder under 2023 also inherits scanned status!
        sub_resp = client.get("/bilder/api/source/folders?path=2023").json()
        assert sub_resp["listing"]["current_scan"] is not None
        assert sub_resp["listing"]["current_scan"]["present_files"] == 1
        assert sub_resp["listing"]["folders"][0]["name"] == "summer"
        assert sub_resp["listing"]["folders"][0]["last_scan"]["present_files"] == 1

        # 2. /api/statistics returns cameras, lenses, formats, GPS %, DB size, seasonality, and thumbnails
        stats_resp = client.get("/bilder/api/statistics")
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["archive"]["photos_active"] == 2
        assert stats["archive"]["database_size_bytes"] > 0
        assert stats["metadata"]["photos_with_gps"] == 1
        assert stats["metadata"]["gps_percent"] == 50.0
        cam_names = {c["name"] for c in stats["cameras"]}
        assert cam_names == {"Nikon Z6 II", "Fujifilm X-T5"}
        lens_names = {l["name"] for l in stats["lenses"]}
        assert "NIKKOR Z 35mm f/1.8 S" in lens_names
        assert stats["formats"][0]["format"] == "JPG"
        assert stats["formats"][0]["count"] == 2
        assert len(stats["months_seasonality"]) == 12

        # 3. /api/inspector/configuration exposes full SQLite embedded table structure & per-table KB
        cfg = client.get("/bilder/api/inspector/configuration?dataset=catalog").json()
        db_struct = cfg["database_structure"]
        assert db_struct["table_count"] >= 24
        assert db_struct["total_rows"] > 0
        assert db_struct["page_size"] > 0
        tbl_map = {t["name"]: t for t in db_struct["tables"]}
        assert tbl_map["photo"]["row_count"] == 2
        assert tbl_map["file"]["row_count"] == 2
        if db_struct["dbstat_available"]:
            assert tbl_map["photo"]["total_bytes"] > 0


def test_compare_catalog_backup_detects_added_lost_moved_and_bitrot(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()

    unchanged_bytes = _build_synthetic_jpeg(
        exif_bytes=_build_tiff_exif(dt_original="2023:01:01 10:00:00")
    )
    moved_bytes = _build_synthetic_jpeg(
        exif_bytes=_build_tiff_exif(dt_original="2023:02:02 10:00:00")
    )
    lost_bytes = _build_synthetic_jpeg(
        exif_bytes=_build_tiff_exif(dt_original="2023:03:03 10:00:00")
    )
    bitrot_old_bytes = _build_synthetic_jpeg(
        exif_bytes=_build_tiff_exif(dt_original="2023:04:04 10:00:00")
    )

    (archive / "unchanged.jpg").write_bytes(unchanged_bytes)
    (archive / "moved_orig.jpg").write_bytes(moved_bytes)
    (archive / "lost.jpg").write_bytes(lost_bytes)
    (archive / "bitrot.jpg").write_bytes(bitrot_old_bytes)

    backup_db = tmp_path / "catalog-backup.db"
    scan_catalog(backup_db, archive, label="Archive")

    # Apply realistic year-later changes to the archive
    (archive / "renamed").mkdir()
    (archive / "moved_orig.jpg").rename(archive / "renamed" / "moved_new.jpg")
    (archive / "lost.jpg").unlink()
    # Flip a byte in bitrot.jpg (different SHA-256 at the same path)
    (archive / "bitrot.jpg").write_bytes(bitrot_old_bytes + b"\x00corrupt")
    (archive / "brand_new.jpg").write_bytes(
        _build_synthetic_jpeg(
            exif_bytes=_build_tiff_exif(dt_original="2024:05:05 12:00:00")
        )
    )

    live_db = tmp_path / "catalog-live.db"
    scan_catalog(live_db, archive, label="Archive")

    app = create_app(
        database_path=tmp_path / "bilder.db",
        catalog_database_path=live_db,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )

    with TestClient(app) as client:
        # Invalid non-SQLite payload rejected cleanly with HTTP 400
        bad = client.post(
            "/bilder/api/system/compare-backup",
            content=b"not a sqlite file",
            headers={"Content-Type": "application/octet-stream", "X-Filename": "bad.txt"},
        )
        assert bad.status_code == 400

        resp = client.post(
            "/bilder/api/system/compare-backup",
            content=backup_db.read_bytes(),
            headers={
                "Content-Type": "application/octet-stream",
                "X-Filename": "catalog-2025.db",
            },
        )
        assert resp.status_code == 200
        report = resp.json()
        assert report["read_only"] is True
        assert report["backup"]["label"] == "catalog-2025.db"
        assert report["backup"]["files_present"] == 4
        assert report["current"]["files_present"] == 4

        ch = report["changes"]
        assert ch["unchanged_count"] == 1
        assert ch["added_count"] == 1
        assert ch["added_samples"][0]["rel_path"] == "brand_new.jpg"
        assert ch["lost_count"] == 1
        assert ch["lost_samples"][0]["rel_path"] == "lost.jpg"
        assert ch["moved_count"] == 1
        assert ch["moved_samples"][0]["old_path"] == "moved_orig.jpg"
        assert ch["moved_samples"][0]["new_path"] == "renamed/moved_new.jpg"
        assert ch["modified_sha256_count"] == 1
        assert ch["modified_sha256_samples"][0]["rel_path"] == "bitrot.jpg"
        assert (
            ch["modified_sha256_samples"][0]["old_sha256"]
            != ch["modified_sha256_samples"][0]["new_sha256"]
        )


def test_inspector_hides_synthetic_fixture_by_default_and_respects_env(tmp_path, monkeypatch):
    monkeypatch.delenv("BILDER_ENABLE_SYNTHETIC_DEMO", raising=False)
    catalog_db = tmp_path / "catalog.db"
    conn = connect_catalog(catalog_db)
    try:
        initialize_catalog(conn)
    finally:
        conn.close()

    app = create_app(
        database_path=tmp_path / "bilder.db",
        catalog_database_path=catalog_db,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )

    with TestClient(app) as client:
        meta = client.get("/bilder/api/inspector/meta").json()
        assert meta["default_dataset"] == "catalog"
        assert [d["id"] for d in meta["datasets"]] == ["catalog"]

        # Explicit synthetic query still works for automated tests / demo
        synth_dash = client.get("/bilder/api/inspector/dashboard?dataset=synthetic")
        assert synth_dash.status_code == 200
        assert synth_dash.json()["dataset"] == "synthetic"

        monkeypatch.setenv("BILDER_ENABLE_SYNTHETIC_DEMO", "true")
        meta_enabled = client.get("/bilder/api/inspector/meta").json()
        assert [d["id"] for d in meta_enabled["datasets"]] == ["catalog", "synthetic"]


