"""Compile a tune for a C64: data for player.s, a .prg to run, or a .sid file.

Used by `Tune.export`. How to use the player in a program: references/music-assembly.md.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from .instrument import FIXED, Row, Sweep, Table, triangle
from .registers import frequency, note_name
from .tune import Note

if TYPE_CHECKING:
    from .instrument import Filter, Instrument
    from .tune import Tune

SOURCE = Path(__file__).with_name("player.s")
LOWEST = 12  # MIDI number of note 0
LAST = LOWEST + 96
REST, TIE, LONG, OTHER, SLIDE, TEMPO, CHORD, END = 0x60, 0x61, 0x62, 0x63, 0x64, 0x65, 0x66, 0x7F
JUMP = 63  # ticks of a table row: go to the row in `value`
STEP, REGISTER = 0x40, 0x80  # in the ticks: a step from the value before; a frequency register
TABLES = {
    "ct": "wave", "et": "adsr", "pt": "pitch", "wt": "width", "ft": "cutoff", "ty": "filter type"
}  # fmt: skip
NO_SWEEP = (("low", 0), ("high", 0))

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
.if FM
    lda #$0b                    ; screen off: its bad lines would delay the samples
    sta $d011
.endif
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
    tempos = list(dict.fromkeys(bar.times for bar in tune.bars))
    swings = {bar.times: bar.swing for bar in tune.bars}
    swing = any(any(x) for x in swings.values())
    means = [sum(times) // 4 for times in tempos]
    row = max(means)
    for wrong, message in (
        (not used, "the tune has no notes to play"),
        (len(used) > 256, "the player takes 256 instruments"),
        (row >> 16 > 255, "the player takes a tempo below 256"),
        (row * tune.rows_per_bar >> 16 > 0xFFFF, "the player takes bars of up to 65535 ticks"),
        (len(tempos) > 256, "the player takes 256 tempos"),
        (swing and len(tempos) > 64, "the player takes 64 tempos if one has several numbers"),
        (tune.tick > 0x10000, "the player takes ticks of up to 65536 cycles"),
    ):
        if wrong:
            raise ValueError(message)
    numbers = {ins.name: n for n, ins in enumerate(used)}
    pitch = _Table("pitch")
    for ins in used:
        pitch.add(ins.pitch)
    chords = {table for note in tune.notes for table in note.tables.values()}
    for table in dict.fromkeys(x for note in tune.notes for x in note.tables.values()):
        pitch.add(table)
    filters = list(
        dict.fromkeys([i.filter for i in used if i.filter] + [p.filter for p in tune.plays])
    )
    if len(filters) > LAST - LOWEST:
        raise ValueError(f"the player takes {LAST - LOWEST} filters")
    for note in tune.notes:
        _check_range(tune, note)
    chunks: dict[tuple[int, ...], int] = {}
    orders = [
        [chunks.setdefault(chunk, len(chunks)) for chunk in _voice(tune, voice, numbers, pitch)]
        for voice in range(3)
    ]
    if tune.plays:
        plays = [
            Note(3, play.row, play.rows, LOWEST + filters.index(play.filter), used[0])
            for play in tune.plays
        ]
        orders.append([chunks.setdefault(x, len(chunks)) for x in _events(tune, plays, {}, pitch)])
    skips = any(ins.skip_row for ins in used)
    if skips:  # a voice of rests, one in each row, is the clock of the rows
        orders.append([chunks.setdefault(x, len(chunks)) for x in _row_clock(tune)])
    out = [
        "; made by peek6510.music from a .tune",
        f"TICK = {tune.tick}  ; cycles",
        f"ROW_TICKS = {means[0] >> 16}",
        f"ROW_FRACTION = {means[0] & 0xFFFF}",
        f"BAR_TIME = {means[0] * tune.rows_per_bar}",
        f"TEMPOS = {len(tempos)}",
        f"SWING = {int(swing)}",
        f"SLIDES = {int(any(note.slides for note in tune.notes))}",
        f"INSTRUMENTS = {len(used)}",
        ".define FREQUENCIES "
        + ", ".join(str(frequency(n + LOWEST, tune.tuning)) for n in range(97)),
        '.segment "RODATA"',
        "tune_data:",
        f"FILTERS = {len(filters)}",
        f"FM = {len({item.fm for item in filters if item.fm})}",
        f"GLIDES = {int(any(ins.glide for ins in used))}",
        f"FILTER_COLUMN = {int(bool(tune.plays))}",
        f"SKIPS = {int(skips)}",
        f"CHORDS = {int(bool(chords))}",
        f"FADE = {int(tune.fade)}",
        f"WAITS = {int(any(ins.wait for ins in used))}",
        f"VIB_STEPS = {int(any(ins.vibrato_step for ins in used))}",
        f"ENVELOPES = {int(any(len(set(ins.envelope.values)) > 1 for ins in used))}",
        f"RESETS = {int(any(isinstance(i.width, Sweep) and i.width.reset for i in used))}",
        *_instruments(used, filters, pitch),
        *(_filters(tune, filters) if filters else ["ft_banks = 0"]),
    ]
    volumes: list[list[int]] = []
    for bar in tune.bars:
        tempo = tempos.index(bar.times)
        if volumes and volumes[-1][:2] == [bar.volume, tempo] and volumes[-1][2] < 255:
            volumes[-1][2] += 1
        else:
            volumes.append([bar.volume, tempo, 1])
    if len(volumes) > 255:
        raise ValueError("the player takes 254 changes of volume or tempo")
    out += _bytes("vol_value", [v for v, _, _ in volumes] + [volumes[-1][0]])
    out += _bytes("vol_bars", [n for _, _, n in volumes] + [0])
    if len(tempos) > 1:
        out += _bytes("vol_tempo", [n for _, n, _ in volumes])
        for k in range(3):  # of a row, and of a bar
            out += _bytes(f"row_{k}", [t >> 8 * k & 255 for t in means])
        for k in range(4):
            out += _bytes(f"bar_time_{k}", [t * tune.rows_per_bar >> 8 * k & 255 for t in means])
    if swing:
        for k in range(4):  # signed
            out += _bytes(f"swing_{k}", [x >> 8 * k & 255 for t in tempos for x in swings[t]])
    out += [".define ORDERS " + ", ".join(f"order_{n}" for n in range(len(orders)))]
    out += ["order_lo: .lobytes ORDERS", "order_hi: .hibytes ORDERS"]
    for voice, order in enumerate(orders):
        out += [f"order_{voice}:"] + [f"    .addr bar_{n}" for n in order] + ["    .addr 0"]
    for chunk, n in chunks.items():
        out += _bytes(f"bar_{n}", [*chunk, END])
    return "\n".join([*out, "tune_data_end:", ""])


def size(tune: Tune) -> str:
    """Bytes of the data on a C64 and rows of each table, or why the player cannot play it."""
    try:
        source = data(tune)
    except ValueError as error:
        return f"does not build: {error}"
    count: Counter[str] = Counter()
    rows: Counter[str] = Counter()
    label = ""
    for line in source.split("tune_data:\n")[1].splitlines():
        if not line.startswith(" "):
            label = line.split(":")[0]
        if "ORDERS" in line:
            continue  # six or ten bytes
        n = line.count(",") + 1 if ".byte" in line or ".addr" in line else 0
        kind = "instruments"
        if label.startswith(("bar_", "order_", "vol_", "row_", "swing_")):
            kind = "notes"
        elif label[:3] in [f"{name}_" for name in TABLES] or label.startswith(("shapes", "end_")):
            kind = "tables"
        count[kind] += 2 * n if ".addr" in line else n
        if label.endswith("_ticks"):
            rows[TABLES[label[:2]]] += n
    parts = ", ".join(f"{kind} {count[kind]:,}" for kind in ("instruments", "tables", "notes"))
    table = ", ".join(f"{name} {n}" for name, n in rows.items())
    return f"{count.total():,} bytes of data: {parts}; table rows: {table}"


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

    numbers = (2, 0x7C, 0, init, 0x1000, 1, 1)
    head = b"PSID" + b"".join(n.to_bytes(2, "big") for n in numbers) + (1).to_bytes(4, "big")
    flags = (0b01_01_00).to_bytes(2, "big")
    # $cc00-$cfff, after the tables of player.s: a SID player puts its own code there. Without
    # this it chooses the memory after the data, where the variables are.
    free = b"\xcc\x04"
    return head + text(tune.title) + text("") + text("") + flags + free + bytes(2) + b"\x00\x10"


# The voices ---------------------------------------------------------------------------------------


def _voice(tune: Tune, voice: int, numbers: dict[str, int], pitch: _Table) -> list[tuple[int, ...]]:
    return _events(tune, [note for note in tune.notes if note.voice == voice], numbers, pitch)


Event = tuple[int, int, int | None, tuple[int, ...]]  # row, rows, pitch, first bytes


def _events(
    tune: Tune, notes: list[Note], numbers: dict[str, int], pitch: _Table
) -> list[tuple[int, ...]]:
    """The bytes of these notes, cut where a bar and an event end together."""
    bar, end = tune.rows_per_bar, len(tune.bars) * tune.rows_per_bar
    events: list[Event] = []
    row = 0
    marks: dict[int, int] = {}  # row -> instrument
    for note in notes:
        events += _rest(row, note.row, bar)
        if numbers:
            marks[note.row] = numbers[note.instrument.name]
        events += _split(tune, note, pitch)
        row = note.end
    if row:  # nothing to write for a voice that never plays
        events += _rest(row, end, bar)
    return _bars(tune, events, marks)


def _bars(tune: Tune, events: list[Event], marks: dict[int, int]) -> list[tuple[int, ...]]:
    """`marks`: rows that choose an instrument."""
    bar = tune.rows_per_bar
    tempos = list(dict.fromkeys(bar.times for bar in tune.bars))
    changes = {r: tempos.index(tune.bars[r // bar].times) for r in tune.tempo_changes}
    out: list[tuple[int, ...]] = []
    chunk: list[int] = []
    length = instrument = -1
    for row, rows, pitch, kind in _cut(events, sorted(changes)):
        if row % bar == 0 and chunk:
            out.append(tuple(chunk))
            chunk, length, instrument = [], -1, -1
        if row in changes:
            chunk += [TEMPO, changes[row]]
        if row in marks and marks[row] != instrument:
            instrument = marks[row]
            chunk += [0xC0 | instrument] if instrument < 64 else [OTHER, instrument]
        if rows != length:
            length = rows
            chunk += [0x7F + rows] if rows <= 64 else [LONG, rows]
        chunk += kind
        if pitch is not None:
            if not 0 <= pitch - LOWEST < 96:
                raise ValueError(f"the player has no note {note_name(pitch)}")
            chunk.append(pitch - LOWEST)
    return [*out, tuple(chunk)] if chunk else out


def _row_clock(tune: Tune) -> list[tuple[int, ...]]:
    rows = range(len(tune.bars) * tune.rows_per_bar)
    return _bars(tune, [(row, 1, None, (REST,)) for row in rows], {})


def _cut(events: list[Event], rows: list[int]) -> list[Event]:
    """No event goes on over a change of the tempo."""
    out: list[Event] = []
    rows = list(rows)
    for row, length, pitch, kind in events:
        while rows and rows[0] <= row:
            rows.pop(0)
        while rows and rows[0] < row + length:
            out.append((row, rows[0] - row, pitch, kind))
            row, length = rows[0], row + length - rows[0]
            kind = _go_on(kind)
            rows.pop(0)
        out.append((row, length, pitch, kind))
    return out


def _go_on(kind: tuple[int, ...]) -> tuple[int, ...]:
    """The rest of an event that is cut: a slide goes on, a table is not started again."""
    return kind if SLIDE in kind[:1] or kind == (REST,) else (TIE,)


def _check_range(tune: Tune, note: Note) -> None:
    """The table of frequencies in player.s has the notes C0 to B7."""
    start = tune.at(note.row)
    moves = [(0, note.pitch), *((tune.at(note.row + rows) - start, p) for rows, p in note.ties)]
    stops = [at for at, _ in moves[1:]] + [tune.at(note.row + note.rows) - start]
    tables = {tune.at(note.row + rows) - start: x for rows, x in note.tables.items()}
    table, since = note.instrument.pitch, 0
    ways = [(note.pitch, note.pitch)]  # lowest and highest pitch
    for (rows, end), (_, before) in zip(note.ties, moves, strict=False):
        ways.append((min(before, end), max(before, end)) if rows in note.slides else (end, end))
    for (at, _), (lowest, highest), stop in zip(moves, ways, stops, strict=True):
        if at in tables:
            table, since = tables[at], at
        first, last = at - since, max(stop, at + 1) - since
        if last > len(table.values):  # all values of a loop, or from here to the end
            used = {*table.values[min(first, table.back) :], table[last]}
        else:
            used = {table[j] for j in range(first, last)}
        bends = [value for value in used if value < FIXED]
        for pitch, value in ((lowest, min(bends)), (highest, max(bends))) if bends else ():
            if not 0 <= (pitch - LOWEST) * 256 + value < 96 * 256:
                name = f"@{note.instrument.name} {note_name(pitch)}"
                bend = f"{value / 256:+.3g}"
                raise ValueError(f"{name} with `pitch {bend}`: the player has only C0 to B7")


def _rest(row: int, end: int, bar: int) -> list[Event]:
    out: list[Event] = []
    while row < end:
        rows = min(end, (row // bar + 1) * bar, row + 255) - row
        out.append((row, rows, None, (REST,)))
        row += rows
    return out


def _split(tune: Tune, note: Note, tables: _Table) -> list[Event]:
    """A note, its tied notes, and long ones in parts of 255 rows or fewer. The last part of
    a long one has 255, so that the hard restart fits in it."""
    out: list[Event] = []
    starts = [(0, note.pitch), *note.ties]
    steps = tune.slide_steps(note)
    for (at, pitch), (stop, _) in zip(starts, [*starts[1:], (note.rows, 0)], strict=True):
        kind = (TIE,) if at else ()
        if at in steps:
            kind = (SLIDE, *(steps[at] >> shift & 255 for shift in (0, 8, 16)))
        if at in note.tables:
            row = tables.add(note.tables[at])
            kind = (CHORD, row & 255, *([row >> 8] if tables.banks else []), *kind)
        while at < stop:
            left = stop - at
            rows = left if left <= 255 else min(left - 255, 255)
            out.append((note.row + at, rows, pitch, kind))
            at += rows
            kind = _go_on(kind)
    return out


# The instruments ----------------------------------------------------------------------------------


def _filters(tune: Tune, filters: list[Filter]) -> list[str]:
    """Cutoff tables hold 32 times the cutoff: the upper byte is $D416."""
    table = _Table("cutoff")
    starts = []
    for item in filters:
        rows = tuple(Row(x.value << 5, x.ticks, x.step) for x in item.cutoff.rows)
        starts.append(table.add(Table(rows, item.cutoff.loop)))
    early = [(play.row, 0, 0, play.filter) for play in tune.plays]
    early += [(n.row, 1, n.voice, n.instrument.filter) for n in tune.notes if n.instrument.filter]
    first = min(early, key=lambda item: item[:3])[3]
    out = [f"FIRST_FILTER = {filters.index(first)}", f"FIRST_VOICES = {tune.first_filtered}"]
    types = _Table("filter type")
    places = [types.add(item.mode) for item in filters]
    changes = any(len(set(item.mode.values)) > 1 for item in filters)
    out.append(f"TYPES = {int(changes)}")
    if changes:
        out += _bytes("fi_type", places)
        out += _bytes("ty_ticks", [ticks for ticks, _ in types.rows])
        out += _bytes("ty_value", [value for _, value in types.rows])
    else:
        out += _bytes("fi_mode", [item.mode[0] & 0xF0 for item in filters])
        out += _bytes("fi_res", [(item.mode[0] & 15) << 4 for item in filters])
    out += _bytes("fi_voices", [item.voices for item in filters])
    out += _bytes("fi_cutoff", [at & 255 for at in starts])
    if table.banks:
        out += _bytes("fi_bank", [at >> 8 for at in starts])
    if depths := sorted({item.fm for item in filters if item.fm}):
        if len(depths) > 4:
            raise ValueError("the player takes 4 different depths of `fm`")
        out += _bytes("fm_depths", depths)
        out += _bytes("fi_limit", [255 - item.fm for item in filters])
        pages = [f">FM_TABLES + {depths.index(i.fm)}" if i.fm else "0" for i in filters]
        out += ["fi_fm:"] + [f"    .byte {page}" for page in pages]
    return out + _rows("ft", table)


def _rows(name: str, table: _Table) -> list[str]:
    out = [f"{name}_banks = {int(table.banks)}"]
    out += _bytes(f"{name}_ticks", [ticks for ticks, _ in table.rows])
    out += _bytes(f"{name}_lo", [value & 255 for _, value in table.rows])
    return out + _bytes(f"{name}_hi", [value >> 8 & 255 for _, value in table.rows])


def _instruments(used: list[Instrument], filters: list[Filter], pitch: _Table) -> list[str]:
    fields: dict[str, list[int]] = {}
    control, width = _Table("wave"), _Table("width")
    envelope = _Table("adsr")
    envelopes = any(len(set(ins.envelope.values)) > 1 for ins in used)
    controls, decays = _Ends("wave"), _Ends("adsr")
    shapes: list[int] = []
    places: dict[int, int] = {}
    for ins in used:

        def put(name: str, value: int, limit: int = 255, ins: Instrument = ins) -> None:
            if not 0 <= value <= limit:
                raise ValueError(f"@{ins.name}: the player takes `{name}` up to {limit}")
            fields.setdefault(name, []).append(value)

        if filters:
            put("filter", filters.index(ins.filter) + 1 if ins.filter else 0)
        if any(other.glide for other in used):
            put("glide", ins.glide | 0x80 * ins.glide_now)
        if envelopes:
            put("envelope", envelope.add(ins.envelope))
        else:
            put("ad", ins.envelope[0] >> 8)
            put("sr", ins.envelope[0] & 255)
        put("end", ins.end)
        put("ctl_end", len(ins.control_end))
        put("ctl_at", controls.add(ins.control_end))
        put("env_end", len(ins.envelope_end))
        put("env_at", decays.add(ins.envelope_end))
        if any(other.skip_row for other in used):
            put("skip", int(ins.skip_row))
        if any(other.wait for other in used):
            put("wait", int(ins.wait))
        put("control", control.add(ins.control))
        at = pitch.add(ins.pitch)
        put("pitch", at & 255)
        put("pitch_bank", at >> 8)
        sweep = ins.width if isinstance(ins.width, Sweep) else None
        at = 0 if isinstance(ins.width, Sweep) else width.add(ins.width)
        put("width", at & 255)
        put("width_bank", at >> 8)
        start, step = (sweep.start & 0xFFF, sweep.step) if sweep else (0, 0)
        put("start_lo", start & 255)
        put("start_hi", start >> 8)
        put("step_lo", step & 255)
        put("step_hi", step >> 8)
        put("every", sweep.every - 1 if sweep else 0)
        if any(isinstance(other.width, Sweep) and other.width.reset for other in used):
            put("reset", sweep.reset if sweep else 0)
        for name, value in (("low", sweep.low), ("high", sweep.high)) if sweep else NO_SWEEP:
            put(f"{name}_lo", value & 255)
            put(f"{name}_hi", value >> 8)
        period, _, after, _ = ins.vibrato or (0, 0.0, 0, 0)
        full, shift, growth = ins.swing
        if period and period not in places and not ins.vibrato_step:
            places[period] = len(shapes)
            shapes += triangle(period)
        put("period", period)
        put("half", (period + 1) // 2)
        put("shape", places.get(period, 0))
        if any(other.vibrato_step for other in used):
            put("vib_lo", ins.vibrato_step & 255)
            put("vib_hi", ins.vibrato_step >> 8)
            put("top", period // 4 + 1)
            put("bottom", period // 4 + period // 2 + 1)
        put("after", after)
        put("full", full)
        put("shift", shift, 4)
        growth = min(growth, 0xFFFF)
        put("grow_lo", growth & 255)
        put("grow_hi", growth >> 8)
    if len(shapes) > 256:
        raise ValueError("too many vibrato lengths for the player: together 256 ticks or fewer")
    for table in (width, pitch):
        if not table.banks:
            del fields["width_bank" if table is width else "pitch_bank"]
    out = [line for name, values in fields.items() for line in _bytes(f"i_{name}", values)]
    out += _bytes("shapes", shapes or [0])
    out += _bytes("ct_ticks", [n for n, _ in control.rows])
    out += _bytes("ct_value", [value for _, value in control.rows])
    if envelopes:
        out += _bytes("et_ticks", [n for n, _ in envelope.rows])
        out += _bytes("et_ad", [value >> 8 & 255 for _, value in envelope.rows])
        out += _bytes("et_sr", [value & 255 for _, value in envelope.rows])
    out += _bytes("end_ctl", controls.values or [0])
    out += _bytes("end_ad", [value >> 8 for value in decays.values or [0]])
    out += _bytes("end_sr", [value & 255 for value in decays.values or [0]])
    return out + _rows("wt", width) + _rows("pt", pitch)


class _Ends:
    """The last ticks of the notes, backwards: the first value of each is for the last tick."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.values: list[int] = []

    def add(self, end: tuple[int, ...]) -> int:
        """Its place, less one: the player adds the ticks that are left."""
        back = list(end[::-1])
        for at in range(len(self.values) + 1):
            if (known := self.values[at : at + len(back)]) == back[: len(known)]:
                self.values += back[len(known) :]
                break
        else:
            at = 0
        if len(self.values) > 256:
            raise ValueError(f"the ends of `{self.name}` are too long for the player: 256 ticks")
        return at - 1 & 255


class _Table:
    """Rows of all instruments: ticks, and a value or a step. 0 ticks: the value stays.

    Tables of pitch, width and cutoff can have more than 256 rows together. They are then in banks
    of 256, and each table is within one bank."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.rows: list[tuple[int, int]] = []
        self.loops: dict[Table, int] = {}
        self.first = 0
        if name == "width":  # row 0 means a sweep, in every bank
            self.first = 1
            self.rows.append((0, 0))

    @property
    def banks(self) -> bool:
        return len(self.rows) > 256

    def add(self, table: Table) -> int:
        """The first row of this table."""
        if table in self.loops:
            return self.loops[table]
        rows: list[tuple[int, int]] = []
        target = None
        flags = 0
        for n, (value, ticks, step) in enumerate(table.rows):
            if n == table.loop:
                target = len(rows)
            if step:
                if value == 0:  # the value before goes on, and a ramp on both sides too
                    rows += [(flags & REGISTER | STEP | k, 0) for k in _parts(ticks)]
                    continue
                flags = flags & REGISTER | STEP
            else:
                flags = REGISTER if value >= FIXED else 0
            value &= 0xFFFF
            if rows and len(rows) != target and not step:
                left, before = rows[-1]
                if before == value and left & ~JUMP == flags:
                    ticks += left & JUMP
                    rows.pop()
            rows += [(flags | k, value) for k in _parts(ticks)]
        held = target is not None and len({(k & ~JUMP, value) for k, value in rows[target:]}) == 1
        if held and not rows[-1][0] & STEP:
            target = None  # one value: it stays
        if target is None:
            while len(rows) > 1 and not rows[-1][0] & STEP and _same(rows[-2], rows[-1]):
                rows.pop()
            if rows[-1][0] & STEP:  # the last step is made, then nothing moves
                rows.append((rows[-1][0] & REGISTER | STEP, 0))
            else:
                rows[-1] = rows[-1][0] & ~JUMP, rows[-1][1]
            for at in range(self.first, len(self.rows) - len(rows) + 1):
                fits = self.first <= at % 256 <= 256 - len(rows)
                if fits and self.rows[at : at + len(rows)] == rows:
                    self.loops[table] = at
                    return at
        self._room(len(rows) + (target is not None))
        if target is not None:
            rows.append((JUMP, len(self.rows) + target & 255))
        self.loops[table] = len(self.rows)
        self.rows += rows
        return len(self.rows) - len(rows)

    def _room(self, count: int) -> None:
        """Start another bank if this many rows do not fit into the last one."""
        if count + self.first > 256:
            raise ValueError(f"a {self.name} table is too long for the player: 256 rows")
        if len(self.rows) % 256 + count > 256 or (self.rows and len(self.rows) % 256 == 0):
            if self.name not in ("pitch", "width", "cutoff"):
                raise ValueError(f"the {self.name} tables are too long for the player: 256 rows")
            self.rows += [(0, 0)] * (-len(self.rows) % 256 + self.first)


def _same(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] & ~JUMP == b[0] & ~JUMP and a[1] == b[1]


def _parts(ticks: int) -> list[int]:
    """Ticks for one row each."""
    whole, rest = divmod(ticks, JUMP - 1)
    return [JUMP - 1] * whole + ([rest] if rest else [])


def _bytes(label: str, values: list[int]) -> list[str]:
    lines = [values[n : n + 24] for n in range(0, len(values), 24)]
    return [f"{label}:"] + ["    .byte " + ", ".join(map(str, line)) for line in lines]
