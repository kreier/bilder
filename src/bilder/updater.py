"""Application update checker and opt-in host-trigger coordination.

Checks GitHub Releases for newer Bilder versions using only the Python standard
library and supports a safe, socket-free file trigger in ``/data/db`` so a host
script (``scripts/update-docker.sh --check-trigger``) on a Raspberry Pi can
pull and recreate the Docker container without exposing ``docker.sock`` inside
the unprivileged container.
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import __version__

DEFAULT_UPDATE_REPO = "kreier/bilder"
DEFAULT_CACHE_TTL_SECONDS = 900  # 15 minutes
SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    return _utc_now().isoformat()


def parse_semver(version: str | None) -> tuple[int, int, int] | None:
    """Parse a SemVer string like 'v0.3.1' or '0.3.1' into a comparable tuple."""

    if not version:
        return None
    match = SEMVER_RE.match(version.strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def is_newer_version(current: str, latest: str | None) -> bool:
    """Return True if latest is strictly newer than current by SemVer."""

    cur_tuple = parse_semver(current)
    lat_tuple = parse_semver(latest)
    if cur_tuple is None or lat_tuple is None:
        return False
    return lat_tuple > cur_tuple


def is_running_in_docker() -> bool:
    """Return True when executing inside a Docker container."""

    override = os.environ.get("BILDER_IN_DOCKER", "").strip().lower()
    if override in {"1", "true", "yes"}:
        return True
    if override in {"0", "false", "no"}:
        return False
    return Path("/.dockerenv").is_file()


def fetch_latest_github_release(
    repo: str = DEFAULT_UPDATE_REPO,
    *,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Fetch the latest published GitHub Release metadata for repo."""

    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"bilder/{__version__}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))

    tag_name = str(payload.get("tag_name") or "").strip()
    return {
        "latest_version": tag_name.lstrip("v") or None,
        "latest_tag": tag_name or None,
        "release_name": payload.get("name") or tag_name or None,
        "release_url": payload.get("html_url")
        or f"https://github.com/{repo}/releases",
        "published_at": payload.get("published_at"),
    }


class UpdateTriggerDisabledError(Exception):
    """Raised when an update trigger is requested without opt-in configuration."""


class UpdateAlreadyPendingError(Exception):
    """Raised when an update request is already pending or running."""


class UpdateManager:
    """Thread-safe release checker and opt-in host update trigger coordinator."""

    def __init__(
        self,
        *,
        state_dir: Path,
        repo: str | None = None,
        current_version: str = __version__,
        trigger_enabled: bool | None = None,
        in_docker: bool | None = None,
        cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        fetcher: Any = None,
    ) -> None:
        self.state_dir = state_dir
        self.repo = (
            repo
            if repo is not None
            else os.environ.get("BILDER_UPDATE_REPO", DEFAULT_UPDATE_REPO).strip()
            or DEFAULT_UPDATE_REPO
        )
        self.current_version = current_version
        if trigger_enabled is not None:
            self.trigger_enabled = trigger_enabled
        else:
            self.trigger_enabled = os.environ.get(
                "BILDER_ENABLE_UPDATE_TRIGGER", ""
            ).strip().lower() in {"1", "true", "yes"}
        self.in_docker = in_docker if in_docker is not None else is_running_in_docker()
        self.cache_ttl = timedelta(seconds=cache_ttl_seconds)
        self._fetcher = fetcher or fetch_latest_github_release

        self._lock = threading.Lock()
        self._cached_release: dict[str, Any] | None = None
        self._cached_at: datetime | None = None
        self._last_error: str | None = None

    @property
    def request_file(self) -> Path:
        return self.state_dir / ".update-request.json"

    @property
    def status_file(self) -> Path:
        return self.state_dir / ".update-status.json"

    def _read_json_file(self, path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _read_trigger_status(self) -> dict[str, Any]:
        pending = self._read_json_file(self.request_file)
        host_status = self._read_json_file(self.status_file)

        if pending is not None:
            state = "requested"
            if host_status and host_status.get("state") == "updating":
                state = "updating"
            return {
                "state": state,
                "requested_at": pending.get("requested_at"),
                "target_version": pending.get("target_version"),
                "updated_at": host_status.get("updated_at") if host_status else None,
                "message": (
                    host_status.get("message")
                    if host_status and state == "updating"
                    else "Update requested — waiting for host scripts/update-docker.sh watcher."
                ),
            }

        if host_status is not None:
            return {
                "state": str(host_status.get("state") or "idle"),
                "requested_at": host_status.get("requested_at"),
                "target_version": host_status.get("target_version"),
                "updated_at": host_status.get("updated_at"),
                "message": host_status.get("message"),
            }

        return {
            "state": "idle",
            "requested_at": None,
            "target_version": None,
            "updated_at": None,
            "message": None,
        }

    def check(self, *, force: bool = False) -> dict[str, Any]:
        """Return release check status (using cache unless force=True)."""

        now = _utc_now()
        should_fetch = force
        with self._lock:
            if (
                not should_fetch
                and (
                    self._cached_at is None
                    or (now - self._cached_at) >= self.cache_ttl
                )
            ):
                should_fetch = True

        if should_fetch:
            try:
                release_info = self._fetcher(self.repo)
                with self._lock:
                    self._cached_release = release_info
                    self._cached_at = _utc_now()
                    self._last_error = None
            except (urllib.error.URLError, OSError, ValueError, RuntimeError) as exc:
                with self._lock:
                    self._cached_at = _utc_now()
                    self._last_error = f"Could not check GitHub releases: {exc}"

        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        """Return the current cached update status and host trigger state."""

        with self._lock:
            release = dict(self._cached_release) if self._cached_release else None
            checked_at = self._cached_at.isoformat() if self._cached_at else None
            error = self._last_error

        latest_version = release.get("latest_version") if release else None
        update_available = is_newer_version(self.current_version, latest_version)

        update_command = (
            "./scripts/update-docker.sh"
            if self.in_docker
            else "git pull && .venv/bin/pip install -e . && npm --prefix frontend install"
        )

        return {
            "repo": self.repo,
            "current_version": self.current_version,
            "latest_version": latest_version,
            "latest_tag": release.get("latest_tag") if release else None,
            "release_name": release.get("release_name") if release else None,
            "release_url": (
                release.get("release_url")
                if release
                else f"https://github.com/{self.repo}/releases"
            ),
            "published_at": release.get("published_at") if release else None,
            "update_available": update_available,
            "checked_at": checked_at,
            "error": error,
            "running_in_docker": self.in_docker,
            "trigger_enabled": self.trigger_enabled,
            "trigger": self._read_trigger_status(),
            "update_command": update_command,
        }

    def request_update(self, *, target_version: str | None = None) -> dict[str, Any]:
        """Write an opt-in .update-request.json trigger file for the Pi4 host watcher."""

        if not self.trigger_enabled:
            raise UpdateTriggerDisabledError(
                "Host update trigger is disabled. Set BILDER_ENABLE_UPDATE_TRIGGER=true "
                "and schedule scripts/update-docker.sh --check-trigger on the Docker host, "
                "or run ./scripts/update-docker.sh manually over SSH."
            )

        with self._lock:
            if self.request_file.is_file():
                raise UpdateAlreadyPendingError(
                    "An update request is already pending."
                )

            resolved_target = target_version
            if not resolved_target and self._cached_release:
                resolved_target = self._cached_release.get("latest_version")

            self.state_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "requested_at": _utc_now_iso(),
                "current_version": self.current_version,
                "target_version": resolved_target or "latest",
            }
            tmp_file = self.request_file.with_suffix(".tmp")
            tmp_file.write_text(
                json.dumps(payload, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            os.replace(tmp_file, self.request_file)

        return self.get_status()
