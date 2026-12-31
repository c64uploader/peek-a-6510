"""Instruments of a tune: the registers of one voice, tick by tick from the start of a note."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache, cached_property
from itertools import groupby
from math import lcm
from typing import NamedTuple

from .registers import frequency

FIXED = 1 << 16  # marks a frequency register among the values of `pitch`


class Row(NamedTuple):
    value: int
    ticks: int = 1
    step: bool = False  # each tick adds the value to the one before


@dataclass(frozen=True)
class Table:
    """Values tick by tick. The last one stays, or the table goes back to row `loop`."""

    rows: tuple[Row, ...]
    loop: int | None = None

    def _play(self, rows: Sequence[Row], now: int) -> list[int]:
        out = []
        for value, ticks, step in rows:
            for _ in range(ticks):
                now = now + value if step else value
                out.append(now)
        return out

    @cached_property
    def _loop(self) -> tuple[list[int], int, int]:
        """All values up to the end of the loop, the first tick that comes again, and how much
        higher the loop is each time: steps alone can go on without an end."""
        out = self._play(self.rows[: self.loop], 0)
        if self.loop is None:
            return out, len(out) - 1, 0
        part = self.rows[self.loop :]
        start, back = out[-1] if out else 0, len(out)
        out += self._play(part, start)
        if all(row.step for row in part):
            return out, back, out[-1] - start
        if part[0].step and out[-1] != start:  # the second time, it starts from another value
            back = len(out)
            out += self._play(part, out[-1])
        return out, back, 0

    @property
    def values(self) -> list[int]:
        """Each value once, without the repeats of the loop."""
        return self._loop[0]

    @property
    def back(self) -> int:
        """The first tick of the loop, or of the value that stays."""
        return self._loop[1]

    def __getitem__(self, j: int) -> int:
        values, back, higher = self._loop
        if j < len(values):
            return values[j]
        rounds, at = divmod(j - back, len(values) - back)
        return values[back + at] + rounds * higher


RAMP = 64  # ticks: a longer ramp is in parts


def ramp(a: int, b: int, ticks: int) -> list[Row]:
    """The whole steps from `a`, which is the value before them, to `b` in the last tick.

    Two sizes of a step are enough to arrive at `b` exactly."""
    out: list[Row] = []
    now = a
    for at in range(0, ticks, RAMP):
        part = min(RAMP, ticks - at)
        to = a + round((b - a) * (at + part) / ticks)
        size, more = divmod(abs(to - now), part)
        sign = 1 if to >= now else -1
        for step, count in ((size + 1, more), (size, part - more)):
            if count and out and out[-1].value == sign * step:
                out[-1] = Row(sign * step, out[-1].ticks + count, True)
            elif count:
                out.append(Row(sign * step, count, True))
        now = to
    return out


@dataclass(frozen=True)
class Sweep:
    """Pulse width that moves between two limits, and goes on from note to note.

    It turns when it is at a limit or past it."""

    low: int
    high: int
    step: int = 4
    every: int = 1  # ticks between two steps
    start: int = 0
    reset: int = 0  # 1: each note starts it again, on its way up; 2: on its way down

    def alone(self, ticks: int) -> list[int]:
        """The widths of a note that starts the sweep."""
        out, now, way, wait = [self.start], self.start, -1 if self.reset == 2 else 1, 0
        while len(out) < ticks:
            if wait:
                wait -= 1
            else:
                wait, now = self.every - 1, now + way * self.step & 0xFFF
                if way > 0 and now >= self.high or way < 0 and now <= self.low:
                    way = -way
            out.append(now)
        return out


@dataclass(frozen=True)
class Filter:
    """The one filter of the SID: its type, cutoff and resonance."""

    name: str
    mode: Table  # bits 4 to 7 of $D418, and the resonance in bits 0 to 3
    cutoff: Table  # 11 bits
    voices: int = 7  # bits, for a filter that plays on its own
    fm: int = 0  # how far the output of voice 3 moves the upper 8 bits of the cutoff

    def upper(self, cutoff: int) -> int:
        """$D416 with voice 3 at its lowest. With `fm` there is room for all of the depth."""
        return min(cutoff >> 3, 255 - self.fm)


@dataclass(frozen=True)
class Instrument:
    """The registers of one voice, tick by tick from the start of a note."""

    name: str
    control: Table
    envelope: Table  # attack-decay * 256 + sustain-release
    width: Table | Sweep
    pitch: Table  # in 1/256 semitones; or FIXED + frequency register
    # The last ticks before the next note. Empty: only the gate is off, in the last one
    control_end: tuple[int, ...] = ()
    envelope_end: tuple[int, ...] = ()
    vibrato: tuple[int, float, int, int] | None = None  # period, depth, after, rise
    vibrato_step: int = 0  # of the frequency register in each tick, instead of a depth
    skip_row: bool = False  # width and vibrato stand still on the first tick of a row
    filter: Filter | None = None  # its notes start it
    glide: int = 0  # a new pitch goes 1/2**glide of the way that is left in each tick
    glide_now: bool = False  # a new note moves on its first tick, not after it
    arp: tuple[int, ...] = ()  # ticks of each tone of a chord, or one number for all
    wait: bool = False  # the gate opens after `adsr` is written: the envelope of the SID is late

    @property
    def end(self) -> int:
        """Ticks before the next note in which something ends."""
        return max(len(self.control_end), len(self.envelope_end))

    @property
    def decay(self) -> int:
        """The decay, 0 to 15, of the envelope that is held."""
        return self.envelope.values[-1] >> 8 & 15

    def chord(self, tones: Sequence[int], since: int | None = None) -> Table:
        """The pitch of a note that plays these tones in turn, in semitones from the first.

        `+0` in `pitch`, or less than a semitone, is the tone that is due; other values count from
        the first tone. `since`: for a tied chord, the ticks since the arpeggio began. It goes on
        from there, with only the part of `pitch` that is held."""
        ticks = self.arp if len(self.arp) == len(tones) else self.arp[:1] * len(tones)
        around = [tone << 8 for tone, n in zip(tones, ticks, strict=True) for _ in range(n)]
        around = around if len(tones) > 1 else [tones[0] << 8]
        now = since or 0
        first = 0 if since is None else max(self.pitch.back, now)
        start = max(0, self.pitch.back - first)
        size = lcm(len(around), len(self.pitch.values) - self.pitch.back)
        if size > 240:
            raise ValueError("`arp` and the loop in `pitch` come together only after 240 ticks")
        values = []
        for j in range(start + size):
            value = self.pitch[first + j]
            values.append(value + (around[(now + j) % len(around)] if abs(value) < 256 else 0))
        rows, loop = [], 0
        for part in (values[:start], values[start:]):
            loop = len(rows)
            rows += [Row(value, len(list(same))) for value, same in groupby(part)]
        return Table(tuple(rows), loop if len(rows) - loop > 1 else None)

    @property
    def is_drum(self) -> bool:
        """Noise that goes on after the attack of the note."""
        return any(self.control[j] & 0x80 for j in range(3, 8))

    @property
    def swing(self) -> tuple[int, int, int]:
        """Vibrato in whole numbers: full depth in 1/256 semitones, shifted right by the second
        number to fit in a byte, and how much it grows in a tick, times 256."""
        _, depth, _, rise = self.vibrato or (0, 0.0, 0, 1)
        shift = 0
        while round(depth * 256) >> shift > 255:
            shift += 1
        full = round(depth * 256) >> shift
        return full, shift, -(-full * 256 // max(1, rise))


def bent(pitch: int, value: int, tuning: int = 0) -> tuple[int, int]:
    """Frequency register of a note with a `value` from its table of pitches, without vibrato,
    and how much higher the next semitone is: 0 for a fixed frequency. `pitch` counts 1/256
    semitones.

    Only whole numbers and no division, so that player.s gets the same values."""
    if value >= FIXED:
        return value - FIXED, 0
    semitone, part = divmod(pitch + value, 256)
    low = frequency(semitone, tuning)
    step = frequency(semitone + 1, tuning) - low
    return low + (step * part + 128 >> 8), step


@cache
def triangle(period: int) -> list[int]:
    """One swing of a vibrato without its sign, 0 to 255."""
    quarters = [4 * n / period for n in range(period)]
    return [round(255 * min(q % 2, 2 - q % 2)) for q in quarters]


def swing_at(ins: Instrument, ticks: int, swing: int) -> int:
    """How far the vibrato bends the frequency register after so many ticks of it.

    It starts at the pitch of the note: a quarter up, a half down, a quarter up."""
    assert ins.vibrato
    period = ins.vibrato[0]
    phase = ticks % period
    if ins.vibrato_step:
        up, down = period // 4, period // 2
        return ins.vibrato_step * (
            phase if phase <= up else 2 * up - phase if phase <= up + down else phase - period
        )
    bend = swing * triangle(period)[phase] + 128 >> 8
    return bend if 2 * phase < period else -bend
