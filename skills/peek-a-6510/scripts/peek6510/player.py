"""Compile a tune for a C64: data for player.s, a .prg to run, or a .sid file.

Used by `Tune.save`. How to use the player in a program: references/tune.md.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from . import tune as language

if TYPE_CHECKING:
    from .tune import Instrument, Note, Tune

SOURCE = Path(__file__).with_name("player.s")
LOWEST = 12  # MIDI number of note 0
REST, TIE, LONG, OTHER, END = 0x60, 0x61, 0x62, 0x63, 0x7F

STUB = """
.segment "CODE"
    sei
    lda #$7f
    sta $dc0d
    lda $dc0d
    jsr tune_init
    lda #<irq
    sta $0314
    lda #>irq
    sta $0315
    lda #<(TICK - 1)
    sta $dc04
    lda #>(TICK - 1)
    sta $dc05
    lda #$81
    sta $dc0d
    lda #$11
    sta $dc0e
    cli
    jmp *
irq:
    lda $dc0d
    jsr tune_play
    jmp $ea81
"""
JUMPS = """
.segment "CODE"
    jmp tune_play
start:
    lda #<(TICK - 1)
    sta $dc04
    lda #>(TICK - 1)
    sta $dc05
    jmp tune_init
"""
LAYOUT = """
MEMORY {{
    HEAD: start = {head}, size = 2, file = {has_head};
    MAIN: start = {start}, size = {size}, file = %O;
}}
SEGMENTS {{
    LOADADDR: load = HEAD, type = ro, optional = yes;
    BASIC: load = MAIN, type = ro, optional = yes;
    CODE: load = MAIN, type = ro;
    RODATA: load = MAIN, type = ro;
    BSS: load = MAIN, type = bss, define = yes;
}}
"""


def data(tune: Tune) -> str:
    """The tune as source text for ca65, to include before player.s."""
    used = list(dict.fromkeys(note.instrument for note in tune.notes))
    row = tune.ticks_per_row
    for wrong, message in (
        (not used, "the tune has no notes to play"),
        (len(used) > 256, "the player takes 256 instruments"),
        (row >> 16 > 255, "the player takes a tempo below 256"),
        (row * tune.rows_per_bar >> 16 > 0xFFFF, "the player takes bars of up to 65535 ticks"),
        (tune.tick > 0x10000, "the player takes ticks of up to 65536 cycles"),
    ):
        if wrong:
            raise ValueError(message)
    numbers = {ins.name: n for n, ins in enumerate(used)}
    for note in tune.notes:
        _check_range(tune, note)
    chunks: dict[tuple[int, ...], int] = {}
    orders = [
        [chunks.setdefault(chunk, len(chunks)) for chunk in _voice(tune, voice, numbers)]
        for voice in range(3)
    ]
    out = [
        "; made by peek6510.player from a .tune",
        f"TICK = {tune.tick}  ; cycles",
        f"ROW_TICKS = {row >> 16}",
        f"ROW_FRACTION = {row & 0xFFFF}",
        f"BAR_TIME = {row * tune.rows_per_bar}",
        f"INSTRUMENTS = {len(used)}",
        ".define FREQUENCIES " + ", ".join(str(language.frequency(n + LOWEST)) for n in range(97)),
        '.segment "RODATA"',
        "tune_data:",
        *_instruments(used),
    ]
    volumes: list[list[int]] = []
    for bar in tune.bars:
        if volumes and volumes[-1][0] == bar.volume and volumes[-1][1] < 255:
            volumes[-1][1] += 1
        else:
            volumes.append([bar.volume, 1])
    if len(volumes) > 255:
        raise ValueError("the player takes 254 changes of the volume")
    out += _bytes("vol_value", [v for v, _ in volumes] + [volumes[-1][0]])
    out += _bytes("vol_bars", [n for _, n in volumes] + [0])
    out += [".define ORDERS order_0, order_1, order_2"]
    out += ["order_lo: .lobytes ORDERS", "order_hi: .hibytes ORDERS"]
    for voice, order in enumerate(orders):
        out += [f"order_{voice}:"] + [f"    .addr bar_{n}" for n in order] + ["    .addr 0"]
    for chunk, n in chunks.items():
        out += _bytes(f"bar_{n}", [*chunk, END])
    return "\n".join([*out, "tune_data_end:", ""])


def build(tune: Tune, path: Path) -> dict[str, int]:
    """Write a .prg or a .sid file. Returns the address of each label. Needs cl65 (cc65)."""
    sid = path.suffix == ".sid"
    start = 0x1000 if sid else 0x080D
    # BASIC runs the program with SYS 2061
    basic = '.segment "BASIC"\n.byte $0b,$08,$0a,$00,$9e,"2061",0,0,0\n'
    parts = [
        "" if sid else '.segment "LOADADDR"\n.word $0801\n' + basic,
        data(tune),
        JUMPS if sid else STUB,
        SOURCE.read_text(),
    ]
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        (tmp / "all.s").write_text("\n".join(parts))
        (tmp / "all.cfg").write_text(
            LAYOUT.format(
                head="$0",
                has_head='""' if sid else "%O",
                start="$1000" if sid else "$0801",
                size="$C000" if sid else "$C7FF",
            )
        )
        command = ["cl65", "-t", "none", "-C", "all.cfg", "-Ln", "all.lbl", "-g"]
        try:
            done = subprocess.run(
                [*command, "-o", "all.bin", "all.s"], cwd=tmp, capture_output=True, text=True
            )
        except FileNotFoundError:
            raise RuntimeError("cl65 is missing: install cc65") from None
        if done.returncode:
            raise RuntimeError(f"cl65: {done.stderr[-800:]}")
        code = (tmp / "all.bin").read_bytes()
        rows = [line.split() for line in (tmp / "all.lbl").read_text().splitlines()]
    labels = {name[1:]: int(address, 16) for _, address, name in rows}
    path.write_bytes((_header(tune, labels["start"]) if sid else b"") + code)
    return labels | {"start": labels.get("start", start)}


def _header(tune: Tune, init: int) -> bytes:
    """PSID version 2: play at $1000, once per timer interrupt, PAL, 6581."""

    def text(value: str) -> bytes:
        return value.encode("latin-1", "replace")[:31].ljust(32, b"\0")

    first = tune.text.lstrip().split("\n")[0]
    title = first.removeprefix("#").strip() if first.startswith("#") else ""
    numbers = (2, 0x7C, 0, init, 0x1000, 1, 1)
    head = b"PSID" + b"".join(n.to_bytes(2, "big") for n in numbers) + (1).to_bytes(4, "big")
    flags = (0b01_01_00).to_bytes(2, "big")
    return head + text(title) + text("") + text("") + flags + bytes(4) + b"\x00\x10"


# The voices ---------------------------------------------------------------------------------------


def _voice(tune: Tune, voice: int, numbers: dict[str, int]) -> list[tuple[int, ...]]:
    """The events of a voice, cut where a bar and an event end together."""
    bar, end = tune.rows_per_bar, len(tune.bars) * tune.rows_per_bar
    events: list[tuple[int, int, int | None, int]] = []  # row, rows, note, kind
    row = 0
    marks: dict[int, int] = {}  # row -> instrument
    for note in [n for n in tune.notes if n.voice == voice]:
        events += _rest(row, note.row, bar)
        marks[note.row] = numbers[note.instrument.name]
        events += _split(note)
        row = note.row + note.rows
    if row:  # nothing to write for a voice that never plays
        events += _rest(row, end, bar)
    out: list[tuple[int, ...]] = []
    chunk: list[int] = []
    length = instrument = -1
    for row, rows, pitch, kind in events:
        if row % bar == 0 and chunk:
            out.append(tuple(chunk))
            chunk, length, instrument = [], -1, -1
        if row in marks and marks[row] != instrument:
            instrument = marks[row]
            chunk += [0xC0 | instrument] if instrument < 64 else [OTHER, instrument]
        if rows != length:
            length = rows
            chunk += [0x7F + rows] if rows <= 64 else [LONG, rows]
        if kind == REST or pitch is None:
            chunk.append(REST)
            continue
        if not 0 <= pitch - LOWEST < 96:
            raise ValueError(f"the player has no note {language.note_name(pitch)}")
        chunk += [TIE, pitch - LOWEST] if kind == TIE else [pitch - LOWEST]
    return [*out, tuple(chunk)] if chunk else out


def _check_range(tune: Tune, note: Note) -> None:
    """The table of frequencies in player.s has the notes C0 to B7."""
    start = tune.at(note.row)
    moves = [(0, note.pitch), *((tune.at(note.row + rows) - start, p) for rows, p in note.ties)]
    stops = [at for at, _ in moves[1:]] + [tune.at(note.row + note.rows) - start]
    table = note.instrument.pitch
    for (at, pitch), stop in zip(moves, stops, strict=True):
        for value in table[min(at, len(table) - 1) : max(stop, 1)]:
            if value[0] != "=" and not 0 <= pitch - LOWEST + round(float(value) * 256) / 256 < 96:
                name = f"@{note.instrument.name} {language.note_name(pitch)}"
                raise ValueError(f"{name} with `pitch {value}`: the player has only C0 to B7")


def _rest(row: int, end: int, bar: int) -> list[tuple[int, int, int | None, int]]:
    out: list[tuple[int, int, int | None, int]] = []
    while row < end:
        rows = min(end, (row // bar + 1) * bar, row + 255) - row
        out.append((row, rows, None, REST))
        row += rows
    return out


def _split(note: Note) -> list[tuple[int, int, int | None, int]]:
    """A note, its tied notes, and long ones in parts of 255 rows or fewer. The last part of
    a long one has 255, so that the hard restart fits in it."""
    out: list[tuple[int, int, int | None, int]] = []
    starts = [(0, note.pitch), *note.ties]
    for (at, pitch), (stop, _) in zip(starts, [*starts[1:], (note.rows, 0)], strict=True):
        while at < stop:
            left = stop - at
            rows = left if left <= 255 else min(left - 255, 255)
            out.append((note.row + at, rows, pitch, TIE if at else 0))
            at += rows
    return out


# The instruments ----------------------------------------------------------------------------------


def _instruments(used: list[Instrument]) -> list[str]:
    fields: dict[str, list[int]] = {}
    control, width, pitch = _Table("control"), _Table("pulse"), _Table("pitch")
    width.rows.append((0, 0))  # row 0 means a sweep
    sines: list[int] = []
    places: dict[int, int] = {}
    for ins in used:

        def put(name: str, value: int, limit: int = 255, ins: Instrument = ins) -> None:
            if not 0 <= value <= limit:
                raise ValueError(f"@{ins.name}: the player takes `{name}` up to {limit}")
            fields.setdefault(name, []).append(value)

        put("ad", ins.ad)
        put("sr", ins.sr)
        put("restart", ins.hard_restart)
        put("off", ins.control[-1] & 0xFE)
        put("control", control.add(list(ins.control)))
        put("pitch", pitch.add([_pitch(value) for value in ins.pitch]))
        sweep = ins.width if isinstance(ins.width, language.Sweep) else None
        put("width", 0 if isinstance(ins.width, language.Sweep) else width.add(list(ins.width)))
        start, step = (sweep.start & 0xFFF, sweep.step) if sweep else (0, 0)
        put("start_lo", start & 255)
        put("start_hi", start >> 8)
        put("step_lo", step & 255)
        put("step_hi", step >> 8)
        put("every", sweep.every - 1 if sweep else 0)
        put("low", sweep.low if sweep else 0)
        put("high", sweep.high if sweep else 0)
        period, _, after, _ = ins.vibrato or (0, 0.0, 0, 0)
        full, shift, growth = ins.swing
        if period and period not in places:
            places[period] = len(sines)
            sines += language.sine(period)
        put("period", period)
        put("half", (period + 1) // 2)
        put("sine", places.get(period, 0))
        put("after", after)
        put("full", full)
        put("shift", shift, 4)
        growth = min(growth, 0xFFFF)
        put("grow_lo", growth & 255)
        put("grow_hi", growth >> 8)
    if len(sines) > 256:
        raise ValueError("too many vibrato lengths for the player: together 256 ticks or fewer")
    out = [line for name, values in fields.items() for line in _bytes(f"i_{name}", values)]
    out += _bytes("sines", sines or [0])
    out += _bytes("ct_ticks", [n for n, _ in control.rows])
    out += _bytes("ct_value", [value for _, value in control.rows])
    for name, table in (("wt", width), ("pt", pitch)):
        fixed = [0x80 if value >= FIXED else 0 for _, value in table.rows]
        out += _bytes(f"{name}_ticks", [n | f for (n, _), f in zip(table.rows, fixed, strict=True)])
        out += _bytes(f"{name}_lo", [value & 255 for _, value in table.rows])
        out += _bytes(f"{name}_hi", [value >> 8 & 255 for _, value in table.rows])
    return out


FIXED = 1 << 16  # marks a frequency register among the pitches


def _pitch(value: str) -> int:
    if value[0] == "=":
        return FIXED | int(value[1:], 16)
    return round(float(value) * 256) & 0xFFFF


class _Table:
    """Rows of all instruments: ticks and value. 0 ticks: the value stays."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.rows: list[tuple[int, int]] = []

    def add(self, values: list[int]) -> int:
        """The first row of these values, one for each tick."""
        rows: list[tuple[int, int]] = []
        for value in values:
            if rows and rows[-1][1] == value and rows[-1][0] < 127:
                rows[-1] = rows[-1][0] + 1, value
            else:
                rows.append((1, value))
        while len(rows) > 1 and rows[-2][1] == rows[-1][1]:
            rows.pop()
        rows[-1] = 0, rows[-1][1]
        for at in range(1 if self.name == "pulse" else 0, len(self.rows) - len(rows) + 1):
            if self.rows[at : at + len(rows)] == rows:
                return at
        self.rows += rows
        if len(self.rows) > 256:
            raise ValueError(f"the {self.name} tables are too long for the player: 256 rows")
        return len(self.rows) - len(rows)


def _bytes(label: str, values: list[int]) -> list[str]:
    lines = [values[n : n + 24] for n in range(0, len(values), 24)]
    return [f"{label}:"] + ["    .byte " + ", ".join(map(str, line)) for line in lines]
