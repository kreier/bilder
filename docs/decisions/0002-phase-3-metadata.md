# ADR 0002: Phase 3 Metadata Observations, Provenance & Canonical Reconciliation

**Status:** Accepted  
**Date:** 2026-12-26  
**Deciders:** Bilder Core Architecture  
**Consulted:** `docs/architecture.md` (Section 8), `docs/data-model.md` (Section 6), `docs/decisions/0001-phase-2-schema.md`

---

## 1. Context

With Phase 2B (Data Inspector) and Phase 2C (Deterministic Catalogue Scanner) complete, Bilder maintains a deterministic SQLite catalogue of logical `Photo`s, physical `File`s, byte-level `FileVersion`s, `Finding`s, `ScanRun`s, and append-only `ScanEvent`s.

Phase 3 introduces structured photographic metadata (capture date, camera/lens, exposure settings, dimensions, orientation, GPS, title, description, rating, keywords) while strictly honoring the Phase 2A architectural commitments:

1. **Non-destructive:** Source image files on the NAS are never modified.
2. **History & provenance are first-class:** Extracted values from EXIF, XMP, and the filesystem are preserved as immutable observations rather than silently overwritten.
3. **Manual/catalog values take precedence and are reversible:** Human decisions override extracted metadata without erasing the underlying extracted evidence, and reverting a manual override restores the extracted value cleanly.
4. **Competing observations remain visible:** When different sources or multiple physical files under one logical `Photo` disagree (e.g. EXIF vs. XMP capture timestamps), the conflict is flagged rather than hidden.
5. **Minimal dependencies:** Header-only metadata extraction uses Python's standard library so the scanner runs reliably and quickly on Raspberry Pi (`linux/arm64`) and desktop hosts without requiring native image libraries or loading full RAW pixel buffers into RAM.

---

## 2. Decision

### 2.1 Relational Schema Extension (Backwards-Compatible with ADR 0001)

We add two tables to the Phase 2 SQLite catalogue (`src/bilder/catalog.py`) using idempotent `CREATE TABLE IF NOT EXISTS` statements so existing `catalog.db` files upgrade cleanly on open:

1. **`metadata_observation` (Immutable Observation Layer)**
   - Records every raw metadata fact reported by a source (`manual`, `xmp`, `exif`, `filesystem`, `inferred`, `external`).
   - Links to `photo_id` (required), plus optional `file_id`, `file_version_id`, and `scan_run_id`.
   - Stores normalized `field_name`, `value_text`, optional structured `value_json`, `confidence` (`0.0..1.0`), `extractor_version`, `evidence_json`, `observed_at`, and optional `superseded_at` (for reversible manual edits/reversions while preserving full history).

2. **`photo_metadata` (Materialized Canonical Layer)**
   - One row per `photo_id`, deterministically derived by reconciling all non-superseded `metadata_observation` rows for that `Photo`.
   - Exposes indexed, searchable columns (`captured_at`, `width`, `height`, `orientation`, `camera_make`, `camera_model`, `lens_model`, `focal_length_mm`, `aperture_fnumber`, `exposure_time`, `iso`, `gps_latitude`, `gps_longitude`, `gps_altitude_m`, `title`, `description`, `rating`, `keywords_json`, `has_gps`, `has_conflicts`).
   - Stores `provenance_json` mapping each canonical field to its winning `observation_id`, `source_type`, distinct value count, and `has_conflict` flag.

### 2.2 Deterministic Precedence & Conflict Rules

For each canonical field on a `Photo`, active (non-superseded) observations are ranked strictly by source precedence:

```text
1. manual      (explicit human/catalog override — always wins)
2. xmp         (embedded XMP packet or companion .xmp sidecar)
3. exif        (embedded EXIF / TIFF IFD metadata)
4. external    (external catalog import, e.g. future Apple Photos bridge)
5. filesystem  (lowest-precedence fallback such as st_mtime)
```

- `inferred` (AI/probabilistic) observations are stored for provenance but **never** automatically promoted into `photo_metadata` without explicit future user acceptance.
- Within the same `source_type`, ties are broken deterministically by `(confidence DESC, observed_at DESC, id DESC)`.
- A field is marked `has_conflict = true` whenever two or more active observations from non-manual, non-filesystem sources (or within the same winning tier) report distinct values (for example, conflicting EXIF vs. XMP `captured_at`, or two files belonging to the same `Photo` with different EXIF camera models).
- `photo_metadata` can be recomputed deterministically at any time from `metadata_observation`.

### 2.3 Header-Only Standard-Library Extraction (`src/bilder/metadata_extract.py`)

Extraction reads only container headers and sidecars (never modifying source files):
- **JPEG:** SOF dimensions, APP1 EXIF (TIFF IFD0, ExifIFD, GPSInfo), APP1 embedded XMP.
- **TIFF & TIFF-based RAW (`.tif`, `.tiff`, `.dng`, `.nef`, `.cr2`, `.arw`, `.orf`, `.pef`, `.srw`):** IFD0/ExifIFD/GPSInfo + embedded XMP tag `0x02BC`.
- **PNG:** `IHDR` dimensions, `eXIf` chunk, `iTXt` embedded XMP.
- **WebP:** `VP8`/`VP8L`/`VP8X` dimensions, `EXIF` and `XMP ` RIFF chunks.
- **Sidecar XMP:** Companion `.xmp` files (`<stem>.xmp` or `<filename>.xmp`) parsed via stdlib `xml.etree.ElementTree`.
- **Filesystem:** `filesystem_mtime` recorded as a low-precedence (`confidence=0.5`) fallback observation for `captured_at`.

### 2.4 API Separation

To preserve the Phase 2B invariant that the Data Inspector endpoints (`/api/inspector/*`) remain strictly read-only, manual metadata overrides live under dedicated photo metadata endpoints (`PUT /api/photos/{photo_id}/metadata`, `DELETE /api/photos/{photo_id}/metadata/{field_name}`).

---

## 3. Consequences

### Positive
- Zero new runtime dependencies — fast, reliable, cross-architecture Docker builds for Raspberry Pi 4 (`linux/arm64`) and `linux/amd64`.
- Existing `catalog.db` files upgrade seamlessly and backfill metadata automatically on the next incremental rescan without re-hashing unchanged files.
- Full provenance and reversible manual overrides are immediately inspectable in the Web UI.

### Trade-offs
- Exotic proprietary maker-notes or obscure HEIC metadata layouts not covered by standard EXIF/XMP boxes may be expanded incrementally later without changing the observation schema.
