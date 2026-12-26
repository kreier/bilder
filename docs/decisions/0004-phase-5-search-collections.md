# ADR 0004: Phase 5 Structured Search, Timeline & Virtual Collections

**Status:** Accepted  
**Date:** 2026-12-26  
**Deciders:** Bilder Core Architecture  
**Consulted:** `docs/current_plan.md`, `docs/architecture.md`, `docs/data-model.md`, ADR 0001, ADR 0002, ADR 0003

---

## 1. Context

With Phases 1–4 complete, Bilder has a deterministic catalogue, Data Inspector, EXIF/XMP/filesystem metadata extraction with provenance, and approval-gated preservation workflows.

Phase 5 turns Bilder into a practical photo-management application operating strictly on the structured SQLite catalogue (never rescanning the filesystem for search) across all eight planned dimensions:

- `date` (reconciled `captured_at`, year/month timeline buckets, date ranges)
- `location` (GPS presence / coordinates)
- `person` (user-curated people linked to logical `Photo`s)
- `tag` (user-curated tags + extracted XMP keywords)
- `format` (file extension / RAW vs. JPEG representation)
- `source` (`ScanRoot`)
- `collection` (virtual albums grouping logical `Photo`s without moving files on disk)
- `state` (lifecycle status: `active`, `missing`, `quarantined`)

---

## 2. Decision

### 2.1 Relational Schema Extension (Backwards-Compatible)

We add six normalized tables to `src/bilder/catalog.py` using idempotent `CREATE TABLE IF NOT EXISTS`:

1. **`collection`** (`id`, `name UNIQUE`, `description`, `cover_photo_id`, `created_at`, `updated_at`)
2. **`collection_photo`** (`collection_id`, `photo_id`, `added_at`, composite PK)
3. **`tag`** (`id`, `name UNIQUE`, `created_at`)
4. **`photo_tag`** (`photo_id`, `tag_id`, `source`, `added_at`, composite PK)
5. **`person`** (`id`, `name UNIQUE`, `notes`, `created_at`)
6. **`photo_person`** (`photo_id`, `person_id`, `source`, `added_at`, composite PK)

All relationships attach to the **logical `Photo`** (`photo_id`), never to filesystem paths or SHA-256 hashes — so renaming, moving, or deduplicating files never breaks albums, tags, or people.

### 2.2 Read-Only Preview Streaming (`GET /api/photos/{photo_id}/preview`)

- Serves browser-renderable image representations (`.jpg`, `.jpeg`, `.png`, `.webp`, `.gif`) strictly read-only from the cataloged `File` path, preferring `present` canonical files and verifying path containment inside the file's registered `ScanRoot` before serving.
- Never writes to or modifies the canonical NAS archive.
- RAW-only photos without a browser-renderable companion file return HTTP `415` so the UI renders a clean format badge card.

---

## 3. Consequences

### Positive
- All search, timeline aggregation, and collection management run in milliseconds directly against indexed SQLite tables.
- Virtual collections, tags, and people are non-destructive and survive file moves or rescans cleanly.
- Leaves the canonical NAS strictly read-only while making **Search**, **Timeline**, and **Collections** visually usable.
