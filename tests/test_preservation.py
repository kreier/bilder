"""Tests for Phase 4 Preservation: 6-state classification, approval gate, quarantine, restore, and deleted memory."""

from fastapi.testclient import TestClient

from bilder.api.app import create_app
from bilder.scanner_v2 import scan_catalog


def test_phase4_preservation_nas_first_quarantine_restore_and_deleted_detection(tmp_path):
    nas_dir = tmp_path / "nas_canonical"
    ext_dir = tmp_path / "external_card"
    quarantine_dir = tmp_path / "quarantine"
    nas_dir.mkdir()
    ext_dir.mkdir()

    # 1. Canonical NAS has:
    #    - one standard photo + an exact duplicate copy
    #    - one photo that will later go missing and be marked deleted
    dup_bytes = b"canonical-photo-and-duplicate-bytes"
    (nas_dir / "a_original.jpg").write_bytes(dup_bytes)
    (nas_dir / "z_duplicate_copy.jpg").write_bytes(dup_bytes)

    deleted_bytes = b"photo-user-will-mark-deleted"
    doomed = nas_dir / "doomed.jpg"
    doomed.write_bytes(deleted_bytes)

    # 2. External card has one brand-new photo not yet on the NAS
    new_ext_bytes = b"brand-new-external-photo-bytes"
    (ext_dir / "trip_new.jpg").write_bytes(new_ext_bytes)

    catalog_db = tmp_path / "catalog.db"
    scan_catalog(catalog_db, nas_dir, label="Canonical NAS")
    scan_catalog(catalog_db, ext_dir, label="SD Card")

    # Delete doomed.jpg on disk and rescan NAS -> becomes missing
    doomed.unlink()
    scan_catalog(catalog_db, nas_dir, label="Canonical NAS")

    app = create_app(
        database_path=tmp_path / "bilder.db",
        catalog_database_path=catalog_db,
        quarantine_dir=quarantine_dir,
        base_path="/bilder",
        static_dir=tmp_path / "none",
    )

    with TestClient(app) as client:
        # Mark SD Card root as 'external'
        summary0 = client.get("/bilder/api/preservation/summary").json()
        roots = {r["label"]: r["scan_root_id"] for r in summary0["scan_roots"]}
        role_resp = client.put(
            f"/bilder/api/preservation/roots/{roots['SD Card']}/role",
            json={"role": "external"},
        )
        assert role_resp.status_code == 200
        assert role_resp.json()["role"] == "external"

        # Check initial 6-state classification
        summary1 = client.get("/bilder/api/preservation/summary").json()
        assert summary1["counts"]["preserved"] == 1
        assert summary1["counts"]["new"] == 1
        assert summary1["counts"]["missing"] == 1
        assert summary1["quarantine"]["configured"] is True
        assert summary1["quarantine"]["writable"] is True

        # Analyze -> creates preserve_to_nas (for trip_new.jpg) and quarantine_file (for duplicate_copy.jpg)
        analysis = client.post("/bilder/api/preservation/analyze").json()
        assert analysis["created_count"] == 2
        assert analysis["by_type"]["preserve_to_nas"] == 1
        assert analysis["by_type"]["quarantine_file"] == 1

        ops = client.get("/bilder/api/preservation/operations").json()["operations"]
        ops_by_type = {op["operation_type"]: op for op in ops}
        preserve_op = ops_by_type["preserve_to_nas"]
        quarantine_op = ops_by_type["quarantine_file"]

        # Both full paths (kept + quarantine candidate) must be exposed and swappable
        assert quarantine_op["details"]["kept_path"].endswith("a_original.jpg")
        assert quarantine_op["source_path"].endswith("z_duplicate_copy.jpg")

        swapped = client.post(
            f"/bilder/api/preservation/operations/{quarantine_op['id']}/swap-duplicate"
        )
        assert swapped.status_code == 200
        assert swapped.json()["details"]["kept_path"].endswith("z_duplicate_copy.jpg")
        assert swapped.json()["source_path"].endswith("a_original.jpg")

        # Swap back so z_duplicate_copy.jpg is quarantined below
        swapped_back = client.post(
            f"/bilder/api/preservation/operations/{quarantine_op['id']}/swap-duplicate"
        )
        assert swapped_back.status_code == 200
        assert swapped_back.json()["source_path"].endswith("z_duplicate_copy.jpg")

        # SAFETY GATE: executing an unapproved 'recommended' operation MUST fail with 400
        unapproved_exec = client.post(
            f"/bilder/api/preservation/operations/{quarantine_op['id']}/execute",
            json={"dry_run": False, "confirm": True},
        )
        assert unapproved_exec.status_code == 400

        # Approve preserve_to_nas -> Dry Run first (does NOT write file) -> Real Execute (SHA-256 verified)
        assert (
            client.post(
                f"/bilder/api/preservation/operations/{preserve_op['id']}/approve",
                json={"approved_by": "tester"},
            ).status_code
            == 200
        )
        dry = client.post(
            f"/bilder/api/preservation/operations/{preserve_op['id']}/execute",
            json={"dry_run": True},
        ).json()
        assert dry["dry_run"] is True
        assert dry["plan"]["target_writable"] is True
        assert not (nas_dir / "preserved" / "trip_new.jpg").exists()

        # Real execution requires confirm=True
        no_confirm = client.post(
            f"/bilder/api/preservation/operations/{preserve_op['id']}/execute",
            json={"dry_run": False, "confirm": False},
        )
        assert no_confirm.status_code == 400

        real_preserve = client.post(
            f"/bilder/api/preservation/operations/{preserve_op['id']}/execute",
            json={"dry_run": False, "confirm": True},
        )
        assert real_preserve.status_code == 200
        assert real_preserve.json()["verified"] is True
        assert (nas_dir / "preserved" / "trip_new.jpg").read_bytes() == new_ext_bytes
        # External copy remains untouched
        assert (ext_dir / "trip_new.jpg").exists()

        # Approve & execute duplicate quarantine_file -> moves redundant copy into quarantine_dir with SHA-256 check
        assert (
            client.post(
                f"/bilder/api/preservation/operations/{quarantine_op['id']}/approve"
            ).status_code
            == 200
        )
        real_q = client.post(
            f"/bilder/api/preservation/operations/{quarantine_op['id']}/execute",
            json={"dry_run": False, "confirm": True},
        )
        assert real_q.status_code == 200
        assert real_q.json()["verified"] is True
        assert (nas_dir / "a_original.jpg").exists()
        assert not (nas_dir / "z_duplicate_copy.jpg").exists()

        # Quarantine inventory lists the quarantined copy -> request restore -> approve -> execute -> restored!
        q_items = client.get("/bilder/api/preservation/quarantine").json()["items"]
        assert len(q_items) == 1
        assert q_items[0]["state"] == "quarantined"

        restore_op = client.post(
            f"/bilder/api/preservation/quarantine/{q_items[0]['id']}/request-restore"
        ).json()
        assert restore_op["operation_type"] == "restore_file"
        assert restore_op["status"] == "recommended"

        assert (
            client.post(
                f"/bilder/api/preservation/operations/{restore_op['id']}/approve"
            ).status_code
            == 200
        )
        real_restore = client.post(
            f"/bilder/api/preservation/operations/{restore_op['id']}/execute",
            json={"dry_run": False, "confirm": True},
        )
        assert real_restore.status_code == 200
        assert real_restore.json()["verified"] is True
        assert (nas_dir / "z_duplicate_copy.jpg").read_bytes() == dup_bytes

        # Previously-deleted detection: mark missing doomed.jpg photo deleted, then reappear on SD Card
        missing_photos = client.get(
            "/bilder/api/preservation/photos?state=missing"
        ).json()["photos"]
        assert len(missing_photos) == 1
        doomed_photo_id = missing_photos[0]["photo_id"]

        del_op = client.post(
            "/bilder/api/preservation/operations/mark-deleted",
            json={"photo_id": doomed_photo_id, "reason": "User retired blurry shot"},
        ).json()
        assert (
            client.post(
                f"/bilder/api/preservation/operations/{del_op['id']}/approve"
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/bilder/api/preservation/operations/{del_op['id']}/execute",
                json={"dry_run": False, "confirm": True},
            ).status_code
            == 200
        )

        # Now same bytes reappear on the external SD card!
        (ext_dir / "reappeared_doomed.jpg").write_bytes(deleted_bytes)
        scan_catalog(catalog_db, ext_dir, label="SD Card")

        summary_after = client.get("/bilder/api/preservation/summary").json()
        assert summary_after["counts"]["deleted"] == 1
        assert summary_after["counts"]["previously_deleted_matches"] >= 1
        assert any(
            m["rel_path"] == "reappeared_doomed.jpg"
            for m in summary_after["previously_deleted_reappearances"]
        )

        # Analyze must NOT recommend re-importing the previously-deleted photo to the NAS
        analysis2 = client.post("/bilder/api/preservation/analyze").json()
        assert analysis2["by_type"]["preserve_to_nas"] == 0
