"""Unit and live integration tests for screen capture, hardware decoders, input, and snapshots."""

from __future__ import annotations

import struct
import time
import zlib
from pathlib import Path

import pytest
from peek6510.vice import (
    JOY_FIRE,
    Frame,
    Vice,
    crop_display,
    decode_screen_ram,
    diff_frames,
    encode_indexed_png,
    format_cia,
    format_raster_map,
    format_sid,
    format_vic,
)


def _read_png_chunks(data: bytes) -> dict[bytes, bytes]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    chunks: dict[bytes, bytes] = {}
    while pos < len(data):
        (length,) = struct.unpack_from(">I", data, pos)
        ctype = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        (crc,) = struct.unpack_from(">I", data, pos + 8 + length)
        assert (zlib.crc32(data[pos + 4 : pos + 8 + length]) & 0xFFFFFFFF) == crc
        chunks[ctype] = payload
        pos += 12 + length
    return chunks


def test_decode_screen_ram() -> None:
    buf = bytearray([0x20] * 1000)
    # "HELLO 123!" in C64 screen codes
    sample = bytes([8, 5, 12, 12, 15, 32, 49, 50, 51, 33])
    buf[: len(sample)] = sample
    # Reverse-video "A" on row 1
    buf[40] = 0x81
    text = decode_screen_ram(bytes(buf))
    assert text == "HELLO 123!\nA"
    assert decode_screen_ram(bytes(buf), lowercase=True) == "hello 123!\na"


def test_crop_display_and_png_encoding() -> None:
    dw, dh = 10, 8
    pixels = bytes((y * dw + x) % 4 for y in range(dh) for x in range(dw))

    full, fw, fh = crop_display(pixels, dw, dh, 2, 2, 4, 4, crop="full")
    assert (fw, fh) == (10, 8)
    assert full == pixels

    inner, iw, ih = crop_display(pixels, dw, dh, 2, 2, 4, 4, crop="inner")
    assert (iw, ih) == (4, 4)
    assert inner[0] == pixels[2 * dw + 2]

    vis, vw, vh = crop_display(pixels, dw, dh, 2, 2, 4, 4, crop="visible")
    assert (vw, vh) == (10, 8)
    assert vis == pixels

    with pytest.raises(ValueError):
        crop_display(pixels, dw, dh, 2, 2, 4, 4, crop="bogus")

    palette = [(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255)]
    png = encode_indexed_png(inner, iw, ih, palette)
    chunks = _read_png_chunks(png)
    w, h, bpp, color_type = struct.unpack_from(">IIBB", chunks[b"IHDR"], 0)
    assert (w, h, bpp, color_type) == (4, 4, 8, 3)
    assert len(chunks[b"PLTE"]) == 12
    raw = zlib.decompress(chunks[b"IDAT"])
    assert len(raw) == 4 * (1 + 4)
    assert chunks[b"IEND"] == b""


def test_format_raster_map() -> None:
    dw, dh = 10, 8
    xo, yo, iw, ih = 2, 2, 4, 4
    buf = bytearray([14] * (dw * dh))  # ltblue border everywhere
    for x in range(xo, xo + iw):
        buf[2 * dw + x] = 6  # blue screen row 2
        buf[3 * dw + x] = 6
    # 6 distinct colors on row 4 inside screen -> truncated with +2
    for i, color in enumerate((0, 1, 2, 3, 4, 5)):
        if i < iw:
            buf[4 * dw + xo + i] = color
    buf[4 * dw + xo + 3] = 5
    # Put 5 colors across a wider screen below
    rmap = format_raster_map(bytes(buf), dw, dh, xo, yo, iw, ih, margin=2)
    lines = rmap.splitlines()
    assert lines[0] == "L000-L001 border=ltblue"
    assert lines[1] == "L002-L003 L=ltblue S=blue R=ltblue"
    assert lines[-1] == "L006-L007 border=ltblue"

    wide = bytearray([0] * 12)
    for x in range(6):
        wide[3 + x] = x + 1
    trunc = format_raster_map(bytes(wide), 12, 1, 3, 0, 6, 1, margin=2)
    assert "S=white,red,cyan,purple+2" in trunc

    with pytest.raises(ValueError):
        format_raster_map(bytes(buf), dw, dh, xo, yo, iw, ih, margin=-1)

    sliced = format_raster_map(bytes(buf), dw, dh, xo, yo, iw, ih, lines=(2, 3))
    assert sliced == "L002-L003 L=ltblue S=blue R=ltblue"
    shifted = format_raster_map(bytes(buf), dw, dh, xo, yo, iw, ih, lines=(3, 4), first_line=1)
    assert shifted == "L003-L004 L=ltblue S=blue R=ltblue"
    with pytest.raises(ValueError, match="exceeds"):
        format_raster_map(bytes(buf), dw, dh, xo, yo, iw, ih, lines=(5, 2))

    frame = Frame(bytes(range(12)), 4, 3, x0=104, y0=19)
    assert repr(frame) == "Frame(4x3, origin=(104, 19))"
    fp, fw, fh = frame
    assert (fp, fw, fh) == (bytes(range(12)), 4, 3)
    assert frame.raster_row(20) == bytes([4, 5, 6, 7])
    assert frame.pixel(2, 1) == 6
    with pytest.raises(IndexError):
        frame.raster_row(18)
    with pytest.raises(IndexError):
        frame.raster_row(22)
    with pytest.raises(IndexError):
        frame.pixel(4, 0)
    with pytest.raises(IndexError):
        frame.pixel(0, 3)

    f1 = bytes([0] * 16)
    f2 = bytearray(f1)
    f2[5] = 1
    f2[10] = 2
    assert diff_frames(f1, f1, 4, 4) == "identical"
    assert diff_frames(f1, bytes(f2), 4, 4) == "changed: 2 px  x=1..2 y=1..2"
    with pytest.raises(ValueError):
        diff_frames(f1, b"\x00", 4, 4)


def test_format_vic_sid_cia() -> None:
    vic_regs = bytearray(0x2F)
    vic_regs[0x11] = 0x9B  # den=on, raster bit8=1, 25row, yscroll=3
    vic_regs[0x12] = 0x32  # raster=$132
    vic_regs[0x15] = 0x01  # sprite 0 enabled
    vic_regs[0x16] = 0xC8  # 40col, xscroll=0
    vic_regs[0x00] = 100
    vic_regs[0x01] = 120
    vic_regs[0x18] = 0x15  # screen $0400, char $1000
    vic_regs[0x19] = 0x01  # RST
    vic_regs[0x1A] = 0x01  # RST
    vic_regs[0x20] = 0x0E
    vic_regs[0x21] = 0x06
    vic_regs[0x27] = 0x01
    vic_text = format_vic(bytes(vic_regs), dd00=0x03)
    assert "mode=text" in vic_text
    assert "raster=$132(306)" in vic_text
    assert "geom=25row/40col xscroll=0 yscroll=3" in vic_text
    assert "screen=$0400" in vic_text
    assert "spr0: x=100 y=120 col=1(white)" in vic_text

    vic_regs[0x11] = 0x15  # 24row, yscroll=5
    vic_regs[0x16] = 0xC2  # 38col, xscroll=2
    vic_border = format_vic(bytes(vic_regs), dd00=0x03)
    assert "geom=24row/38col xscroll=2 yscroll=5" in vic_border

    sid_muted = bytearray(0x19)
    assert format_sid(bytes(sid_muted)) == "SID: muted (vol=0)"

    sid_idle = bytearray(0x19)
    sid_idle[0x18] = 0x0F
    idle_text = format_sid(bytes(sid_idle))
    assert "vol=15" in idle_text
    assert "voices: all off" in idle_text

    sid_regs = bytearray(0x19)
    sid_regs[0x04] = 0x21  # SAW + gate
    sid_regs[0x18] = 0x1F  # LP + vol 15
    sid_text = format_sid(bytes(sid_regs))
    assert "vol=15" in sid_text
    assert "filter=(LP)" in sid_text
    assert "wave=SAW" in sid_text
    assert "v1:" in sid_text
    assert "v2:" not in sid_text

    cia1 = bytearray(0x10)
    cia2 = bytearray(0x10)
    cia1[0x0D] = 0x81
    cia2[0x00] = 0x03
    cia_text = format_cia(bytes(cia1), bytes(cia2))
    assert "CIA1:" in cia_text and "ICR=$81" in cia_text
    assert "CIA2:" in cia_text and "PA=$03" in cia_text


def test_screen_text_and_screenshot(vice: Vice, tmp_path: Path) -> None:
    vice.reset(hard=True)
    with vice.running():
        time.sleep(0.6)

    text = repr(vice.screen_text())
    assert "READY." in text

    for crop, expected_min in (
        ("inner", (320, 200)),
        ("visible", (320, 200)),
        ("full", (320, 200)),
    ):
        frame = vice.frame(crop=crop)
        assert isinstance(frame, Frame)
        assert repr(frame).startswith(f"Frame({frame.width}x{frame.height}, origin=(")
        fpix, fw, fh = frame.pixels, frame.width, frame.height
        assert len(fpix) == fw * fh
        assert all(0 <= b <= 15 for b in fpix)
        assert len(set(fpix)) >= 2
        if crop == "inner":
            assert (fw, fh) == (320, 200)
            assert (frame.x0, frame.y0) == (136, 51)
            background = vice.u8(0xD021, bank="io") & 15
            assert set(frame.raster_row(51)) == set(frame.raster_row(250)) == {background}
        elif crop == "full":
            assert (frame.x0, frame.y0) == (0, 1)
        else:
            assert (frame.x0, frame.y0) == (104, 19)
            assert len(frame.raster_row(100)) == fw
        out = vice.screenshot(tmp_path / f"shot_{crop}.png", crop=crop)
        chunks = _read_png_chunks(out.read_bytes())
        w, h, bpp, color_type = struct.unpack_from(">IIBB", chunks[b"IHDR"], 0)
        assert (bpp, color_type) == (8, 3)
        assert w >= expected_min[0] and h >= expected_min[1]
        raw = zlib.decompress(chunks[b"IDAT"])
        pixels = {b for row in range(h) for b in raw[row * (w + 1) + 1 : (row + 1) * (w + 1)]}
        assert len(pixels) >= 2

    rmap = repr(vice.raster_map())
    assert "border=" in rmap
    assert "L=" in rmap and "S=" in rmap and "R=" in rmap
    rmap_slice = repr(vice.raster_map(lines=(100, 105))).splitlines()
    assert rmap_slice[0].startswith("L100")

    prev = vice.frame(crop="visible")
    assert repr(vice.frame_diff(prev, crop="visible")) == "identical"
    with pytest.raises(ValueError, match="mismatch"):
        vice.frame_diff(prev, crop="inner")

    saved = vice.mem(0x0400, 4, bank="ram")
    try:
        vice.poke(0x0400, bytes([3, 54, 52, 33]), bank="ram")  # "C64!"
        assert "C64!" in repr(vice.screen_text())
    finally:
        vice.poke(0x0400, saved, bank="ram")


def test_hw_decoders_preserve_irq_flags(vice: Vice) -> None:
    # With IRQs masked, let the KERNAL's CIA1 timer and a raster compare become pending, then
    # check that the program still sees both after inspection. (A bare $DC0D peek while the
    # KERNAL handler runs can be stale: VICE applies the handler's acknowledge lazily.)
    code = bytes.fromhex(
        "78 ad0ddc a9ff 8d19d0"  # sei; ack CIA1; ack VIC-II
        "a200 a000 ca d0fd 88 d0fa"  # wait > 5 frames
        "ea ad0ddc 8d00c1 ad19d0 8d01c1 ea"  # $C013: nop; store both flags; nop
    )
    with vice.snapshot():
        vice.poke(0xC000, code)
        vice.set_reg(pc=0xC000)
        vice.until(0xC013)
        flags = [vice.u8(a, bank="io", sidefx=False) for a in (0xDC0D, 0xD019)]
        assert flags[0] == 0x81
        assert flags[1] & 0x01

        assert "VIC-II:" in repr(vice.vic())
        assert "SID:" in repr(vice.sid())
        assert "CIA1:" in repr(vice.cia())

        assert [vice.u8(a, bank="io", sidefx=False) for a in (0xDC0D, 0xD019)] == flags
        vice.until(0xC020)
        assert [vice.u8(0xC100), vice.u8(0xC101)] == flags


def test_keys_joy_snapshot_and_resource(vice: Vice, tmp_path: Path) -> None:
    vice.reset(hard=True)
    with vice.running():
        time.sleep(0.6)

    vice.keys("PRINT 1+1\n")
    with vice.running():
        time.sleep(0.4)
    assert "\n 2\n" in repr(vice.screen_text())

    with pytest.raises(ValueError):
        vice.joy(2, "diagonal")
    with pytest.raises(ValueError):
        vice.joy(3, 0)
    with pytest.raises(ValueError):
        vice.joy(1, 0x100)

    snap = tmp_path / "state.vsf"
    vice.poke(0xC090, 0x55)
    vice.save_snapshot(snap)
    vice.poke(0xC090, 0xAA)
    assert vice.u8(0xC090) == 0xAA
    vice.load_snapshot(snap)
    assert vice.u8(0xC090) == 0x55

    orig_speed = vice.resource("Speed")
    assert isinstance(orig_speed, int)
    try:
        vice.set_resource("Speed", 200)
        assert vice.resource("Speed") == 200
    finally:
        vice.set_resource("Speed", orig_speed)


def test_joy_reaches_the_cia(vice: Vice) -> None:
    device = vice.resource("JoyPort2Device")
    vice.set_resource("JoyPort2Device", 37)  # joyport I/O simulation: raw, active-low levels
    try:
        vice.poke(0xC000, bytes.fromhex("78 ad00dc 8d00c1 4c01c0"))  # sei; copy $DC00 to $C100
        for inputs, expected in (
            ((0x1F,), 0x1F),
            ((0x1F & ~JOY_FIRE,), 0x0F),
            (("up", "fire"), 0x11),
        ):
            vice.joy(2, *inputs)
            vice.set_reg(pc=0xC000)
            vice.run(0.05)
            assert vice.u8(0xC100) & 0x1F == expected
    finally:
        vice.set_resource("JoyPort2Device", device)


def test_frame_rows_match_raster_lines(vice: Vice) -> None:
    with vice.snapshot():
        vice.poke(0xC000, bytes.fromhex("78 4c01c0"))  # sei; jmp *
        vice.set_reg(pc=0xC000)
        vice.poke(0xD020, 2, bank="io")
        vice.step_frames(2)
        vice.until_raster(100, 0)
        vice.poke(0xD020, 7, bank="io")
        vice.until_raster(110)
        vice.poke(0xD020, 2, bank="io")
        vice.until_raster(200)
        frame = vice.frame("full")
        x = 120  # left border
        assert [frame.raster_row(n)[x] for n in (99, 100, 109, 111)] == [2, 7, 7, 2]
        rows = vice.raster_map(lines=(99, 100)).splitlines()
        assert rows[0].startswith("L099 ") and "L=red" in rows[0]
        assert rows[1].startswith("L100 ") and "L=yellow" in rows[1]
