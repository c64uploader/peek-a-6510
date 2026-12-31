"""How loud and how bright each voice is, tick by tick, from its sound and not from its registers.

The gate says when a note is let go, not when it stops: it can ring for a long time, or be hidden
by the filter. So each voice is rendered alone, with the filter of the song, and measured."""

from __future__ import annotations

from collections.abc import Sequence

from ..sound import RATE, Dump, np
from .check import _alone, _render, _steady, _weigh

DB = 3  # dB in a step of loudness; 15 is the loudest tick of the song
QUIET = 3  # 36 dB below the loudest tick
LOW = 125  # Hz: brightness 0. Two steps are an octave
DIGITS = "0123456789abcdef"
FFT = 1024


def _ear() -> np.ndarray:
    """Less of the deepest bass, 4 dB more above 1500 Hz: how loud music is, not a single tone."""
    f2 = np.linspace(0, RATE / 2, 4097) ** 2
    high = f2 / 1500**2
    return f2 / (f2 + 45**2) * np.sqrt((1 + 2.5 * high) / (1 + high))


def measure(
    dump: Dump, states: np.ndarray, at: np.ndarray, tick: float, clock: int, chip: int
) -> tuple[np.ndarray, np.ndarray]:
    """Loudness and brightness in steps, by voice and tick. `at`: the tick of each row of `states`
    in the dump, which can have more of them."""
    second = tick / clock
    sounds = _render([(_alone(dump, v), chip, int((at[-1] + 1) * tick)) for v in range(3)])
    place = (at * second * RATE).astype(int)
    db, bright = np.zeros((2, 3, len(states)))
    f = np.fft.rfftfreq(FFT, 1 / RATE)
    for v, x in enumerate(sounds):
        x = np.append(_weigh(_steady(x), _ear()), np.zeros(4 * FFT)).astype(float)
        total = np.append(0, np.cumsum(x**2))
        # whole periods of the note, or the loudness of a low one would go up and down; not longer
        # than the tick if one fits, or the next note would be in it
        hz = np.maximum((states[:, 7 * v] | states[:, 7 * v + 1] << 8) * clock / 2**24, 1)
        size = np.where(
            states[:, 7 * v + 4] & 0x80, second, np.maximum(np.floor(second * hz), 1) / hz
        )
        size = (np.minimum(size, 2.5 * second) * RATE).astype(int)
        db[v] = 10 * np.log10((total[place + size] - total[place]) / size + 1e-12)
        for part in np.array_split(np.arange(len(place)), len(place) // 2000 + 1):
            window = x[place[part, None] + np.arange(FFT)] * np.hanning(FFT)
            parts = np.abs(np.fft.rfft(window, axis=1))  # not squared: overtones are weak
            parts[:, :2] = 0
            middle = parts @ np.log2(np.maximum(f, 1) / LOW) / (parts.sum(axis=1) + 1e-9)
            bright[v, part] = 2 * middle
    loud = 15 - (np.percentile(db.max(axis=0), 99.5) - db) / DB
    return np.clip(loud, 0, 15), np.clip(bright, 0, 15)


def usual(notes: Sequence[np.ndarray]) -> np.ndarray:
    """The middle of the notes in each tick, as far as a third of them go."""
    lengths = sorted(map(len, notes), reverse=True)
    long = lengths[(len(lengths) - 1) // 3] if lengths else 0
    return np.array([np.median([x[i] for x in notes if len(x) > i]) for i in range(long)])


def digits(values: np.ndarray, still: float = 0.7) -> list[str]:
    """One digit for each tick. It stays the same until the value has moved by `still`."""
    out: list[int] = []
    for x in values.tolist():
        out.append(round(x) if not out or abs(x - out[-1]) > still else out[-1])
    return [DIGITS[x] for x in out]


def differ(notes: Sequence[np.ndarray], line: list[str], first: int = 0) -> float:
    """The steps by which 9 of 10 ticks are at most away from the line. The ticks before `first`
    still have the end of the note before, and what is nearly silent does not count."""
    told = np.maximum([DIGITS.index(x) for x in line], QUIET)
    away = [abs(np.maximum(x[: len(told)], QUIET) - told[: len(x)])[first:] for x in notes]
    every = np.concatenate([*away, np.zeros(0)])
    return float(np.percentile(every, 90)) if len(every) else 0.0
