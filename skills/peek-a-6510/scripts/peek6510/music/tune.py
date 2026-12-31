"""A tune: its bars and notes, the SID registers of every tick, a SID dump, and sound."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from .. import sound
from .._text import Text
from ..sound import Dump, np
from .instrument import FIXED, Filter, Instrument, Sweep, Table, bent, swing_at
from .registers import FRAME, note_name, to_dump

if TYPE_CHECKING:
    from .check import Report
    from .part import Part
    from .transcript import Transcript

FM_PERIOD = 160  # cycles between two samples of a filter with `fm`


@dataclass(repr=False)
class Note:
    """One attack. Pitches that follow without an attack are in `ties`."""

    voice: int  # 0..2
    row: int  # from the start of the tune
    rows: int
    pitch: int  # as in `midi`
    instrument: Instrument
    ties: list[tuple[int, int]] = field(default_factory=list)  # (rows after `row`, pitch)
    slides: dict[int, int] = field(default_factory=dict)  # ties that slide, and rows of the slide
    # Rows after `row` from which this table of pitches plays, not the one of the instrument
    tables: dict[int, Table] = field(default_factory=dict)

    @property
    def end(self) -> int:
        return self.row + self.rows

    def __repr__(self) -> str:
        name = f"@{self.instrument.name} {note_name(self.pitch)}:{self.rows}"
        return f"<voice {self.voice + 1} row {self.row} {name}>"


@dataclass(frozen=True)
class Play:
    """A filter in the fourth column of the bars."""

    row: int
    rows: int
    filter: Filter


@dataclass(frozen=True)
class Bar:
    label: str  # "Hymn.3": section and bar, as in the score
    volume: int
    line: int
    tempo: tuple[float, ...]  # ticks per row: 1, 2 or 4 numbers that take turns

    @cached_property
    def times(self) -> tuple[int, ...]:
        """Ticks of four rows times 65536, as player.s counts them. Compare this, not `tempo`."""
        times = [round(ticks * 65536) for ticks in self.tempo]
        times[times.index(max(times))] -= sum(times) % len(times)  # for a whole mean
        return tuple(times * (4 // len(times)))

    @cached_property
    def row_time(self) -> int:
        """The mean of `times`."""
        return sum(self.times) // 4

    @cached_property
    def swing(self) -> tuple[int, ...]:
        """How much later than with even rows each of four rows starts."""
        return tuple(sum(self.times[:n]) - n * self.row_time for n in range(4))


@dataclass(frozen=True, repr=False)
class Tune:
    tempo: tuple[float, ...]
    rows_per_bar: int
    instruments: dict[str, Instrument]
    bars: list[Bar]
    notes: list[Note]
    tick: int = FRAME  # cycles from one tick to the next; shorter in a multispeed tune
    text: str = field(default=Text(), compare=False)
    plays: list[Play] = field(default_factory=list)
    tuning: int = 0  # cents
    fade: bool = False  # the last notes fade after the end of the tune
    title: str = ""

    def __repr__(self) -> str:
        places = ", ".join(f"{name} {n}" for name, n in self.sections.items())
        return (
            f"<Tune {self.seconds:.0f} s, {len(self.bars)} bars of {self.rows_per_bar} rows, "
            f"tempo {self._tempos}; first bars: {places}; "
            f"instruments: {' '.join(self.instruments)}; C64: {self.size}>"
        )

    @cached_property
    def size(self) -> str:
        """What the data takes on a C64, or why the player cannot play it."""
        from . import player

        return player.size(self)

    @property
    def _tempos(self) -> str:
        bars = [self.bars[r // self.rows_per_bar] for r in (0, *self.tempo_changes)]
        out = [" ".join(f"{ticks:g}" for ticks in bar.tempo) for bar in bars[:6]]
        return ", ".join(out) + (" ..." if len(bars) > 6 else "")

    def show(self, *names: str) -> Text:
        """The lines of these sections, sounds, filters, chords or figures, with ramps as the
        steps that play. A sound made from another comes with that one."""
        from .score import show

        return Text(show(self, names))

    def edit(self, *changes: str) -> Tune:
        """The tune with another score: `edit(old, new)`, or `edit(old, new, old, new)` in one go.

        Each `old` must be in the score exactly once."""
        text = self.text
        for old, new in zip(changes[::2], changes[1::2], strict=True):
            if (count := text.count(old)) != 1:
                raise ValueError(f"`{old}` is in the score {count} times, not once")
            text = text.replace(old, new)
        from .score import parse

        return parse(text)

    def export(self, *paths: str | Path, first: int = 1, last: int | None = None) -> Tune:
        """Write files, by the end of the name: the score (.tune), sound (.wav, .mp3, .dump),
        or a program for a C64 (.prg, .sid, or .inc: the data for player.s).

        `first`, `last`: only these bars, for sound."""
        for path in map(Path, paths):
            kind = path.suffix
            if kind in (".wav", ".mp3"):
                sound.save(path, self.render(first, last))
            elif kind == ".dump":
                sound.save_dump(
                    path, self.dump(first, last), self.tick, title=self.title or path.stem
                )
            elif kind not in (".tune", ".prg", ".sid", ".inc"):
                raise ValueError(f"{path}: use .tune, .wav, .mp3, .dump, .prg, .sid or .inc")
            elif first != 1 or last:
                raise ValueError(f"a {kind} holds all bars")
            elif kind == ".tune":
                path.write_text(self.text)
            else:
                from . import player

                if kind == ".inc":
                    path.write_text(player.data(self))
                else:
                    player.build(self, path)
        return self

    def check(
        self, first: int = 1, last: int | None = None, chip: int = 6581, every: int = 4
    ) -> Report:
        """Loudness, late notes, clashes and other faults of these bars, as numbers to read."""
        from .check import check

        return check(self, first, last, chip, every)

    def part(
        self,
        start: int | str | None = None,
        end: int | str | None = None,
        *,
        bars: int | tuple[int, int] | None = None,
        voice: int | None = None,
        sound: str | None = None,
        has: str | None = None,
    ) -> Part:
        """A part of the tune, to look at closely, from a time "0:07.6" or a tick 381 to
        another; without an end, only this moment. `bars`: 5, or (5, 8). `sound`:
        its name in the score. `has`: "glide" or
        "vibrato", only the notes with one, and what is beside them."""
        return self._played.part(start, end, bars=bars, voice=voice, sound=sound, has=has)

    @cached_property
    def _played(self) -> Transcript:
        from .transcript import transcribe

        return transcribe(self)

    @cached_property
    def _starts(self) -> list[int]:
        """Start of each bar, and the end: ticks times 65536, as player.s counts them."""
        out = [0]
        for bar in self.bars:
            out.append(out[-1] + self.rows_per_bar * bar.row_time)
        return out

    def _time(self, row: int) -> int:
        n = min(row // self.rows_per_bar, len(self.bars) - 1)
        rows = row - n * self.rows_per_bar
        return self._starts[n] + rows * self.bars[n].row_time + self.bars[n].swing[rows % 4]

    @cached_property
    def tempo_changes(self) -> list[int]:
        """Rows with another tempo than before."""
        pairs = enumerate(zip(self.bars, self.bars[1:], strict=False), 1)
        return [n * self.rows_per_bar for n, (a, b) in pairs if a.times != b.times]

    def slide_steps(self, note: Note) -> dict[int, int]:
        """The slides of a note: rows after its start, and `_slide_step`."""
        points = [(0, note.pitch), *note.ties]
        return {
            at: self._slide_step(note.row + at, note.slides[at], pitch - before)
            for (_, before), (at, pitch) in zip(points, points[1:], strict=False)
            if at in note.slides
        }

    def _slide_step(self, row: int, rows: int, way: int) -> int:
        """What a slide adds in a tick, in 1/65536 semitones. It arrives in the last tick of these
        rows."""
        time = self._time(row + rows) - self._time(row)
        ticks = time >> 16
        if time & 0xFFFF == 0 and any(t & 0xFFFF for b in self.bars for t in b.times):
            ticks -= 1  # the rounding of `at` can take one
        size = -(-(abs(way) << 16) // max(1, ticks))
        return size if way >= 0 else -size

    def at(self, row: int) -> int:
        """First tick of a row, from the start of the tune: rounded, and a half to even."""
        time = self._time(row) + 0x8000
        tick = time >> 16
        return tick - 1 if time & 0xFFFF == 0 and tick & 1 else tick

    @cached_property
    def row_ticks(self) -> frozenset[int]:
        """The ticks that start a row."""
        return frozenset(self.at(row) for row in range(len(self.bars) * self.rows_per_bar))

    @property
    def seconds(self) -> float:
        return self.at(len(self.bars) * self.rows_per_bar) * self.tick / sound.PAL

    @property
    def sections(self) -> dict[str, int]:
        """Name of each section and its first bar, from 1."""
        return {
            bar.label.rsplit(".", 1)[0]: n
            for n, bar in enumerate(self.bars, 1)
            if bar.label.endswith(".1")
        }

    def registers(self, ring: int = 25) -> np.ndarray:
        """All 25 registers of every tick. `ring` ticks follow, in which the last notes fade.

        While a filter with `fm` plays, $D416 is its value with voice 3 at its lowest."""
        return self._registers(ring)[0]

    def _registers(self, ring: int = 25) -> tuple[np.ndarray, np.ndarray]:
        """The registers, and the depth of `fm` in each tick."""
        end = self.at(len(self.bars) * self.rows_per_bar) + 1
        table = np.zeros((end + ring, 25), np.int64)
        for n, bar in enumerate(self.bars):  # from the first whole tick in the bar
            table[-(-self._starts[n] >> 16) :, 24] = bar.volume
        spans = [(self.at(note.row), self.at(note.row + note.rows), note) for note in self.notes]
        widths = _widths(spans, self.row_ticks)
        for voice in range(3):
            mine = [span for span in spans if span[2].voice == voice]
            nexts = [start for start, _, _ in mine][1:] + [end + ring]
            was = 0  # frequency of the tick before, without vibrato
            part = table[:, 7 * voice : 7 * voice + 7]
            for (start, stop, note), following in zip(mine, nexts, strict=False):
                s, length = note.instrument, stop - start
                moves = {self.at(note.row + rows) - start: end for rows, end in note.ties}
                slides = {
                    self.at(note.row + rows) - start: step
                    for rows, step in self.slide_steps(note).items()
                }
                changes = [
                    self.at(r) - start for r in self.tempo_changes if note.row < r < note.end
                ]
                # not before the last tie or change of the tempo
                final = min(s.end, length - max([0, *moves, *changes]))
                if self.fade and stop == end - 1:  # no note follows: this one keeps its release
                    final = 0
                tables = {self.at(note.row + rows) - start: x for rows, x in note.tables.items()}
                table_of, since = s.pitch, 0
                pitch, target, slide = note.pitch << 16, note.pitch << 16, 0
                swing = swung = 0  # of the vibrato: steps of the frequency register, and its ticks
                made = None
                left = 0  # of a glide, in steps of the frequency register
                for j in range(length):
                    jumps = j in moves and j not in slides and pitch != moves[j] << 16
                    if j in moves:
                        target, slide = moves[j] << 16, slides.get(j, 0)
                        pitch = pitch if j in slides else target
                    if pitch != target:
                        pitch += slide
                        if pitch >= target if slide > 0 else pitch <= target:
                            pitch = target
                    if j in tables:
                        table_of, since = tables[j], j
                    value = table_of[j - since]
                    q, step = bent(pitch >> 8, value, self.tuning)
                    if s.glide and was and (j == 0 or jumps):
                        left = max(-0x8000, min(0x7FFF, q - was))
                    if j == 0 and not s.glide_now:
                        q = was if left else q
                    elif left:
                        left -= left >> s.glide or 1
                        q -= left
                    was = q = q & 0xFFFF
                    if s.vibrato and j > s.vibrato[2]:
                        swung += not (s.skip_row and start + j in self.row_ticks)
                        full, shift, growth = s.swing
                        grown = min(full * 256, swung * growth) >> 8
                        # the player has time for one voice per tick
                        if made != (step, grown) and (start + j) % 3 == voice:
                            made = step, grown
                            swing = (step * grown + 128 >> 8) << shift
                        if value < FIXED:
                            q += swing_at(s, swung, swing)
                    q &= 0xFFFF
                    w = widths[start + j, voice]
                    control, envelope = s.control[j], s.envelope[j]
                    if (ahead := length - j) <= final and j > 0:
                        if ahead <= len(s.control_end):
                            control = s.control_end[-ahead]
                        if ahead <= len(s.envelope_end):
                            envelope = s.envelope_end[-ahead]
                    if j > 0 and ahead == 1:
                        control &= 0xFE
                    ad, sr = envelope >> 8, envelope & 0xFF
                    part[start + j] = q & 255, q >> 8, w & 255, w >> 8, control, ad, sr
                part[stop:following] = part[stop - 1]
                part[stop:following, 4] &= 0xFE
        return table, self._filter(table)

    @property
    def first_filtered(self) -> int:
        """Bits of the voices whose first note has a filter."""
        first = {note.voice: note for note in reversed(self.notes)}
        return sum(1 << voice for voice, note in first.items() if note.instrument.filter)

    def _filter(self, table: np.ndarray) -> np.ndarray:
        """Write the filter registers of every tick, and return the depth of `fm`.

        A filter in the fourth column decides alone. Otherwise the newest note with a filter
        moves the cutoff, and each voice is filtered if its last note has a filter."""
        starts: dict[int, list[Note]] = {}
        for note in sorted(self.notes, key=lambda note: -note.voice):  # voice 1 comes last
            starts.setdefault(self.at(note.row), []).append(note)
        plays = {self.at(play.row): play.filter for play in self.plays}
        ends = {self.at(play.row + play.rows) for play in self.plays}
        firsts = [(f, 0, x) for f, x in plays.items()] + [
            (f, 1, note.instrument.filter)
            for f, notes in starts.items()
            for note in notes
            if note.instrument.filter
        ]
        depth = np.zeros(len(table), np.int64)
        if not firsts:
            return depth
        # type, resonance and voices before the first note: a change of them can click
        now = min(reversed(firsts), key=lambda item: item[:2])[2]
        began, voices, alone = None, self.first_filtered, False
        for f in range(len(table)):
            alone = alone and f not in ends
            for note in starts.get(f, []):
                bit = 1 << note.voice
                voices = voices | bit if note.instrument.filter else voices & ~bit
                if note.instrument.filter and not alone and f not in plays:
                    now, began = note.instrument.filter, f
            if f in plays:
                now, began, alone = plays[f], f, True
            tick = 0 if began is None else f - began
            cutoff = now.cutoff[tick] & 0x7FF
            table[f, 21:24] = (
                0 if now.fm else cutoff & 7,
                now.upper(cutoff),
                (now.mode[tick] & 15) << 4 | (now.voices if alone else voices),
            )
            table[f, 24] |= now.mode[tick] & 0xF0
            depth[f] = now.fm
        return depth

    def dump(self, first: int = 1, last: int | None = None) -> Dump:
        """Register writes of bars `first` to `last`, for everything in `peek6510.sound`."""
        bars, last = len(self.bars), last or len(self.bars)
        if not 1 <= first <= last <= bars:
            raise ValueError(f"the tune has bars 1 to {bars}")
        table, depth = self._registers()
        stop = len(table) if last == bars else self.at(last * self.rows_per_bar)
        part = slice(self.at((first - 1) * self.rows_per_bar), stop)
        late = np.zeros((len(table), 3), bool)
        for note in self.notes:
            late[self.at(note.row) :, note.voice] = note.instrument.wait
        dump = to_dump(table[part], self.tick, late[part])
        return _fm(dump, table[part], depth[part], self.tick) if depth[part].any() else dump

    def render(self, first: int = 1, last: int | None = None, chip: int = 6581) -> np.ndarray:
        """Samples of bars `first` to `last`, as from `sound.render`. With `end fade` the last
        notes go on until their release is over."""
        dump = self.dump(first, last)
        end = (dump[-1][0] // self.tick + 1) * self.tick
        if (last or len(self.bars)) == len(self.bars):
            stop, start = (self.at(bar * self.rows_per_bar) for bar in (len(self.bars), first - 1))
            end = max((stop - start) * self.tick, sound.fade_end(dump))
        return sound.render(dump, chip=chip, end=end)


def _widths(
    spans: Sequence[tuple[int, int, Note]], rows: Collection[int] = ()
) -> dict[tuple[int, int], int]:
    """Pulse width by (tick, voice). `rows`: ticks in which an instrument with `skip row` waits.

    A sweep belongs to its instrument and goes on in the next note, also in another voice.
    Its direction and its wait belong to the voice."""
    out: dict[tuple[int, int], int] = {}
    moving: dict[int, list[tuple[int, bool, bool, str, Sweep]]] = {}
    for start, stop, note in spans:
        width, moved = note.instrument.width, 0
        for f in range(start, stop):
            moves = f > start and not (note.instrument.skip_row and f in rows)
            moved += moves
            if isinstance(width, Sweep):
                item = -note.voice, moves, f == start, note.instrument.name, width
                moving.setdefault(f, []).append(item)
            else:
                out[f, note.voice] = width[moved] & 0xFFF
    value: dict[object, int] = {}
    direction, wait = [1, 1, 1], [0, 0, 0]
    for f in sorted(moving):
        for minus, moves, starts, name, sweep in sorted(moving[f], key=lambda item: item[0]):
            voice = -minus
            place = (name, voice) if sweep.reset else name
            if starts and sweep.reset:  # then each voice has its own
                value[place] = sweep.start
                direction[voice], wait[voice] = 1 if sweep.reset == 1 else -1, 0
            now = value.setdefault(place, sweep.start)
            if moves:
                if wait[voice] > 0:
                    wait[voice] -= 1
                else:
                    wait[voice] = sweep.every - 1
                    now = (now + direction[voice] * sweep.step) & 0xFFF
                    if direction[voice] > 0 and now >= sweep.high:
                        direction[voice] = -1
                    elif direction[voice] < 0 and now <= sweep.low:
                        direction[voice] = 1
                    value[place] = now
            out[f, voice] = now
    return out


def _fm(dump: Dump, registers: np.ndarray, depth: np.ndarray, tick: int) -> Dump:
    """The dump with the fast cutoff of the ticks in which `fm` is on."""
    begin = np.arange(len(registers)) * tick + 1200  # when the values of a tick reach voice 3
    speed = registers[:, 14] | registers[:, 15] << 8
    phase, phases = 0, []  # of its oscillator, at `begin`
    for step, control in zip(speed.tolist(), registers[:, 18].tolist(), strict=True):
        phase = 0 if control & 8 else phase
        phases.append(phase)
        phase = 0 if control & 8 else (phase + step * tick) % (1 << 24)
    on = np.flatnonzero(depth)
    time = np.arange(on[0] * tick, (on[-1] + 1) * tick, FM_PERIOD)
    time = time[depth[time // tick] > 0]
    at = np.maximum(0, (time - 1200) // tick)
    control = registers[at, 18]
    now = np.array(phases)[at] + np.where(control & 8, 0, speed[at] * (time - begin[at]))
    now %= 1 << 24
    tri = np.where(now >> 23, ~(now >> 15), now >> 15) & 0xFF
    width = registers[at, 16] | registers[at, 17] << 8
    out = np.full(len(time), 0xFF)  # combined waves: about the bits that all of them have
    for bit, wave in ((0x10, tri), (0x20, now >> 16), (0x40, (now >> 12 >= width) * 0xFF)):
        out &= np.where(control & bit, wave, 0xFF)
    out = np.where(control & 0x70, out, 0)
    values = registers[time // tick, 22] + (out * depth[time // tick] >> 8)
    fast = [(int(c), 22, int(v)) for c, v in zip(time, values, strict=True)]
    slow = [w for w in dump if w[1] != 22 or not depth[w[0] // tick]]
    off = np.flatnonzero((depth[1:] == 0) & (depth[:-1] > 0)) + 1  # back to the plain cutoff
    slow += [(int(f) * tick + 1722, 22, int(registers[f, 22])) for f in off]
    return sorted({*slow, *fast})
