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
HEIF_EXTENSIONS = frozenset({".heic", ".heif"})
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

        # XMP GPS coordinates (e.g. "48,51.402N", "48,51,24.1N", or decimal "-33.8688")
        lat_raw = _xmp_extract_text(desc, q("exif", "GPSLatitude"))
        lon_raw = _xmp_extract_text(desc, q("exif", "GPSLongitude"))
        lat_val = _parse_xmp_gps_coord(lat_raw)
        lon_val = _parse_xmp_gps_coord(lon_raw)
        if lat_val is not None and lon_val is not None:
            add_xmp("gps_latitude", f"{lat_val:.6f}", lat_val, "exif:GPSLatitude")
            add_xmp("gps_longitude", f"{lon_val:.6f}", lon_val, "exif:GPSLongitude")

        alt_raw = _xmp_extract_text(desc, q("exif", "GPSAltitude"))
        if alt_raw:
            alt_val = _parse_xmp_rational_or_float(alt_raw)
            if alt_val is not None:
                alt_ref = _xmp_extract_text(desc, q("exif", "GPSAltitudeRef"))
                if alt_ref == "1":
                    alt_val = -abs(alt_val)
                alt_r = round(alt_val, 1)
                add_xmp("gps_altitude_m", str(alt_r), alt_r, "exif:GPSAltitude")

    return observations


def _parse_xmp_rational_or_float(raw: str | None) -> float | None:
    if not raw:
        return None
    s = raw.strip()
    if "/" in s:
        parts = s.split("/", 1)
        try:
            num, den = float(parts[0]), float(parts[1])
            return num / den if den != 0 else None
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_xmp_gps_coord(raw: str | None) -> float | None:
    """Parse XMP exif:GPSLatitude / GPSLongitude in DMS ('48,51.4N') or decimal format."""

    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None

    hemisphere = ""
    if s[-1].upper() in {"N", "S", "E", "W"}:
        hemisphere = s[-1].upper()
        s = s[:-1].strip()

    parts = [p.strip() for p in s.split(",") if p.strip()]
    try:
        if len(parts) == 1:
            dec = float(parts[0])
        elif len(parts) == 2:
            deg = float(parts[0])
            mins = float(parts[1])
            dec = abs(deg) + mins / 60.0
            if deg < 0:
                dec = -dec
        elif len(parts) >= 3:
            deg = float(parts[0])
            mins = float(parts[1])
            secs = float(parts[2])
            dec = abs(deg) + mins / 60.0 + secs / 3600.0
            if deg < 0:
                dec = -dec
        else:
            return None
    except ValueError:
        return None

    if hemisphere in {"S", "W"}:
        dec = -abs(dec)
    elif hemisphere in {"N", "E"}:
        dec = abs(dec)

    if not (-180.0 <= dec <= 180.0):
        return None
    return round(dec, 6)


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


# ---------------------------------------------------------------------------
# Pure-Python ISO-BMFF extractor for HEIC / HEIF (iPhone, Galaxy S24) & CR3
# ---------------------------------------------------------------------------

_CANON_CR3_UUID = bytes.fromhex("85c0b687820f11e08111f4ce462b6a48")


def _iter_isobmff_boxes(
    data: bytes,
    start: int,
    end: int,
) -> list[tuple[bytes, int, int]]:
    """Return list of (box_type, payload_start, box_end) within data[start:end]."""

    boxes: list[tuple[bytes, int, int]] = []
    pos = start
    while pos + 8 <= end:
        size, box_type = struct.unpack_from(">I4s", data, pos)
        hdr_len = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack_from(">Q", data, pos + 8)[0]
            hdr_len = 16
        elif size == 0:
            size = end - pos
        if size < hdr_len or pos + size > end:
            break
        boxes.append((box_type, pos + hdr_len, pos + size))
        pos += size
    return boxes


def _read_uint_be(data: bytes, pos: int, nbytes: int) -> int:
    if nbytes == 0:
        return 0
    return int.from_bytes(data[pos : pos + nbytes], "big")


def _parse_heif_meta_box(
    meta_data: bytes,
    meta_start: int,
    meta_end: int,
) -> tuple[
    set[int],
    set[int],
    dict[int, list[tuple[int, int, int]]],
    tuple[int, int] | None,
    bytes | None,
]:
    """Parse HEIF 'meta' FullBox returning (exif_ids, xmp_ids, item_extents, max_ispe, idat)."""

    exif_ids: set[int] = set()
    xmp_ids: set[int] = set()
    # item_id -> list of (construction_method, offset, length)
    extents_by_item: dict[int, list[tuple[int, int, int]]] = {}
    max_ispe: tuple[int, int] | None = None
    idat_payload: bytes | None = None

    # FullBox header is 4 bytes (version + flags)
    if meta_start + 4 > meta_end:
        return exif_ids, xmp_ids, extents_by_item, max_ispe, idat_payload

    for btype, bstart, bend in _iter_isobmff_boxes(meta_data, meta_start + 4, meta_end):
        if btype == b"iinf" and bstart + 6 <= bend:
            ver = meta_data[bstart]
            if ver == 0:
                entry_pos = bstart + 6
            else:
                if bstart + 8 > bend:
                    continue
                entry_pos = bstart + 8
            for ctype, cstart, cend in _iter_isobmff_boxes(meta_data, entry_pos, bend):
                if ctype != b"infe" or cstart + 8 > cend:
                    continue
                infe_ver = meta_data[cstart]
                if infe_ver == 2 and cstart + 12 <= cend:
                    item_id = struct.unpack_from(">H", meta_data, cstart + 4)[0]
                    item_type = meta_data[cstart + 8 : cstart + 12]
                    rest = meta_data[cstart + 12 : cend]
                elif infe_ver == 3 and cstart + 14 <= cend:
                    item_id = struct.unpack_from(">I", meta_data, cstart + 4)[0]
                    item_type = meta_data[cstart + 10 : cstart + 14]
                    rest = meta_data[cstart + 14 : cend]
                else:
                    continue
                if item_type == b"Exif":
                    exif_ids.add(item_id)
                elif item_type == b"mime" and b"application/rdf+xml" in rest:
                    xmp_ids.add(item_id)

        elif btype == b"iloc" and bstart + 8 <= bend:
            ver = meta_data[bstart]
            sizes1 = meta_data[bstart + 4]
            sizes2 = meta_data[bstart + 5]
            offset_size = (sizes1 >> 4) & 0x0F
            length_size = sizes1 & 0x0F
            base_offset_size = (sizes2 >> 4) & 0x0F
            index_size = (sizes2 & 0x0F) if ver in {1, 2} else 0
            if max(offset_size, length_size, base_offset_size, index_size) > 8:
                continue
            pos = bstart + 6
            if ver < 2:
                if pos + 2 > bend:
                    continue
                item_count = struct.unpack_from(">H", meta_data, pos)[0]
                pos += 2
            elif ver == 2:
                if pos + 4 > bend:
                    continue
                item_count = struct.unpack_from(">I", meta_data, pos)[0]
                pos += 4
            else:
                continue

            for _ in range(min(item_count, 4096)):
                id_len = 4 if ver == 2 else 2
                if pos + id_len > bend:
                    break
                item_id = _read_uint_be(meta_data, pos, id_len)
                pos += id_len

                construction_method = 0
                if ver in {1, 2}:
                    if pos + 2 > bend:
                        break
                    construction_method = struct.unpack_from(">H", meta_data, pos)[0] & 0x0F
                    pos += 2

                if pos + 2 + base_offset_size + 2 > bend:
                    break
                pos += 2  # data_reference_index
                base_offset = _read_uint_be(meta_data, pos, base_offset_size)
                pos += base_offset_size
                extent_count = struct.unpack_from(">H", meta_data, pos)[0]
                pos += 2

                extents: list[tuple[int, int, int]] = []
                for _ in range(min(extent_count, 64)):
                    if pos + index_size + offset_size + length_size > bend:
                        break
                    pos += index_size
                    ext_off = _read_uint_be(meta_data, pos, offset_size)
                    pos += offset_size
                    ext_len = _read_uint_be(meta_data, pos, length_size)
                    pos += length_size
                    if ext_len > 0:
                        extents.append((construction_method, base_offset + ext_off, ext_len))
                if extents:
                    extents_by_item[item_id] = extents

        elif btype == b"iprp":
            for ptype, pstart, pend in _iter_isobmff_boxes(meta_data, bstart, bend):
                if ptype != b"ipco":
                    continue
                for ctype, cstart, cend in _iter_isobmff_boxes(meta_data, pstart, pend):
                    if ctype == b"ispe" and cstart + 12 <= cend:
                        w, h = struct.unpack_from(">II", meta_data, cstart + 4)
                        if w > 0 and h > 0:
                            if max_ispe is None or (w * h > max_ispe[0] * max_ispe[1]):
                                max_ispe = (w, h)

        elif btype == b"idat":
            idat_payload = meta_data[bstart:bend]

    return exif_ids, xmp_ids, extents_by_item, max_ispe, idat_payload


def _read_heif_item_bytes(
    fh: Any,
    file_size: int,
    extents: list[tuple[int, int, int]],
    idat_payload: bytes | None,
    *,
    max_bytes: int = 2 * 1024 * 1024,
) -> bytes:
    chunks: list[bytes] = []
    total = 0
    for method, offset, length in extents:
        if length <= 0 or total + length > max_bytes:
            break
        if method == 0:
            if offset < 0 or offset + length > file_size:
                break
            fh.seek(offset)
            chunks.append(fh.read(length))
            total += length
        elif method == 1 and idat_payload is not None:
            if offset < 0 or offset + length > len(idat_payload):
                break
            chunks.append(idat_payload[offset : offset + length])
            total += length
    return b"".join(chunks)


def _extract_tiff_from_heif_exif_payload(payload: bytes) -> bytes | None:
    """Locate the TIFF header inside a HEIF 'Exif' item payload (ISO/IEC 23008-12 Annex A.2.1)."""

    if len(payload) < 12:
        return None
    tiff_offset = struct.unpack_from(">I", payload, 0)[0]
    candidate_start = 4 + tiff_offset
    if candidate_start + 8 <= len(payload):
        cand = payload[candidate_start:]
        if cand.startswith((b"II\x2a\x00", b"MM\x00\x2a")):
            return cand
        if cand.startswith(JPEG_EXIF_PREFIX):
            return cand[len(JPEG_EXIF_PREFIX) :]

    # Defensive fallback scan in case an encoder wrote an atypical Exif prefix
    for marker in (JPEG_EXIF_PREFIX, b"II\x2a\x00", b"MM\x00\x2a"):
        idx = payload.find(marker, 0, min(len(payload), 64))
        if idx != -1:
            return (
                payload[idx + len(JPEG_EXIF_PREFIX) :]
                if marker == JPEG_EXIF_PREFIX
                else payload[idx:]
            )
    return None


def _extract_heif(path: Path) -> list[ExtractedObservation]:
    """Extract EXIF (including GPS), XMP, and dimensions from HEIC/HEIF files using stdlib."""

    observations: list[ExtractedObservation] = []
    file_size = path.stat().st_size
    if file_size < 16:
        return observations

    with path.open("rb") as fh:
        # Walk top-level ISO-BMFF boxes without reading media payloads ('mdat')
        pos = 0
        meta_bytes: bytes | None = None
        while pos + 8 <= file_size:
            fh.seek(pos)
            hdr = fh.read(16)
            if len(hdr) < 8:
                break
            size, btype = struct.unpack_from(">I4s", hdr, 0)
            hdr_len = 8
            if size == 1:
                if len(hdr) < 16:
                    break
                size = struct.unpack_from(">Q", hdr, 8)[0]
                hdr_len = 16
            elif size == 0:
                size = file_size - pos
            if size < hdr_len or pos + size > file_size:
                break

            if btype == b"meta":
                payload_size = size - hdr_len
                if 4 <= payload_size <= 4 * 1024 * 1024:
                    fh.seek(pos + hdr_len)
                    meta_bytes = fh.read(payload_size)
                break
            pos += size

        if not meta_bytes:
            return observations

        exif_ids, xmp_ids, extents_by_item, max_ispe, idat_payload = _parse_heif_meta_box(
            meta_bytes, 0, len(meta_bytes)
        )

        for item_id in sorted(exif_ids):
            extents = extents_by_item.get(item_id)
            if not extents:
                continue
            payload = _read_heif_item_bytes(fh, file_size, extents, idat_payload)
            tiff_bytes = _extract_tiff_from_heif_exif_payload(payload)
            if tiff_bytes:
                observations.extend(
                    parse_tiff_exif(tiff_bytes, container_label="heif_exif")
                )

        for item_id in sorted(xmp_ids):
            extents = extents_by_item.get(item_id)
            if not extents:
                continue
            payload = _read_heif_item_bytes(fh, file_size, extents, idat_payload)
            if payload:
                observations.extend(
                    parse_xmp_xml(payload, origin_evidence={"container": "heif_xmp"})
                )

    existing_fields = {obs.field_name for obs in observations}
    if max_ispe is not None:
        w, h = max_ispe
        if "width" not in existing_fields:
            observations.append(
                ExtractedObservation(
                    source_type="exif",
                    field_name="width",
                    value_text=str(w),
                    value_json=w,
                    evidence={"container": "heif_ispe"},
                )
            )
        if "height" not in existing_fields:
            observations.append(
                ExtractedObservation(
                    source_type="exif",
                    field_name="height",
                    value_text=str(h),
                    value_json=h,
                    evidence={"container": "heif_ispe"},
                )
            )
    return observations


def _extract_cr3(path: Path) -> list[ExtractedObservation]:
    """Extract EXIF/GPS/XMP from Canon CR3 ISO-BMFF files via moov/uuid CMT1/CMT2/CMT4 boxes."""

    observations: list[ExtractedObservation] = []
    file_size = path.stat().st_size
    if file_size < 16:
        return observations

    with path.open("rb") as fh:
        pos = 0
        while pos + 8 <= file_size:
            fh.seek(pos)
            hdr = fh.read(16)
            if len(hdr) < 8:
                break
            size, btype = struct.unpack_from(">I4s", hdr, 0)
            hdr_len = 8
            if size == 1 and len(hdr) >= 16:
                size = struct.unpack_from(">Q", hdr, 8)[0]
                hdr_len = 16
            elif size == 0:
                size = file_size - pos
            if size < hdr_len or pos + size > file_size:
                break

            if btype == b"moov" and (size - hdr_len) <= 8 * 1024 * 1024:
                fh.seek(pos + hdr_len)
                moov_bytes = fh.read(size - hdr_len)
                for ctype, cstart, cend in _iter_isobmff_boxes(moov_bytes, 0, len(moov_bytes)):
                    if ctype != b"uuid" or cend - cstart < 16:
                        continue
                    if moov_bytes[cstart : cstart + 16] != _CANON_CR3_UUID:
                        continue
                    for stype, sstart, send in _iter_isobmff_boxes(
                        moov_bytes, cstart + 16, cend
                    ):
                        if stype in {b"CMT1", b"CMT2", b"CMT4"}:
                            observations.extend(
                                parse_tiff_exif(
                                    moov_bytes[sstart:send],
                                    container_label=f"cr3_{stype.decode('ascii').lower()}",
                                )
                            )
                break
            elif btype == b"uuid" and (size - hdr_len) <= 2 * 1024 * 1024:
                fh.seek(pos + hdr_len)
                uuid_bytes = fh.read(size - hdr_len)
                if len(uuid_bytes) > 16 and b"<x:xmpmeta" in uuid_bytes[:128]:
                    observations.extend(
                        parse_xmp_xml(
                            uuid_bytes[16:],
                            origin_evidence={"container": "cr3_xmp"},
                        )
                    )
            pos += size

    return observations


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
        elif ext in HEIF_EXTENSIONS:
            observations.extend(_extract_heif(file_path))
        elif ext == ".cr3":
            observations.extend(_extract_cr3(file_path))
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
