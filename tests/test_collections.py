"""Tests for Phase 5 Search, Chronological Timeline, Virtual Collections, Tags, People & Previews (ADR 0004)."""

from fastapi.testclient import TestClient

from bilder.api.app import create_app
from bilder.catalog import connect_catalog
from bilder.scanner_v2 import scan_catalog
from tests.test_metadata import _build_synthetic_jpeg, _build_synthetic_png, _build_tiff_exif


def test_phase5_search_timeline_collections_tags_people_and_previews(tmp_path):
    nas_dir = tmp_path / "nas_archive"
    ext_dir = tmp_path / "external_source"
    nas_dir.mkdir()
    ext_dir.mkdir()

    # Photo 1 (NAS): RAW + JPEG companion with EXIF (2024-05, Nikon Z6 II, GPS) + XMP keywords & rating 5
    xmp_mountain = """<x:xmpmeta xmlns:x="adobe:ns:meta/">
      <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
               xmlns:dc="http://purl.org/dc/elements/1.1/"
               xmlns:xmp="http://ns.adobe.com/xap/1.0/">
        <rdf:Description xmp:Rating="5">
          <dc:title><rdf:Alt><rdf:li xml:lang="x-default">Alpine Morning</rdf:li></rdf:Alt></dc:title>
          <dc:subject><rdf:Bag><rdf:li>mountains</rdf:li><rdf:li>sunrise</rdf:li></rdf:Bag></dc:subject>
        </rdf:Description>
      </rdf:RDF>
    </x:xmpmeta>"""
    jpg1_bytes = _build_synthetic_jpeg(
        exif_bytes=_build_tiff_exif(
            make="Nikon",
            model="Nikon Z6 II",
            dt_original="2024:05:12 06:15:00",
        ),
        xmp_xml=xmp_mountain,
    )
    (nas_dir / "DSC_0001.jpg").write_bytes(jpg1_bytes)
    (nas_dir / "DSC_0001.nef").write_bytes(b"synthetic-raw-companion-bytes")

    # Photo 2 (NAS): PNG with EXIF-less capture (2023-11 via XMP) and no GPS, rating 3
    xmp_city = """<x:xmpmeta xmlns:x="adobe:ns:meta/">
      <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
               xmlns:dc="http://purl.org/dc/elements/1.1/"
               xmlns:xmp="http://ns.adobe.com/xap/1.0/">
        <rdf:Description xmp:CreateDate="2023-11-04T19:30:00Z" xmp:Rating="3">
          <dc:title><rdf:Alt><rdf:li xml:lang="x-default">Night Street</rdf:li></rdf:Alt></dc:title>
          <dc:subject><rdf:Bag><rdf:li>mountains</rdf:li></rdf:Bag></dc:subject>
        </rdf:Description>
      </rdf:RDF>
    </x:xmpmeta>"""
    (nas_dir / "city.png").write_bytes(_build_synthetic_png(800, 600))
    (nas_dir / "city.xmp").write_text(xmp_city, encoding="utf-8")

    # Photo 3 (NAS): RAW-only file (no JPEG companion -> preview should return 415)
    (nas_dir / "raw_only.nef").write_bytes(b"synthetic-standalone-raw-bytes")

    # Photo 4 (External): JPEG from a different camera (Fujifilm X-T5, 2024-05, no GPS)
    jpg4_bytes = _build_synthetic_jpeg(
        exif_bytes=_build_tiff_exif(
            make="Fujifilm",
            model="X-T5",
            dt_original="2024:05:20 11:00:00",
            gps_lat=None,
            gps_lon=None,
        ),
    )
    (ext_dir / "portrait.jpg").write_bytes(jpg4_bytes)

    catalog_db = tmp_path / "catalog.db"
    scan_catalog(catalog_db, nas_dir, label="Canonical NAS")
    scan_catalog(catalog_db, ext_dir, label="Travel SD")

    # Clear captured_at on raw_only.nef photo so we can also exercise undated filtering
    conn = connect_catalog(catalog_db)
    try:
        photo1_id = int(
            conn.execute(
                "SELECT photo_id FROM file WHERE filename = 'DSC_0001.jpg'"
            ).fetchone()["photo_id"]
        )
        photo2_id = int(
            conn.execute(
                "SELECT photo_id FROM file WHERE filename = 'city.png'"
            ).fetchone()["photo_id"]
        )
        photo3_id = int(
            conn.execute(
                "SELECT photo_id FROM file WHERE filename = 'raw_only.nef'"
            ).fetchone()["photo_id"]
        )
        photo4_id = int(
            conn.execute(
                "SELECT photo_id FROM file WHERE filename = 'portrait.jpg'"
            ).fetchone()["photo_id"]
        )
        conn.execute(
            "UPDATE photo_metadata SET captured_at = NULL WHERE photo_id = ?",
            (photo3_id,),
        )
        conn.commit()
    finally:
        conn.close()

    app = create_app(
        database_path=tmp_path / "bilder.db",
        catalog_database_path=catalog_db,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )

    with TestClient(app) as client:
        # 1. Baseline search & pagination
        all_resp = client.get("/bilder/api/search?limit=2&offset=0").json()
        assert all_resp["total"] == 4
        assert len(all_resp["photos"]) == 2

        page2 = client.get("/bilder/api/search?limit=2&offset=2").json()
        assert page2["total"] == 4
        assert len(page2["photos"]) == 2
        assert {p["id"] for p in all_resp["photos"] + page2["photos"]} == {
            photo1_id,
            photo2_id,
            photo3_id,
            photo4_id,
        }

        # 2. Facet counts (years, cameras, formats, sources, tags including XMP keywords)
        facets = client.get("/bilder/api/search/facets").json()
        year_map = {y["year"]: y["count"] for y in facets["years"]}
        assert year_map["2024"] == 2
        assert year_map["2023"] == 1
        camera_map = {c["name"]: c["count"] for c in facets["cameras"]}
        assert camera_map["Nikon Z6 II"] == 1
        assert camera_map["X-T5"] == 1
        fmt_map = {f["format"]: f["count"] for f in facets["formats"]}
        assert fmt_map["jpg"] == 2
        assert fmt_map["nef"] == 2
        assert fmt_map["png"] == 1
        tag_map = {t["name"]: t["count"] for t in facets["tags"]}
        assert tag_map["mountains"] == 2  # distinct count across photo1 + photo2 XMP
        assert tag_map["sunrise"] == 1
        sources_by_label = {s["label"]: s["id"] for s in facets["sources"]}
        assert set(sources_by_label.keys()) == {"Canonical NAS", "Travel SD"}

        # 3. Search across all 8 Stage 5 dimensions
        # Date: year + month + date range + undated
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?year=2024&month=5").json()["photos"]
        } == {photo1_id, photo4_id}
        assert {
            p["id"]
            for p in client.get(
                "/bilder/api/search?date_from=2024-05-15&date_to=2024-05-31"
            ).json()["photos"]
        } == {photo4_id}
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?undated=true").json()["photos"]
        } == {photo3_id}

        # Location (GPS)
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?has_gps=true").json()["photos"]
        } == {photo1_id}
        assert (
            client.get("/bilder/api/search?has_gps=false").json()["total"] == 3
        )

        # Camera, format, source, state, rating, free-text q
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?camera=X-T5").json()["photos"]
        } == {photo4_id}
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?format=nef").json()["photos"]
        } == {photo1_id, photo3_id}
        assert {
            p["id"]
            for p in client.get(
                f"/bilder/api/search?scan_root_id={sources_by_label['Travel SD']}"
            ).json()["photos"]
        } == {photo4_id}
        assert (
            client.get("/bilder/api/search?state=active").json()["total"] == 4
        )
        assert (
            client.get("/bilder/api/search?state=invalid_status").status_code == 400
        )
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?min_rating=4").json()["photos"]
        } == {photo1_id}
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?q=Alpine").json()["photos"]
        } == {photo1_id}
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?tag=sunrise").json()["photos"]
        } == {photo1_id}

        # 4. Chronological Timeline buckets
        timeline = client.get("/bilder/api/timeline").json()
        assert timeline["total_photos"] == 4
        assert timeline["undated_count"] == 1
        assert timeline["years"] == [
            {"year": "2024", "count": 2, "months": [{"month": "05", "count": 2}]},
            {"year": "2023", "count": 1, "months": [{"month": "11", "count": 1}]},
        ]

        # 5. Tags & People management + search filtering
        assert (
            client.post(
                f"/bilder/api/photos/{photo4_id}/tags", json={"name": "favorites"}
            ).status_code
            == 200
        )
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?tag=favorites").json()["photos"]
        } == {photo4_id}

        assert (
            client.post(
                f"/bilder/api/photos/{photo4_id}/people", json={"name": "Alice"}
            ).status_code
            == 200
        )
        people_list = client.get("/bilder/api/people").json()["people"]
        assert len(people_list) == 1
        assert people_list[0]["name"] == "Alice"
        assert people_list[0]["photo_count"] == 1

        assert {
            p["id"]
            for p in client.get("/bilder/api/search?person=alice").json()["photos"]
        } == {photo4_id}
        assert {
            p["id"]
            for p in client.get("/bilder/api/search?q=Alice").json()["photos"]
        } == {photo4_id}

        # Remove tag & person
        assert (
            client.delete(
                f"/bilder/api/photos/{photo4_id}/tags/favorites"
            ).json()["removed"]
            is True
        )
        assert (
            client.delete(
                f"/bilder/api/photos/{photo4_id}/people/Alice"
            ).json()["removed"]
            is True
        )
        assert client.get("/bilder/api/search?person=Alice").json()["total"] == 0

        # 6. Virtual Collections CRUD + membership (files on disk stay untouched)
        created = client.post(
            "/bilder/api/collections",
            json={"name": "Spring Highlights", "description": "Best shots from May"},
        )
        assert created.status_code == 200
        col_id = created.json()["id"]

        # Duplicate collection name rejected with 400
        dup_col = client.post(
            "/bilder/api/collections", json={"name": "Spring Highlights"}
        )
        assert dup_col.status_code == 400

        # Add logical Photos to virtual collection
        add_resp = client.post(
            f"/bilder/api/collections/{col_id}/photos",
            json={"photo_ids": [photo1_id, photo4_id]},
        )
        assert add_resp.status_code == 200
        assert add_resp.json()["added_count"] == 2

        # Filter search by collection_id
        col_search = client.get(
            f"/bilder/api/search?collection_id={col_id}"
        ).json()
        assert {p["id"] for p in col_search["photos"]} == {photo1_id, photo4_id}

        # Rename collection
        renamed = client.put(
            f"/bilder/api/collections/{col_id}",
            json={"name": "May Favorites"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "May Favorites"
        assert renamed.json()["photo_count"] == 2

        # Remove one photo from collection -> original file remains on disk
        rm_resp = client.delete(
            f"/bilder/api/collections/{col_id}/photos/{photo4_id}"
        )
        assert rm_resp.status_code == 200
        assert rm_resp.json()["removed"] is True
        assert (ext_dir / "portrait.jpg").exists()

        # Delete virtual collection -> logical photos & files remain completely untouched
        del_col = client.delete(f"/bilder/api/collections/{col_id}")
        assert del_col.status_code == 200
        assert client.get("/bilder/api/collections").json()["collections"] == []
        assert (nas_dir / "DSC_0001.jpg").read_bytes() == jpg1_bytes

        # 7. Safe Read-Only Image Preview endpoint
        # RAW+JPEG photo prefers JPEG companion and returns 200 image/jpeg
        p1_prev = client.get(f"/bilder/api/photos/{photo1_id}/preview")
        assert p1_prev.status_code == 200
        assert p1_prev.headers["content-type"].startswith("image/jpeg")
        assert p1_prev.content == jpg1_bytes

        # PNG photo returns 200 image/png
        p2_prev = client.get(f"/bilder/api/photos/{photo2_id}/preview")
        assert p2_prev.status_code == 200
        assert p2_prev.headers["content-type"].startswith("image/png")

        # RAW-only photo without JPEG companion returns 415 Unsupported Media Type
        p3_prev = client.get(f"/bilder/api/photos/{photo3_id}/preview")
        assert p3_prev.status_code == 415

        # Nonexistent photo returns 404
        missing_prev = client.get("/bilder/api/photos/999999/preview")
        assert missing_prev.status_code == 404
