"""Phase 3 metadata reconciliation, provenance tracking, and reversible manual overrides.

Implements ADR 0002:
- Immutable MetadataObservation storage with deduplication per FileVersion
- Deterministic canonical PhotoMetadata reconciliation:
    manual > xmp > exif > external > filesystem
  (unaccepted 'inferred' observations are never auto-promoted)
- Conflict detection across competing non-fallback observations
- Reversible manual overrides (superseding rather than deleting history)
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .catalog import (
    has_phase3_schema,
    record_metadata_observation,
    utc_now,
)
from .metadata_extract import (
    EXTRACTOR_VERSION,
    ExtractedObservation,
    extract_file_metadata,
)

# Lower number = higher precedence
SOURCE_PRECEDENCE: dict[str, int] = {
    "manual": 0,
    "xmp": 1,
    "exif": 2,
    "external": 3,
    "filesystem": 4,
}

CANONICAL_FIELDS: tuple[str, ...] = (
    "captured_at",
    "width",
    "height",
    "orientation",
    "camera_make",
    "camera_model",
    "lens_model",
    "focal_length_mm",
    "aperture_fnumber",
    "exposure_time",
    "iso",
    "gps_latitude",
    "gps_longitude",
    "gps_altitude_m",
    "title",
    "description",
    "rating",
    "keywords",
)

MANUAL_EDITABLE_FIELDS: frozenset[str] = frozenset(
    {
        "captured_at",
        "title",
        "description",
        "rating",
        "keywords",
        "camera_make",
        "camera_model",
        "lens_model",
        "orientation",
        "gps_latitude",
        "gps_longitude",
        "gps_altitude_m",
    }
)


class MetadataError(Exception):
    """Base error for Phase 3 metadata operations."""


class MetadataNotFoundError(MetadataError):
    """Raised when a target Photo does not exist."""


class MetadataValidationError(MetadataError):
    """Raised when a manual metadata field or value is invalid."""


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _parse_float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_keywords(value_text: str, value_json: str | None) -> list[str]:
    if value_json:
        try:
            parsed = json.loads(value_json)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in value_text.split(",") if part.strip()]


def reconcile_photo_metadata(
    connection: sqlite3.Connection,
    photo_id: int,
    *,
    commit: bool = True,
) -> dict[str, Any]:
    """Deterministically reconcile active MetadataObservations into photo_metadata."""

    if not has_phase3_schema(connection):
        raise MetadataError("Phase 3 metadata tables are not initialized.")

    rows = connection.execute(
        """
        SELECT
            id,
            file_id,
            file_version_id,
            source_type,
            field_name,
            value_text,
            value_json,
            confidence,
            observed_at
        FROM metadata_observation
        WHERE photo_id = ?
          AND superseded_at IS NULL
        ORDER BY observed_at DESC, id DESC
        """,
        (photo_id,),
    ).fetchall()

    by_field: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        field_name = str(row["field_name"])
        if field_name not in CANONICAL_FIELDS:
            continue
        by_field.setdefault(field_name, []).append(row)

    resolved: dict[str, Any] = {field: None for field in CANONICAL_FIELDS}
    provenance: dict[str, Any] = {}
    any_conflict = False

    for field_name, obs_list in by_field.items():
        # Filter out unaccepted 'inferred' observations from automatic promotion
        eligible = [
            obs for obs in obs_list if str(obs["source_type"]) in SOURCE_PRECEDENCE
        ]
        if not eligible:
            continue

        # Sort deterministically by (precedence ASC, confidence DESC, observed_at DESC, id DESC)
        eligible.sort(
            key=lambda r: (
                SOURCE_PRECEDENCE[str(r["source_type"])],
                -float(r["confidence"]),
                "" if r["observed_at"] is None else str(r["observed_at"]),
                int(r["id"]),
            )
        )
        # Re-sort ties cleanly so newest observed_at / highest id wins within same tier+confidence
        best_tier = SOURCE_PRECEDENCE[str(eligible[0]["source_type"])]
        same_tier = [
            r for r in eligible if SOURCE_PRECEDENCE[str(r["source_type"])] == best_tier
        ]
        same_tier.sort(
            key=lambda r: (
                float(r["confidence"]),
                str(r["observed_at"] or ""),
                int(r["id"]),
            ),
            reverse=True,
        )
        winner = same_tier[0]

        # Conflict check: distinct values among non-fallback, non-manual observations
        authoritative_extracted = [
            r
            for r in eligible
            if str(r["source_type"]) in {"xmp", "exif", "external"}
        ]
        distinct_extracted_values = {
            str(r["value_text"]).strip() for r in authoritative_extracted
        }
        has_field_conflict = len(distinct_extracted_values) > 1
        if has_field_conflict:
            any_conflict = True

        val_text = str(winner["value_text"])
        if field_name in {"width", "height", "orientation", "iso", "rating"}:
            resolved[field_name] = _parse_int(val_text)
        elif field_name in {
            "focal_length_mm",
            "aperture_fnumber",
            "gps_latitude",
            "gps_longitude",
            "gps_altitude_m",
        }:
            resolved[field_name] = _parse_float(val_text)
        elif field_name == "keywords":
            resolved[field_name] = _parse_keywords(val_text, winner["value_json"])
        else:
            resolved[field_name] = val_text

        provenance[field_name] = {
            "observation_id": int(winner["id"]),
            "source_type": str(winner["source_type"]),
            "confidence": float(winner["confidence"]),
            "observation_count": len(obs_list),
            "distinct_extracted_values": len(distinct_extracted_values),
            "has_conflict": has_field_conflict,
        }

    has_gps = (
        1
        if resolved["gps_latitude"] is not None
        and resolved["gps_longitude"] is not None
        else 0
    )
    keywords_json = (
        json.dumps(resolved["keywords"], sort_keys=False)
        if resolved["keywords"] is not None
        else None
    )
    provenance_json = json.dumps(provenance, sort_keys=True) if provenance else None
    reconciled_at = utc_now()

    if not provenance:
        connection.execute(
            "DELETE FROM photo_metadata WHERE photo_id = ?",
            (photo_id,),
        )
    else:
        connection.execute(
            """
            INSERT INTO photo_metadata (
                photo_id,
                captured_at,
                width,
                height,
                orientation,
                camera_make,
                camera_model,
                lens_model,
                focal_length_mm,
                aperture_fnumber,
                exposure_time,
                iso,
                gps_latitude,
                gps_longitude,
                gps_altitude_m,
                title,
                description,
                rating,
                keywords_json,
                has_gps,
                has_conflicts,
                provenance_json,
                reconciled_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(photo_id) DO UPDATE SET
                captured_at = excluded.captured_at,
                width = excluded.width,
                height = excluded.height,
                orientation = excluded.orientation,
                camera_make = excluded.camera_make,
                camera_model = excluded.camera_model,
                lens_model = excluded.lens_model,
                focal_length_mm = excluded.focal_length_mm,
                aperture_fnumber = excluded.aperture_fnumber,
                exposure_time = excluded.exposure_time,
                iso = excluded.iso,
                gps_latitude = excluded.gps_latitude,
                gps_longitude = excluded.gps_longitude,
                gps_altitude_m = excluded.gps_altitude_m,
                title = excluded.title,
                description = excluded.description,
                rating = excluded.rating,
                keywords_json = excluded.keywords_json,
                has_gps = excluded.has_gps,
                has_conflicts = excluded.has_conflicts,
                provenance_json = excluded.provenance_json,
                reconciled_at = excluded.reconciled_at
            """,
            (
                photo_id,
                resolved["captured_at"],
                resolved["width"],
                resolved["height"],
                resolved["orientation"],
                resolved["camera_make"],
                resolved["camera_model"],
                resolved["lens_model"],
                resolved["focal_length_mm"],
                resolved["aperture_fnumber"],
                resolved["exposure_time"],
                resolved["iso"],
                resolved["gps_latitude"],
                resolved["gps_longitude"],
                resolved["gps_altitude_m"],
                resolved["title"],
                resolved["description"],
                resolved["rating"],
                keywords_json,
                has_gps,
                1 if any_conflict else 0,
                provenance_json,
                reconciled_at,
            ),
        )

    if commit:
        connection.commit()

    return {
        "photo_id": photo_id,
        **resolved,
        "has_gps": bool(has_gps),
        "has_conflicts": any_conflict,
        "provenance": provenance,
        "reconciled_at": reconciled_at,
    }


def record_extracted_observations(
    connection: sqlite3.Connection,
    *,
    photo_id: int,
    file_id: int,
    file_version_id: int,
    scan_run_id: int | None,
    observations: list[ExtractedObservation],
    extractor_version: str = EXTRACTOR_VERSION,
    commit: bool = True,
) -> int:
    """Persist new extracted observations idempotently and reconcile photo_metadata."""

    existing_keys = {
        (str(r["source_type"]), str(r["field_name"]), str(r["value_text"]))
        for r in connection.execute(
            """
            SELECT source_type, field_name, value_text
            FROM metadata_observation
            WHERE file_version_id = ?
              AND superseded_at IS NULL
            """,
            (file_version_id,),
        ).fetchall()
    }

    inserted = 0
    for obs in observations:
        key = (obs.source_type, obs.field_name, obs.value_text)
        if key in existing_keys:
            continue
        existing_keys.add(key)
        record_metadata_observation(
            connection,
            photo_id=photo_id,
            file_id=file_id,
            file_version_id=file_version_id,
            scan_run_id=scan_run_id,
            source_type=obs.source_type,
            field_name=obs.field_name,
            value_text=obs.value_text,
            value_json=obs.value_json,
            confidence=obs.confidence,
            extractor_version=extractor_version,
            evidence=obs.evidence,
            commit=False,
        )
        inserted += 1

    if inserted > 0:
        reconcile_photo_metadata(connection, photo_id, commit=False)
        if commit:
            connection.commit()
    return inserted


def extract_and_record_file_metadata(
    connection: sqlite3.Connection,
    *,
    photo_id: int,
    file_id: int,
    file_version_id: int,
    scan_run_id: int | None,
    file_path: Path,
    root_path: Path | None = None,
    filesystem_mtime: str | None = None,
    known_xmp_by_dir: dict[Path, dict[str, Path]] | None = None,
    commit: bool = True,
) -> int:
    """Extract EXIF/XMP/filesystem metadata for a FileVersion and reconcile its Photo."""

    extracted = extract_file_metadata(
        file_path,
        root_path=root_path,
        filesystem_mtime=filesystem_mtime,
        known_xmp_by_dir=known_xmp_by_dir,
    )
    if not extracted:
        return 0
    return record_extracted_observations(
        connection,
        photo_id=photo_id,
        file_id=file_id,
        file_version_id=file_version_id,
        scan_run_id=scan_run_id,
        observations=extracted,
        commit=commit,
    )


def _validate_manual_value(field_name: str, raw_value: str) -> tuple[str, Any]:
    if field_name not in MANUAL_EDITABLE_FIELDS:
        raise MetadataValidationError(
            f"Field '{field_name}' is not manually editable. "
            f"Allowed fields: {', '.join(sorted(MANUAL_EDITABLE_FIELDS))}."
        )

    cleaned = raw_value.strip()
    if not cleaned:
        raise MetadataValidationError(
            f"Value for '{field_name}' cannot be empty (use DELETE to revert a manual override)."
        )

    if field_name == "rating":
        try:
            rating = int(cleaned)
        except ValueError as exc:
            raise MetadataValidationError("Rating must be an integer between 0 and 5.") from exc
        if not (0 <= rating <= 5):
            raise MetadataValidationError("Rating must be between 0 and 5.")
        return str(rating), rating

    if field_name == "orientation":
        try:
            orient = int(cleaned)
        except ValueError as exc:
            raise MetadataValidationError("Orientation must be an integer between 1 and 8.") from exc
        if not (1 <= orient <= 8):
            raise MetadataValidationError("Orientation must be between 1 and 8.")
        return str(orient), orient

    if field_name == "gps_latitude":
        try:
            lat = round(float(cleaned), 6)
        except ValueError as exc:
            raise MetadataValidationError("GPS latitude must be a decimal number.") from exc
        if not (-90.0 <= lat <= 90.0):
            raise MetadataValidationError("GPS latitude must be between -90 and 90.")
        return f"{lat:.6f}", lat

    if field_name == "gps_longitude":
        try:
            lon = round(float(cleaned), 6)
        except ValueError as exc:
            raise MetadataValidationError("GPS longitude must be a decimal number.") from exc
        if not (-180.0 <= lon <= 180.0):
            raise MetadataValidationError("GPS longitude must be between -180 and 180.")
        return f"{lon:.6f}", lon

    if field_name == "gps_altitude_m":
        try:
            alt = round(float(cleaned), 1)
        except ValueError as exc:
            raise MetadataValidationError("GPS altitude must be a number in meters.") from exc
        return str(alt), alt

    if field_name == "keywords":
        items = [part.strip() for part in cleaned.split(",") if part.strip()]
        if not items:
            raise MetadataValidationError("Provide at least one keyword.")
        deduped = list(dict.fromkeys(items))
        return ", ".join(deduped), deduped

    return cleaned, cleaned


def set_manual_metadata(
    connection: sqlite3.Connection,
    *,
    photo_id: int,
    field_name: str,
    value: str,
    note: str | None = None,
) -> dict[str, Any]:
    """Record a reversible manual metadata override (takes precedence over extracted values)."""

    photo_row = connection.execute(
        "SELECT id FROM photo WHERE id = ?",
        (photo_id,),
    ).fetchone()
    if photo_row is None:
        raise MetadataNotFoundError(f"Photo #{photo_id} not found.")

    value_text, value_json = _validate_manual_value(field_name, value)
    now = utc_now()

    # Supersede any previous active manual override without deleting history
    connection.execute(
        """
        UPDATE metadata_observation
        SET superseded_at = ?
        WHERE photo_id = ?
          AND field_name = ?
          AND source_type = 'manual'
          AND superseded_at IS NULL
        """,
        (now, photo_id, field_name),
    )

    evidence: dict[str, Any] = {"actor": "manual"}
    if note and note.strip():
        evidence["note"] = note.strip()

    obs_id = record_metadata_observation(
        connection,
        photo_id=photo_id,
        source_type="manual",
        field_name=field_name,
        value_text=value_text,
        value_json=value_json,
        confidence=1.0,
        extractor_version="manual",
        evidence=evidence,
        observed_at=now,
        commit=False,
    )

    canonical = reconcile_photo_metadata(connection, photo_id, commit=False)
    connection.commit()
    return {
        "observation_id": obs_id,
        "canonical_metadata": canonical,
    }


def clear_manual_metadata(
    connection: sqlite3.Connection,
    *,
    photo_id: int,
    field_name: str,
) -> dict[str, Any]:
    """Revert active manual override(s) for a field so extracted metadata takes effect again."""

    photo_row = connection.execute(
        "SELECT id FROM photo WHERE id = ?",
        (photo_id,),
    ).fetchone()
    if photo_row is None:
        raise MetadataNotFoundError(f"Photo #{photo_id} not found.")

    if field_name not in MANUAL_EDITABLE_FIELDS:
        raise MetadataValidationError(f"Field '{field_name}' is not a manual override field.")

    now = utc_now()
    cursor = connection.execute(
        """
        UPDATE metadata_observation
        SET superseded_at = ?
        WHERE photo_id = ?
          AND field_name = ?
          AND source_type = 'manual'
          AND superseded_at IS NULL
        """,
        (now, photo_id, field_name),
    )
    reverted_count = int(cursor.rowcount)
    canonical = reconcile_photo_metadata(connection, photo_id, commit=False)
    connection.commit()
    return {
        "reverted_count": reverted_count,
        "canonical_metadata": canonical,
    }
