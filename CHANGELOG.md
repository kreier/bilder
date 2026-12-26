# Changelog

All notable changes to Bilder are documented here.

Bilder is in active early development. The changelog records development milestones, architectural freezes, and releases.

## v1.0.0 — First Stable Release: HEIC/HEIF & CR3 EXIF/GPS, Welcoming Overview, Dark Mode, Diagnostics Export & Pi 4 Scaling (2026-12-27)

### HEIC/HEIF, Canon CR3 & XMP GPS + No-Rehash Metadata Backfill
- Added pure-Python ISO-BMFF header extraction in [`src/bilder/metadata_extract.py`](src/bilder/metadata_extract.py) for **`.heic` / `.heif`** (iPhone, Samsung Galaxy) and **Canon `.cr3`**, extracting full EXIF dates, camera/lens, exposure, dimensions (`ispe`), embedded XMP, and **GPS coordinates** with zero native dependencies.
- Added XMP GPS coordinate & altitude parsing (`exif:GPSLatitude`, `exif:GPSLongitude`, `exif:GPSAltitude`) in [`src/bilder/metadata_extract.py`](src/bilder/metadata_extract.py).
- Added `pillow-heif` support in [`pyproject.toml`](pyproject.toml), [`src/bilder/thumbnails.py`](src/bilder/thumbnails.py), [`src/bilder/perceptual.py`](src/bilder/perceptual.py), and [`src/bilder/collections.py`](src/bilder/collections.py) for HEIC/HEIF cached WebP thumbnails, browser previews, and perceptual hashing (plus RAW embedded JPEG perceptual hashing and faster WebP `method=2` encoding).
- Added a header-only **Metadata Backfill** background job (`backfill_catalog_metadata` in [`src/bilder/metadata.py`](src/bilder/metadata.py), `/api/system/backfill-metadata`, UI in [`System.tsx`](frontend/src/pages/System.tsx)) to extract EXIF/GPS for existing HEIC/CR3/XMP files without re-hashing the photo archive.

### Welcoming Overview, Dark Mode, Lightbox Ratings & Responsive Layout
- Redesigned [`frontend/src/pages/Overview.tsx`](frontend/src/pages/Overview.tsx) with a Quick Search bar, clickable **Archive Health** cards, **On This Day** memories strip, **Recently Captured** strip, **Rediscover Memories (Shuffle ↻)** strip with inline lightbox, and `GET /api/overview/highlights` ([`src/bilder/collections.py`](src/bilder/collections.py)).
- Added a unified CSS-variable **Light / Dark Mode** theme system across all pages and inspector views ([`frontend/src/styles.css`](frontend/src/styles.css), [`AppLayout.tsx`](frontend/src/layouts/AppLayout.tsx), [`shared.tsx`](frontend/src/pages/inspector/shared.tsx)), including dark-adapted OpenStreetMap tiles and a dedicated dark palette for the offline Natural Earth vector map ([`MapView.tsx`](frontend/src/pages/MapView.tsx)), plus a responsive mobile/tablet navigation drawer.
- Added 1-click reversible **5-Star Ratings** (backed by ADR 0002 manual overrides) in [`PhotoGallery.tsx`](frontend/src/components/PhotoGallery.tsx) and hash query-parameter deep-linking in [`Search.tsx`](frontend/src/pages/Search.tsx).

### SQLite WAL Concurrency, Preservation Speedup & Scoped Multi-Worker Analysis
- Enabled SQLite **WAL mode** (`PRAGMA journal_mode = WAL`, `synchronous = NORMAL`, `busy_timeout = 5000`) in [`src/bilder/catalog.py`](src/bilder/catalog.py) and added a safe `POST /api/system/maintenance/optimize` WAL checkpoint action.
- Eliminated correlated per-file `file_version` subqueries and per-operation `fsync` commits in [`src/bilder/preservation.py`](src/bilder/preservation.py), cutting Pi 4 recommendation analysis from ~15s to seconds, and upgraded [`Preservation.tsx`](frontend/src/pages/Preservation.tsx) with an elapsed progress banner + anticipated-time hint, 50/page pagination, compact photo thumbnails, and bulk approve/reject (`POST /api/preservation/operations/bulk-decide`).
- Added optional **Year**, **Folder prefix**, and **Workers (1–4)** multi-threaded Pillow decoding controls to [`src/bilder/analysis.py`](src/bilder/analysis.py) and [`Analysis.tsx`](frontend/src/pages/Analysis.tsx).

### Statistics Upgrades & Privacy-Safe Diagnostics Hub
- Adopted EXIF camera-name normalization in [`src/bilder/statistics.py`](src/bilder/statistics.py) and updated [`Statistics.tsx`](frontend/src/pages/Statistics.tsx) to show exact distinct totals (`Top 25 of N Camera Models`, `Top 20 of N Lenses`), a searchable **Show All** multi-column view, and click-to-search links on cameras and formats.
- Upgraded [`Diagnostics.tsx`](frontend/src/pages/Diagnostics.tsx) with live runtime/decoder checks, the full SQLite **`dbstat`** storage breakdown table, SQLite WAL maintenance, and one-click **Privacy-Safe Diagnostics Export** (`GET /api/system/diagnostics-export`, Markdown + JSON — guaranteed zero filenames, paths, or GPS coordinates).
- Added synthetic verification tests in [`tests/test_v1_features.py`](tests/test_v1_features.py).

---

## v0.9.0 — Live Progress/ETA, Offline GPS Map, RAW Previews, Bulk Proposals & Curation Import (2026-12-26)

### Live Progress Bar, Speed & Adaptive ETA
- Added sliding-window throughput & ETA tracking (`_RateTracker`) in [`src/bilder/jobs.py`](src/bilder/jobs.py) and exact file/phase totals in [`src/bilder/scanner_v2.py`](src/bilder/scanner_v2.py).
- Added live progress bars, percentages, `files/s` (`photos/s`), and adaptive ETAs to both **Browse** (Hashing + Finalizing) and **Analysis** banners.

### Embedded RAW Previews & Single-Pass Thumbnail Warming
- Added pure-Python embedded JPEG preview extractor [`src/bilder/raw_preview.py`](src/bilder/raw_preview.py) supporting `.nef`, `.cr2`, `.arw`, `.dng`, `.orf`, `.rw2`, `.raf`, `.pef`, `.srw`, and `.cr3` via TIFF IFD tags (`0x0201`/`0x0202`) + fallback JPEG stream scanning, integrated with [`src/bilder/thumbnails.py`](src/bilder/thumbnails.py) so RAW-only photos render cached thumbnails cleanly.
- Added an opt-in **Warm 400px thumbnails** toggle during **Analysis** (`perceptual.py`, `analysis.py`) saving cached grid thumbnails during the same Pillow decode with zero extra NAS reads.

### Analysis Scale-Up, Offline GPS Map, Timeline Month Chart & Disaster-Recovery Import
- Added **Proposals & Clusters pagination** (with direct page jump), multi-select proposal checkboxes (**Accept Selected** / **Dismiss Selected**), and **Accept All Exact Matches (pHash d=0)** (`POST /api/analysis/proposals/bulk-decide`) to [`frontend/src/pages/Analysis.tsx`](frontend/src/pages/Analysis.tsx).
- Added an interactive zoomable **Locations & GPS Map** page ([`frontend/src/pages/MapView.tsx`](frontend/src/pages/MapView.tsx), `#/map`, `GET /api/map/clusters`, `GET /api/map/photos`) with drag-to-pan and non-passive mousewheel/double-click Web Mercator slippy OpenStreetMap tiles (`z=2..16`) that never accidentally scroll the page, an **Offline Vector** privacy toggle bundled with Public Domain **Natural Earth 110m** country polygons ([`frontend/src/utils/worldMap.ts`](frontend/src/utils/worldMap.ts), 177 countries with borders, hover country labels, and zero external requests), automatic spatial clustering (`world 8°` → `region 2°` → `local 0.25°` → `street 0.02°`), clickable cluster pins, inline gallery, and opt-in OpenStreetMap links.
- Added a **SQLite Embedded Structure** inspector under **Database → Configuration** ([`inspector.py`](src/bilder/inspector.py), [`ConfigurationView.tsx`](frontend/src/pages/inspector/ConfigurationView.tsx)) showing SQLite version, page/index stats, and per-table row counts, columns, indexes, and disk KB usage via SQLite `dbstat`, and hid the built-in Synthetic Test Fixture selector from live UI deployments by default (opt-in via `BILDER_ENABLE_SYNTHETIC_DEMO=true`).
- Added a dedicated **Statistics** page ([`frontend/src/pages/Statistics.tsx`](frontend/src/pages/Statistics.tsx), `#/statistics`, [`src/bilder/statistics.py`](src/bilder/statistics.py), `GET /api/statistics`) with archive/storage totals, SQLite DB size in KB, cached thumbnail coverage (also surfaced on **Analysis**), GPS/metadata/date provenance, Top Cameras & Lenses, File Formats & Storage, Month-of-Year Seasonality, and Focal Length / ISO / Aperture distributions.
- Updated **Browse** (`_lookup_scanned_paths` in [`src/bilder/api/app.py`](src/bilder/api/app.py)) so scanning the root or any parent folder automatically marks all nested subfolders as `✓ SCANNED` with their exact cataloged file counts.
- Added a **12-Month Column Bar Chart** to **Timeline** ([`Timeline.tsx`](frontend/src/pages/Timeline.tsx)) and direct **Page Jump** inputs to both **Timeline** and **Search** ([`Search.tsx`](frontend/src/pages/Search.tsx)).
- Added **Import Curated Data (`.json`)** (`POST /api/system/import/curation`, [`System.tsx`](frontend/src/pages/System.tsx)) matching photos by `sha256` → `rel_path` → `photo_id` to restore Virtual Collections, Tags, People, Manual Metadata Overrides, and Proposal Decisions even after a total catalogue rebuild.
- Added **Compare Against Older Backup (`.db`)** ([`src/bilder/backup_compare.py`](src/bilder/backup_compare.py), `POST /api/system/compare-backup`, [`System.tsx`](frontend/src/pages/System.tsx)) to audit an older `catalog.db` snapshot read-only against the live archive — reporting added files, moved/deduplicated files, genuinely lost content, SHA-256 byte changes (potential bit-rot), and archive/curation metric deltas.

---

## v0.8.1 — Major Scanner Finalization Speedup for 74k+ Photo Archives (2026-12-26)

### Performance Fixes (100×+ Faster Pass 2 Finalization)
- Eliminated the per-photo NAS `iterdir()` + `stat()` storm in [`src/bilder/metadata_extract.py`](src/bilder/metadata_extract.py) (`find_xmp_sidecars`) by pre-indexing discovered `.xmp` sidecars in memory during Pass 1 and checking filenames before `is_file()` in standalone mode.
- Eliminated the $O(N^2)$ unindexed SQLite full-table scan (`rel_path LIKE ?`) in [`src/bilder/scanner_v2.py`](src/bilder/scanner_v2.py) (`_find_raw_jpeg_companion_photo`) and per-photo correlated `sha256` subqueries (`_find_exact_hash_photos`) by preloading $O(1)$ in-memory `sha256` and RAW+JPEG companion dictionaries before Pass 2.
- Moved EXIF/XMP header extraction for new photos into Pass 1 right after hashing (while files are hot in the Linux page cache), avoiding 74k+ redundant NAS file opens during finalization.
- Preloaded `versions_with_metadata` before Pass 1 (speeding up incremental rescans), increased Pass 2 SQLite commit batch size to 250, and enabled a 16 MB SQLite page cache (`PRAGMA cache_size = -16000`).

---

## v0.8.0 — Lazy Cached Thumbnails, Full-Archive Scaling, Timeline Graph & Online Backup (2026-12-26)

### Lazy Cached Thumbnails & Fast Gallery Previews
- Added on-demand sharded disk thumbnail caching in [`src/bilder/thumbnails.py`](src/bilder/thumbnails.py) (`size=thumb` at 400px for grids/Analysis, `size=medium` at 1400px for lightbox, `size=full` for original download) persisted under `<catalog_db_dir>/thumbnails` (or `BILDER_THUMBNAIL_DIR`), keyed by `file_version_id` with EXIF auto-rotation and atomic writes — never touching the read-only NAS.
- Added Thumbnail Cache size/count reporting and **Clear Cache** (`POST /api/system/thumbnails/clear`) under **System**.

### Full-Archive Performance Scaling (70k+ Photos)
- Batched SQLite transactions (every 100 items) across [`src/bilder/catalog.py`](src/bilder/catalog.py), [`src/bilder/metadata.py`](src/bilder/metadata.py), and [`src/bilder/scanner_v2.py`](src/bilder/scanner_v2.py) to eliminate per-photo `fsync` overhead during large folder scans and finalization.
- Added multi-index 4×16-bit band bucketing (exact + 1-bit neighbor probes across both `pHash` and `dHash`) in [`src/bilder/analysis.py`](src/bilder/analysis.py) so visual similarity clustering scales efficiently beyond 70,000 photos on Raspberry Pi 4.
- Updated [`src/bilder/perceptual.py`](src/bilder/perceptual.py) for Pillow 14 compatibility (`get_flattened_data` with `getdata` fallback).

### Analysis UI Polish, Timeline Column Chart & Gallery Ergonomics
- Upgraded **Analysis** ([`frontend/src/pages/Analysis.tsx`](frontend/src/pages/Analysis.tsx)) with a **Thumbnail Preview Size** selector (`Small 120px`, `Medium 180px`, `Large 280px`), full wrapping relative paths + dimensions + capture dates under every preview, compact Hamming distance chips, and a single concise explanation note in the filter bar instead of repeating boilerplate on every proposal card.
- Added an interactive **Photos by Year** column graph to **Timeline** ([`frontend/src/pages/Timeline.tsx`](frontend/src/pages/Timeline.tsx)) with automatic label thinning for 36+ year archives, live hover counts, and a Linear/Log Y-axis scale toggle.
- Upgraded [`frontend/src/components/PhotoGallery.tsx`](frontend/src/components/PhotoGallery.tsx) with cached thumbnails, lightbox keyboard navigation (`←` / `→` / `Esc`), **Full Original ↗** link, click-to-open OpenStreetMap GPS links, and multi-select bulk actions for Virtual Collections, Tags (`POST /api/photos/bulk/tags`), and People (`POST /api/photos/bulk/people`).
- Removed obsolete `Stage X` / `Phase X` developer badges and labels from user-facing UI pages.

### Database Size Visibility & Online Catalogue Backup / Export
- Added live SQLite database file size display (in KB) to **Database** ([`Database.tsx`](frontend/src/pages/Database.tsx), [`DashboardView.tsx`](frontend/src/pages/inspector/DashboardView.tsx)) and **System** ([`System.tsx`](frontend/src/pages/System.tsx)).
- Added crash-safe online SQLite backup (`GET /api/system/backup/database` via `sqlite3.backup()`) and portable curated-data JSON export (`GET /api/system/export/curation` covering Virtual Collections, Tags, People, Manual Metadata Overrides, and Proposal Decisions) under **System**.

---

## v0.7.0 — Phase 6 Advanced Analysis, Perceptual Hashing & Proposals (2026-12-26)

### Architecture & Schema (ADR 0005)
- Adopted [ADR 0005: Phase 6 Advanced Analysis — Perceptual Hashing, Clustering & Non-Authoritative Proposals](docs/decisions/0005-phase-6-advanced-analysis.md).
- Extended [`src/bilder/catalog.py`](src/bilder/catalog.py) backwards-compatibly with `photo_visual_signature`, `analysis_cluster`, `analysis_cluster_member`, and `analysis_proposal` enforcing the invariant that **AI/analysis can propose while the deterministic catalogue remains authoritative**.

### Perceptual Hashing, Clustering & Non-Authoritative Proposals Engine
- Added [`src/bilder/perceptual.py`](src/bilder/perceptual.py) computing 64-bit DCT **pHash**, 64-bit gradient **dHash**, 64-bit **aHash**, and 12-bin RGB color signatures with `pillow` acceleration (plus a pure-Python stdlib PNG/BMP fallback decoder).
- Added [`src/bilder/analysis.py`](src/bilder/analysis.py), background analysis job coordination in [`src/bilder/jobs.py`](src/bilder/jobs.py), and `/api/analysis/*` routes in [`src/bilder/api/analysis.py`](src/bilder/api/analysis.py):
  - Incremental perceptual fingerprinting (skips already-analyzed `FileVersion`s).
  - Visual similarity clustering (`visual_similarity`), camera burst detection (`burst`), and chronological event grouping (`event`).
  - Non-authoritative proposal queue (`visual_duplicate`, `metadata_date_from_filename`, `metadata_conflict_resolution`, `collection_suggestion`, and extensible `person_tag_suggestion`) with permanent dismissal memory (`dedupe_key`) and safe, reversible catalogue-only acceptance actions.
  - On-demand visual similarity discovery (`GET /api/analysis/photos/{photo_id}/similar`).

### Scanner Polish, Analysis UI & Documentation
- Updated [`src/bilder/scanner_v2.py`](src/bilder/scanner_v2.py), [`src/bilder/jobs.py`](src/bilder/jobs.py), and [`frontend/src/pages/Browse.tsx`](frontend/src/pages/Browse.tsx) to report live **`Finalizing catalogue…`** progress during Pass 2 catalogue writes and check `Cancel Scan` cooperatively throughout discovery, hashing, and finalization.
- Added the **Analysis** page ([`frontend/src/pages/Analysis.tsx`](frontend/src/pages/Analysis.tsx)) and sidebar link (`#/analysis`) with coverage cards, live progress banner, Proposals review queue, Cluster browser, and Find Visually Similar lookup.
- Updated [`README.md`](README.md) to reflect the completed 6-stage architecture, self-hosted Docker/Pi 4 setup, and local development workflow, and added automated tests in [`tests/test_analysis.py`](tests/test_analysis.py).

---

## v0.6.0 — Phase 5 Structured Search, Timeline & Virtual Collections (2026-12-26)

### Architecture & Schema (ADR 0004)
- Adopted [ADR 0004: Phase 5 Search, Chronological Timeline & Virtual Collections](docs/decisions/0004-phase-5-search-collections.md).
- Extended [`src/bilder/catalog.py`](src/bilder/catalog.py) backwards-compatibly with virtual collections (`collection`, `collection_photo`), structured tags (`tag`, `photo_tag`), and people (`person`, `photo_person`) — strictly referencing logical `photo_id` without modifying files on disk.

### Search, Timeline, Collections & Safe Preview API
- Implemented [`src/bilder/collections.py`](src/bilder/collections.py) and `/api/search*`, `/api/timeline`, `/api/collections*`, `/api/photos/{id}/tags*`, `/api/people`, `/api/photos/{id}/people*`, and `/api/photos/{id}/preview` in [`src/bilder/api/collections.py`](src/bilder/api/collections.py):
  - Structured faceted search operating strictly on the SQLite catalogue across all 8 Phase 5 dimensions (`date`, `location`/GPS, `person`, `tag` + XMP keywords, `format`, `source`, `collection`, `state`) plus camera, minimum rating, sort order, and pagination.
  - Chronological Year → Month timeline buckets with an undated bucket derived from reconciled `photo_metadata.captured_at`.
  - Virtual collection CRUD, photo membership management, tags, and people management without ever moving, duplicating, or deleting files on the NAS.
  - Safe read-only image preview streaming (`GET /api/photos/{id}/preview`) validated against registered `ScanRoot` boundaries, preferring JPEG companions for RAW+JPEG photos and returning `415` cleanly for RAW-only photos.

### Web UI & Verification
- Added reusable visual photo grid & lightbox component [`frontend/src/components/PhotoGallery.tsx`](frontend/src/components/PhotoGallery.tsx) with lazy read-only previews and inline Tags, People, and Virtual Collections editing.
- Replaced placeholder views with full **Search** ([`frontend/src/pages/Search.tsx`](frontend/src/pages/Search.tsx)), **Timeline** ([`frontend/src/pages/Timeline.tsx`](frontend/src/pages/Timeline.tsx)), and **Collections** ([`frontend/src/pages/Collections.tsx`](frontend/src/pages/Collections.tsx)) pages.
- Added comprehensive Stage 5 tests in [`tests/test_collections.py`](tests/test_collections.py).

---

## v0.5.0 — Phase 4 Preservation, Approval-Gated Quarantine & Restore (2026-12-26)

### Architecture & Schema (ADR 0003)
- Adopted [ADR 0003: Phase 4 Preservation Classification, Approval-Gated Operations & Quarantine](docs/decisions/0003-phase-4-preservation.md).
- Extended [`src/bilder/catalog.py`](src/bilder/catalog.py) backwards-compatibly with `scan_root_role`, `preservation_operation`, `quarantine_item`, and `deleted_content_fingerprint`.

### Preservation Engine & Safety Workflow
- Implemented [`src/bilder/preservation.py`](src/bilder/preservation.py) and `/api/preservation/*` routes in [`src/bilder/api/preservation.py`](src/bilder/api/preservation.py):
  - Deterministic six-state Photo classification (`preserved`, `new`, `missing`, `quarantined`, `restorable`, `deleted`) distinguishing canonical NAS roots from external sources.
  - Recommendation analyzer (`POST /api/preservation/analyze`) proposing `preserve_to_nas` for external-only photos, `quarantine_file` for redundant exact-SHA-256 duplicates, and `restore_file` for restorable missing files — never automatically deleting photographs.
  - Strict explicit approval gate (`recommended → approved → dry-run → confirmed execute → SHA-256 verified`) with `dry_run=True` default and post-write SHA-256 verification before any source file is moved.
  - Reversible quarantine inventory (`GET /api/preservation/quarantine`, `POST /api/preservation/quarantine/{id}/request-restore`) and previously-deleted fingerprint detection (`deleted_content_fingerprint`).

### Web UI & Verification
- Added the **Preservation** page ([`frontend/src/pages/Preservation.tsx`](frontend/src/pages/Preservation.tsx)) and sidebar link (`#/preservation`) featuring the 6-state dashboard cards, Operations approval/dry-run/execute queue, Photos by State view, ScanRoot role toggle (`Canonical NAS` vs. `External Source`), and Quarantine inventory.
- Added end-to-end tests in [`tests/test_preservation.py`](tests/test_preservation.py).

---

## v0.4.0 — Phase 3 Metadata Observations, Provenance & Reconciliation (2026-12-26)

### Architecture & Schema (ADR 0002)
- Adopted [ADR 0002: Phase 3 Metadata Observations, Provenance & Canonical Reconciliation](docs/decisions/0002-phase-3-metadata.md).
- Extended [`src/bilder/catalog.py`](src/bilder/catalog.py) backwards-compatibly with `metadata_observation` (immutable raw metadata observations with source type, confidence, extractor version, evidence, and reversible `superseded_at`) and `photo_metadata` (materialized canonical searchable metadata + per-field `provenance_json` and conflict flags).

### Pure-Python Extraction & Reconciliation Engine
- Added header-only standard-library metadata extractor [`src/bilder/metadata_extract.py`](src/bilder/metadata_extract.py) (zero new dependencies) supporting EXIF (JPEG APP1, TIFF/DNG/NEF/CR2/ARW/ORF/PEF/SRW IFD0/ExifIFD/GPSInfo, PNG `eXIf`, WebP `EXIF`), XMP (embedded packets and companion `.xmp` sidecars), image dimensions, and filesystem `st_mtime` fallback.
- Added reconciliation & reversible manual override engine in [`src/bilder/metadata.py`](src/bilder/metadata.py) enforcing deterministic precedence (`manual > xmp > exif > external > filesystem`, never auto-promoting unaccepted `inferred` values) and surfacing competing extracted observations as conflicts rather than silently discarding them.
- Integrated extraction into [`src/bilder/scanner_v2.py`](src/bilder/scanner_v2.py) with automatic metadata backfill on incremental rescans of unchanged files without re-hashing.

### Metadata APIs, Inspector UI & Tests
- Added `PUT /api/photos/{photo_id}/metadata` and `DELETE /api/photos/{photo_id}/metadata/{field_name}` in [`src/bilder/api/app.py`](src/bilder/api/app.py) for reversible manual overrides while keeping `/api/inspector/*` strictly read-only.
- Updated **Database** ([`PhotosView.tsx`](frontend/src/pages/inspector/PhotosView.tsx), [`DashboardView.tsx`](frontend/src/pages/inspector/DashboardView.tsx), [`FileVersionsView.tsx`](frontend/src/pages/inspector/FileVersionsView.tsx)) with Camera/GPS/Conflict filters, Canonical Effective Metadata with source provenance badges, inline reversible Manual Override editor, and full Metadata Observations provenance log.
- Enriched the 11-scenario synthetic dataset ([`src/bilder/synthetic.py`](src/bilder/synthetic.py)) with synthetic EXIF, GPS, manual override, and EXIF-vs-XMP conflict observations, and added end-to-end tests in [`tests/test_metadata.py`](tests/test_metadata.py).

---

## v0.3.1 — Docker Update Workflow, System Update UI & GHCR Cleanup (2026-12-26)

### In-App Update Checker & Safe Pi4 Docker Updater
- Added [`src/bilder/updater.py`](src/bilder/updater.py) and FastAPI endpoints (`GET /api/system/update`, `POST /api/system/update/check`, `POST /api/system/update/request`) checking GitHub Releases with 15-minute caching and SemVer comparison.
- Added a **Version & Updates** card to **System** ([`frontend/src/pages/System.tsx`](frontend/src/pages/System.tsx)) showing installed vs. latest release, one-click **Check for Updates**, copyable host update commands, and an opt-in **Update Container** button when `BILDER_ENABLE_UPDATE_TRIGGER=true`.
- Added [`scripts/update-docker.sh`](scripts/update-docker.sh) for Raspberry Pi 4 Docker hosts — works standalone over SSH or via cron/systemd `--check-trigger` (watching `.update-request.json` in `/data/db`, backing up `catalog.db`, pulling & recreating `bilder`, verifying `/api/health`, and pruning dangling images without ever mounting `docker.sock` inside the container).

### Multi-Arch-Safe GHCR Package Cleanup
- Added [`scripts/cleanup-ghcr.py`](scripts/cleanup-ghcr.py) to prune stale `sha-*`-only tags and orphaned untagged GHCR package versions while inspecting OCI manifest indexes to preserve all child platform manifests (`linux/amd64`, `linux/arm64`) referenced by kept releases.
- Updated [`.github/workflows/docker.yml`](.github/workflows/docker.yml) to build and publish Docker images once per `v*` release tag (with `provenance: false`, `sbom: false`, and clean SemVer + `latest` tags) and automatically run the `cleanup-ghcr` job after each release.
- Added automated tests in [`tests/test_updater.py`](tests/test_updater.py).

---

## v0.3.0 — Phase 2B Data Inspector & Phase 2C Deterministic Catalogue Scanner (2026-12-26)

### Phase 2C Deterministic Catalogue Scanner (`catalog.db`)
- Implemented the deterministic Phase 2C filesystem → ADR 0001 SQLite scanner in [`src/bilder/scanner_v2.py`](src/bilder/scanner_v2.py):
  - Deterministic sorted directory traversal skipping hidden/NAS system entries (`@eaDir`, `#recycle`, `.DS_Store`) and symlinks by default.
  - Photo vs. non-photo classification (`Finding` records for videos, sidecars, and unsupported formats with structured evidence).
  - Conservative logical `Photo` association grouping exact SHA-256 physical duplicates and same-folder RAW+JPEG companions without forcing conflicting merges.
  - Fast incremental rescans (skipping re-hashing unchanged `size + mtime` files), in-place modification tracking (new `FileVersion` on stable `file_id`), move/rename detection (`file_moved`), and safe missing/restore reconciliation only on completed runs (never on cancel or unavailable roots).
- Switched the background UI scanner ([`src/bilder/jobs.py`](src/bilder/jobs.py)), CLI (`bilder scan`), `/api/overview`, `/api/scans`, and **Browse** `✓ SCANNED` badges to write and read a clean ADR 0001 Phase 2 catalogue (`catalog.db` alongside `bilder.db`, or `BILDER_CATALOG_DATABASE`).

### Read-Only Phase 2B Data Inspector (`#/database`)
- Implemented the read-only SQLite query layer in [`src/bilder/inspector.py`](src/bilder/inspector.py) (`mode=ro`, `PRAGMA query_only = ON`) and `/api/inspector/*` endpoints in [`src/bilder/api/inspector.py`](src/bilder/api/inspector.py) covering all 9 Inspector areas: Dashboard, Photos, Files, FileVersions, Findings, Scan Roots, Scan Runs, Events, and Configuration.
- Defaulted **Database** ([`frontend/src/pages/Database.tsx`](frontend/src/pages/Database.tsx)) directly to the clean **Live Phase 2 Catalogue** (`catalog.db`) so new deployments start empty with zero synthetic demo data; kept the 11-scenario synthetic fixture ([`src/bilder/synthetic.py`](src/bilder/synthetic.py)) strictly opt-in via the dataset selector.
- Added multi-segment hash deep-linking (`#/database/photos/3`, `#/database/files/5`, `#/database/scan-runs/2`, etc.), updated **Overview** and **Scans** for Phase 2 metrics, and added comprehensive test coverage in [`tests/test_inspector.py`](tests/test_inspector.py) and [`tests/test_scanner_v2.py`](tests/test_scanner_v2.py).

---

## v0.2.3 — Folder Size Estimator, Live UI Scanning & Phase 2 Schema Groundwork (2026-12-26)

### Metadata-Only Folder Estimator & Background UI Scanner
- Added non-hashing recursive folder/size estimation (`estimate_tree`) in [`src/bilder/sources.py`](src/bilder/sources.py) for both `filesystem` and `smb` sources, skipping Synology/OS metadata (`@eaDir`, `#recycle`, `.DS_Store`) by default and estimating full-hash duration.
- Added thread-safe [`src/bilder/jobs.py`](src/bilder/jobs.py) background job coordinator and FastAPI endpoints (`/api/source/estimate`, `/api/scans/start`, `/api/scans/job`, and cancel routes) with safe cancellation that never marks existing files missing.
- Updated [`src/bilder/api/app.py`](src/bilder/api/app.py) so `GET /api/source/folders` reports `last_scan` status and cataloged file counts for already-scanned folders.
- Updated **Browse** ([`frontend/src/pages/Browse.tsx`](frontend/src/pages/Browse.tsx)) with **Estimate Scan Time for All Folders**, a guard requiring a root estimate before **Scan Entire Root**, an extra long-duration confirmation dialog when the estimate exceeds 10 minutes, live progress banners, and **`✓ SCANNED`** badges with **Rescan** buttons.

### Stage 2B Groundwork (ADR 0001 Schema & Synthetic Fixtures)
- Implemented the frozen Phase 2 relational SQLite schema in [`src/bilder/catalog.py`](src/bilder/catalog.py) (`photo`, `scan_root`, `file`, `file_version`, `photo_derivation`, `scan_run`, `finding`, `scan_event`).
- Added the 11-scenario deterministic synthetic catalog generator in [`tests/fixtures/generate_catalog.py`](tests/fixtures/generate_catalog.py) and full validation tests in [`tests/test_catalog.py`](tests/test_catalog.py).

---

## v0.2.2 — Read-Only Source Connection, Root Folder Explorer & Navigation Shell (2026-12-26)

### Read-Only Source Connectors & API
- Added extensible read-only source connector abstraction in [`src/bilder/sources.py`](src/bilder/sources.py) supporting both `filesystem` (local paths and OS-mounted NAS shares) and direct `smb` (DiskStation/CIFS via `smbprotocol` with `BILDER_SMB_*` env vars or a Linux CIFS credentials file).
- Added `.env` loading via `python-dotenv` without exposing secrets in API responses or logs.
- Added FastAPI endpoints in [`src/bilder/api/app.py`](src/bilder/api/app.py): `GET /api/source`, `POST /api/source/connect`, `GET /api/source/folders` (non-recursive, path-traversal-safe, filters NAS/OS system folders like `@eaDir` and `#recycle` by default), `GET /api/scans`, and `GET /api/system`.

### Web UI Navigation & Browse Explorer
- Wired all sidebar navigation links in [`frontend/src/layouts/AppLayout.tsx`](frontend/src/layouts/AppLayout.tsx) and [`frontend/src/App.tsx`](frontend/src/App.tsx) via hash routing (`#/overview`, `#/browse`, `#/search`, `#/timeline`, `#/collections`, `#/scans`, `#/database`, `#/diagnostics`, `#/system`).
- Built the **Browse** page ([`frontend/src/pages/Browse.tsx`](frontend/src/pages/Browse.tsx)) with live source connection verification, root-layer folder browsing with breadcrumbs, hidden-entry toggle, and copyable targeted CLI scan hints.
- Built live **Scans**, **Diagnostics**, and **System** views alongside clean roadmap placeholder tiles for **Search**, **Timeline**, **Collections**, and **Database** (Stage 2B).

### Deployment & Testing
- Updated [`.env.example`](.env.example) and [`docker-compose.example.yml`](docker-compose.example.yml) with sanitized `filesystem` and `smb` source configuration variables.
- Added unit and API tests for both `filesystem` and mocked `smb` source connectors in [`tests/test_sources.py`](tests/test_sources.py) and [`tests/test_api.py`](tests/test_api.py).

---

## v0.2.1 — Self-Hosted `/bilder` Serving & Docker Containerization (2026-12-26)

### Backend & Subpath Serving
- Added `BasePathMiddleware` in [`src/bilder/api/app.py`](src/bilder/api/app.py) (`BILDER_BASE_PATH`, default `/bilder`) so `/bilder` redirects to `/bilder/` and both `/bilder/api/*` and `/bilder/assets/*` work seamlessly behind Traefik (with or without `StripPrefix`) as well as directly on port 8000.
- Refactored FastAPI app creation into `create_app()` with automatic SQLite schema initialization on startup, preventing errors on a fresh empty database.
- Added built-in static SPA serving of `frontend/dist` directly from FastAPI for single-container deployments.
- Unified package/API/scanner version strings via `bilder.__version__` and added the `bilder` CLI console script in [`pyproject.toml`](pyproject.toml).

### Frontend & Development Workflow
- Updated [`frontend/src/api/client.ts`](frontend/src/api/client.ts) so self-hosted builds call the live FastAPI backend relative to `/bilder/api/*`, while GitHub Pages explicitly enables in-browser WASM via `VITE_FORCE_WASM=true`.
- Added a Vite `/api` development proxy (`VITE_DEV_API_TARGET`, default `http://127.0.0.1:8000`) in [`frontend/vite.config.ts`](frontend/vite.config.ts) for seamless local, LAN, and SSH-tunneled development.

### Docker, CI/CD & Testing
- Added multi-stage non-root [`Dockerfile`](Dockerfile) (Node 22 frontend build + Python 3.12 runtime) and [`.dockerignore`](.dockerignore) excluding databases and local secrets.
- Added sanitized [`docker-compose.example.yml`](docker-compose.example.yml) and [`.env.example`](.env.example) for Raspberry Pi 4 + Traefik + read-only NAS photo mounts.
- Added [`.github/workflows/docker.yml`](.github/workflows/docker.yml) to run `pytest` and publish multi-architecture (`linux/amd64`, `linux/arm64`) images to `ghcr.io/kreier/bilder`.
- Added FastAPI endpoint, base-path prefix, and static SPA tests in [`tests/test_api.py`](tests/test_api.py).

---

## v0.2.0 — Phase 2A Architecture Freeze, Phase 2B Specs & SQLite WASM Demo (2026-09-11)

### In-Browser SQLite WASM & Web Interface
- Added in-browser SQLite WebAssembly (`sql.js`) engine in [`frontend/src/api/wasm.ts`](frontend/src/api/wasm.ts) enabling catalog inspection directly in the browser without a live Python server.
- Bundled `sql.js` WASM binary via Vite's native asset pipeline (`?url` import) with cache-busted `bilder.db` loading.
- Updated browser tab title and replaced default favicon with a camera icon.
- Configured Vite base path in [`frontend/vite.config.ts`](frontend/vite.config.ts) for GitHub Pages deployment at `https://kreier.github.io/bilder/`.

### Deployment & CI/CD
- Added automated GitHub Actions workflow [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) to build and deploy the frontend to GitHub Pages, including `/api/v1/status.json` generation via `kreier/status-api`.
- Added license and release badges to [`README.md`](README.md).

### Architecture & Documentation
- Formally froze Phase 2A architectural principles, conceptual data model, and configuration contract ([`docs/architecture.md`](docs/architecture.md), [`docs/data-model.md`](docs/data-model.md), [`docs/configuration.md`](docs/configuration.md)).
- Adopted [ADR 0001: Phase 2 Relational SQLite Schema](docs/decisions/0001-phase-2-schema.md) defining the concrete DDL for `photo`, `file`, `file_version`, `photo_derivation`, `scan_root`, `scan_run`, `scan_event`, and `finding`.
- Documented the Phase 2B Data Inspector specification ([`docs/phase-2b-inspector.md`](docs/phase-2b-inspector.md)) and 11 synthetic validation scenarios ([`docs/test-scenarios.md`](docs/test-scenarios.md)).

---

## v0.1.0 — Phase 1 Foundation & Working Prototype (2026-09-11)

*(Formerly tagged `v0.1`)*

### Added
- **SQLite Database Layer:** Initial Phase 1 schema and helpers in [`src/bilder/database.py`](src/bilder/database.py) (`source`, `scan_session`, `file_version`, `source_copy`, `file_observation`).
- **Filesystem Scanner Groundwork:** Read-only scanner in [`src/bilder/scanner.py`](src/bilder/scanner.py) with SHA-256 content versioning, missing-file reconciliation, and file move/restore tracking.
- **FastAPI Backend:** Web API in [`src/bilder/api/app.py`](src/bilder/api/app.py) providing `/api/health` and `/api/overview`.
- **Web Frontend:** Initial React 19, TypeScript, and Vite dashboard in [`frontend/`](frontend/).
- **Testing & Project Setup:** Added `pyproject.toml` and automated `pytest` suites for database and scanner behavior.
- **Legacy Archive:** Preserved earlier standalone folder-summary scripts under [`archive/`](archive/).

---

## Legacy Script Releases (`v0.0.*`)

Early standalone Python folder-analysis and reporting scripts, now preserved under [`archive/`](archive/) for historical reference:

- **v0.0.20260209** *(formerly `v26.02`)*: Per-subfolder summary and detail reporting in CSV and Excel with auto-sized columns and network/cloud target notes.
- **v0.0.20260123** *(formerly `v26.01`)*: Added Excel export support and historical collection growth visualization.
- **v0.0.20241102** *(formerly `v24.11`)*: Initial folder inventory script (`investigate.py`) with file counts, byte totals, CSV export, UTF-8 support for German folder names, and experimental PDF photo-book generation.

---

## Versioning

Bilder follows Semantic Versioning (`v0.x.y`) for the database-backed application, with historical legacy script releases normalized under `v0.0.<YYYYMMDD>`:
- **`v0.0.<YYYYMMDD>`:** Legacy standalone folder-summary scripts (`archive/`).
- **`v0.1.0`:** Stage 1 — Foundation & Phase 1 prototype.
- **`v0.2.x`:** Stage 2 — Phase 2A architecture freeze, Phase 2B Data Inspector specs, WASM demo, and self-hosted Docker/Traefik packaging.
