"""Lazy on-demand disk-cached thumbnail generator for fast browsing on Pi 4 and LAN.

Thumbnails are persisted under <catalog_db_dir>/thumbnails (or BILDER_THUMBNAIL_DIR),
keyed by file_version_id and sharded into 100 subdirectories (00..99). The canonical
photo archive is strictly read-only and never modified.
"""

from __future__ import annotations

import io
import os
import threading
from pathlib import Path
from typing import Any

from .raw_preview import RAW_PREVIEW_EXTENSIONS, extract_embedded_jpeg

try:
    from PIL import Image, ImageOps, features

    _HAS_PILLOW = True
    _HAS_WEBP = bool(features.check("webp"))
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    _HAS_PILLOW = False
    _HAS_WEBP = False

try:
    import pillow_heif  # type: ignore[import-untyped]

    pillow_heif.register_heif_opener()
    _HAS_HEIF = True
except ImportError:
    _HAS_HEIF = False

HEIF_EXTENSIONS = frozenset({".heic", ".heif"})


def heif_supported() -> bool:
    """Return True when Pillow can decode HEIC/HEIF files via pillow-heif."""

    return _HAS_PILLOW and _HAS_HEIF

THUMBNAIL_PRESETS: dict[str, tuple[int, int]] = {
    # preset_name: (max_dimension_px, quality)
    "thumb": (400, 80),
    "medium": (1400, 84),
}

_THUMB_EXTENSIONS = frozenset({".webp", ".jpg", ".jpeg"})


def _output_format() -> tuple[str, str, str]:
    if _HAS_WEBP:
        return "WEBP", ".webp", "image/webp"
    return "JPEG", ".jpg", "image/jpeg"


def save_pil_thumbnail(
    pil_image: Any,
    *,
    cache_dir: Path,
    file_version_id: int,
    size: str = "thumb",
) -> tuple[Path, str] | None:
    """Save a cached thumbnail from an already-decoded, EXIF-oriented RGB PIL Image."""

    if not _HAS_PILLOW or Image is None:
        return None
    preset = THUMBNAIL_PRESETS.get(size)
    if preset is None:
        return None

    max_dim, quality = preset
    pil_fmt, ext, media_type = _output_format()
    shard_dir = cache_dir / f"{file_version_id % 100:02d}"
    target = shard_dir / f"fv_{file_version_id}_{size}{ext}"
    if target.is_file() and target.stat().st_size > 0:
        return target, media_type

    try:
        shard_dir.mkdir(parents=True, exist_ok=True)
        work = pil_image.copy()
        if work.mode != "RGB":
            work = work.convert("RGB")
        resampling = getattr(Image, "Resampling", Image).LANCZOS
        work.thumbnail((max_dim, max_dim), resampling)

        tmp_name = f".tmp_{os.getpid()}_{threading.get_ident()}_{file_version_id}_{size}{ext}"
        tmp_path = shard_dir / tmp_name
        try:
            save_kwargs: dict[str, Any] = {"quality": quality}
            if pil_fmt == "JPEG":
                save_kwargs["optimize"] = True
                save_kwargs["progressive"] = True
            elif pil_fmt == "WEBP":
                save_kwargs["method"] = 2
            work.save(tmp_path, format=pil_fmt, **save_kwargs)
            os.replace(tmp_path, target)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return target, media_type
    except Exception:
        return None


def get_or_create_thumbnail(
    source_path: Path,
    *,
    cache_dir: Path,
    file_version_id: int,
    size: str = "thumb",
) -> tuple[Path, str] | None:
    """Return (cached_path, media_type) for a photo FileVersion, generating lazily on cache miss.

    Supports both standard images and camera RAW files (via embedded JPEG extraction).
    Returns None when Pillow is unavailable or the source cannot be decoded.
    """

    if not _HAS_PILLOW or Image is None or ImageOps is None:
        return None
    preset = THUMBNAIL_PRESETS.get(size)
    if preset is None:
        return None

    max_dim, _quality = preset
    _pil_fmt, ext, media_type = _output_format()
    shard_dir = cache_dir / f"{file_version_id % 100:02d}"
    target = shard_dir / f"fv_{file_version_id}_{size}{ext}"

    if target.is_file() and target.stat().st_size > 0:
        return target, media_type

    try:
        if source_path.suffix.lower() in RAW_PREVIEW_EXTENSIONS:
            jpeg_bytes = extract_embedded_jpeg(source_path)
            if not jpeg_bytes:
                return None
            with Image.open(io.BytesIO(jpeg_bytes)) as img:
                oriented = ImageOps.exif_transpose(img)
                return save_pil_thumbnail(
                    oriented,
                    cache_dir=cache_dir,
                    file_version_id=file_version_id,
                    size=size,
                )

        with Image.open(source_path) as img:
            if img.format == "JPEG":
                try:
                    img.draft("RGB", (max_dim * 2, max_dim * 2))
                except Exception:
                    pass
            oriented = ImageOps.exif_transpose(img)
            return save_pil_thumbnail(
                oriented,
                cache_dir=cache_dir,
                file_version_id=file_version_id,
                size=size,
            )
    except Exception:
        return None


def get_thumbnail_cache_stats(cache_dir: Path) -> dict[str, Any]:
    """Return cached thumbnail file count and total disk bytes."""

    file_count = 0
    total_bytes = 0
    if cache_dir.is_dir():
        for root_str, _dirs, files in os.walk(cache_dir):
            root_path = Path(root_str)
            for fname in files:
                if fname.startswith(".tmp_"):
                    continue
                fpath = root_path / fname
                if fpath.suffix.lower() not in _THUMB_EXTENSIONS:
                    continue
                try:
                    total_bytes += fpath.stat().st_size
                    file_count += 1
                except OSError:
                    continue

    return {
        "path": str(cache_dir),
        "enabled": _HAS_PILLOW,
        "format": "webp" if _HAS_WEBP else "jpeg",
        "file_count": file_count,
        "total_bytes": total_bytes,
    }


def clear_thumbnail_cache(cache_dir: Path) -> dict[str, Any]:
    """Delete all generated thumbnail files inside cache_dir (they regenerate lazily)."""

    removed_files = 0
    freed_bytes = 0
    if cache_dir.is_dir():
        for root_str, _dirs, files in os.walk(cache_dir):
            root_path = Path(root_str)
            for fname in files:
                fpath = root_path / fname
                if fpath.suffix.lower() not in _THUMB_EXTENSIONS and not fname.startswith(".tmp_"):
                    continue
                try:
                    size = fpath.stat().st_size
                    fpath.unlink()
                    removed_files += 1
                    freed_bytes += size
                except OSError:
                    continue

    return {
        "removed_files": removed_files,
        "freed_bytes": freed_bytes,
        "cache": get_thumbnail_cache_stats(cache_dir),
    }
