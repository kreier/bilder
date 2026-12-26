# Bilder

![GitHub License](https://img.shields.io/github/license/kreier/bilder)
![GitHub Release](https://img.shields.io/github/v/release/kreier/bilder)

Bilder is a self-hosted, preservation-first photo archive and management system designed to catalog, inspect, preserve, search, and analyze a large personal photo collection while keeping original files safely under your control on a NAS.

## Status

**v1.0.0 ready — all 6 roadmap phases implemented, scaled & validated on 70k+ photo Raspberry Pi 4 archives**

Bilder implements the full 6-phase architecture outlined in [`docs/current_plan.md`](docs/current_plan.md) plus real-archive scaling and usability refinements:

- **Phase 1 — Foundation (`v0.1.0`):** Initial SQLite model, read-only scanner groundwork, FastAPI backend, and React web shell.
- **Phase 2 — Deterministic Catalogue (`v0.2.0`–`v0.3.1`):**
  - **2A:** Froze core identity principles and SQLite schema ([ADR 0001](docs/decisions/0001-phase-2-schema.md)).
  - **2B:** Built the read-only **Data Inspector** (`#/database`) covering Photos, Files, FileVersions, Findings, Scan Roots, Scan Runs, Events, and Configuration.
  - **2C:** Implemented the deterministic scanner (`scanner_v2.py`), folder size estimator, live UI background scanning with cancellation, and safe host-side Docker updates for Raspberry Pi 4.
- **Phase 3 — Metadata & Provenance (`v0.4.0`):** Pure-Python EXIF, XMP (embedded + `.xmp` sidecar), GPS, and filesystem metadata extraction with immutable `MetadataObservation` provenance, deterministic reconciliation (`manual > xmp > exif > external > filesystem`), conflict flagging, and reversible manual overrides ([ADR 0002](docs/decisions/0002-phase-3-metadata.md)).
- **Phase 4 — Preservation (`v0.5.0`):** Six-state NAS-first preservation classification (`preserved`, `new`, `missing`, `quarantined`, `restorable`, `deleted`), recommendation analyzer, strict approval-gated dry-run → SHA-256-verified execution, reversible quarantine inventory, duplicate keep-path swapping, and previously-deleted fingerprint memory ([ADR 0003](docs/decisions/0003-phase-4-preservation.md)).
- **Phase 5 — Search, Timeline & Virtual Collections (`v0.6.0`):** Structured faceted search across all 8 dimensions (`date`, GPS `location`, `person`, `tag`/XMP keywords, `format`, `source`, `collection`, `state`), Year → Month chronological timeline, non-destructive virtual collections, tags, people, visual photo gallery/lightbox, and safe read-only preview streaming ([ADR 0004](docs/decisions/0004-phase-5-search-collections.md)).
- **Phase 6 — Advanced Analysis & Proposals (`v0.7.0`):** Incremental 64-bit perceptual hashing (`pHash`, `dHash`, `aHash`, RGB histogram), visual similarity clustering, chronological burst & event clustering, on-demand "Find Visually Similar" discovery, and a non-authoritative reviewable proposals queue (`visual_duplicate`, `metadata_date_from_filename`, `metadata_conflict_resolution`, `collection_suggestion`, `person_tag_suggestion`) ([ADR 0005](docs/decisions/0005-phase-6-advanced-analysis.md)).
- **Real-Archive Scale, Map, Statistics & v1.0 Polish (`v0.8.0`–`v1.0.0`):** Lazy sharded WebP thumbnail cache, embedded camera RAW previews, pure-Python HEIC/HEIF & Canon CR3 EXIF/GPS extraction (+ optional `pillow-heif` thumbnails/perceptual hashing and header-only metadata backfill without re-hashing), interactive zoomable GPS Map with offline Natural Earth vector mode, Archive Statistics with normalized camera counts, welcoming Overview with *On This Day* & *Rediscover* strips, Dark/Light mode, SQLite WAL concurrency, backup comparison, curation JSON import/export, and privacy-safe Diagnostics Export.

Historical standalone folder-analysis scripts are preserved under [`archive/`](archive/).

## Architecture

```text
                         ┌─────────────────┐
                         │     Browser     │
                         │  React + Vite   │
                         └────────┬────────┘
                                  │ HTTP / API (/bilder/api/*)
                         ┌────────▼────────┐
                         │  Bilder Server  │
                         │  Raspberry Pi 4 │
                         │  or Linux Host  │
                         ├─────────────────┤
                         │ FastAPI         │
                         │ SQLite Catalogue│
                         │ Background Jobs │
                         └───────┬─────────┘
                                 │
                 ┌───────────────┼────────────────┐
                 │               │                │
          ┌──────▼──────┐ ┌─────▼──────┐  ┌──────▼──────┐
          │  NAS Archive│ │  Catalog   │  │   External  │
          │  (Read-Only │ │  SQLite DB │  │   Sources   │
          │   by Default│ │ catalog.db │  │ (SD/Cloud*) │
          └─────────────┘ └────────────┘  └─────────────┘
```

*\*Planned future companion: macOS Bilder Bridge for Apple PhotoKit / iCloud Photos integration.*

## Core identity & safety invariants

Bilder strictly separates logical identity from physical filesystem files:

```text
Photo 1 ────< File 1 ────< FileVersion
```

- **Photo (`photo_id`):** Logical photograph identity — never replaced by SHA-256 or perceptual hashes. Exact duplicates, RAW+JPEG companions, and moved files remain linked transparently.
- **File (`file_id`):** Tracked physical file at a specific path within a `ScanRoot`. Moving/renaming preserves `file_id`.
- **FileVersion (`file_version_id`):** Observed byte-level state with authoritative SHA-256, byte size, and mtime.
- **Non-destructive by default:** Scanning, search, timeline, virtual collections, and Phase 6 analysis are read-only against your photo archive.
- **Approval-gated preservation:** Storage changes follow `discover → compare → recommend → explicit user approval → dry-run → quarantine → SHA-256 verify → reversible restore`. No automatic permanent deletion.
- **Authoritative catalogue:** Probabilistic and AI analysis can **propose** relationships, metadata fixes, albums, or person tags; nothing is promoted into canonical catalogue state without explicit human acceptance.

## Quick start

### Option 1: Self-hosted Docker (Raspberry Pi 4 / Linux + Traefik)

Multi-architecture images (`linux/amd64`, `linux/arm64`) are published to GitHub Container Registry (`ghcr.io/kreier/bilder:latest`).

1. Copy [`docker-compose.example.yml`](docker-compose.example.yml) and [`.env.example`](.env.example) to your server (e.g., `/srv/bilder/`).
2. Configure `BILDER_HOST`, `DB_HOST_PATH`, and your read-only `PHOTOS_HOST_PATH` mount in `.env`.
3. Start Bilder:
   ```bash
   docker compose up -d
   ```
4. *(Optional)* Enable safe one-click container updates from **System → Version & Updates** (without mounting `docker.sock` inside the container) by setting `BILDER_ENABLE_UPDATE_TRIGGER=true` in `.env` and scheduling [`scripts/update-docker.sh`](scripts/update-docker.sh) via host `cron`:
   ```cron
   * * * * * /srv/bilder/update-docker.sh --check-trigger --compose-dir /srv/bilder >> /srv/bilder/update.log 2>&1
   ```

### Option 2: Local development (two terminals)

```bash
# Setup Python virtual environment & install Bilder
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Terminal 1: FastAPI backend
BILDER_DATABASE=/tmp/bilder-dev.db .venv/bin/uvicorn bilder.api.app:app --reload --host 127.0.0.1 --port 8010

# Terminal 2: Vite React frontend
npm --prefix frontend install
VITE_DEV_API_TARGET=http://127.0.0.1:8010 npm --prefix frontend run dev -- --port 5173
```

### CLI scanning & testing

```bash
# Scan a directory directly into a Phase 2–6 SQLite catalogue
.venv/bin/bilder scan /path/to/test-photos --database /tmp/catalog.db --source-name "Test Archive"

# Run automated test suite (safe: uses only synthetic fixtures and temporary directories)
.venv/bin/pytest -v
```

## Documentation

Design specifications and Architecture Decision Records are maintained under `docs/`:

- **Architecture:** [`docs/architecture.md`](docs/architecture.md)
- **Data Model:** [`docs/data-model.md`](docs/data-model.md)
- **Roadmap:** [`docs/current_plan.md`](docs/current_plan.md)
- **Data Inspector Spec:** [`docs/phase-2b-inspector.md`](docs/phase-2b-inspector.md)
- **Architecture Decision Records (`docs/decisions/`):**
  - [ADR 0001: Phase 2 Relational SQLite Schema](docs/decisions/0001-phase-2-schema.md)
  - [ADR 0002: Phase 3 Metadata Observations, Provenance & Reconciliation](docs/decisions/0002-phase-3-metadata.md)
  - [ADR 0003: Phase 4 Preservation Classification, Approval-Gated Operations & Quarantine](docs/decisions/0003-phase-4-preservation.md)
  - [ADR 0004: Phase 5 Search, Chronological Timeline & Virtual Collections](docs/decisions/0004-phase-5-search-collections.md)
  - [ADR 0005: Phase 6 Advanced Analysis — Perceptual Hashing, Clustering & Non-Authoritative Proposals](docs/decisions/0005-phase-6-advanced-analysis.md)
- **Agent Guidelines:** [`AGENTS.md`](AGENTS.md)
- **Changelog:** [`CHANGELOG.md`](CHANGELOG.md)

## Repository structure

```text
bilder/
├── archive/          # Historical standalone scripts (v0.0.*)
├── docs/             # Architecture, specs, roadmap, and ADRs 0001–0005
├── frontend/         # React 19 / TypeScript / Vite web interface
├── scripts/          # Host Docker updater and GHCR cleanup utilities
├── src/bilder/       # Python catalogue, scanner, metadata, preservation, search & analysis
├── tests/            # Synthetic fixture-based pytest suite
├── Dockerfile        # Multi-stage non-root container (amd64 + arm64)
├── pyproject.toml    # Python package configuration and dependencies
├── CHANGELOG.md
└── README.md
```

## License

This project is licensed under the [MIT License](LICENSE).
