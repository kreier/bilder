#!/usr/bin/env bash
# Safe host-side updater for the self-hosted Bilder Docker container (e.g. Raspberry Pi 4).
#
# Usage:
#   ./scripts/update-docker.sh                     # Update immediately
#   ./scripts/update-docker.sh --check-trigger     # Run only if UI created .update-request.json
#   ./scripts/update-docker.sh --compose-dir /opt/bilder --db-dir /opt/bilder/data/db
#
# Optional cron entry on the Pi4 for UI-triggered updates (no docker.sock in container):
#   * * * * * /path/to/bilder/scripts/update-docker.sh --check-trigger --compose-dir /path/to/bilder >> /tmp/bilder-update.log 2>&1

set -euo pipefail

COMPOSE_DIR="$(pwd)"
SERVICE_NAME="bilder"
DB_DIR=""
HEALTH_URL="http://127.0.0.1:8000/api/health"
CHECK_TRIGGER=0
DO_BACKUP=1
DO_PRUNE=1

while [[ $# -gt 0 ]]; do
    case "$1" in
        --compose-dir)
            COMPOSE_DIR="$2"
            shift 2
            ;;
        --service)
            SERVICE_NAME="$2"
            shift 2
            ;;
        --db-dir)
            DB_DIR="$2"
            shift 2
            ;;
        --health-url)
            HEALTH_URL="$2"
            shift 2
            ;;
        --check-trigger)
            CHECK_TRIGGER=1
            shift
            ;;
        --no-backup)
            DO_BACKUP=0
            shift
            ;;
        --no-prune)
            DO_PRUNE=0
            shift
            ;;
        -h|--help)
            sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 2
            ;;
    esac
done

cd "$COMPOSE_DIR"

# Resolve DB_DIR from .env (DB_HOST_PATH) if not explicitly passed
if [[ -z "$DB_DIR" ]]; then
    if [[ -f ".env" ]]; then
        env_db_path="$(grep -E '^DB_HOST_PATH=' .env | tail -n 1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true)"
        if [[ -n "$env_db_path" ]]; then
            DB_DIR="$env_db_path"
        fi
    fi
fi
DB_DIR="${DB_DIR:-./data/db}"

REQUEST_FILE="${DB_DIR}/.update-request.json"
STATUS_FILE="${DB_DIR}/.update-status.json"
LOCK_FILE="${DB_DIR}/.update.lock"

utc_now() {
    date -u +"%Y-%m-%dT%H:%M:%SZ"
}

write_status() {
    local state="$1"
    local message="$2"
    local target="${3:-latest}"
    mkdir -p "$DB_DIR"
    local tmp_file="${STATUS_FILE}.tmp"
    cat > "$tmp_file" <<EOF
{
  "state": "${state}",
  "target_version": "${target}",
  "updated_at": "$(utc_now)",
  "message": "${message}"
}
EOF
    mv "$tmp_file" "$STATUS_FILE"
}

if [[ "$CHECK_TRIGGER" -eq 1 ]]; then
    if [[ ! -f "$REQUEST_FILE" ]]; then
        exit 0
    fi
fi

# Prevent overlapping updates (e.g. from cron)
if command -v flock >/dev/null 2>&1; then
    mkdir -p "$DB_DIR"
    exec 9>"$LOCK_FILE"
    if ! flock -n 9; then
        echo "[$(utc_now)] Another Bilder update is already running; exiting."
        exit 0
    fi
fi

TARGET_VERSION="latest"
if [[ -f "$REQUEST_FILE" ]] && command -v python3 >/dev/null 2>&1; then
    TARGET_VERSION="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("target_version") or "latest")' "$REQUEST_FILE" 2>/dev/null || echo "latest")"
fi

echo "[$(utc_now)] Starting Bilder Docker update (service=${SERVICE_NAME}, target=${TARGET_VERSION})..."
write_status "updating" "Pulling latest Bilder Docker image and recreating container..." "$TARGET_VERSION"

on_error() {
    local code=$?
    echo "[$(utc_now)] Update failed with exit code ${code}." >&2
    write_status "failed" "Docker update failed (exit code ${code}). Check host logs." "$TARGET_VERSION"
    rm -f "$REQUEST_FILE"
    exit "$code"
}
trap on_error ERR

# 1. Backup Phase 2 catalogue before recreating the container
if [[ "$DO_BACKUP" -eq 1 && -f "${DB_DIR}/catalog.db" ]]; then
    backup_dir="${DB_DIR}/backups"
    mkdir -p "$backup_dir"
    backup_file="${backup_dir}/catalog-$(date -u +%Y%m%dT%H%M%SZ).db"
    cp -p "${DB_DIR}/catalog.db" "$backup_file"
    # Keep the 5 most recent backups
    ls -1t "${backup_dir}"/catalog-*.db 2>/dev/null | tail -n +6 | xargs -r rm -f || true
    echo "[$(utc_now)] Backed up catalog.db to ${backup_file}"
fi

# 2. Pull latest image and recreate only the Bilder container
docker compose pull "$SERVICE_NAME"
docker compose up -d "$SERVICE_NAME"

# 3. Wait for container health endpoint (best-effort; Traefik-only setups may not publish port 8000 on localhost)
NEW_VERSION="unknown"
for _ in $(seq 1 20); do
    if health_json="$(docker compose exec -T "$SERVICE_NAME" python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).read().decode())" 2>/dev/null)"; then
        NEW_VERSION="$(printf '%s' "$health_json" | python3 -c 'import json, sys; print(json.load(sys.stdin).get("version", "unknown"))' 2>/dev/null || echo "unknown")"
        break
    fi
    sleep 2
done

# 4. Prune old dangling images so Raspberry Pi SD cards stay clean
if [[ "$DO_PRUNE" -eq 1 ]]; then
    docker image prune -f >/dev/null 2>&1 || true
fi

rm -f "$REQUEST_FILE"
write_status "completed" "Updated successfully to v${NEW_VERSION}." "$NEW_VERSION"
echo "[$(utc_now)] Bilder update completed (running version: v${NEW_VERSION})."
