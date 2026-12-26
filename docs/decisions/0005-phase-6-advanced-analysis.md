# ADR 0005: Phase 6 Advanced Analysis — Perceptual Hashing, Clustering & Non-Authoritative Proposals

- **Status:** Accepted
- **Date:** 2026-12-26
- **Phase:** Stage 6 (Phase 6 — Advanced Analysis)

## Context

Phases 1–5 established Bilder's deterministic foundation:
- Logical `Photo` vs. physical `File` / `FileVersion` (ADR 0001)
- Immutable `MetadataObservation` provenance & canonical `photo_metadata` (ADR 0002)
- Six-state NAS preservation, approval-gated quarantine & restore (ADR 0003)
- Structured faceted search, timeline, virtual collections, tags, people & read-only previews (ADR 0004)

Phase 6 adds probabilistic visual analysis and discovery on top of this structured catalogue:
- Perceptual hashing (`pHash`, `dHash`, `aHash`) and color signatures to detect visually similar photos, resized copies, recompressed variants, and near-duplicates across distinct logical `Photo`s
- Visual similarity clustering and chronological burst/event clustering
- Non-authoritative metadata correction, visual-variant, virtual-collection, and person/face tagging proposals

## Core Invariant

> **AI / probabilistic analysis can propose; the deterministic catalogue remains authoritative.**

Analysis MUST NEVER:
- Replace `photo_id` or `sha256` with perceptual hashes
- Silently merge distinct `Photo` records or delete/move files on disk
- Auto-promote `inferred` metadata or person tags without explicit user acceptance

## Decision

### 1. Additive SQLite Schema (`catalog.db`)

Extend `catalog.db` backwards-compatibly with four Phase 6 tables:

1. **`photo_visual_signature`**:
   - Stores per-Photo perceptual fingerprints (`phash_64`, `dhash_64`, `ahash_64`, normalized `color_hist_json`) tied to the exact `(file_id, file_version_id)` analyzed, plus `decoder` (`pillow` or `stdlib`) and `analyzer_version`.
   - Enables incremental fingerprinting: unchanged `file_version_id`s are skipped on subsequent runs.
2. **`analysis_cluster`** & **`analysis_cluster_member`**:
   - Stores derived groupings (`visual_similarity`, `burst`, `event`) with representative photo, similarity statistics, time span, and per-member Hamming distance / similarity scores.
3. **`analysis_proposal`**:
   - Stores structured, reviewable, non-authoritative proposals (`visual_duplicate`, `metadata_date_from_filename`, `metadata_conflict_resolution`, `collection_suggestion`, `person_tag_suggestion`) with deterministic `dedupe_key`, `confidence`, human-readable `reason`, structured `payload_json`, and lifecycle status (`pending`, `accepted`, `dismissed`, `superseded`).
   - Dismissed proposals retain their `dedupe_key` so subsequent analysis runs never nag the user with previously rejected suggestions.

### 2. Explicit Human Acceptance -> Reversible Catalogue Actions

Accepting a proposal executes a safe, audited, reversible catalogue-only action (never touching files on disk):
- `visual_duplicate` → records a directional `photo_derivation` (`derivation_type='visual_variant'`) between the two `Photo`s with Hamming distance evidence.
- `metadata_date_from_filename` / `metadata_conflict_resolution` → records a Phase 3 `manual` `metadata_observation` referencing `proposal_id` in `evidence_json` and reconciles `photo_metadata` (100% reversible via Phase 3 override revert).
- `collection_suggestion` → creates a Phase 5 virtual `collection` and links the cluster's logical `Photo`s.
- `person_tag_suggestion` → records a Phase 5 `photo_person` association with `source='proposal_accepted'`.

### 3. Perceptual Hashing Decoder Strategy

- `pillow` is added as a lightweight, wheel-distributed dependency for fast C-accelerated decoding of JPEG, PNG, WebP, TIFF, GIF, and BMP (including JPEG `draft("L", (32, 32))` acceleration suitable for Raspberry Pi 4).
- A pure-Python standard-library fallback decoder (supporting PNG and BMP) is retained so unit tests and minimal environments without Pillow installed remain functional and transparent (`decoder="stdlib"`).
- Real 64-bit DCT **pHash**, 64-bit gradient **dHash**, 64-bit **aHash**, and 12-bin RGB/luma color histograms are computed in pure Python math (`math.cos`) with zero NumPy/SciPy/OpenCV bloat.

### 4. Background Execution & Cancellation

Because perceptual fingerprinting reads image files from the read-only NAS mount, full-archive analysis runs asynchronously in `BackgroundJobManager` with live progress (`phase`, `photos_processed`, `total_photos`, `current_photo`) and cooperative cancellation.
