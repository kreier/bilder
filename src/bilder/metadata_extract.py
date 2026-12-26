"""Pure-Python standard-library header-only metadata extractor (Phase 3 / ADR 0002).

Extracts immutable metadata observations from:
- EXIF (JPEG APP1, TIFF/DNG/NEF/CR2/ARW/ORF/PEF/SRW IFD0/ExifIFD/GPSInfo, PNG eXIf, WebP EXIF)
- XMP (embedded JPEG/TIFF/PNG/WebP XMP packets and companion .xmp sidecars)
- Image dimensions (JPEG SOF, PNG IHDR, WebP VP8/VP8L/VP8X, TIFF IFD)
- Filesystem metadata (st_mtime fallback)

Never modifies source files and never decodes full pixel buffers.
"""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__

EXTRACTOR_VERSION = f"bilder-metadata/{__version__}"

JPEG_EXIF_PREFIX = b"Exif\x00\x00"
JPEG_XMP_PREFIX = b"http://ns.adobe.com/xap/1.0/\x00"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

TIFF_BASED_EXTENSIONS = frozenset(
    {".tif", ".tiff", ".dng", ".nef", ".cr2", ".arw", ".orf", ".pef", ".srw"}
)
JPEG_EXTENSIONS = frozenset({".jpg", ".jpeg"})

EXIF_DATETIME_RE = re.compile(
    r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(.*)$"
)

# TIFF type -> (struct code, unit byte size)
_TIFF_TYPES: dict[int, tuple[str, int]] = {
    1: ("B", 1),   # BYTE
    2: ("s", 1),   # ASCII
    3: ("H", 2),   # SHORT
    4: ("I", 4),   # LONG
    5: ("II", 8),  # RATIONAL
    6: ("b", 1),   # SBYTE
    7: ("B", 1),   # UNDEFINED
    8: ("h", 2),   # SSHORT
    9: ("i", 4),   # SLONG
    10: ("ii", 8), # SRATIONAL
    11: ("f", 4),  # FLOAT
    12: ("d", 8),  # DOUBLE
}

XMP_NAMESPACES = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "photoshop": "http://ns.adobe.com/photoshop/1.0/",
    "exif": "http://ns.adobe.com/exif/1.0/",
    "exifEX": "http://cipa.jp/exif/1.0/",
    "tiff": "http://ns.adobe.com/tiff/1.0/",
    "aux": "http://ns.adobe.com/exif/1.0/aux/",
}


@dataclass(frozen=True)
class ExtractedObservation:
    """A single metadata fact extracted from a file, sidecar, or filesystem."""

    source_type: str
    field_name: str
    value_text: str
    value_json: Any = None
    confidence: float = 1.0
    evidence: dict[str, Any] = field(default_factory=dict)


def normalize_exif_datetime(
    raw: str | None,
    offset: str | None = None,
) -> str | None:
    """Convert EXIF 'YYYY:MM:DD HH:MM:SS' (+ optional offset) to ISO-8601."""

    if not raw:
        return None
    cleaned = raw.strip().strip("\x00").strip()
    if not cleaned or cleaned.startswith("0000"):
        return None

    match = EXIF_DATETIME_RE.match(cleaned)
    if match:
        year, month, day, hour, minute, second, tail = match.groups()
        if year == "0000" or month == "00" or day == "00":
            return None
        iso = f"{year}-{month}-{day}T{hour}:{minute}:{second}"
        tail_clean = tail.strip()
        if tail_clean and (tail_clean.startswith(("+", "-", "Z"))):
            return f"{iso}{tail_clean}"
        if offset:
            off_clean = offset.strip().strip("\x00").strip()
            if re.match(r"^[+-]\d{2}:\d{2}$", off_clean) or off_clean == "Z":
                return f"{iso}{off_clean}"
        return iso

    # Already ISO-like?
    if re.match(r"^\d{4}-\d{2}-\d{2}", cleaned):
        return cleaned
    return None


def _format_exposure_time(num: int, den: int) -> str | None:
    if den == 0 or num <= 0:
        return None
    if num >= den:
        val = num / den
        return str(int(val)) if val == int(val) else f"{val:.2f}".rstrip("0").rstrip(".")
    # Express fast shutter speeds as clean fraction like 1/250
    inv = round(den / num)
    if inv > 0:
        return f"1/{inv}"
    return f"{num}/{den}"


def _rational_to_float(value: Any) -> float | None:
    if isinstance(value, tuple) and len(value) == 2:
        num, den = value
        if den:
            return float(num) / float(den)
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _gps_dms_to_decimal(dms: Any, ref: str | None) -> float | None:
    if not isinstance(dms, list) or len(dms) < 3:
        return None
    deg = _rational_to_float(dms[0])
    minutes = _rational_to_float(dms[1])
    seconds = _rational_to_float(dms[2])
    if deg is None or minutes is None or seconds is None:
        return None
    decimal = deg + (minutes / 60.0) + (seconds / 3600.0)
    if ref and ref.strip().upper() in {"S", "W"}:
        decimal = -abs(decimal)
    return round(decimal, 6)


def _read_ifd(
    data: bytes,
    offset: int,
    endian: str,
) -> dict[int, Any]:
    """Read a single TIFF IFD table defensively within bounds of data."""

    result: dict[int, Any] = {}
    if offset < 0 or offset + 2 > len(data):
        return result

    entry_count = struct.unpack_from(f"{endian}H", data, offset)[0]
    pos = offset + 2

    # Bound entry count against corrupted headers
    max_entries = min(entry_count, 256)
    for _ in range(max_entries):
        if pos + 12 > len(data):
            break
        tag, typ, count, val_or_off = struct.unpack_from(f"{endian}HHII", data, pos)
        pos += 12

        type_info = _TIFF_TYPES.get(typ)
        if type_info is None or count == 0 or count > 262144:
            continue
        fmt_code, unit_size = type_info
        total_bytes = count * unit_size

        if total_bytes <= 4:
            raw_slice = data[pos - 4 : pos - 4 + total_bytes]
        else:
            if val_or_off + total_bytes > len(data):
                continue
            raw_slice = data[val_or_off : val_or_off + total_bytes]

        try:
            if typ == 2:  # ASCII
                decoded = raw_slice.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
                result[tag] = decoded
            elif typ in {1, 7} and tag == 0x02BC:  # Embedded XMP bytes
                result[tag] = raw_slice
            elif typ in {5, 10}:  # RATIONAL / SRATIONAL
                pairs = [
                    struct.unpack_from(f"{endian}{fmt_code}", raw_slice, i * 8)
                    for i in range(count)
                ]
                result[tag] = pairs[0] if count == 1 else pairs
            else:
                values = list(struct.unpack_from(f"{endian}{count}{fmt_code}", raw_slice, 0))
                result[tag] = values[0] if count == 1 else values
        except struct.error:
            continue

    return result


def parse_tiff_exif(
    data: bytes,
    *,
    container_label: str = "exif",
) -> list[ExtractedObservation]:
    """Parse EXIF/TIFF IFD0, ExifIFD, GPSInfo, and embedded XMP from a TIFF buffer."""

    observations: list[ExtractedObservation] = []
    if len(data) < 8:
        return observations

    byte_order = data[:2]
    if byte_order == b"II":
        endian = "<"
    elif byte_order == b"MM":
        endian = ">"
    else:
        return observations

    magic = struct.unpack_from(f"{endian}H", data, 2)[0]
    if magic != 42:
        return observations

    ifd0_offset = struct.unpack_from(f"{endian}I", data, 4)[0]
    ifd0 = _read_ifd(data, ifd0_offset, endian)
    if not ifd0:
        return observations

    exif_ifd: dict[int, Any] = {}
    exif_ptr = ifd0.get(0x8769)
    if isinstance(exif_ptr, int):
        exif_ifd = _read_ifd(data, exif_ptr, endian)

    gps_ifd: dict[int, Any] = {}
    gps_ptr = ifd0.get(0x8825)
    if isinstance(gps_ptr, int):
        gps_ifd = _read_ifd(data, gps_ptr, endian)

    def add_exif(field_name: str, value_text: str, value_json: Any, tag_hex: str, tag_name: str) -> None:
        observations.append(
            ExtractedObservation(
                source_type="exif",
                field_name=field_name,
                value_text=value_text,
                value_json=value_json,
                confidence=1.0,
                evidence={"container": container_label, "tag_id": tag_hex, "tag": tag_name},
            )
        )

    # Camera Make / Model
    make = ifd0.get(0x010F)
    if isinstance(make, str) and make:
        add_exif("camera_make", make, make, "0x010F", "Make")

    model = ifd0.get(0x0110)
    if isinstance(model, str) and model:
        add_exif("camera_model", model, model, "0x0110", "Model")

    # Orientation
    orientation = ifd0.get(0x0112)
    if isinstance(orientation, int) and 1 <= orientation <= 8:
        add_exif("orientation", str(orientation), orientation, "0x0112", "Orientation")

    # Dimensions (prefer Exif PixelX/YDimension over IFD0 ImageWidth/Length)
    width = exif_ifd.get(0xA002) or ifd0.get(0x0100)
    height = exif_ifd.get(0xA003) or ifd0.get(0x0101)
    if isinstance(width, int) and width > 0:
        tag_id = "0xA002" if 0xA002 in exif_ifd else "0x0100"
        add_exif("width", str(width), width, tag_id, "ImageWidth")
    if isinstance(height, int) and height > 0:
        tag_id = "0xA003" if 0xA003 in exif_ifd else "0x0101"
        add_exif("height", str(height), height, tag_id, "ImageLength")

    # Capture timestamp (DateTimeOriginal > CreateDate > DateTime)
    dt_candidates = [
        (exif_ifd.get(0x9003), exif_ifd.get(0x9011), "0x9003", "DateTimeOriginal"),
        (exif_ifd.get(0x9004), exif_ifd.get(0x9012), "0x9004", "DateTimeDigitized"),
        (ifd0.get(0x0132), exif_ifd.get(0x9010), "0x0132", "DateTime"),
    ]
    for raw_dt, raw_off, tag_id, tag_name in dt_candidates:
        if isinstance(raw_dt, str):
            iso_dt = normalize_exif_datetime(
                raw_dt, raw_off if isinstance(raw_off, str) else None
            )
            if iso_dt:
                add_exif("captured_at", iso_dt, iso_dt, tag_id, tag_name)
                break

    # Lens & Exposure
    lens = exif_ifd.get(0xA434)
    if isinstance(lens, str) and lens:
        add_exif("lens_model", lens, lens, "0xA434", "LensModel")

    focal = _rational_to_float(exif_ifd.get(0x920A))
    if focal is not None and focal > 0:
        focal_r = round(focal, 1)
        add_exif("focal_length_mm", str(focal_r), focal_r, "0x920A", "FocalLength")

    fnumber = _rational_to_float(exif_ifd.get(0x829D))
    if fnumber is not None and fnumber > 0:
        fnum_r = round(fnumber, 1)
        add_exif("aperture_fnumber", str(fnum_r), fnum_r, "0x829D", "FNumber")

    exp_raw = exif_ifd.get(0x829A)
    if isinstance(exp_raw, tuple) and len(exp_raw) == 2:
        exp_str = _format_exposure_time(int(exp_raw[0]), int(exp_raw[1]))
        if exp_str:
            add_exif("exposure_time", exp_str, exp_str, "0x829A", "ExposureTime")

    iso_raw = exif_ifd.get(0x8827)
    if isinstance(iso_raw, list) and iso_raw:
        iso_raw = iso_raw[0]
    if isinstance(iso_raw, int) and iso_raw > 0:
        add_exif("iso", str(iso_raw), iso_raw, "0x8827", "ISOSpeedRatings")

    # GPS
    if gps_ifd:
        lat = _gps_dms_to_decimal(gps_ifd.get(0x0002), gps_ifd.get(0x0001))
        lon = _gps_dms_to_decimal(gps_ifd.get(0x0004), gps_ifd.get(0x0003))
        if lat is not None and lon is not None:
            add_exif("gps_latitude", f"{lat:.6f}", lat, "0x0002", "GPSLatitude")
            add_exif("gps_longitude", f"{lon:.6f}", lon, "0x0004", "GPSLongitude")
        alt = _rational_to_float(gps_ifd.get(0x0006))
        if alt is not None:
            alt_ref = gps_ifd.get(0x0005)
            if alt_ref == 1:
                alt = -abs(alt)
            alt_r = round(alt, 1)
            add_exif("gps_altitude_m", str(alt_r), alt_r, "0x0006", "GPSAltitude")

    # Embedded XMP inside TIFF/RAW (tag 0x02BC)
    xmp_bytes = ifd0.get(0x02BC)
    if isinstance(xmp_bytes, (bytes, bytearray)) and xmp_bytes:
        observations.extend(
            parse_xmp_xml(
                bytes(xmp_bytes),
                origin_evidence={"container": container_label, "tag_id": "0x02BC"},
            )
        )

    return observations


def _xmp_extract_text(desc: ET.Element, qname: str) -> str | None:
    attr_val = desc.attrib.get(qname)
    if attr_val and attr_val.strip():
        return attr_val.strip()

    elem = desc.find(qname)
    if elem is None:
        return None
    if elem.text and elem.text.strip():
        return elem.text.strip()

    # Check rdf:Alt / rdf:Seq / rdf:Bag -> rdf:li
    li_qname = f"{{{XMP_NAMESPACES['rdf']}}}li"
    for li in elem.iter(li_qname):
        if li.text and li.text.strip():
            return li.text.strip()
    return None


def _xmp_extract_list(desc: ET.Element, qname: str) -> list[str]:
    elem = desc.find(qname)
    if elem is None:
        return []
    li_qname = f"{{{XMP_NAMESPACES['rdf']}}}li"
    items: list[str] = []
    seen: set[str] = set()
    for li in elem.iter(li_qname):
        if li.text and li.text.strip():
            text = li.text.strip()
            if text not in seen:
                seen.add(text)
                items.append(text)
    return items


def parse_xmp_xml(
    xml_bytes: bytes,
    *,
    origin_evidence: dict[str, Any] | None = None,
) -> list[ExtractedObservation]:
    """Parse standard Dublin Core, XMP, Photoshop, EXIF, and TIFF properties from XMP XML."""

    observations: list[ExtractedObservation] = []
    if not xml_bytes:
        return observations

    text = xml_bytes.decode("utf-8", errors="replace")
    # Locate the XML payload inside XMP packet wrapper if present
    start_idx = text.find("<x:xmpmeta")
    if start_idx == -1:
        start_idx = text.find("<rdf:RDF")
    if start_idx != -1:
        text = text[start_idx:]
    end_tag = "</x:xmpmeta>"
    end_idx = text.find(end_tag)
    if end_idx != -1:
        text = text[: end_idx + len(end_tag)]

    try:
        root = ET.fromstring(text.strip())
    except ET.ParseError:
        return observations

    rdf_desc_qname = f"{{{XMP_NAMESPACES['rdf']}}}Description"
    descriptions = list(root.iter(rdf_desc_qname))
    if not descriptions:
        return observations

    base_ev = dict(origin_evidence or {})
    seen_fields: set[str] = set()

    def q(ns: str, local: str) -> str:
        return f"{{{XMP_NAMESPACES[ns]}}}{local}"

    def add_xmp(field_name: str, value_text: str, value_json: Any, prop_name: str) -> None:
        if field_name in seen_fields:
            return
        seen_fields.add(field_name)
        observations.append(
            ExtractedObservation(
                source_type="xmp",
                field_name=field_name,
                value_text=value_text,
                value_json=value_json,
                confidence=1.0,
                evidence={**base_ev, "property": prop_name},
            )
        )

    for desc in descriptions:
        # Capture date
        for ns, local in [
            ("exif", "DateTimeOriginal"),
            ("photoshop", "DateCreated"),
            ("xmp", "CreateDate"),
        ]:
            raw_dt = _xmp_extract_text(desc, q(ns, local))
            iso_dt = normalize_exif_datetime(raw_dt)
            if iso_dt:
                add_xmp("captured_at", iso_dt, iso_dt, f"{ns}:{local}")
                break

        title = _xmp_extract_text(desc, q("dc", "title"))
        if title:
            add_xmp("title", title, title, "dc:title")

        description = _xmp_extract_text(desc, q("dc", "description"))
        if description:
            add_xmp("description", description, description, "dc:description")

        rating_raw = _xmp_extract_text(desc, q("xmp", "Rating"))
        if rating_raw is not None:
            try:
                rating_val = int(float(rating_raw))
                if 0 <= rating_val <= 5:
                    add_xmp("rating", str(rating_val), rating_val, "xmp:Rating")
            except ValueError:
                pass

        keywords = _xmp_extract_list(desc, q("dc", "subject"))
        if keywords:
            add_xmp("keywords", ", ".join(keywords), keywords, "dc:subject")

        make = _xmp_extract_text(desc, q("tiff", "Make"))
        if make:
            add_xmp("camera_make", make, make, "tiff:Make")

        model = _xmp_extract_text(desc, q("tiff", "Model"))
        if model:
            add_xmp("camera_model", model, model, "tiff:Model")

        for ns, local in [("exifEX", "LensModel"), ("aux", "Lens")]:
            lens = _xmp_extract_text(desc, q(ns, local))
            if lens:
                add_xmp("lens_model", lens, lens, f"{ns}:{local}")
                break

        orient_raw = _xmp_extract_text(desc, q("tiff", "Orientation"))
        if orient_raw and orient_raw.isdigit():
            orient_val = int(orient_raw)
            if 1 <= orient_val <= 8:
                add_xmp("orientation", str(orient_val), orient_val, "tiff:Orientation")

    return observations


def _extract_jpeg(path: Path) -> list[ExtractedObservation]:
    observations: list[ExtractedObservation] = []
    sof_width: int | None = None
    sof_height: int | None = None

    with path.open("rb") as fh:
        if fh.read(2) != b"\xff\xd8":
            return observations

        while True:
            byte = fh.read(1)
            if not byte:
                break
            if byte != b"\xff":
                continue
            marker = fh.read(1)
            while marker == b"\xff":
                marker = fh.read(1)
            if not marker:
                break
            m = marker[0]
            # Start of Scan (SOS) or End of Image (EOI) -> stop before pixel data
            if m in {0xDA, 0xD9}:
                break
            if 0xD0 <= m <= 0xD7 or m == 0x01:
                continue

            len_bytes = fh.read(2)
            if len(len_bytes) < 2:
                break
            seg_len = struct.unpack(">H", len_bytes)[0]
            if seg_len < 2:
                break
            payload_len = seg_len - 2

            if m == 0xE1:  # APP1 (EXIF or XMP)
                payload = fh.read(payload_len)
                if payload.startswith(JPEG_EXIF_PREFIX):
                    observations.extend(
                        parse_tiff_exif(
                            payload[len(JPEG_EXIF_PREFIX) :],
                            container_label="jpeg_app1_exif",
                        )
                    )
                elif payload.startswith(JPEG_XMP_PREFIX):
                    observations.extend(
                        parse_xmp_xml(
                            payload[len(JPEG_XMP_PREFIX) :],
                            origin_evidence={"container": "jpeg_app1_xmp"},
                        )
                    )
            elif m in {0xC0, 0xC1, 0xC2, 0xC3} and sof_width is None:
                payload = fh.read(payload_len)
                if len(payload) >= 5:
                    sof_height, sof_width = struct.unpack(">HH", payload[1:5])
            else:
                fh.seek(payload_len, 1)

    existing_fields = {obs.field_name for obs in observations}
    if sof_width and sof_height:
        if "width" not in existing_fields:
            observations.append(
                ExtractedObservation(
                    source_type="exif",
                    field_name="width",
                    value_text=str(sof_width),
                    value_json=sof_width,
                    confidence=1.0,
                    evidence={"container": "jpeg_sof", "tag": "SOFWidth"},
                )
            )
        if "height" not in existing_fields:
            observations.append(
                ExtractedObservation(
                    source_type="exif",
                    field_name="height",
                    value_text=str(sof_height),
                    value_json=sof_height,
                    confidence=1.0,
                    evidence={"container": "jpeg_sof", "tag": "SOFHeight"},
                )
            )
    return observations


def _extract_png(path: Path) -> list[ExtractedObservation]:
    observations: list[ExtractedObservation] = []
    with path.open("rb") as fh:
        if fh.read(8) != PNG_SIGNATURE:
            return observations

        while True:
            header = fh.read(8)
            if len(header) < 8:
                break
            length, chunk_type = struct.unpack(">I4s", header)
            if chunk_type == b"IHDR" and length >= 8:
                data = fh.read(length)
                fh.seek(4, 1)  # CRC
                width, height = struct.unpack(">II", data[:8])
                if width > 0 and height > 0:
                    observations.append(
                        ExtractedObservation(
                            source_type="exif",
                            field_name="width",
                            value_text=str(width),
                            value_json=width,
                            evidence={"container": "png_ihdr"},
                        )
                    )
                    observations.append(
                        ExtractedObservation(
                            source_type="exif",
                            field_name="height",
                            value_text=str(height),
                            value_json=height,
                            evidence={"container": "png_ihdr"},
                        )
                    )
            elif chunk_type == b"eXIf" and length <= 1_048_576:
                data = fh.read(length)
                fh.seek(4, 1)
                observations.extend(
                    parse_tiff_exif(data, container_label="png_exif")
                )
            elif chunk_type == b"iTXt" and length <= 1_048_576:
                data = fh.read(length)
                fh.seek(4, 1)
                if data.startswith(b"XML:com.adobe.xmp\x00"):
                    rest = data[len(b"XML:com.adobe.xmp\x00") :]
                    if len(rest) >= 2:
                        comp_flag = rest[0]
                        # Skip compression method, language tag, translated keyword
                        after_flags = rest[2:]
                        parts = after_flags.split(b"\x00", 2)
                        if len(parts) == 3:
                            xmp_payload = parts[2]
                            if comp_flag == 1:
                                try:
                                    xmp_payload = zlib.decompress(xmp_payload)
                                except zlib.error:
                                    xmp_payload = b""
                            observations.extend(
                                parse_xmp_xml(
                                    xmp_payload,
                                    origin_evidence={"container": "png_itxt_xmp"},
                                )
                            )
            elif chunk_type in {b"IDAT", b"IEND"}:
                break
            else:
                fh.seek(length + 4, 1)

    return observations


def _extract_webp(path: Path) -> list[ExtractedObservation]:
    observations: list[ExtractedObservation] = []
    width: int | None = None
    height: int | None = None

    with path.open("rb") as fh:
        riff = fh.read(12)
        if len(riff) < 12 or riff[:4] != b"RIFF" or riff[8:12] != b"WEBP":
            return observations

        while True:
            hdr = fh.read(8)
            if len(hdr) < 8:
                break
            fourcc = hdr[:4]
            chunk_size = struct.unpack("<I", hdr[4:8])[0]
            padded_size = chunk_size + (chunk_size % 2)

            if fourcc == b"VP8X" and chunk_size >= 10:
                data = fh.read(padded_size)
                width = 1 + int.from_bytes(data[4:7], "little")
                height = 1 + int.from_bytes(data[7:10], "little")
            elif fourcc == b"VP8L" and chunk_size >= 5 and width is None:
                data = fh.read(padded_size)
                bits = struct.unpack("<I", data[1:5])[0]
                width = (bits & 0x3FFF) + 1
                height = ((bits >> 14) & 0x3FFF) + 1
            elif fourcc == b"EXIF" and chunk_size <= 1_048_576:
                data = fh.read(padded_size)[:chunk_size]
                if data.startswith(JPEG_EXIF_PREFIX):
                    data = data[len(JPEG_EXIF_PREFIX) :]
                observations.extend(parse_tiff_exif(data, container_label="webp_exif"))
            elif fourcc == b"XMP " and chunk_size <= 1_048_576:
                data = fh.read(padded_size)[:chunk_size]
                observations.extend(
                    parse_xmp_xml(data, origin_evidence={"container": "webp_xmp"})
                )
            else:
                fh.seek(padded_size, 1)

    existing_fields = {obs.field_name for obs in observations}
    if width and height:
        if "width" not in existing_fields:
            observations.append(
                ExtractedObservation(
                    source_type="exif",
                    field_name="width",
                    value_text=str(width),
                    value_json=width,
                    evidence={"container": "webp_header"},
                )
            )
        if "height" not in existing_fields:
            observations.append(
                ExtractedObservation(
                    source_type="exif",
                    field_name="height",
                    value_text=str(height),
                    value_json=height,
                    evidence={"container": "webp_header"},
                )
            )
    return observations


def _extract_tiff_or_raw(path: Path) -> list[ExtractedObservation]:
    # Read up to 512 KB of header bytes for TIFF/RAW IFD metadata without reading sensor payload
    with path.open("rb") as fh:
        header = fh.read(512 * 1024)
    return parse_tiff_exif(header, container_label=f"tiff_{path.suffix.lower().lstrip('.')}")


def find_xmp_sidecars(
    file_path: Path,
    *,
    known_xmp_by_dir: dict[Path, dict[str, Path]] | None = None,
) -> list[Path]:
    """Return companion .xmp sidecar paths in the same directory (deterministic order)."""

    parent = file_path.parent
    target_names = (
        f"{file_path.stem.lower()}.xmp",
        f"{file_path.name.lower()}.xmp",
    )

    if known_xmp_by_dir is not None:
        dir_map = known_xmp_by_dir.get(parent)
        if not dir_map:
            return []
        matches: list[Path] = []
        seen: set[Path] = set()
        for name in sorted(set(target_names)):
            found = dir_map.get(name)
            if found is not None and found not in seen:
                seen.add(found)
                matches.append(found)
        return matches

    if not parent.is_dir():
        return []

    target_set = set(target_names)
    matches = []
    try:
        for entry in sorted(parent.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.lower() in target_set and entry.is_file():
                matches.append(entry)
    except OSError:
        return []
    return matches


def extract_file_metadata(
    file_path: Path,
    *,
    root_path: Path | None = None,
    filesystem_mtime: str | None = None,
    known_xmp_by_dir: dict[Path, dict[str, Path]] | None = None,
) -> list[ExtractedObservation]:
    """Extract all deterministic EXIF, XMP (embedded + sidecar), and filesystem observations."""

    observations: list[ExtractedObservation] = []
    ext = file_path.suffix.lower()

    try:
        if ext in JPEG_EXTENSIONS:
            observations.extend(_extract_jpeg(file_path))
        elif ext == ".png":
            observations.extend(_extract_png(file_path))
        elif ext == ".webp":
            observations.extend(_extract_webp(file_path))
        elif ext in TIFF_BASED_EXTENSIONS:
            observations.extend(_extract_tiff_or_raw(file_path))
    except OSError:
        # Never fail a scan on unreadable/truncated metadata headers
        pass

    # Companion .xmp sidecars
    for sidecar in find_xmp_sidecars(file_path, known_xmp_by_dir=known_xmp_by_dir):
        try:
            sidecar_bytes = sidecar.read_bytes()
        except OSError:
            continue
        sidecar_label = sidecar.name
        if root_path is not None:
            try:
                sidecar_label = sidecar.relative_to(root_path).as_posix()
            except ValueError:
                pass
        observations.extend(
            parse_xmp_xml(
                sidecar_bytes,
                origin_evidence={"sidecar": sidecar_label},
            )
        )

    # Filesystem mtime fallback (lowest precedence, confidence 0.5)
    if filesystem_mtime:
        observations.append(
            ExtractedObservation(
                source_type="filesystem",
                field_name="captured_at",
                value_text=filesystem_mtime,
                value_json=filesystem_mtime,
                confidence=0.5,
                evidence={"attribute": "filesystem_mtime"},
            )
        )

    return observations
