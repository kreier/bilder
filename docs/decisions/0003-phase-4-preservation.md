# ADR 0003: Phase 4 Preservation Classification, Approval-Gated Operations & Quarantine

**Status:** Accepted  
**Date:** 2026-12-26  
**Deciders:** Bilder Core Architecture  
**Consulted:** `AGENTS.md`, `docs/current_plan.md`, `docs/architecture.md`, `docs/data-model.md`, ADR 0001, ADR 0002

---

## 1. Context

With Phases 1–3 complete, Bilder has a deterministic SQLite catalogue of logical `Photo`s, physical `File`s, SHA-256 `FileVersion`s, `ScanRoot`s, `ScanRun`s, `ScanEvent`s, `Finding`s, and reconciled `MetadataObservation` / `PhotoMetadata`.

Phase 4 makes the core storage principle operational:

> **Maximum number of pictures on the NAS first.**

while strictly enforcing the repository safety contract (`AGENTS.md`):
1. **No automatic permanent deletion.** Every potentially destructive file action follows:
   `Discover → Compare → Recommend → Explicit User Approval → Quarantine → Verify → (Optional explicit later action)`.
2. **A duplicate detection result is a recommendation, never permission to delete.**
3. **Every operation preserves an auditable record** (paths, SHA-256 before/after, approval timestamp, verification status, dry-run flag).
4. **Canonical archive vs. external sources:** Only `ScanRoot`s designated as `canonical` count as safely preserved on the NAS; `external` roots represent non-canonical sources whose unique photos should be preserved onto the NAS first.

---

## 2. Decision

### 2.1 Relational Schema Extension (Backwards-Compatible)

We add three tables to `src/bilder/catalog.py` using idempotent `CREATE TABLE IF NOT EXISTS`:

1. **`scan_root_role`** — designates each `ScanRoot` as `'canonical'` (NAS archive, default) or `'external'` (camera cards, laptops, external drives, cloud/bridge imports), plus optional per-root `quarantine_path`.
2. **`preservation_operation`** — auditable state-machine ledger for storage operations (`preserve_to_nas`, `quarantine_file`, `restore_file`, `mark_deleted`) transitioning strictly through:
   `recommended → approved | rejected` and `approved → executed → verified | failed`.
3. **`quarantine_item`** — durable inventory of quarantined physical files recording `original_root_id`, `original_rel_path`, `quarantine_path`, verified `sha256`, `size_bytes`, and lifecycle state (`quarantined`, `restored`, `purged`).

We also add a lightweight tombstone table **`deleted_content_fingerprint`** recording historical `(photo_id, sha256)` pairs for explicitly retired/deleted photos so future scans or analyses can detect **previously-deleted reappearances** without erasing logical history.

### 2.2 Deterministic Six-State Preservation Classification

Each logical `Photo` is deterministically classified from catalogue state into one of six states:

| State | Meaning |
| --- | --- |
| `preserved` | At least one `present` `File` exists under a `canonical` (NAS) `ScanRoot` and the Photo is not quarantined. |
| `new` | At least one `present` `File` exists under an `external` `ScanRoot`, and **zero** `present` `File`s exist under any `canonical` `ScanRoot` (candidates for **Preserve to NAS**). |
| `restorable` | Zero `present` `File`s on a `canonical` root, **and** a verified recovery copy exists in an active `quarantine_item` or on a `present` `external` root (or missing canonical copy with quarantine backup). |
| `quarantined` | Active `quarantine_item` exists and no active `present` canonical copy remains (isolated and verified; restorable at any time). |
| `deleted` | Explicitly marked deleted via an approved operation; historical `photo_id` and `sha256` fingerprints are retained for previously-deleted reappearance detection. |
| `missing` | Zero `present` `File`s, not quarantined, not explicitly deleted, and no verified restore source found. |

### 2.3 Safety & Verification Invariants

- **Approval gate:** Executing any `preservation_operation` is rejected unless `status == 'approved'`.
- **Dry-run default:** Execution defaults to `dry_run=True`, returning a full verification plan (source/target paths, size, SHA-256, target writability) without mutating disk. Real filesystem execution requires explicit `dry_run=False` and `confirm=True`.
- **Post-write SHA-256 verification:** Every `preserve_to_nas`, `quarantine_file`, and `restore_file` write computes SHA-256 before and after writing; source files are never moved or removed unless the destination write succeeds and matches byte-for-byte.
- **Read-only mount compatibility:** When `/data/photos` is mounted `:ro`, discovery, classification, recommendations, approvals, and dry-run plans still operate cleanly; real file writes fail safely with a clear read-only message rather than partial mutations.

---

## 3. Consequences

### Positive
- Operationalizes "NAS first" preservation, safe duplicate quarantine, restore workflows, and previously-deleted detection directly atop the Phase 2/3 catalogue.
- Guarantees zero silent or automatic deletion; every action is reversible from quarantine and fully audited in SQLite.

### Deferred
- Explicit final purge of verified quarantined files from disk remains intentionally manual/deferred to a later storage-reclamation task after real-world validation of quarantine and restore.
