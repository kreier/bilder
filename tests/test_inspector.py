"""Tests for the Phase 2B read-only Data Inspector query layer and FastAPI endpoints."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from bilder.api.app import create_app
from bilder.inspector import connect_readonly
from bilder.synthetic import generate_synthetic_catalog


def test_inspector_readonly_connection_blocks_writes(tmp_path):
    catalog_path = tmp_path / "catalog.db"
    generate_synthetic_catalog(catalog_path)

    conn = connect_readonly(catalog_path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO photo (status) VALUES ('active')")
    finally:
        conn.close()


def test_inspector_defaults_to_clean_empty_catalog_and_opt_in_synthetic(tmp_path):
    phase1_db = tmp_path / "bilder.db"
    synth_db = tmp_path / "synthetic.db"

    app = create_app(
        database_path=phase1_db,
        base_path="/bilder",
        static_dir=tmp_path / "none",
        synthetic_database_path=synth_db,
    )

    with TestClient(app) as client:
        meta_resp = client.get("/bilder/api/inspector/meta")
        assert meta_resp.status_code == 200
        meta = meta_resp.json()
        assert meta["read_only"] is True
        assert meta["default_dataset"] == "catalog"

        # Default auto opens the clean, empty live Phase 2 catalogue (no fake synthetic data)
        empty_dash = client.get("/bilder/api/inspector/dashboard").json()
        assert empty_dash["dataset"] == "catalog"
        assert empty_dash["counts"]["photos"]["total"] == 0
        assert empty_dash["counts"]["files"]["total"] == 0
        assert empty_dash["counts"]["scan_runs"]["total"] == 0
        assert empty_dash["latest_scan_run"] is None

        # Synthetic 11-scenario fixture remains explicitly opt-in via dataset=synthetic
        dash_resp = client.get("/bilder/api/inspector/dashboard?dataset=synthetic")
        assert dash_resp.status_code == 200
        dash = dash_resp.json()
        assert dash["dataset"] == "synthetic"
        assert dash["counts"]["photos"]["total"] == 15
        assert dash["counts"]["photos"]["missing"] == 1
        assert dash["counts"]["files"]["total"] == 17
        assert dash["counts"]["file_versions"] == 18
        assert dash["counts"]["photo_derivations"] == 3
        assert dash["counts"]["findings"]["total"] == 2
        assert dash["counts"]["scan_roots"] == 2
        assert dash["counts"]["scan_runs"]["total"] == 4
        assert dash["highlights"]["hash_conflicts"] == 1
        assert dash["highlights"]["duplicate_hashes"] == 1
        assert dash["highlights"]["failed_scan_runs"] == 1
        assert dash["highlights"]["multi_version_files"] == 1
        assert len(dash["recent_events"]) > 0


def test_inspector_validates_all_11_scenarios_via_api(tmp_path):
    phase1_db = tmp_path / "bilder.db"
    catalog_db = tmp_path / "phase2_catalog.db"
    ids = generate_synthetic_catalog(catalog_db)
    sc = ids["scenarios"]

    app = create_app(
        database_path=phase1_db,
        catalog_database_path=catalog_db,
        base_path="/bilder",
        static_dir=tmp_path / "none",
        synthetic_database_path=tmp_path / "synth.db",
    )

    with TestClient(app) as client:
        # Configured catalog becomes default dataset
        meta = client.get("/bilder/api/inspector/meta").json()
        assert meta["default_dataset"] == "catalog"

        # Scenario 1: Standard photograph
        s1_photo = client.get(
            f"/bilder/api/inspector/photos/{sc['1_standard']['photo_id']}"
        ).json()
        assert s1_photo["dataset"] == "catalog"
        assert s1_photo["photo"]["status"] == "active"
        assert len(s1_photo["files"]) == 1
        assert s1_photo["files"][0]["rel_path"] == "2024/05/img_001.jpg"

        # Scenario 2: Physical duplicates (1 Photo, 2 Files, shared SHA-256)
        s2_photo = client.get(
            f"/bilder/api/inspector/photos/{sc['2_duplicates']['photo_id']}"
        ).json()
        assert len(s2_photo["files"]) == 2
        assert s2_photo["hash_conflicts"] == []
        s2_ver = client.get(
            f"/bilder/api/inspector/file-versions/{sc['2_duplicates']['version_ids'][0]}"
        ).json()
        assert s2_ver["has_cross_photo_conflict"] is False
        assert len(s2_ver["same_sha256_versions"]) == 2

        # Scenario 3: RAW + JPEG companion under 1 Photo
        s3_photo = client.get(
            f"/bilder/api/inspector/photos/{sc['3_raw_jpeg']['photo_id']}"
        ).json()
        filenames = sorted(f["filename"] for f in s3_photo["files"])
        assert filenames == ["DSC_0100.JPG", "DSC_0100.NEF"]
        s3_file = client.get(
            f"/bilder/api/inspector/files/{sc['3_raw_jpeg']['raw_file_id']}"
        ).json()
        assert len(s3_file["sibling_files"]) == 1
        assert s3_file["sibling_files"][0]["filename"] == "DSC_0100.JPG"

        # Scenario 4: In-place file modification (v1 historical + v2 current with size delta)
        s4_file = client.get(
            f"/bilder/api/inspector/files/{sc['4_in_place_edit']['file_id']}"
        ).json()
        assert len(s4_file["versions"]) == 2
        assert s4_file["versions"][0]["is_current"] is True
        assert s4_file["versions"][0]["version_number"] == 2
        assert s4_file["versions"][0]["size_delta_bytes"] == 12_400
        assert s4_file["versions"][1]["is_current"] is False

        # Scenario 5: Move / Rename preserves file_id and exposes move event
        s5_file = client.get(
            f"/bilder/api/inspector/files/{sc['5_move_rename']['file_id']}"
        ).json()
        assert s5_file["file"]["rel_path"] == "2024/sorted/family.jpg"
        move_events = [e for e in s5_file["events"] if e["event_type"] == "file_moved"]
        assert len(move_events) == 1
        assert move_events[0]["details"]["old_path"] == "inbox/photo_temp.jpg"

        # Scenario 6: Missing file & missing photo retained with explanation
        missing_photos = client.get("/bilder/api/inspector/photos?status=missing").json()
        assert missing_photos["total"] == 1
        assert missing_photos["photos"][0]["id"] == sc["6_missing"]["photo_id"]
        s6_photo = client.get(
            f"/bilder/api/inspector/photos/{sc['6_missing']['photo_id']}"
        ).json()
        assert s6_photo["photo"]["status"] == "missing"
        assert any("missing" in note.lower() for note in s6_photo["summary_notes"])

        # Scenario 7: Finding promoted to File with bidirectional provenance
        s7_finding = client.get(
            f"/bilder/api/inspector/findings/{sc['7_finding_promoted']['promoted_finding_id']}"
        ).json()
        assert s7_finding["finding"]["state"] == "classified"
        assert s7_finding["promoted_file"]["id"] == sc["7_finding_promoted"]["file_id"]
        s7_file = client.get(
            f"/bilder/api/inspector/files/{sc['7_finding_promoted']['file_id']}"
        ).json()
        assert (
            s7_file["promoted_from_finding"]["id"]
            == sc["7_finding_promoted"]["promoted_finding_id"]
        )

        # Scenario 8: Derived Photo (Crop) bidirectional navigation
        s8_src = client.get(
            f"/bilder/api/inspector/photos/{sc['8_derived_crop']['source_photo_id']}"
        ).json()
        assert len(s8_src["derivations"]["derivatives"]) == 1
        assert (
            s8_src["derivations"]["derivatives"][0]["photo_id"]
            == sc["8_derived_crop"]["derived_photo_id"]
        )
        s8_der = client.get(
            f"/bilder/api/inspector/photos/{sc['8_derived_crop']['derived_photo_id']}"
        ).json()
        assert len(s8_der["derivations"]["sources"]) == 1
        assert s8_der["derivations"]["sources"][0]["derivation_type"] == "crop"

        # Scenario 9: Multi-parent Composite Derivation
        s9_comp = client.get(
            f"/bilder/api/inspector/photos/{sc['9_composite']['composite_photo_id']}"
        ).json()
        parent_ids = sorted(s["photo_id"] for s in s9_comp["derivations"]["sources"])
        assert parent_ids == sorted(sc["9_composite"]["source_photo_ids"])

        # Scenario 10: Unavailable root -> failed ScanRun, existing file remains present
        s10_run = client.get(
            f"/bilder/api/inspector/scan-runs/{sc['10_unavailable_root']['failed_run_id']}"
        ).json()
        assert s10_run["scan_run"]["status"] == "failed"
        assert "root_unavailable" in s10_run["event_counts_by_type"]
        s10_root = client.get(
            f"/bilder/api/inspector/scan-roots/{sc['10_unavailable_root']['scan_root_id']}"
        ).json()
        assert s10_root["counts"]["files"]["present"] == 1
        assert s10_root["counts"]["files"]["missing"] == 0

        # Scenario 11: Hash conflict across distinct Photos surfaced without merging
        s11_photo_a = client.get(
            f"/bilder/api/inspector/photos/{sc['11_hash_conflict']['photo_ids'][0]}"
        ).json()
        assert len(s11_photo_a["hash_conflicts"]) == 1
        assert (
            s11_photo_a["hash_conflicts"][0]["photo_id"]
            == sc["11_hash_conflict"]["photo_ids"][1]
        )
        assert any(e["event_type"] == "hash_conflict" for e in s11_photo_a["events"])

        # Events filtering & Configuration snapshots
        conflict_events = client.get(
            "/bilder/api/inspector/events?event_type=hash_conflict"
        ).json()
        assert conflict_events["total"] == 1

        cfg = client.get("/bilder/api/inspector/configuration").json()
        assert len(cfg["scan_roots"]) == 2
        assert len(cfg["historical_snapshots"]) == 2

        # List filters & error responses
        dup_versions = client.get(
            "/bilder/api/inspector/file-versions?duplicates_only=true"
        ).json()
        assert dup_versions["total"] == 4  # 2 duplicate copies + 2 conflict files

        assert client.get("/bilder/api/inspector/photos/999999").status_code == 404
        assert client.get("/bilder/api/inspector/files/999999").status_code == 404
        assert client.get("/bilder/api/inspector/photos?status=bogus").status_code == 400
        assert client.get("/bilder/api/inspector/dashboard?dataset=bogus").status_code == 400
