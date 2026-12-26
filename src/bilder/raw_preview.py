"""Pure-Python embedded JPEG preview extractor for camera RAW files.

Supports Nikon NEF, Canon CR2, Sony ARW, Adobe DNG, Olympus ORF, Panasonic RW2,
Pentax PEF, Samsung SRW, and Fujifilm RAF without external libraw/dcraw binaries.

Strategy:
1. Parse TIFF IFD0 / SubIFDs for explicit JPEGInterchangeFormat (0x0201) +
   JPEGInterchangeFormatLength (0x0202) tags and pick the largest valid embedded JPEG.
2. Fall back to scanning the header window (up to 6 MB) for embedded JPEG SOI..EOI
   streams (e.g. Fujifilm RAF / CR3 / Panasonic RW2 preview blocks).
"""

from __future__ import annotations

import struct
from pathlib import Path

RAW_PREVIEW_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".dng",
        ".nef",
        ".cr2",
        ".cr3",
        ".arw",
        ".orf",
        ".rw2",
        ".raf",
        ".pef",
        ".srw",
    }
)

_MIN_PREVIEW_BYTES = 2048
_MAX_SCAN_BYTES = 6 * 1024 * 1024


def _read_u16(buf: bytes, off: int, endian: str) -> int:
    return struct.unpack_from(f"{endian}H", buf, off)[0]


def _read_u32(buf: bytes, off: int, endian: str) -> int:
    return struct.unpack_from(f"{endian}I", buf, off)[0]


def _collect_tiff_jpeg_ranges(data: bytes) -> list[tuple[int, int]]:
    """Inspect TIFF IFDs and SubIFDs for (offset, length) of embedded JPEGs."""

    if len(data) < 16:
        return []
    bom = data[:2]
    if bom == b"II":
        endian = "<"
    elif bom == b"MM":
        endian = ">"
    else:
        return []

    magic = _read_u16(data, 2, endian)
    if magic not in (42, 0x0055, 0x4F52):  # TIFF, RW2, ORF
        return []

    first_ifd = _read_u32(data, 4, endian)
    visited: set[int] = set()
    queue: list[int] = [first_ifd]
    ranges: list[tuple[int, int]] = []

    while queue and len(visited) < 32:
        ifd_off = queue.pop(0)
        if ifd_off <= 0 or ifd_off in visited or ifd_off + 2 > len(data):
            continue
        visited.add(ifd_off)

        entry_count = _read_u16(data, ifd_off, endian)
        pos = ifd_off + 2
        jpeg_off: int | None = None
        jpeg_len: int | None = None

        for _ in range(entry_count):
            if pos + 12 > len(data):
                break
            tag = _read_u16(data, pos, endian)
            typ = _read_u16(data, pos + 2, endian)
            cnt = _read_u32(data, pos + 4, endian)
            val_off = pos + 8

            if tag == 0x0201 and typ in (3, 4) and cnt == 1:
                jpeg_off = (
                    _read_u16(data, val_off, endian)
                    if typ == 3
                    else _read_u32(data, val_off, endian)
                )
            elif tag == 0x0202 and typ in (3, 4) and cnt == 1:
                jpeg_len = (
                    _read_u16(data, val_off, endian)
                    if typ == 3
                    else _read_u32(data, val_off, endian)
                )
            elif tag == 0x014A and typ == 4 and cnt >= 1:
                # SubIFDs tag
                if cnt == 1:
                    queue.append(_read_u32(data, val_off, endian))
                else:
                    sub_ptr = _read_u32(data, val_off, endian)
                    for i in range(min(cnt, 8)):
                        if sub_ptr + (i + 1) * 4 <= len(data):
                            queue.append(_read_u32(data, sub_ptr + i * 4, endian))
            pos += 12

        if jpeg_off is not None and jpeg_len is not None and jpeg_len >= _MIN_PREVIEW_BYTES:
            ranges.append((jpeg_off, jpeg_len))

        if pos + 4 <= len(data):
            next_ifd = _read_u32(data, pos, endian)
            if next_ifd > 0 and next_ifd not in visited:
                queue.append(next_ifd)

    return ranges


def _scan_embedded_jpeg_bytes(data: bytes) -> bytes | None:
    """Scan binary prefix for the largest plausible embedded JPEG stream."""

    best: bytes | None = None
    pos = 0
    limit = len(data)

    while pos < limit - 4:
        soi = data.find(b"\xff\xd8\xff", pos)
        if soi < 0:
            break
        marker_after = data[soi + 3]
        # Valid first JPEG markers after SOI: APP0..APP15 (0xE0..0xEF), DQT (0xDB), SOF0/2 (0xC0/0xC2)
        if not (0xE0 <= marker_after <= 0xEF or marker_after in (0xDB, 0xC0, 0xC2)):
            pos = soi + 3
            continue

        eoi = data.find(b"\xff\xd9", soi + 4)
        if eoi < 0:
            break
        candidate = data[soi : eoi + 2]
        if len(candidate) >= _MIN_PREVIEW_BYTES:
            if best is None or len(candidate) > len(best):
                best = candidate
        pos = eoi + 2

    return best


def extract_embedded_jpeg(raw_path: Path) -> bytes | None:
    """Extract the largest embedded JPEG preview from a RAW file, or None if unavailable."""

    if raw_path.suffix.lower() not in RAW_PREVIEW_EXTENSIONS or not raw_path.is_file():
        return None

    try:
        file_size = raw_path.stat().st_size
        if file_size < _MIN_PREVIEW_BYTES:
            return None

        with raw_path.open("rb") as fh:
            prefix = fh.read(min(file_size, 512 * 1024))
            ranges = _collect_tiff_jpeg_ranges(prefix)

            best_bytes: bytes | None = None
            for off, length in sorted(ranges, key=lambda pair: -pair[1]):
                if off < 0 or off + length > file_size or length > 20 * 1024 * 1024:
                    continue
                fh.seek(off)
                chunk = fh.read(length)
                if chunk.startswith(b"\xff\xd8\xff"):
                    best_bytes = chunk
                    break

            if best_bytes is not None:
                return best_bytes

            # Fallback scan over first 6 MB for non-TIFF RAWs (RAF, CR3, etc.)
            fh.seek(0)
            scan_buf = fh.read(min(file_size, _MAX_SCAN_BYTES))
            return _scan_embedded_jpeg_bytes(scan_buf)
    except OSError:
        return None
