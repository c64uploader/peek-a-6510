"""Needs numpy and pyresidfp: uv run --all-extras pytest"""

import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyresidfp")

from peek6510 import sound as so  # noqa: E402
from peek6510.vice import Vice  # noqa: E402

A4 = round(440 * 2**24 / so.PAL)
NOTE = [(0, 0, A4 & 255), (0, 1, A4 >> 8), (0, 6, 0xF0), (0, 0x18, 0x0F), (0, 4, 0x21)]
PROGRAM = """
start:  sei
        lda #$0f
        sta $d418
        lda #$f0
        sta $d406
loop:   inc $d020
        lda #$21
        sta $d404
        lda #$1d
        sta $d401
        jmp loop
"""


def peak(x: np.ndarray, n: int = 8192) -> float:
    f, p = so.spectrum(x[4800:], n)
    return float(f[np.argmax(p)])


def test_pitch_clock_and_length() -> None:
    x = so.render(NOTE, end=3 * so.PAL)
    assert abs(len(x) - 3 * so.RATE) < 100
    assert abs(peak(x, 65536) - 440) < 1
    ntsc = so.render(NOTE, clock=so.NTSC, end=3 * so.NTSC)
    assert abs(peak(ntsc, 65536) - 440 * so.NTSC / so.PAL) < 1


def test_engine_keeps_its_state() -> None:
    sid = so.ReSidFp()
    parts = [sid.run(NOTE, 300_001), sid.run([], so.PAL)]
    for _ in range(5):  # equal but for dither, also at the start
        whole = so.render(NOTE, end=so.PAL)
        assert np.abs(np.concatenate(parts) - whole).max() < 0.001


def test_custom_engine() -> None:
    class Silence:
        def __init__(self, chip: int, clock: int) -> None:
            self.args = chip, clock

        def run(self, dump: Sequence[tuple[int, int, int]], end: int) -> np.ndarray:
            return np.zeros(end)

        def read(self, reg: int) -> int:
            return 0

    assert len(so.render(NOTE, 6581, Silence, end=7)) == 7
    with pytest.raises(ValueError, match="6581"):
        so.render(NOTE, 6582)


def test_solo_keeps_sync_source_running() -> None:
    # Voice 1 synced by voice 3, which has another pitch.
    dump = [*NOTE[:-1], (0, 15, 0x0B), (0, 20, 0xF0), (0, 18, 0x21), (0, 4, 0x23)]
    alone = so.render(so.solo(dump, {0}), end=so.PAL)
    off3 = so.render([*dump, (0, 0x18, 0x8F)], end=so.PAL)  # the chip's own way to mute voice 3
    assert np.abs(so.bands(alone) - so.bands(off3))[1:].max() < 0.5  # [0] is nearly empty
    unsynced = so.render(so.solo([*dump, (0, 15, 0)], {0}), end=so.PAL)
    assert np.abs(so.bands(alone) - so.bands(unsynced)).max() > 3
    assert so.level(so.render(so.solo(dump, ()), end=so.PAL)[so.RATE // 2 :]) < -50


def test_scale_cutoff_moves_filter() -> None:
    dump = [(0, 0x15, 4), (0, 0x16, 0x20)]
    assert so.scale_cutoff(dump, 0.5)[-2:] == [(0, 0x15, 2), (0, 0x16, 0x10)]
    assert so.scale_cutoff(dump, 99)[-2:] == [(0, 0x15, 7), (0, 0x16, 0xFF)]
    assert so.filter_peak(64) < so.filter_peak(256)


def test_adsr_delay_bug_depends_on_write_order() -> None:
    values = [(5, 0x09), (6, 0xF8)]
    late = [
        np.mean(so.attack_delays(order, 0xF8, notes=40) > 5)
        for order in ([*values, (4, 0x09)], [(4, 0x09), *values])
    ]
    assert late[0] > 0.5 and late[1] == 0


def test_read_log(tmp_path: Path) -> None:
    path = tmp_path / "x.dump"
    path.write_text("100 24 0\n100 4 33\n10 24 15\n50 1 9\n40 1 8\n")
    assert so.read_dump(path)[-1] == (100, 1, 8)
    assert so.read_dump(path, 220, 270) == [(0, 24, 15), (0, 4, 33), (40, 1, 9)]


def test_record_in_vice_and_render(tmp_path: Path) -> None:
    if not (shutil.which("x64sc") and shutil.which("cl65")):
        pytest.skip("needs x64sc and cl65")
    source, prg, lbl = (tmp_path / f"p.{suffix}" for suffix in ("s", "prg", "lbl"))
    source.write_text(PROGRAM)
    subprocess.run(
        ["cl65", "-g", "-t", "c64", "-C", "c64-asm.cfg", "-u", "__EXEHDR__", "-Ln", str(lbl),
         "-o", str(prg), str(source)], check=True,
    )  # fmt: skip
    v = Vice.launch(sound=tmp_path / "p.dump")
    try:
        with pytest.raises(RuntimeError, match="recording"), v.fast():
            pass
        v.load_symbols(str(lbl))
        v.autostart(str(prg))
        v.until("start", timeout=30)
        start = v.cycle()
        v.run(0.3)
        end = v.cycle()
    finally:
        v.quit()
    dump = so.read_dump(tmp_path / "p.dump", start, end)
    assert dump[-1][0] <= end - start and end - start - dump[-1][0] < 100
    gaps = [b[0] - a[0] for a, b in zip(dump[-41:-1], dump[-40:], strict=True)]
    assert set(gaps) & {6, 15}  # sta to sta, and around the loop
    expected = 0x1D00 * so.PAL / 2**24
    assert abs(peak(so.render(dump)) - expected) < 12


def test_score() -> None:
    step = 32 * 5000  # 32 ticks of 5000 cycles
    dump: list[tuple[int, int, int]] = []

    def pitch(tick: float, voice: int, semitone: float) -> None:
        f = round(440 * 2 ** ((semitone - 57) / 12) * 2**24 / so.PAL)
        dump.extend((int(tick * 5000), 7 * voice + i, b) for i, b in enumerate((f & 255, f >> 8)))

    def control(tick: float, voice: int, value: int) -> None:
        dump.append((int(tick * 5000) + 1, 7 * voice + 4, value))

    # Voice 1: A4 with vibrato, a hard restart, a slow slide from A4 to C5, off in step 3
    for tick in range(32):
        pitch(tick, 0, 57 + 0.2 * np.sin(tick))
    for tick in range(64):
        pitch(32 + tick, 0, 60 - 3 * 0.93**tick)
    for tick, value in ((0, 0x21), (30, 0x08), (32, 0x21), (96, 0x20)):
        control(tick, 0, value)
    # Voice 2: a minor chord, one tick per note, then legato to G4
    for tick in range(64):
        pitch(tick, 1, 57 + (0, 3, 7)[tick % 3])
    pitch(64, 1, 55)
    control(0, 1, 0x41)
    # Voice 3: a falling drum, noise
    for tick in range(32):
        pitch(tick, 2, 21 + 30 * 0.6**tick)
    for tick, value in ((0, 0x11), (30, 0x10), (32, 0x81), (127, 0x81)):
        control(tick, 2, value)
    dump.sort()

    voices: list[list[tuple[int, str]]] = [[], [], []]
    for note in so.notes(dump, step):
        voices[note.voice].append((note.step, str(note)))
    assert voices[0] == [(0, "A4"), (1, "C5"), (3, "off")]
    assert voices[1] == [(0, "A4 0-3-7"), (2, "~G4")]
    assert voices[2] == [(0, "A1"), (1, "noise")]
    last = so.note_table(dump, step, bar=2).splitlines()[-1]
    assert [cell.strip() for cell in last.split("|")] == ["bar   2 step  1", "off", "", ""]
