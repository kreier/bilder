"""Perceptual image fingerprinting (pHash, dHash, aHash, color histogram) for Phase 6.

Uses Pillow when installed for fast C-accelerated decoding of JPEG/PNG/WebP/TIFF/GIF/BMP
(including JPEG draft-mode acceleration suitable for Raspberry Pi 4), and includes a
pure-Python standard-library PNG/BMP fallback decoder so tests and minimal environments
work without native image libraries.
"""

from __future__ import annotations

import io
import math
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .raw_preview import RAW_PREVIEW_EXTENSIONS, extract_embedded_jpeg

try:
    from PIL import Image, ImageOps

    _HAS_PILLOW = True
except ImportError:  # pragma: no cover - exercised when Pillow is absent
    Image = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    _HAS_PILLOW = False

try:
    import pillow_heif  # type: ignore[import-untyped]

    pillow_heif.register_heif_opener()
    _HAS_HEIF = True
except ImportError:
    _HAS_HEIF = False

ANALYZABLE_IMAGE_EXTENSIONS: frozenset[str] = (
    frozenset(
        {
            ".jpg",
            ".jpeg",
            ".png",
            ".webp",
            ".gif",
            ".bmp",
            ".tif",
            ".tiff",
            ".heic",
            ".heif",
        }
    )
    | RAW_PREVIEW_EXTENSIONS
)

# Precomputed 1D DCT-II basis for top-8 frequencies over N=32 samples
_DCT_N = 32
_DCT_K = 8
_DCT_COS: tuple[tuple[float, ...], ...] = tuple(
    tuple(
        math.cos(((2 * x + 1) * u * math.pi) / (2 * _DCT_N))
        for x in range(_DCT_N)
    )
    for u in range(_DCT_K)
)


@dataclass(frozen=True)
class VisualSignature:
    phash_64: str
    dhash_64: str
    ahash_64: str
    color_hist: list[float]
    decoder: str


def pillow_available() -> bool:
    """Return True when Pillow is available for full-format image decoding."""

    return _HAS_PILLOW


def hamming_distance_hex(hex_a: str, hex_b: str) -> int:
    """Return the Hamming distance (differing bit count) between two hex hashes."""

    return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()


def histogram_similarity(
    hist_a: list[float] | None,
    hist_b: list[float] | None,
) -> float:
    """Return normalized RGB histogram intersection similarity in [0.0, 1.0]."""

    if not hist_a or not hist_b or len(hist_a) != len(hist_b):
        return 0.5
    # 3 channels each sum to ~1.0 -> max total intersection = 3.0
    channels = max(1, len(hist_a) // 4)
    total = sum(min(a, b) for a, b in zip(hist_a, hist_b))
    return max(0.0, min(1.0, total / channels))


def combined_visual_similarity(
    *,
    phash_a: str,
    dhash_a: str,
    hist_a: list[float] | None,
    phash_b: str,
    dhash_b: str,
    hist_b: list[float] | None,
) -> tuple[int, int, float]:
    """Compute (phash_distance, dhash_distance, combined_similarity_0_to_1)."""

    p_dist = hamming_distance_hex(phash_a, phash_b)
    d_dist = hamming_distance_hex(dhash_a, dhash_b)
    p_sim = max(0.0, 1.0 - p_dist / 64.0)
    d_sim = max(0.0, 1.0 - d_dist / 64.0)
    c_sim = histogram_similarity(hist_a, hist_b)
    combined = 0.55 * p_sim + 0.30 * d_sim + 0.15 * c_sim
    return p_dist, d_dist, round(combined, 4)


# ---------------------------------------------------------------------------
# Pure-Python math: 64-bit pHash (DCT), dHash, aHash, and 12-bin color hist
# ---------------------------------------------------------------------------


def _resize_rgb_grid(
    rgb: list[tuple[int, int, int]],
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
) -> list[tuple[float, float, float]]:
    """Area-average downsample/resample an RGB pixel buffer to dst_w x dst_h."""

    out: list[tuple[float, float, float]] = []
    for dy in range(dst_h):
        y0 = (dy * src_h) // dst_h
        y1 = max(y0 + 1, ((dy + 1) * src_h) // dst_h)
        for dx in range(dst_w):
            x0 = (dx * src_w) // dst_w
            x1 = max(x0 + 1, ((dx + 1) * src_w) // dst_w)
            sr = sg = sb = 0
            count = 0
            for y in range(y0, min(y1, src_h)):
                row_off = y * src_w
                for x in range(x0, min(x1, src_w)):
                    r, g, b = rgb[row_off + x]
                    sr += r
                    sg += g
                    sb += b
                    count += 1
            if count == 0:
                out.append((0.0, 0.0, 0.0))
            else:
                out.append((sr / count, sg / count, sb / count))
    return out


def _rgb_to_luma(r: float, g: float, b: float) -> float:
    return 0.299 * r + 0.587 * g + 0.114 * b


def _compute_phash_from_32x32(gray32: list[list[float]]) -> str:
    """Compute a 64-bit DCT perceptual hash from a 32x32 grayscale matrix."""

    # Row-wise 1D DCT (only first 8 frequencies needed)
    row_dct: list[list[float]] = []
    for y in range(_DCT_N):
        row = gray32[y]
        row_dct.append(
            [
                sum(row[x] * _DCT_COS[u][x] for x in range(_DCT_N))
                for u in range(_DCT_K)
            ]
        )

    # Column-wise 1D DCT on the 8 columns (only first 8 frequencies needed)
    coeffs: list[float] = []
    for v in range(_DCT_K):
        cos_v = _DCT_COS[v]
        for u in range(_DCT_K):
            val = sum(row_dct[y][u] * cos_v[y] for y in range(_DCT_N))
            coeffs.append(val)

    # Median of 63 AC coefficients (excluding DC coeff[0])
    ac = sorted(coeffs[1:])
    median = ac[len(ac) // 2]

    bits = 0
    for idx, coeff in enumerate(coeffs):
        if coeff > median:
            bits |= 1 << (63 - idx)
    return f"{bits:016x}"


def _compute_dhash_from_9x8(gray9x8: list[list[float]]) -> str:
    """Compute a 64-bit horizontal gradient difference hash from a 9x8 matrix."""

    bits = 0
    bit_pos = 63
    for y in range(8):
        row = gray9x8[y]
        for x in range(8):
            if row[x] > row[x + 1]:
                bits |= 1 << bit_pos
            bit_pos -= 1
    return f"{bits:016x}"


def _compute_ahash_from_8x8(gray8x8: list[float]) -> str:
    """Compute a 64-bit average hash from 64 grayscale samples."""

    avg = sum(gray8x8) / 64.0
    bits = 0
    for idx, val in enumerate(gray8x8):
        if val >= avg:
            bits |= 1 << (63 - idx)
    return f"{bits:016x}"


def _compute_color_hist(rgb32: list[tuple[float, float, float]]) -> list[float]:
    """Compute a normalized 12-bin (4 bins x R, G, B) color signature."""

    bins = [0.0] * 12
    n = float(len(rgb32) or 1)
    for r, g, b in rgb32:
        bins[min(3, int(r) // 64)] += 1.0
        bins[4 + min(3, int(g) // 64)] += 1.0
        bins[8 + min(3, int(b) // 64)] += 1.0
    return [round(v / n, 4) for v in bins]


def _signature_from_rgb_buffer(
    rgb: list[tuple[int, int, int]],
    width: int,
    height: int,
    *,
    decoder: str,
) -> VisualSignature:
    rgb32 = _resize_rgb_grid(rgb, width, height, 32, 32)
    gray32 = [
        [_rgb_to_luma(*rgb32[y * 32 + x]) for x in range(32)]
        for y in range(32)
    ]

    rgb9x8 = _resize_rgb_grid(rgb, width, height, 9, 8)
    gray9x8 = [
        [_rgb_to_luma(*rgb9x8[y * 9 + x]) for x in range(9)]
        for y in range(8)
    ]

    rgb8x8 = _resize_rgb_grid(rgb, width, height, 8, 8)
    gray8x8 = [_rgb_to_luma(*px) for px in rgb8x8]

    return VisualSignature(
        phash_64=_compute_phash_from_32x32(gray32),
        dhash_64=_compute_dhash_from_9x8(gray9x8),
        ahash_64=_compute_ahash_from_8x8(gray8x8),
        color_hist=_compute_color_hist(rgb32),
        decoder=decoder,
    )


# ---------------------------------------------------------------------------
# Pillow fast path
# ---------------------------------------------------------------------------


def _compute_with_pillow(
    path: Path,
    *,
    thumbnail_cache_dir: Path | None = None,
    file_version_id: int | None = None,
) -> VisualSignature | None:
    if Image is None or ImageOps is None:
        return None
    ext = path.suffix.lower()
    if ext in {".heic", ".heif"} and not _HAS_HEIF:
        return None
    try:
        source_obj: Any = path
        if ext in RAW_PREVIEW_EXTENSIONS:
            jpeg_bytes = extract_embedded_jpeg(path)
            if not jpeg_bytes:
                return None
            source_obj = io.BytesIO(jpeg_bytes)

        with Image.open(source_obj) as img:
            # Fast libjpeg subsampled decode for large camera JPEGs
            if img.format == "JPEG":
                try:
                    draft_target = (
                        (800, 800)
                        if thumbnail_cache_dir is not None and file_version_id is not None
                        else (64, 64)
                    )
                    img.draft("RGB", draft_target)
                except Exception:
                    pass
            transposed = ImageOps.exif_transpose(img)
            rgb_img = transposed.convert("RGB")

            # Warm 400px thumbnail cache during the same decode when requested
            if thumbnail_cache_dir is not None and file_version_id is not None:
                from .thumbnails import save_pil_thumbnail

                save_pil_thumbnail(
                    rgb_img,
                    cache_dir=thumbnail_cache_dir,
                    file_version_id=file_version_id,
                    size="thumb",
                )

            resampling = getattr(Image, "Resampling", Image).LANCZOS
            small32 = rgb_img.resize((32, 32), resampling)
            get_pixels32 = getattr(small32, "get_flattened_data", small32.getdata)
            rgb32_raw = list(get_pixels32())
            rgb32 = [(float(r), float(g), float(b)) for r, g, b in rgb32_raw]
            gray32 = [
                [_rgb_to_luma(*rgb32[y * 32 + x]) for x in range(32)]
                for y in range(32)
            ]

            small9x8 = rgb_img.convert("L").resize((9, 8), resampling)
            get_pixels9 = getattr(small9x8, "get_flattened_data", small9x8.getdata)
            g9_raw = list(get_pixels9())
            gray9x8 = [
                [float(g9_raw[y * 9 + x]) for x in range(9)]
                for y in range(8)
            ]

            small8x8 = rgb_img.convert("L").resize((8, 8), resampling)
            get_pixels8 = getattr(small8x8, "get_flattened_data", small8x8.getdata)
            gray8x8 = [float(v) for v in get_pixels8()]

            return VisualSignature(
                phash_64=_compute_phash_from_32x32(gray32),
                dhash_64=_compute_dhash_from_9x8(gray9x8),
                ahash_64=_compute_ahash_from_8x8(gray8x8),
                color_hist=_compute_color_hist(rgb32),
                decoder="pillow",
            )
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Pure-Python standard-library PNG & BMP fallback decoder
# ---------------------------------------------------------------------------


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_stdlib(data: bytes) -> tuple[int, int, list[tuple[int, int, int]]] | None:
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None

    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    idat = bytearray()

    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_start = pos + 8
        chunk_end = chunk_start + length
        if chunk_end + 4 > len(data):
            break
        payload = data[chunk_start:chunk_end]
        if chunk_type == b"IHDR" and length >= 13:
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(
                ">IIBBBBB", payload[:13]
            )
        elif chunk_type == b"IDAT":
            idat.extend(payload)
        elif chunk_type == b"IEND":
            break
        pos = chunk_end + 4

    if width <= 0 or height <= 0 or bit_depth != 8 or interlace != 0 or not idat:
        return None

    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    bpp = channels_map.get(color_type)
    if bpp is None:
        return None

    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error:
        return None

    stride = width * bpp
    expected = (stride + 1) * height
    if len(raw) < expected:
        return None

    prev_row = bytearray(stride)
    pixels: list[tuple[int, int, int]] = []
    idx = 0

    for _y in range(height):
        flt = raw[idx]
        idx += 1
        cur = bytearray(raw[idx : idx + stride])
        idx += stride

        if flt == 1:  # Sub
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif flt == 2:  # Up
            for i in range(stride):
                cur[i] = (cur[i] + prev_row[i]) & 0xFF
        elif flt == 3:  # Average
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((left + prev_row[i]) >> 1)) & 0xFF
        elif flt == 4:  # Paeth
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                up_left = prev_row[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        elif flt != 0:
            return None

        if color_type == 0:
            for x in range(width):
                v = cur[x]
                pixels.append((v, v, v))
        elif color_type == 2:
            for x in range(0, stride, 3):
                pixels.append((cur[x], cur[x + 1], cur[x + 2]))
        elif color_type == 4:
            for x in range(0, stride, 2):
                v = cur[x]
                pixels.append((v, v, v))
        elif color_type == 6:
            for x in range(0, stride, 4):
                pixels.append((cur[x], cur[x + 1], cur[x + 2]))

        prev_row = cur

    return width, height, pixels


def _decode_bmp_stdlib(data: bytes) -> tuple[int, int, list[tuple[int, int, int]]] | None:
    if len(data) < 54 or data[:2] != b"BM":
        return None
    pixel_offset = struct.unpack("<I", data[10:14])[0]
    width, raw_height = struct.unpack("<ii", data[18:26])
    bpp = struct.unpack("<H", data[28:30])[0]
    compression = struct.unpack("<I", data[30:34])[0]
    if width <= 0 or raw_height == 0 or compression != 0 or bpp not in (24, 32):
        return None

    top_down = raw_height < 0
    height = abs(raw_height)
    bytes_per_px = bpp // 8
    row_stride = ((width * bytes_per_px + 3) // 4) * 4
    if pixel_offset + row_stride * height > len(data):
        return None

    pixels: list[tuple[int, int, int]] = []
    rows = range(height) if top_down else range(height - 1, -1, -1)
    for y in rows:
        base = pixel_offset + y * row_stride
        for x in range(width):
            off = base + x * bytes_per_px
            b, g, r = data[off], data[off + 1], data[off + 2]
            pixels.append((r, g, b))
    return width, height, pixels


def _compute_with_stdlib(path: Path) -> VisualSignature | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None

    decoded = _decode_png_stdlib(data) or _decode_bmp_stdlib(data)
    if decoded is None:
        return None

    width, height, pixels = decoded
    return _signature_from_rgb_buffer(pixels, width, height, decoder="stdlib")


def compute_visual_signature(
    path: Path,
    *,
    thumbnail_cache_dir: Path | None = None,
    file_version_id: int | None = None,
) -> VisualSignature | None:
    """Compute perceptual hashes + color signature for an image file, or None if undecodable."""

    if not path.is_file():
        return None

    if _HAS_PILLOW:
        sig = _compute_with_pillow(
            path,
            thumbnail_cache_dir=thumbnail_cache_dir,
            file_version_id=file_version_id,
        )
        if sig is not None:
            return sig

    return _compute_with_stdlib(path)
