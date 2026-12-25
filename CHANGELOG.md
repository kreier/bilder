# Changelog

All notable changes to Bilder are documented here.

Bilder is in active early development. The changelog records development milestones, architectural freezes, and releases.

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
