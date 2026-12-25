"""Read-only source connectors for inspecting photo archive roots.

Supports any configured source behind a common interface:
- ``filesystem``: local directories, NAS mounts (SMB/NFS), external drives
- ``smb``: direct read-only SMB/CIFS connection (e.g., Synology DiskStation)

Connectors never expose secrets in status responses and never mutate source files.
"""

from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


IGNORED_SYSTEM_ENTRIES = frozenset(
    {
        "@eaDir",
        "#recycle",
        "#snapshot",
        ".DS_Store",
        ".Spotlight-V100",
        ".Trashes",
        ".TemporaryItems",
        "Thumbs.db",
        "desktop.ini",
    }
)


class SourceError(Exception):
    """Raised when a source cannot be reached or read."""


class InvalidSourcePathError(SourceError):
    """Raised when a requested relative path is invalid or escapes the root."""


@dataclass(frozen=True)
class FolderEntry:
    """A single folder discovered at the inspected layer."""

    name: str
    rel_path: str
    modified_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FolderListing:
    """Non-recursive single-layer inspection of a source directory."""

    rel_path: str
    parent_path: str | None
    folders: list[FolderEntry]
    folder_count: int
    file_count: int
    hidden_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "rel_path": self.rel_path,
            "parent_path": self.parent_path,
            "folders": [folder.to_dict() for folder in self.folders],
            "folder_count": self.folder_count,
            "file_count": self.file_count,
            "hidden_count": self.hidden_count,
        }


@dataclass(frozen=True)
class SourceStatus:
    """Sanitized status of the configured photo source (never contains secrets)."""

    configured: bool
    source_type: str
    name: str
    target: str
    username: str | None
    credentials_configured: bool
    read_only_mode: bool
    connected: bool
    message: str
    checked_at: str | None = None
    latency_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_relative_path(raw_path: str | None) -> str:
    """Validate and normalize a relative path within a source root."""

    if not raw_path:
        return ""

    cleaned = raw_path.replace("\\", "/").strip()
    if "\x00" in cleaned:
        raise InvalidSourcePathError("Path contains invalid null byte.")

    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":"):
        raise InvalidSourcePathError("Absolute paths are not allowed.")

    parts: list[str] = []
    for segment in cleaned.split("/"):
        if not segment or segment == ".":
            continue
        if segment == "..":
            raise InvalidSourcePathError("Parent directory traversal is not allowed.")
        parts.append(segment)

    return "/".join(parts)


def parent_of_relative_path(rel_path: str) -> str | None:
    """Return the parent relative path, or None if already at root."""

    if not rel_path:
        return None
    if "/" not in rel_path:
        return ""
    return rel_path.rsplit("/", 1)[0]


def is_hidden_entry(name: str) -> bool:
    """Return True for hidden dotfiles or common NAS/OS metadata directories."""

    return name.startswith(".") or name in IGNORED_SYSTEM_ENTRIES


def format_timestamp(timestamp: float | None) -> str | None:
    """Convert a POSIX timestamp to ISO-8601 UTC string."""

    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


def parse_smb_credentials_file(path: str | Path) -> tuple[str | None, str | None]:
    """Parse a standard Linux CIFS credentials file (username=... / password=...)."""

    cred_path = Path(path).expanduser()
    if not cred_path.is_file():
        raise SourceError(f"Credentials file not found: {cred_path}")

    username: str | None = None
    password: str | None = None

    for raw_line in cred_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "username":
            username = value
        elif key == "password":
            password = value

    return username, password


class SourceConnector(ABC):
    """Abstract read-only interface for any Bilder photo source."""

    source_type: str

    @abstractmethod
    def describe(self) -> SourceStatus:
        """Return sanitized configuration metadata without network I/O."""

    @abstractmethod
    def test_connection(self) -> SourceStatus:
        """Actively verify that the source is reachable and readable."""

    @abstractmethod
    def list_layer(
        self,
        rel_path: str = "",
        *,
        include_hidden: bool = False,
    ) -> FolderListing:
        """List folders and count files at a single directory layer (non-recursive)."""


class UnconfiguredSourceConnector(SourceConnector):
    """Fallback connector used when no source environment variables are set."""

    source_type = "unconfigured"

    def describe(self) -> SourceStatus:
        return SourceStatus(
            configured=False,
            source_type=self.source_type,
            name="No source configured",
            target="",
            username=None,
            credentials_configured=False,
            read_only_mode=True,
            connected=False,
            message=(
                "Configure BILDER_SOURCE_PATH for a mounted folder or "
                "BILDER_SMB_HOST + BILDER_SMB_SHARE for direct SMB access."
            ),
        )

    def test_connection(self) -> SourceStatus:
        now = datetime.now(timezone.utc).isoformat()
        base = self.describe()
        return SourceStatus(
            **{
                **base.to_dict(),
                "checked_at": now,
                "latency_ms": 0,
            }
        )

    def list_layer(
        self,
        rel_path: str = "",
        *,
        include_hidden: bool = False,
    ) -> FolderListing:
        raise SourceError(self.describe().message)


class FilesystemSourceConnector(SourceConnector):
    """Read-only connector for local directories and OS-mounted NAS shares."""

    source_type = "filesystem"

    def __init__(self, *, name: str, root_path: str | Path) -> None:
        self.name = name
        self.root_path = Path(root_path).expanduser()

    def describe(self) -> SourceStatus:
        return SourceStatus(
            configured=True,
            source_type=self.source_type,
            name=self.name,
            target=str(self.root_path),
            username=None,
            credentials_configured=False,
            read_only_mode=True,
            connected=False,
            message="Ready to verify connection.",
        )

    def _resolve_target(self, rel_path: str) -> tuple[str, Path]:
        normalized = normalize_relative_path(rel_path)
        root_resolved = self.root_path.resolve()
        target = (root_resolved / normalized).resolve() if normalized else root_resolved

        if not target.is_relative_to(root_resolved):
            raise InvalidSourcePathError("Requested path escapes the configured source root.")

        return normalized, target

    def test_connection(self) -> SourceStatus:
        started = time.monotonic()
        checked_at = datetime.now(timezone.utc).isoformat()

        try:
            if not self.root_path.exists():
                raise SourceError(f"Path does not exist: {self.root_path}")
            if not self.root_path.is_dir():
                raise SourceError(f"Path is not a directory: {self.root_path}")

            # Verify directory readability without traversing deeper.
            with os.scandir(self.root_path) as iterator:
                next(iterator, None)

            latency_ms = int((time.monotonic() - started) * 1000)
            return SourceStatus(
                configured=True,
                source_type=self.source_type,
                name=self.name,
                target=str(self.root_path),
                username=None,
                credentials_configured=False,
                read_only_mode=True,
                connected=True,
                message="Connected and readable (read-only inspection).",
                checked_at=checked_at,
                latency_ms=latency_ms,
            )
        except Exception as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            return SourceStatus(
                configured=True,
                source_type=self.source_type,
                name=self.name,
                target=str(self.root_path),
                username=None,
                credentials_configured=False,
                read_only_mode=True,
                connected=False,
                message=str(exc),
                checked_at=checked_at,
                latency_ms=latency_ms,
            )

    def list_layer(
        self,
        rel_path: str = "",
        *,
        include_hidden: bool = False,
    ) -> FolderListing:
        normalized, target = self._resolve_target(rel_path)

        if not target.exists():
            raise SourceError(f"Directory does not exist: {normalized or '/'}")
        if not target.is_dir():
            raise SourceError(f"Path is not a directory: {normalized or '/'}")

        folders: list[FolderEntry] = []
        file_count = 0
        hidden_count = 0

        try:
            with os.scandir(target) as entries:
                for entry in entries:
                    if is_hidden_entry(entry.name):
                        hidden_count += 1
                        if not include_hidden:
                            continue

                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue

                    if is_dir:
                        try:
                            mtime = format_timestamp(
                                entry.stat(follow_symlinks=False).st_mtime
                            )
                        except OSError:
                            mtime = None

                        child_rel = (
                            f"{normalized}/{entry.name}" if normalized else entry.name
                        )
                        folders.append(
                            FolderEntry(
                                name=entry.name,
                                rel_path=child_rel,
                                modified_at=mtime,
                            )
                        )
                    else:
                        file_count += 1
        except OSError as exc:
            raise SourceError(f"Could not read directory: {exc}") from exc

        folders.sort(key=lambda item: (item.name.casefold(), item.name))

        return FolderListing(
            rel_path=normalized,
            parent_path=parent_of_relative_path(normalized),
            folders=folders,
            folder_count=len(folders),
            file_count=file_count,
            hidden_count=hidden_count,
        )


class SmbSourceConnector(SourceConnector):
    """Direct read-only SMB/CIFS connector (e.g., Synology DiskStation)."""

    source_type = "smb"

    def __init__(
        self,
        *,
        name: str,
        host: str,
        share: str,
        subpath: str = "",
        username: str | None = None,
        password: str | None = None,
        port: int = 445,
        timeout_seconds: int = 5,
        config_error: str | None = None,
    ) -> None:
        self.name = name
        self.host = host.strip()
        self.share = share.strip().strip("/\\")
        self.subpath = normalize_relative_path(subpath)
        self.username = username
        self.password = password
        self.port = port
        self.timeout_seconds = timeout_seconds
        self.config_error = config_error

    @property
    def display_target(self) -> str:
        base = f"//{self.host}/{self.share}"
        return f"{base}/{self.subpath}" if self.subpath else base

    def _unc_path(self, rel_path: str = "") -> tuple[str, str]:
        normalized = normalize_relative_path(rel_path)
        segments = [self.host, self.share]
        if self.subpath:
            segments.extend(self.subpath.split("/"))
        if normalized:
            segments.extend(normalized.split("/"))
        return normalized, "\\\\" + "\\".join(segments)

    def _smb_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "port": self.port,
            "connection_timeout": self.timeout_seconds,
        }
        if self.username is not None:
            kwargs["username"] = self.username
        if self.password is not None:
            kwargs["password"] = self.password
        return kwargs

    def describe(self) -> SourceStatus:
        return SourceStatus(
            configured=bool(self.host and self.share),
            source_type=self.source_type,
            name=self.name,
            target=self.display_target,
            username=self.username,
            credentials_configured=bool(self.username or self.password),
            read_only_mode=True,
            connected=False,
            message="Ready to verify SMB connection.",
        )

    def test_connection(self) -> SourceStatus:
        started = time.monotonic()
        checked_at = datetime.now(timezone.utc).isoformat()

        if self.config_error:
            return SourceStatus(
                configured=False,
                source_type=self.source_type,
                name=self.name,
                target=self.display_target,
                username=self.username,
                credentials_configured=bool(self.username or self.password),
                read_only_mode=True,
                connected=False,
                message=self.config_error,
                checked_at=checked_at,
                latency_ms=0,
            )

        if not self.host or not self.share:
            return SourceStatus(
                configured=False,
                source_type=self.source_type,
                name=self.name,
                target=self.display_target,
                username=self.username,
                credentials_configured=bool(self.username or self.password),
                read_only_mode=True,
                connected=False,
                message="BILDER_SMB_HOST and BILDER_SMB_SHARE must both be configured.",
                checked_at=checked_at,
                latency_ms=0,
            )

        try:
            import smbclient
        except ImportError as exc:
            return SourceStatus(
                configured=True,
                source_type=self.source_type,
                name=self.name,
                target=self.display_target,
                username=self.username,
                credentials_configured=bool(self.username or self.password),
                read_only_mode=True,
                connected=False,
                message=f"smbprotocol is not installed: {exc}",
                checked_at=checked_at,
                latency_ms=0,
            )

        try:
            _, unc_root = self._unc_path("")
            with smbclient.scandir(unc_root, **self._smb_kwargs()) as entries:
                next(entries, None)

            latency_ms = int((time.monotonic() - started) * 1000)
            return SourceStatus(
                configured=True,
                source_type=self.source_type,
                name=self.name,
                target=self.display_target,
                username=self.username,
                credentials_configured=bool(self.username or self.password),
                read_only_mode=True,
                connected=True,
                message="Connected to SMB share (read-only inspection).",
                checked_at=checked_at,
                latency_ms=latency_ms,
            )
        except Exception as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            return SourceStatus(
                configured=True,
                source_type=self.source_type,
                name=self.name,
                target=self.display_target,
                username=self.username,
                credentials_configured=bool(self.username or self.password),
                read_only_mode=True,
                connected=False,
                message=f"SMB connection failed: {exc}",
                checked_at=checked_at,
                latency_ms=latency_ms,
            )

    def list_layer(
        self,
        rel_path: str = "",
        *,
        include_hidden: bool = False,
    ) -> FolderListing:
        try:
            import smbclient
        except ImportError as exc:
            raise SourceError(f"smbprotocol is not installed: {exc}") from exc

        normalized, unc_target = self._unc_path(rel_path)

        folders: list[FolderEntry] = []
        file_count = 0
        hidden_count = 0

        try:
            with smbclient.scandir(unc_target, **self._smb_kwargs()) as entries:
                for entry in entries:
                    if is_hidden_entry(entry.name):
                        hidden_count += 1
                        if not include_hidden:
                            continue

                    if entry.is_dir(follow_symlinks=False):
                        try:
                            mtime = format_timestamp(
                                entry.stat(follow_symlinks=False).st_mtime
                            )
                        except OSError:
                            mtime = None

                        child_rel = (
                            f"{normalized}/{entry.name}" if normalized else entry.name
                        )
                        folders.append(
                            FolderEntry(
                                name=entry.name,
                                rel_path=child_rel,
                                modified_at=mtime,
                            )
                        )
                    else:
                        file_count += 1
        except Exception as exc:
            raise SourceError(f"Could not list SMB directory: {exc}") from exc

        folders.sort(key=lambda item: (item.name.casefold(), item.name))

        return FolderListing(
            rel_path=normalized,
            parent_path=parent_of_relative_path(normalized),
            folders=folders,
            folder_count=len(folders),
            file_count=file_count,
            hidden_count=hidden_count,
        )


def load_source_from_env(
    environ: dict[str, str] | None = None,
) -> SourceConnector:
    """Construct the active SourceConnector from environment variables."""

    env = environ if environ is not None else dict(os.environ)

    source_name = env.get("BILDER_SOURCE_NAME", "").strip()
    source_type = env.get("BILDER_SOURCE_TYPE", "").strip().lower()
    source_path = env.get("BILDER_SOURCE_PATH", "").strip()
    smb_host = env.get("BILDER_SMB_HOST", "").strip()
    smb_share = env.get("BILDER_SMB_SHARE", "").strip()

    if not source_type:
        if smb_host:
            source_type = "smb"
        elif source_path:
            source_type = "filesystem"
        elif Path("/data/photos").is_dir():
            source_type = "filesystem"
            source_path = "/data/photos"

    if source_type == "smb":
        username = env.get("BILDER_SMB_USERNAME") or None
        password = env.get("BILDER_SMB_PASSWORD") or None
        cred_file = env.get("BILDER_SMB_CREDENTIALS_FILE", "").strip()

        config_error: str | None = None
        if cred_file and (username is None or password is None):
            try:
                file_user, file_pass = parse_smb_credentials_file(cred_file)
                username = username or file_user
                password = password or file_pass
            except (SourceError, OSError) as exc:
                config_error = str(exc)

        port_raw = env.get("BILDER_SMB_PORT", "445").strip()
        try:
            port = int(port_raw)
        except ValueError:
            port = 445

        return SmbSourceConnector(
            name=source_name or f"SMB ({smb_host}/{smb_share})".strip(),
            host=smb_host,
            share=smb_share,
            subpath=env.get("BILDER_SMB_SUBPATH", ""),
            username=username,
            password=password,
            port=port,
            config_error=config_error,
        )

    if source_type == "filesystem" and source_path:
        return FilesystemSourceConnector(
            name=source_name or Path(source_path).name or "Filesystem Source",
            root_path=source_path,
        )

    return UnconfiguredSourceConnector()
