"""C64 screen RAM decoding, display cropping, and stdlib-only indexed PNG encoding."""

from __future__ import annotations

import struct
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from .hardware import _COLOR_NAMES

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PUNCT_27_31 = "[£]↑←"


@dataclass(frozen=True, slots=True)
class Frame:
    """Indexed-8 display frame. ``y0`` is the raster line (``$D012``) of its first row."""

    pixels: bytes
    width: int
    height: int
    x0: int = 0
    y0: int = 0

    def __iter__(self) -> Iterator[bytes | int]:
        yield self.pixels
        yield self.width
        yield self.height

    def __repr__(self) -> str:
        return f"Frame({self.width}x{self.height}, origin=({self.x0}, {self.y0}))"

    def raster_row(self, line: int) -> bytes:
        """Return one row of palette indices for VIC-II rasterline ``line``."""
        y = line - self.y0
        if not 0 <= y < self.height:
            raise IndexError(
                f"Rasterline {line} outside frame range [{self.y0}, {self.y0 + self.height})"
            )
        start = y * self.width
        return self.pixels[start : start + self.width]

    def pixel(self, x: int, y: int) -> int:
        """Return the palette index at crop-local coordinates ``(x, y)``."""
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError(f"Pixel ({x}, {y}) outside {self.width}x{self.height} frame")
        return self.pixels[y * self.width + x]


def _screen_code_to_char(code: int, lowercase: bool) -> str:
    c = code & 0x7F
    if c == 0:
        return "@"
    if 1 <= c <= 26:
        return chr((0x60 if lowercase else 0x40) + c)
    if 27 <= c <= 31:
        return _PUNCT_27_31[c - 27]
    if 32 <= c <= 63:
        return chr(c)
    if lowercase and 65 <= c <= 90:
        return chr(c)
    return "."


def decode_screen_ram(raw: bytes, lowercase: bool = False) -> str:
    """Decode a 1000-byte (40x25) C64 screen RAM buffer to readable text lines."""
    if len(raw) < 1000:
        raise ValueError(f"Expected at least 1000 screen bytes, got {len(raw)}")
    lines = [
        "".join(_screen_code_to_char(b, lowercase) for b in raw[r * 40 : (r + 1) * 40]).rstrip()
        for r in range(25)
    ]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def _crop_bounds(
    dw: int,
    dh: int,
    xo: int,
    yo: int,
    iw: int,
    ih: int,
    crop: str = "visible",
) -> tuple[int, int, int, int]:
    if crop == "full":
        return 0, 0, dw, dh
    if crop == "inner":
        return max(0, xo), max(0, yo), min(dw, xo + iw), min(dh, yo + ih)
    if crop == "visible":
        pad = 32
        return (
            max(0, xo - pad),
            max(0, yo - pad),
            min(dw, xo + iw + pad),
            min(dh, yo + ih + pad),
        )
    raise ValueError(f"Unknown crop mode {crop!r}; expected 'inner', 'visible', or 'full'")


def crop_display(
    pixels: bytes,
    dw: int,
    dh: int,
    xo: int,
    yo: int,
    iw: int,
    ih: int,
    crop: str = "visible",
) -> tuple[bytes, int, int]:
    """Crop an indexed-8 DISPLAY_GET framebuffer to ``inner``, ``visible``, or ``full``."""
    x0, y0, x1, y1 = _crop_bounds(dw, dh, xo, yo, iw, ih, crop=crop)
    if crop == "full":
        return pixels, dw, dh
    out = bytearray()
    for y in range(y0, y1):
        row_start = y * dw
        out += pixels[row_start + x0 : row_start + x1]
    return bytes(out), x1 - x0, y1 - y0


def _fmt_colors(segment: bytes) -> str:
    colors = sorted({b & 0x0F for b in segment})
    names = [_COLOR_NAMES[c] for c in colors[:4]]
    if len(colors) > 4:
        return f"{','.join(names)}+{len(colors) - 4}"
    return ",".join(names) or "-"


def format_raster_map(
    pixels: bytes,
    dw: int,
    dh: int,
    xo: int,
    yo: int,
    iw: int,
    ih: int,
    margin: int = 32,
    lines: tuple[int, int] | None = None,
    first_line: int = 0,
) -> str:
    """Compress visible scanlines into run-length bands keyed by VIC raster line.

    ``first_line`` is the raster line shown in row 0 of ``pixels``.
    """
    if margin < 0:
        raise ValueError(f"margin must be >= 0, got {margin}")
    if lines is not None:
        start_line, end_line = lines
        if start_line > end_line:
            raise ValueError(f"lines start {start_line} exceeds end {end_line}")
        y0 = max(0, start_line - first_line)
        y1 = min(dh, end_line - first_line + 1)
    else:
        y0 = max(0, yo - margin)
        y1 = min(dh, yo + ih + margin)
    x0 = max(0, xo - margin)
    x1 = min(dw, xo + iw + margin)
    ix0 = max(x0, xo)
    ix1 = min(x1, xo + iw)
    bands: list[tuple[int, int, str]] = []
    for y in range(y0, y1):
        row = y * dw
        full_row = pixels[row + x0 : row + x1]
        if (y < yo or y >= yo + ih) and len(set(full_row)) == 1:
            summary = f"border={_COLOR_NAMES[full_row[0] & 0x0F]}"
        else:
            left = pixels[row + x0 : row + ix0]
            mid = pixels[row + ix0 : row + ix1]
            right = pixels[row + ix1 : row + x1]
            summary = f"L={_fmt_colors(left)} S={_fmt_colors(mid)} R={_fmt_colors(right)}"
        if bands and bands[-1][2] == summary:
            bands[-1] = (bands[-1][0], y, summary)
        else:
            bands.append((y, y, summary))
    out_lines: list[str] = []
    for first, last, summary in bands:
        start, end = first + first_line, last + first_line
        label = f"L{start:03d}" if start == end else f"L{start:03d}-L{end:03d}"
        out_lines.append(f"{label:<9} {summary}")
    return "\n".join(out_lines)


def diff_frames(before: bytes, after: bytes, width: int, height: int) -> str:
    """Compare two indexed-8 frames and return ``identical`` or changed pixel count + bbox."""
    expected = width * height
    if len(before) != expected or len(after) != expected:
        raise ValueError(f"Expected {expected} pixels, got {len(before)} and {len(after)}")
    if before == after:
        return "identical"
    count = 0
    x0, y0, x1, y1 = width, height, -1, -1
    for y in range(height):
        row = y * width
        if before[row : row + width] == after[row : row + width]:
            continue
        for x in range(width):
            if before[row + x] != after[row + x]:
                count += 1
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    return f"changed: {count} px  x={x0}..{x1} y={y0}..{y1}"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type)
    crc = zlib.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_indexed_png(
    pixels: bytes,
    width: int,
    height: int,
    palette: Sequence[tuple[int, int, int]],
) -> bytes:
    """Encode an 8-bit indexed-color image as PNG using only the Python standard library."""
    if len(pixels) != width * height:
        raise ValueError(f"Expected {width * height} pixels, got {len(pixels)}")
    if not palette or len(palette) > 256:
        raise ValueError(f"Palette must have 1..256 entries, got {len(palette)}")
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    plte = b"".join(struct.pack("BBB", r & 0xFF, g & 0xFF, b & 0xFF) for r, g, b in palette)
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        start = y * width
        raw += pixels[start : start + width]
    idat = zlib.compress(bytes(raw), level=6)
    return (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"PLTE", plte)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
