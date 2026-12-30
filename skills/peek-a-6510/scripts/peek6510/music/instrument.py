"""Instruments of a tune: the registers of one voice, tick by tick from the start of a note."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache, cached_property

from .registers import frequency

FIXED = 1 << 16  # marks a frequency register among the values of `pitch`


@dataclass(frozen=True)
class Table:
    """Values tick by tick. The last one stays, or the table goes back to row `loop`.

    Each row: value, ticks, and how much the value rises in a tick, times 256. A ramp without a
    value goes on where the ramp before it ended."""

    rows: tuple[tuple[int | None, int, int], ...]
    loop: int | None = None

    @cached_property
    def values(self) -> list[int]:
        """Each value once, without the repeats of the loop."""
        out, now = [], 0
        for value, ticks, step in self.rows:
            now = now if value is None else value << 8
            out += [now + step * j >> 8 for j in range(ticks)]
            now += step * ticks
        return out

    def __getitem__(self, j: int) -> int:
        size = len(self.values)
        if j < size:
            return self.values[j]
        if self.loop is None:
            return self.values[-1]
        back = sum(ticks for _, ticks, _ in self.rows[: self.loop])
        return self.values[back + (j - back) % (size - back)]


def ramp(a: int, b: int, ticks: int) -> int:
    """The step of a ramp from `a` to `b`, which comes after it.

    The step is odd, or 0: that is how player.s knows a ramp."""
    step = (b - a) * 256 // ticks | 1
    if abs(step * (ticks - 1) >> 8) > abs(b - a) or step * (b - a) <= 0:
        step -= 2 if step > 0 else -2
    return step if step * (b - a) > 0 else 0


def table(parts: Sequence[tuple[int, int, int]], loop: int | None = None) -> Table:
    """A table of parts: first value, value after it, ticks. A part of one value has it twice.

    A ramp from where the ramp before it ended has no value of its own, which saves a row in
    player.s. It aims from the exact place where that one ended, so nothing adds up."""
    rows: list[tuple[int | None, int, int]] = []
    now = None  # times 256, after a ramp that the next one can go on from
    for n, (a, b, ticks) in enumerate(parts):
        follower = parts[n + 1] if n + 1 < len(parts) and n + 1 != loop else (0, 0, 0)
        follows = a != b and b == follower[0] != follower[1]
        start = a << 8 if now is None else now
        if a != b and (follows or now is not None):  # its end is heard: never past `b`
            way = (b << 8) - start
            size = abs(way) // ticks
            size = max(0, size - (size % 2 == 0))
            step = size if way > 0 else -size
        else:
            step = ramp(a, b, ticks)
        rows.append((a if now is None or not step else None, ticks, step))
        now = start + step * ticks if follows and step else None
    return Table(tuple(rows), loop)


@dataclass(frozen=True)
class Sweep:
    """Pulse width that moves between two limits, and goes on from note to note.

    It turns when it is at a limit or past it."""

    low: int
    high: int
    step: int = 4
    every: int = 1  # ticks between two steps
    start: int = 0


@dataclass(frozen=True)
class Filter:
    """The one filter of the SID: its type, cutoff and resonance."""

    name: str
    mode: Table  # bits 4 to 7 of $D418
    cutoff: Table  # 11 bits
    res: int = 0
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
    ad: int
    sr: int
    width: Table | Sweep
    pitch: Table  # in 1/256 semitones; or FIXED + frequency register
    vibrato: tuple[int, float, int, int] | None = None  # period, depth, after, rise
    vibrato_step: int = 0  # of the frequency register in each tick, instead of a depth
    hard_restart: int = 3  # ticks of hard restart before the next note
    restart_ad: int = 0  # envelope in the hard restart
    restart_sr: int = 0
    skip_row: bool = False  # width and vibrato stand still on the first tick of a row
    filter: Filter | None = None  # its notes start it
    glide: int = 0  # a new pitch goes 1/2**glide of the way that is left in each tick
    glide_now: bool = False  # a new note moves on its first tick, not after it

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

    def frequency(self, pitch: int, j: int, tuning: int = 0) -> tuple[int, int]:
        """Frequency register in tick `j` of a note without vibrato, and how much higher the
        next semitone is: 0 for a fixed frequency. `pitch` counts 1/256 semitones.

        Only whole numbers and no division, so that player.s gets the same values."""
        value = self.pitch[j]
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
