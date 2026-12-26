"""Phase 2 relational SQLite catalogue layer (ADR 0001).

Implements the frozen Phase 2A conceptual data model:
- Photo (opaque logical identity)
- File (tracked physical filesystem entry belonging to one Photo)
- FileVersion (observed byte-level state with SHA-256 hash)
- PhotoDerivation (directional provenance graph between logical Photos)
- ScanRoot (configured filesystem target with reproducible config)
- ScanRun (individual scanner execution with config snapshot and hash)
- Finding (unclassified or candidate filesystem object)
- ScanEvent (append-only audit stream)
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PHASE2_TABLES = (
    "photo",
    "scan_root",
    "file",
    "file_version",
    "photo_derivation",
    "scan_run",
    "finding",
    "scan_event",
)

PHASE3_TABLES = (
    "metadata_observation",
    "photo_metadata",
)

PHASE4_TABLES = (
    "scan_root_role",
    "preservation_operation",
    "quarantine_item",
    "deleted_content_fingerprint",
)

PHASE5_TABLES = (
    "collection",
    "collection_photo",
    "tag",
    "photo_tag",
    "person",
    "photo_person",
)

PHASE6_TABLES = (
    "photo_visual_signature",
    "analysis_cluster",
    "analysis_cluster_member",
    "analysis_proposal",
)

VALID_PHOTO_STATUSES = frozenset({"active", "missing", "quarantined"})
VALID_FILE_STATES = frozenset({"present", "missing", "excluded"})
VALID_SCAN_RUN_STATUSES = frozenset(
    {"running", "completed", "failed", "cancelled", "partial"}
)
VALID_FINDING_STATES = frozenset({"current", "missing", "classified"})
VALID_METADATA_SOURCES = frozenset(
    {"manual", "xmp", "exif", "external", "filesystem", "inferred"}
)
VALID_SCAN_ROOT_ROLES = frozenset({"canonical", "external"})
VALID_PRESERVATION_OP_TYPES = frozenset(
    {"preserve_to_nas", "quarantine_file", "restore_file", "mark_deleted"}
)
VALID_PRESERVATION_OP_STATUSES = frozenset(
    {"recommended", "approved", "rejected", "executed", "verified", "failed", "cancelled"}
)
VALID_QUARANTINE_STATES = frozenset({"quarantined", "restored", "purged"})
VALID_ANALYSIS_CLUSTER_TYPES = frozenset({"visual_similarity", "burst", "event"})
VALID_ANALYSIS_PROPOSAL_TYPES = frozenset(
    {
        "visual_duplicate",
        "metadata_date_from_filename",
        "metadata_conflict_resolution",
        "collection_suggestion",
        "person_tag_suggestion",
    }
)
VALID_ANALYSIS_PROPOSAL_STATUSES = frozenset(
    {"pending", "accepted", "dismissed", "superseded"}
)


PHASE2_SCHEMA = """
PRAGMA foreign_keys = ON;

-- 1. Logical Photo
CREATE TABLE IF NOT EXISTS photo (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    status          TEXT NOT NULL DEFAULT 'active',
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CHECK (status IN ('active', 'missing', 'quarantined'))
);

-- 2. ScanRoot (configured filesystem target)
CREATE TABLE IF NOT EXISTS scan_root (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    path            TEXT NOT NULL UNIQUE,
    label           TEXT,
    is_active       INTEGER NOT NULL DEFAULT 1,
    config_json     TEXT,
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    retired_at      TEXT,

    CHECK (is_active IN (0, 1))
);

-- 3. Physical File (tracked filesystem entity belonging to one Photo)
CREATE TABLE IF NOT EXISTS file (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id        INTEGER NOT NULL,
    scan_root_id    INTEGER NOT NULL,
    rel_path        TEXT NOT NULL,
    filename        TEXT NOT NULL,
    state           TEXT NOT NULL DEFAULT 'present',
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (scan_root_id) REFERENCES scan_root(id) ON DELETE RESTRICT,
    UNIQUE(scan_root_id, rel_path),
    CHECK (state IN ('present', 'missing', 'excluded'))
);

-- 4. FileVersion (an observed byte state for a File)
CREATE TABLE IF NOT EXISTS file_version (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id             INTEGER NOT NULL,
    sha256              TEXT NOT NULL,
    size_bytes          INTEGER NOT NULL,
    filesystem_mtime    TEXT NOT NULL,
    observed_at         TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (file_id) REFERENCES file(id) ON DELETE RESTRICT,
    CHECK (size_bytes >= 0)
);

-- 5. Photo Derivation (provenance graph between logical Photos)
CREATE TABLE IF NOT EXISTS photo_derivation (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    derived_photo_id    INTEGER NOT NULL,
    source_photo_id     INTEGER NOT NULL,
    derivation_type     TEXT NOT NULL,
    evidence_json       TEXT,
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (derived_photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (source_photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    UNIQUE(derived_photo_id, source_photo_id, derivation_type),
    CHECK (derived_photo_id != source_photo_id)
);

-- 6. ScanRun (individual scanner execution)
CREATE TABLE IF NOT EXISTS scan_run (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_root_id        INTEGER NOT NULL,
    status              TEXT NOT NULL,
    scanner_version     TEXT NOT NULL,
    config_snapshot     TEXT NOT NULL,
    config_hash         TEXT NOT NULL,
    started_at          TEXT NOT NULL,
    completed_at        TEXT,
    summary_json        TEXT,

    FOREIGN KEY (scan_root_id) REFERENCES scan_root(id) ON DELETE RESTRICT,
    CHECK (status IN ('running', 'completed', 'failed', 'cancelled', 'partial'))
);

-- 7. Finding (unclassified or candidate filesystem object)
CREATE TABLE IF NOT EXISTS finding (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_run_id         INTEGER NOT NULL,
    scan_root_id        INTEGER NOT NULL,
    rel_path            TEXT NOT NULL,
    filename            TEXT NOT NULL,
    state               TEXT NOT NULL DEFAULT 'current',
    classification      TEXT,
    classified_file_id  INTEGER,
    evidence_json       TEXT,
    discovered_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (scan_run_id) REFERENCES scan_run(id) ON DELETE RESTRICT,
    FOREIGN KEY (scan_root_id) REFERENCES scan_root(id) ON DELETE RESTRICT,
    FOREIGN KEY (classified_file_id) REFERENCES file(id) ON DELETE RESTRICT,
    CHECK (state IN ('current', 'missing', 'classified'))
);

-- 8. ScanEvent (append-only audit log)
CREATE TABLE IF NOT EXISTS scan_event (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_run_id         INTEGER NOT NULL,
    event_type          TEXT NOT NULL,
    entity_type         TEXT,
    entity_id           INTEGER,
    rel_path            TEXT,
    occurred_at         TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    details_json        TEXT,

    FOREIGN KEY (scan_run_id) REFERENCES scan_run(id) ON DELETE RESTRICT
);

-- 9. MetadataObservation (immutable metadata facts with provenance — ADR 0002)
CREATE TABLE IF NOT EXISTS metadata_observation (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id            INTEGER NOT NULL,
    file_id             INTEGER,
    file_version_id     INTEGER,
    scan_run_id         INTEGER,
    source_type         TEXT NOT NULL,
    field_name          TEXT NOT NULL,
    value_text          TEXT NOT NULL,
    value_json          TEXT,
    confidence          REAL NOT NULL DEFAULT 1.0,
    extractor_version   TEXT NOT NULL,
    evidence_json       TEXT,
    observed_at         TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    superseded_at       TEXT,

    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (file_id) REFERENCES file(id) ON DELETE RESTRICT,
    FOREIGN KEY (file_version_id) REFERENCES file_version(id) ON DELETE RESTRICT,
    FOREIGN KEY (scan_run_id) REFERENCES scan_run(id) ON DELETE RESTRICT,
    CHECK (source_type IN ('manual', 'xmp', 'exif', 'external', 'filesystem', 'inferred')),
    CHECK (confidence >= 0.0 AND confidence <= 1.0)
);

-- 10. PhotoMetadata (materialized canonical metadata & provenance per Photo — ADR 0002)
CREATE TABLE IF NOT EXISTS photo_metadata (
    photo_id            INTEGER PRIMARY KEY,
    captured_at         TEXT,
    width               INTEGER,
    height              INTEGER,
    orientation         INTEGER,
    camera_make         TEXT,
    camera_model        TEXT,
    lens_model          TEXT,
    focal_length_mm     REAL,
    aperture_fnumber    REAL,
    exposure_time       TEXT,
    iso                 INTEGER,
    gps_latitude        REAL,
    gps_longitude       REAL,
    gps_altitude_m      REAL,
    title               TEXT,
    description         TEXT,
    rating              INTEGER,
    keywords_json       TEXT,
    has_gps             INTEGER NOT NULL DEFAULT 0,
    has_conflicts       INTEGER NOT NULL DEFAULT 0,
    provenance_json     TEXT,
    reconciled_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    CHECK (has_gps IN (0, 1)),
    CHECK (has_conflicts IN (0, 1))
);

-- 11. ScanRootRole (canonical NAS archive vs. external source — ADR 0003)
CREATE TABLE IF NOT EXISTS scan_root_role (
    scan_root_id        INTEGER PRIMARY KEY,
    role                TEXT NOT NULL DEFAULT 'canonical',
    quarantine_path     TEXT,
    updated_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (scan_root_id) REFERENCES scan_root(id) ON DELETE RESTRICT,
    CHECK (role IN ('canonical', 'external'))
);

-- 12. PreservationOperation (approval-gated storage operation ledger — ADR 0003)
CREATE TABLE IF NOT EXISTS preservation_operation (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_type      TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'recommended',
    photo_id            INTEGER NOT NULL,
    file_id             INTEGER,
    source_path         TEXT,
    target_path         TEXT,
    sha256_before       TEXT,
    sha256_after        TEXT,
    reason              TEXT NOT NULL,
    dry_run             INTEGER NOT NULL DEFAULT 1,
    approved_by         TEXT,
    approved_at         TEXT,
    executed_at         TEXT,
    verified_at         TEXT,
    details_json        TEXT,
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (file_id) REFERENCES file(id) ON DELETE RESTRICT,
    CHECK (operation_type IN ('preserve_to_nas', 'quarantine_file', 'restore_file', 'mark_deleted')),
    CHECK (status IN ('recommended', 'approved', 'rejected', 'executed', 'verified', 'failed', 'cancelled')),
    CHECK (dry_run IN (0, 1))
);

-- 13. QuarantineItem (reversible quarantine inventory — ADR 0003)
CREATE TABLE IF NOT EXISTS quarantine_item (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id            INTEGER NOT NULL,
    file_id             INTEGER NOT NULL,
    operation_id        INTEGER NOT NULL,
    original_root_id    INTEGER NOT NULL,
    original_rel_path   TEXT NOT NULL,
    quarantine_path     TEXT NOT NULL,
    sha256              TEXT NOT NULL,
    size_bytes          INTEGER NOT NULL,
    state               TEXT NOT NULL DEFAULT 'quarantined',
    quarantined_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    restored_at         TEXT,
    purged_at           TEXT,
    notes               TEXT,

    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (file_id) REFERENCES file(id) ON DELETE RESTRICT,
    FOREIGN KEY (operation_id) REFERENCES preservation_operation(id) ON DELETE RESTRICT,
    FOREIGN KEY (original_root_id) REFERENCES scan_root(id) ON DELETE RESTRICT,
    CHECK (size_bytes >= 0),
    CHECK (state IN ('quarantined', 'restored', 'purged'))
);

-- 14. DeletedContentFingerprint (previously-deleted detection memory — ADR 0003)
CREATE TABLE IF NOT EXISTS deleted_content_fingerprint (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id            INTEGER NOT NULL,
    sha256              TEXT NOT NULL,
    operation_id        INTEGER,
    reason              TEXT,
    deleted_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (operation_id) REFERENCES preservation_operation(id) ON DELETE RESTRICT,
    UNIQUE(photo_id, sha256)
);

-- 15. Collection (virtual albums grouping logical Photos — ADR 0004)
CREATE TABLE IF NOT EXISTS collection (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT NOT NULL UNIQUE,
    description         TEXT,
    cover_photo_id      INTEGER,
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (cover_photo_id) REFERENCES photo(id) ON DELETE SET NULL
);

-- 16. CollectionPhoto (many-to-many membership — ADR 0004)
CREATE TABLE IF NOT EXISTS collection_photo (
    collection_id       INTEGER NOT NULL,
    photo_id            INTEGER NOT NULL,
    added_at            TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (collection_id, photo_id),
    FOREIGN KEY (collection_id) REFERENCES collection(id) ON DELETE CASCADE,
    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT
);

-- 17. Tag (structured tags — ADR 0004)
CREATE TABLE IF NOT EXISTS tag (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT NOT NULL UNIQUE,
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 18. PhotoTag (many-to-many tags on logical Photos — ADR 0004)
CREATE TABLE IF NOT EXISTS photo_tag (
    photo_id            INTEGER NOT NULL,
    tag_id              INTEGER NOT NULL,
    source              TEXT NOT NULL DEFAULT 'manual',
    added_at            TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (photo_id, tag_id),
    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (tag_id) REFERENCES tag(id) ON DELETE CASCADE
);

-- 19. Person (people directory — ADR 0004)
CREATE TABLE IF NOT EXISTS person (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT NOT NULL UNIQUE,
    notes               TEXT,
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 20. PhotoPerson (many-to-many people on logical Photos — ADR 0004)
CREATE TABLE IF NOT EXISTS photo_person (
    photo_id            INTEGER NOT NULL,
    person_id           INTEGER NOT NULL,
    source              TEXT NOT NULL DEFAULT 'manual',
    added_at            TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (photo_id, person_id),
    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (person_id) REFERENCES person(id) ON DELETE CASCADE
);

-- 21. PhotoVisualSignature (perceptual hashes & color signature — ADR 0005)
CREATE TABLE IF NOT EXISTS photo_visual_signature (
    photo_id            INTEGER PRIMARY KEY,
    file_id             INTEGER NOT NULL,
    file_version_id     INTEGER NOT NULL,
    phash_64            TEXT NOT NULL,
    dhash_64            TEXT NOT NULL,
    ahash_64            TEXT NOT NULL,
    color_hist_json     TEXT,
    decoder             TEXT NOT NULL,
    analyzer_version    TEXT NOT NULL,
    computed_at         TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (file_id) REFERENCES file(id) ON DELETE RESTRICT,
    FOREIGN KEY (file_version_id) REFERENCES file_version(id) ON DELETE RESTRICT
);

-- 22. AnalysisCluster (visual similarity, burst, and event clusters — ADR 0005)
CREATE TABLE IF NOT EXISTS analysis_cluster (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    cluster_type            TEXT NOT NULL,
    label                   TEXT NOT NULL,
    summary                 TEXT,
    representative_photo_id INTEGER,
    avg_similarity          REAL,
    started_at              TEXT,
    ended_at                TEXT,
    evidence_json           TEXT,
    analyzer_version        TEXT NOT NULL,
    created_at              TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (representative_photo_id) REFERENCES photo(id) ON DELETE SET NULL,
    CHECK (cluster_type IN ('visual_similarity', 'burst', 'event'))
);

-- 23. AnalysisClusterMember (logical Photos belonging to a cluster — ADR 0005)
CREATE TABLE IF NOT EXISTS analysis_cluster_member (
    cluster_id          INTEGER NOT NULL,
    photo_id            INTEGER NOT NULL,
    distance            INTEGER,
    similarity          REAL,

    PRIMARY KEY (cluster_id, photo_id),
    FOREIGN KEY (cluster_id) REFERENCES analysis_cluster(id) ON DELETE CASCADE,
    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT
);

-- 24. AnalysisProposal (non-authoritative AI/probabilistic proposals — ADR 0005)
CREATE TABLE IF NOT EXISTS analysis_proposal (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_type       TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'pending',
    dedupe_key          TEXT NOT NULL UNIQUE,
    photo_id            INTEGER NOT NULL,
    related_photo_id    INTEGER,
    cluster_id          INTEGER,
    confidence          REAL NOT NULL DEFAULT 0.5,
    title               TEXT NOT NULL,
    reason              TEXT NOT NULL,
    payload_json        TEXT NOT NULL,
    analyzer_version    TEXT NOT NULL,
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    decided_at          TEXT,
    decided_by          TEXT,

    FOREIGN KEY (photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (related_photo_id) REFERENCES photo(id) ON DELETE RESTRICT,
    FOREIGN KEY (cluster_id) REFERENCES analysis_cluster(id) ON DELETE SET NULL,
    CHECK (proposal_type IN (
        'visual_duplicate',
        'metadata_date_from_filename',
        'metadata_conflict_resolution',
        'collection_suggestion',
        'person_tag_suggestion'
    )),
    CHECK (status IN ('pending', 'accepted', 'dismissed', 'superseded')),
    CHECK (confidence >= 0.0 AND confidence <= 1.0)
);

-- Indexes for efficient Inspector, Scanner, Metadata, Preservation, and Search navigation
CREATE INDEX IF NOT EXISTS idx_file_photo ON file(photo_id);
CREATE INDEX IF NOT EXISTS idx_file_root ON file(scan_root_id);
CREATE INDEX IF NOT EXISTS idx_file_version_file ON file_version(file_id);
CREATE INDEX IF NOT EXISTS idx_file_version_sha256 ON file_version(sha256);
CREATE INDEX IF NOT EXISTS idx_photo_derivation_derived ON photo_derivation(derived_photo_id);
CREATE INDEX IF NOT EXISTS idx_photo_derivation_source ON photo_derivation(source_photo_id);
CREATE INDEX IF NOT EXISTS idx_scan_run_root ON scan_run(scan_root_id);
CREATE INDEX IF NOT EXISTS idx_finding_root ON finding(scan_root_id);
CREATE INDEX IF NOT EXISTS idx_finding_run ON finding(scan_run_id);
CREATE INDEX IF NOT EXISTS idx_scan_event_run ON scan_event(scan_run_id);
CREATE INDEX IF NOT EXISTS idx_scan_event_type ON scan_event(event_type);
CREATE INDEX IF NOT EXISTS idx_metadata_obs_photo ON metadata_observation(photo_id);
CREATE INDEX IF NOT EXISTS idx_metadata_obs_file_version ON metadata_observation(file_version_id);
CREATE INDEX IF NOT EXISTS idx_metadata_obs_field ON metadata_observation(field_name);
CREATE INDEX IF NOT EXISTS idx_metadata_obs_source ON metadata_observation(source_type);
CREATE INDEX IF NOT EXISTS idx_photo_metadata_captured ON photo_metadata(captured_at);
CREATE INDEX IF NOT EXISTS idx_photo_metadata_camera ON photo_metadata(camera_make, camera_model);
CREATE INDEX IF NOT EXISTS idx_pres_op_status ON preservation_operation(status);
CREATE INDEX IF NOT EXISTS idx_pres_op_photo ON preservation_operation(photo_id);
CREATE INDEX IF NOT EXISTS idx_quarantine_state ON quarantine_item(state);
CREATE INDEX IF NOT EXISTS idx_quarantine_photo ON quarantine_item(photo_id);
CREATE INDEX IF NOT EXISTS idx_deleted_fp_sha256 ON deleted_content_fingerprint(sha256);
CREATE INDEX IF NOT EXISTS idx_collection_photo_photo ON collection_photo(photo_id);
CREATE INDEX IF NOT EXISTS idx_photo_tag_tag ON photo_tag(tag_id);
CREATE INDEX IF NOT EXISTS idx_photo_person_person ON photo_person(person_id);
CREATE INDEX IF NOT EXISTS idx_visual_sig_phash ON photo_visual_signature(phash_64);
CREATE INDEX IF NOT EXISTS idx_analysis_cluster_type ON analysis_cluster(cluster_type);
CREATE INDEX IF NOT EXISTS idx_analysis_cluster_member_photo ON analysis_cluster_member(photo_id);
CREATE INDEX IF NOT EXISTS idx_analysis_proposal_status ON analysis_proposal(status);
CREATE INDEX IF NOT EXISTS idx_analysis_proposal_type ON analysis_proposal(proposal_type);
CREATE INDEX IF NOT EXISTS idx_analysis_proposal_photo ON analysis_proposal(photo_id);
"""


def utc_now() -> str:
    """Return current UTC timestamp in ISO-8601 format."""

    return datetime.now(timezone.utc).isoformat()


def canonical_config_json(config: dict[str, Any]) -> str:
    """Serialize configuration deterministically for hashing and snapshots."""

    return json.dumps(config, sort_keys=True, separators=(",", ":"))


def compute_config_hash(config: dict[str, Any] | str) -> str:
    """Calculate the SHA-256 hash of a canonical configuration snapshot."""

    serialized = (
        config if isinstance(config, str) else canonical_config_json(config)
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _serialize_optional_json(payload: dict[str, Any] | str | None) -> str | None:
    if payload is None:
        return None
    if isinstance(payload, str):
        return payload
    return json.dumps(payload, sort_keys=True)


def connect_catalog(database_path: str | Path) -> sqlite3.Connection:
    """Open a Phase 2 Bilder SQLite catalogue connection with WAL concurrency."""

    raw = str(database_path)
    if raw != ":memory:":
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=15.0)
    else:
        connection = sqlite3.connect(":memory:", timeout=15.0)

    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    if raw != ":memory:":
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.execute("PRAGMA temp_store = MEMORY")
        except sqlite3.OperationalError:
            # Read-only filesystem or immutable snapshot — continue safely.
            pass
    return connection


def initialize_catalog(connection: sqlite3.Connection) -> None:
    """Create the Phase 2 relational SQLite schema (ADR 0001)."""

    connection.executescript(PHASE2_SCHEMA)
    connection.commit()


def has_phase2_schema(connection: sqlite3.Connection) -> bool:
    """Return True if all Phase 2 catalogue tables exist in the database."""

    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        """
    ).fetchall()
    existing = {row["name"] for row in rows}
    return all(table in existing for table in PHASE2_TABLES)


def has_phase3_schema(connection: sqlite3.Connection) -> bool:
    """Return True if all Phase 2 and Phase 3 metadata tables exist."""

    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        """
    ).fetchall()
    existing = {row["name"] for row in rows}
    return all(table in existing for table in (*PHASE2_TABLES, *PHASE3_TABLES))


def has_phase4_schema(connection: sqlite3.Connection) -> bool:
    """Return True if all Phase 2, 3, and 4 preservation tables exist."""

    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        """
    ).fetchall()
    existing = {row["name"] for row in rows}
    return all(
        table in existing
        for table in (*PHASE2_TABLES, *PHASE3_TABLES, *PHASE4_TABLES)
    )


def has_phase5_schema(connection: sqlite3.Connection) -> bool:
    """Return True if all Phase 2–5 tables exist."""

    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        """
    ).fetchall()
    existing = {row["name"] for row in rows}
    return all(
        table in existing
        for table in (*PHASE2_TABLES, *PHASE3_TABLES, *PHASE4_TABLES, *PHASE5_TABLES)
    )


def has_phase6_schema(connection: sqlite3.Connection) -> bool:
    """Return True if all Phase 2–6 tables exist."""

    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        """
    ).fetchall()
    existing = {row["name"] for row in rows}
    return all(
        table in existing
        for table in (
            *PHASE2_TABLES,
            *PHASE3_TABLES,
            *PHASE4_TABLES,
            *PHASE5_TABLES,
            *PHASE6_TABLES,
        )
    )


def create_scan_root(
    connection: sqlite3.Connection,
    *,
    path: str,
    label: str | None = None,
    is_active: bool = True,
    config: dict[str, Any] | None = None,
    created_at: str | None = None,
    retired_at: str | None = None,
) -> int:
    """Insert a ScanRoot and return its ID."""

    timestamp = created_at or utc_now()
    config_json = (
        canonical_config_json(config) if config is not None else None
    )
    cursor = connection.execute(
        """
        INSERT INTO scan_root (
            path,
            label,
            is_active,
            config_json,
            created_at,
            retired_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            path,
            label,
            1 if is_active else 0,
            config_json,
            timestamp,
            retired_at,
        ),
    )
    connection.commit()
    return int(cursor.lastrowid)


def create_scan_run(
    connection: sqlite3.Connection,
    *,
    scan_root_id: int,
    scanner_version: str,
    config_snapshot: dict[str, Any] | str,
    status: str = "running",
    started_at: str | None = None,
    completed_at: str | None = None,
    summary: dict[str, Any] | None = None,
) -> int:
    """Insert a ScanRun with canonical configuration snapshot and hash."""

    if status not in VALID_SCAN_RUN_STATUSES:
        raise ValueError(f"Invalid scan_run status: {status}")

    snapshot_str = (
        config_snapshot
        if isinstance(config_snapshot, str)
        else canonical_config_json(config_snapshot)
    )
    config_hash = compute_config_hash(snapshot_str)
    summary_json = _serialize_optional_json(summary)

    cursor = connection.execute(
        """
        INSERT INTO scan_run (
            scan_root_id,
            status,
            scanner_version,
            config_snapshot,
            config_hash,
            started_at,
            completed_at,
            summary_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scan_root_id,
            status,
            scanner_version,
            snapshot_str,
            config_hash,
            started_at or utc_now(),
            completed_at,
            summary_json,
        ),
    )
    connection.commit()
    return int(cursor.lastrowid)


def finish_scan_run(
    connection: sqlite3.Connection,
    scan_run_id: int,
    *,
    status: str = "completed",
    completed_at: str | None = None,
    summary: dict[str, Any] | None = None,
) -> None:
    """Finalize a ScanRun with status, completion time, and optional summary."""

    if status not in VALID_SCAN_RUN_STATUSES - {"running"}:
        raise ValueError(f"Invalid terminal scan_run status: {status}")

    connection.execute(
        """
        UPDATE scan_run
        SET status = ?,
            completed_at = ?,
            summary_json = COALESCE(?, summary_json)
        WHERE id = ?
        """,
        (
            status,
            completed_at or utc_now(),
            _serialize_optional_json(summary),
            scan_run_id,
        ),
    )
    connection.commit()


def create_photo(
    connection: sqlite3.Connection,
    *,
    status: str = "active",
    created_at: str | None = None,
    updated_at: str | None = None,
    commit: bool = True,
) -> int:
    """Create a logical Photo record and return its opaque ID."""

    if status not in VALID_PHOTO_STATUSES:
        raise ValueError(f"Invalid photo status: {status}")

    created = created_at or utc_now()
    updated = updated_at or created

    cursor = connection.execute(
        """
        INSERT INTO photo (status, created_at, updated_at)
        VALUES (?, ?, ?)
        """,
        (status, created, updated),
    )
    if commit:
        connection.commit()
    return int(cursor.lastrowid)


def update_photo_status(
    connection: sqlite3.Connection,
    photo_id: int,
    status: str,
    *,
    updated_at: str | None = None,
    commit: bool = True,
) -> None:
    """Update a Photo's lifecycle status without deleting history."""

    if status not in VALID_PHOTO_STATUSES:
        raise ValueError(f"Invalid photo status: {status}")

    connection.execute(
        """
        UPDATE photo
        SET status = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (status, updated_at or utc_now(), photo_id),
    )
    if commit:
        connection.commit()


def create_file(
    connection: sqlite3.Connection,
    *,
    photo_id: int,
    scan_root_id: int,
    rel_path: str,
    filename: str | None = None,
    state: str = "present",
    created_at: str | None = None,
    updated_at: str | None = None,
    commit: bool = True,
) -> int:
    """Create a tracked physical File record linked to a logical Photo."""

    if state not in VALID_FILE_STATES:
        raise ValueError(f"Invalid file state: {state}")

    normalized_rel = rel_path.replace("\\", "/").lstrip("/")
    resolved_filename = filename or normalized_rel.rsplit("/", 1)[-1]
    created = created_at or utc_now()
    updated = updated_at or created

    cursor = connection.execute(
        """
        INSERT INTO file (
            photo_id,
            scan_root_id,
            rel_path,
            filename,
            state,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            photo_id,
            scan_root_id,
            normalized_rel,
            resolved_filename,
            state,
            created,
            updated,
        ),
    )
    if commit:
        connection.commit()
    return int(cursor.lastrowid)


def update_file_state(
    connection: sqlite3.Connection,
    file_id: int,
    state: str,
    *,
    updated_at: str | None = None,
    commit: bool = True,
) -> None:
    """Update a File's physical presence state."""

    if state not in VALID_FILE_STATES:
        raise ValueError(f"Invalid file state: {state}")

    connection.execute(
        """
        UPDATE file
        SET state = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (state, updated_at or utc_now(), file_id),
    )
    if commit:
        connection.commit()


def move_file(
    connection: sqlite3.Connection,
    file_id: int,
    *,
    new_rel_path: str,
    new_filename: str | None = None,
    updated_at: str | None = None,
    commit: bool = True,
) -> None:
    """Update a File's tracked path/filename while preserving its stable file_id."""

    normalized_rel = new_rel_path.replace("\\", "/").lstrip("/")
    resolved_filename = new_filename or normalized_rel.rsplit("/", 1)[-1]

    connection.execute(
        """
        UPDATE file
        SET rel_path = ?,
            filename = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (normalized_rel, resolved_filename, updated_at or utc_now(), file_id),
    )
    if commit:
        connection.commit()


def create_file_version(
    connection: sqlite3.Connection,
    *,
    file_id: int,
    sha256: str,
    size_bytes: int,
    filesystem_mtime: str,
    observed_at: str | None = None,
    commit: bool = True,
) -> int:
    """Record an observed byte-level FileVersion for a File."""

    if size_bytes < 0:
        raise ValueError("size_bytes must be non-negative")

    cursor = connection.execute(
        """
        INSERT INTO file_version (
            file_id,
            sha256,
            size_bytes,
            filesystem_mtime,
            observed_at
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            file_id,
            sha256,
            size_bytes,
            filesystem_mtime,
            observed_at or utc_now(),
        ),
    )
    if commit:
        connection.commit()
    return int(cursor.lastrowid)


def create_photo_derivation(
    connection: sqlite3.Connection,
    *,
    derived_photo_id: int,
    source_photo_id: int,
    derivation_type: str,
    evidence: dict[str, Any] | None = None,
    created_at: str | None = None,
) -> int:
    """Record a directional provenance derivation between logical Photos."""

    if derived_photo_id == source_photo_id:
        raise ValueError("A Photo cannot derive from itself.")

    cursor = connection.execute(
        """
        INSERT INTO photo_derivation (
            derived_photo_id,
            source_photo_id,
            derivation_type,
            evidence_json,
            created_at
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            derived_photo_id,
            source_photo_id,
            derivation_type,
            _serialize_optional_json(evidence),
            created_at or utc_now(),
        ),
    )
    connection.commit()
    return int(cursor.lastrowid)


def create_finding(
    connection: sqlite3.Connection,
    *,
    scan_run_id: int,
    scan_root_id: int,
    rel_path: str,
    filename: str | None = None,
    state: str = "current",
    classification: str | None = None,
    classified_file_id: int | None = None,
    evidence: dict[str, Any] | None = None,
    discovered_at: str | None = None,
    commit: bool = True,
) -> int:
    """Record an unclassified or candidate filesystem object."""

    if state not in VALID_FINDING_STATES:
        raise ValueError(f"Invalid finding state: {state}")

    normalized_rel = rel_path.replace("\\", "/").lstrip("/")
    resolved_filename = filename or normalized_rel.rsplit("/", 1)[-1]

    cursor = connection.execute(
        """
        INSERT INTO finding (
            scan_run_id,
            scan_root_id,
            rel_path,
            filename,
            state,
            classification,
            classified_file_id,
            evidence_json,
            discovered_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scan_run_id,
            scan_root_id,
            normalized_rel,
            resolved_filename,
            state,
            classification,
            classified_file_id,
            _serialize_optional_json(evidence),
            discovered_at or utc_now(),
        ),
    )
    if commit:
        connection.commit()
    return int(cursor.lastrowid)


def classify_finding(
    connection: sqlite3.Connection,
    finding_id: int,
    *,
    classified_file_id: int,
    classification: str = "promoted_to_file",
    evidence: dict[str, Any] | None = None,
) -> None:
    """Promote a Finding into a cataloged File while preserving provenance."""

    connection.execute(
        """
        UPDATE finding
        SET state = 'classified',
            classification = ?,
            classified_file_id = ?,
            evidence_json = COALESCE(?, evidence_json)
        WHERE id = ?
        """,
        (
            classification,
            classified_file_id,
            _serialize_optional_json(evidence),
            finding_id,
        ),
    )
    connection.commit()


def record_scan_event(
    connection: sqlite3.Connection,
    *,
    scan_run_id: int,
    event_type: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    rel_path: str | None = None,
    occurred_at: str | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = True,
) -> int:
    """Append an immutable audit event to scan_event."""

    cursor = connection.execute(
        """
        INSERT INTO scan_event (
            scan_run_id,
            event_type,
            entity_type,
            entity_id,
            rel_path,
            occurred_at,
            details_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scan_run_id,
            event_type,
            entity_type,
            entity_id,
            rel_path,
            occurred_at or utc_now(),
            _serialize_optional_json(details),
        ),
    )
    if commit:
        connection.commit()
    return int(cursor.lastrowid)


def record_metadata_observation(
    connection: sqlite3.Connection,
    *,
    photo_id: int,
    source_type: str,
    field_name: str,
    value_text: str,
    extractor_version: str,
    file_id: int | None = None,
    file_version_id: int | None = None,
    scan_run_id: int | None = None,
    value_json: Any = None,
    confidence: float = 1.0,
    evidence: dict[str, Any] | None = None,
    observed_at: str | None = None,
    superseded_at: str | None = None,
    commit: bool = True,
) -> int:
    """Insert an immutable MetadataObservation record (ADR 0002)."""

    if source_type not in VALID_METADATA_SOURCES:
        raise ValueError(f"Invalid metadata source_type: {source_type}")
    if not (0.0 <= confidence <= 1.0):
        raise ValueError(f"Invalid confidence (must be 0.0..1.0): {confidence}")

    serialized_value_json = (
        json.dumps(value_json, sort_keys=True)
        if value_json is not None and not isinstance(value_json, str)
        else value_json
    )

    cursor = connection.execute(
        """
        INSERT INTO metadata_observation (
            photo_id,
            file_id,
            file_version_id,
            scan_run_id,
            source_type,
            field_name,
            value_text,
            value_json,
            confidence,
            extractor_version,
            evidence_json,
            observed_at,
            superseded_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            photo_id,
            file_id,
            file_version_id,
            scan_run_id,
            source_type,
            field_name,
            value_text,
            serialized_value_json,
            float(confidence),
            extractor_version,
            _serialize_optional_json(evidence),
            observed_at or utc_now(),
            superseded_at,
        ),
    )
    if commit:
        connection.commit()
    return int(cursor.lastrowid)


def catalog_counts(connection: sqlite3.Connection) -> dict[str, Any]:
    """Return structured aggregate counts for the Phase 2B/3 Dashboard."""

    def grouped(table: str, column: str) -> dict[str, int]:
        rows = connection.execute(
            f"SELECT {column} AS key, COUNT(*) AS count FROM {table} GROUP BY {column}"
        ).fetchall()
        return {str(row["key"]): int(row["count"]) for row in rows}

    def total(table: str) -> int:
        row = connection.execute(
            f"SELECT COUNT(*) AS count FROM {table}"
        ).fetchone()
        return int(row["count"])

    photos_by_status = grouped("photo", "status")
    files_by_state = grouped("file", "state")
    findings_by_state = grouped("finding", "state")
    runs_by_status = grouped("scan_run", "status")

    metadata_summary = {
        "observations": 0,
        "photos_with_metadata": 0,
        "photos_with_gps": 0,
        "photos_with_conflicts": 0,
    }
    if has_phase3_schema(connection):
        metadata_summary = {
            "observations": total("metadata_observation"),
            "photos_with_metadata": total("photo_metadata"),
            "photos_with_gps": int(
                connection.execute(
                    "SELECT COUNT(*) AS count FROM photo_metadata WHERE has_gps = 1"
                ).fetchone()["count"]
            ),
            "photos_with_conflicts": int(
                connection.execute(
                    "SELECT COUNT(*) AS count FROM photo_metadata WHERE has_conflicts = 1"
                ).fetchone()["count"]
            ),
        }

    return {
        "photos": {
            "total": total("photo"),
            "active": photos_by_status.get("active", 0),
            "missing": photos_by_status.get("missing", 0),
            "quarantined": photos_by_status.get("quarantined", 0),
        },
        "files": {
            "total": total("file"),
            "present": files_by_state.get("present", 0),
            "missing": files_by_state.get("missing", 0),
            "excluded": files_by_state.get("excluded", 0),
        },
        "file_versions": total("file_version"),
        "photo_derivations": total("photo_derivation"),
        "findings": {
            "total": total("finding"),
            "current": findings_by_state.get("current", 0),
            "missing": findings_by_state.get("missing", 0),
            "classified": findings_by_state.get("classified", 0),
        },
        "scan_roots": total("scan_root"),
        "scan_runs": {
            "total": total("scan_run"),
            "completed": runs_by_status.get("completed", 0),
            "failed": runs_by_status.get("failed", 0),
            "running": runs_by_status.get("running", 0),
            "cancelled": runs_by_status.get("cancelled", 0),
            "partial": runs_by_status.get("partial", 0),
        },
        "scan_events": total("scan_event"),
        "metadata": metadata_summary,
    }
