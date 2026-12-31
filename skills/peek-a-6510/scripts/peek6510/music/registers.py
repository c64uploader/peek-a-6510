"""SID registers tick by tick: from a dump and back, and as notes."""

from __future__ import annotations

from functools import cache

from .. import sound
from ..sound import Dump, np

FRAME = 19656  # cycles of a PAL frame, the time between two player calls unless a tune has its own
NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B")


def note_name(number: int) -> str:
    return f"{NAMES[number % 12]}{number // 12 - 1}"


@cache
def frequency(number: float, tuning: int = 0) -> int:
    """Value of the SID frequency register on a PAL machine. `tuning` is in cents."""
    number += tuning / 100
    return min(65535, round(440 * 2 ** ((number - 69) / 12) * 2**24 / sound.PAL))


def from_dump(dump: Dump, tick: float) -> tuple[np.ndarray, list[list[int]]]:
    """Registers at the end of every tick, and the ticks in which each voice has an attack."""
    count = int(dump[-1][0] // tick) + 2
    table = np.zeros((count, 25), np.int64)
    attacks: list[list[int]] = [[], [], []]
    now, f = [0] * 25, 0
    for cycle, reg, value in dump:
        g = int(cycle // tick)
        while f < g:
            table[f] = now
            f += 1
        voice, part = divmod(reg, 7)
        rises = part == 4 and value & 1 and not now[reg] & 1
        if voice < 3 and rises and (not attacks[voice] or attacks[voice][-1] != g):
            attacks[voice].append(g)
        now[reg] = value
    table[f:] = now
    return table, attacks


def pitch(states: np.ndarray, voice: int, clock: int = sound.PAL) -> np.ndarray:
    """Pitch of a voice in every tick, in semitones; C4 is 60."""
    q = np.maximum(states[:, 7 * voice] | states[:, 7 * voice + 1] << 8, 1)
    return 69 + 12 * np.log2(q * clock / 2**24 / 440)


def cutoff(states: np.ndarray) -> np.ndarray:
    return states[:, 21] & 7 | (states[:, 22] & 255) << 3


def to_dump(registers: np.ndarray, tick: int = FRAME, late: np.ndarray | None = None) -> Dump:
    """The changes in a table of 25 registers per tick, as a list of register writes. `late`: the
    ticks in which the gate of a voice comes 14 cycles after its `adsr`."""
    dump: Dump = []
    last = [-1] * 25
    for f, row in enumerate(registers.tolist()):
        for reg, value in enumerate(row):
            if value != last[reg]:
                voice, part = divmod(reg, 7)
                delay = 300 + 400 * voice + 14 * part if voice < 3 else 1700 + reg
                if part == 4 and voice < 3 and late is not None and late[f, voice]:
                    delay = 398 + 400 * voice
                dump.append((f * tick + delay, reg, value))
                last[reg] = value
    return sorted(dump) if late is not None else dump
