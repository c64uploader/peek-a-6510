"""Chords that one voice plays as a fast loop of tones, and ticks of noise that go through them."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from ..sound import np

TONES = range(2, 7)  # in a chord
WIDE = 3  # semitones, at least, from the lowest to the highest: less is a trill or a vibrato
SHORT = 6  # ticks, at least
FAST = 3  # ticks that a tone can last
SAME = 0.4  # semitones between two ticks of one tone
AGAIN = 0.2  # and from one round to the next: more is a slide
TRUE = 0.25  # semitones by which the distance between two tones of a chord can be off
APART = 5  # ticks, at least, from one tick of noise to the next


@dataclass(frozen=True)
class Chord:
    """A loop of tones, from its lowest one. A note can start it at any place."""

    first: int  # ticks of the note
    stop: int
    pitch: int  # the lowest tone
    tones: tuple[int, ...]  # semitones from the lowest, as they are played
    ticks: tuple[int, ...]  # how long each of them lasts

    @property
    def rate(self) -> tuple[int, ...]:
        """The ticks of a tone, once if they are all the same."""
        return self.ticks[:1] if len(set(self.ticks)) == 1 else self.ticks

    @property
    def hollow(self) -> bool:
        """Two tones, only octaves and fifths, or a very wide loop: harmony, or how it sounds."""
        few = len(self.tones) == 2 or len({x % 12 for x in self.tones}) == 2
        return few or max(self.tones) > 24

    def due(self, line: np.ndarray) -> np.ndarray:
        """The tone that is due in each tick of the note, also before the chord starts."""
        cycle = np.repeat(self.tones, self.ticks) + self.pitch
        at = np.arange(len(line))
        part = slice(self.first, self.stop)

        def misses(due: np.ndarray) -> float:
            off = np.abs(line - due)[part]
            return float(np.median(off) + np.mean(off > 0.5))

        return min((cycle[(at + turn) % len(cycle)] for turn in range(len(cycle))), key=misses)


Shape = tuple[tuple[int, ...], tuple[int, ...]]  # tones and ticks


def _loop(cycle: list[float]) -> tuple[float, Shape] | None:
    """The lowest pitch and the shape, if this is a chord."""
    size = len(cycle)
    cuts = [i for i in range(size) if abs(cycle[i] - cycle[i - 1]) >= SAME]
    if len(cuts) not in TONES:
        return None
    ends = [*cuts[1:], cuts[0] + size]
    low = min(cycle)
    if low < 0 or any(abs(x - low - round(x - low)) > TRUE for x in cycle):  # an effect
        return None
    tones = [round(cycle[i] - low) for i in cuts]
    ticks = [b - a for a, b in zip(cuts, ends, strict=True)]
    if max(ticks) > FAST or max(tones) - min(tones) < WIDE:
        return None
    if len({x % 12 for x in tones}) == 1:  # the octaves of one note are its sound
        return None
    if len(cuts) == 2 and max(tones) - min(tones) > 12:
        return None
    if max(abs(a - b) for a, b in zip(tones, tones[1:], strict=False)) < WIDE:  # it only swings
        return None
    if any(tones == tones[k:] + tones[:k] for k in range(1, len(tones))):
        return None
    turns = [(tones[i:] + tones[:i], ticks[i:] + ticks[:i]) for i in range(len(tones))]
    best, lengths = min(x for x in turns if x[0][0] == 0)
    return low, (tuple(best), tuple(lengths))


def find(line: np.ndarray, tone: np.ndarray) -> list[Chord]:
    """The chords in a note that go round twice or more. `tone`: ticks that are neither silent nor
    noise; the others can be anything, as a loop goes on under them."""
    n, out = len(line), []
    pitch = line.tolist()
    length = _lengths(pitch, tone.tolist())
    i = 0
    while i < n:
        if not 0 < length[i] <= 2 * FAST:
            i += 1
            continue
        best: tuple[int, int, tuple[float, Shape], list[float]] | None = None
        for size in range(TONES[0], TONES[-1] * FAST + 1):
            if i + 2 * size > n:
                break
            cycle: list[float | None] = [None] * size
            stop = i
            for t in range(i, n):
                if not length[t]:
                    continue
                old = cycle[(t - i) % size]
                if length[t] > 2 * FAST or old is not None and abs(pitch[t] - old) >= AGAIN:
                    break
                if old is None:
                    cycle[(t - i) % size] = pitch[t]
                stop = t + 1
            whole = [x for x in cycle if x is not None]
            sounding = np.count_nonzero(tone[i:stop])
            if stop - i < max(SHORT, 2 * size) or 2 * sounding < stop - i:
                continue
            if len(whole) < size or best and stop <= best[0] + 1:
                continue
            shape = _loop(whole)
            if not shape or len(set(shape[1][1])) > 1 and stop - i < 3 * size:
                continue
            # each tone is heard twice: under noise, one tick of a drum can look like a tone
            seen = Counter(round(pitch[t] - shape[0]) for t in range(i, stop) if length[t])
            if all(seen[x] > 1 for x in shape[1][0]):
                best = stop, size, shape, whole
        if not best:
            i += 1
            continue
        stop, size, (low, (tones, ticks)), cycle_ = best
        first = i
        if out and out[-1].stop == i:  # two chords can share tones: the new one as early as it can
            while (
                first - 1 >= out[-1].first + 2 * sum(out[-1].ticks)
                and length[first - 1]
                and abs(pitch[first - 1] - cycle_[(first - 1 - i) % size]) < SAME
            ):
                first -= 1
            old_ = out.pop()
            out.append(Chord(old_.first, first, old_.pitch, old_.tones, old_.ticks))
        out.append(Chord(first, stop, round(low), tones, ticks))
        i = stop
    return out


def _lengths(pitch: list[float], tone: list[bool]) -> list[int]:
    """How many ticks the pitch stays the same around each tick; 0: no tone."""
    out, a = [0] * len(pitch), 0
    for t in range(1, len(pitch) + 1):
        if t == len(pitch) or tone[t] != tone[a] or abs(pitch[t] - pitch[t - 1]) >= SAME:
            if tone[a]:
                out[a:t] = [t - a] * (t - a)
            a = t
    return out


def fit(line: np.ndarray, tone: np.ndarray, shapes: Iterable[Shape]) -> Chord | None:
    """One of these chords, if it goes round at least once and up to the end of the note."""
    heard = np.flatnonzero(tone)
    if len({round(x) for x in line[heard].tolist()}) < 3:  # two tones once are only two notes
        return None
    for skip in range(min(FAST + 1, len(heard))):  # the attack can have another pitch
        ticks = heard[skip:]
        for tones, lengths in shapes:
            size = sum(lengths)
            if len(tones) < 3 or ticks[-1] - ticks[0] + 1 < size:
                continue
            cycle = np.repeat(tones, lengths)
            for turn in range(size):
                at = (ticks - ticks[0] + turn) % size
                away = line[ticks] - cycle[at]
                low = float(np.median(away))
                if np.abs(away - low).max() < SAME and set(cycle[at].tolist()) == set(tones):
                    return Chord(int(ticks[0]), int(ticks[-1]) + 1, round(low), tones, lengths)
    return None


@dataclass(frozen=True)
class Ticking:
    """A tick of noise at a regular distance, as a hi-hat in the notes of another instrument."""

    first: int
    every: int
    wave: int  # without the gate
    frequency: int

    def ticks(self, n: int) -> range:
        return range(self.first, n, self.every)


def ticking(
    control: list[int], frequency: list[int], known: set[tuple[int, int, int]] | None = None
) -> Ticking | None:
    """`known`: distance, wave and frequency. With these, two ticks in a note are enough."""
    n = len(control)
    noise = [x & 0x80 > 0 for x in control]
    alone = [
        t for t in range(1, n) if noise[t] and not noise[t - 1] and not (t + 1 < n and noise[t + 1])
    ]
    for ticks in (alone, alone[1:]):  # the first one can be the attack
        if len(ticks) < 2:
            continue
        every = ticks[1] - ticks[0]
        x = Ticking(ticks[0], every, control[ticks[0]] & 0xFE, frequency[ticks[0]])
        same = all(control[t] & 0xFE == x.wave and frequency[t] == x.frequency for t in ticks)
        if every < APART or not same or ticks != list(x.ticks(n)):
            continue
        if len(ticks) > 2 or known and (every, x.wave, x.frequency) in known:
            return x
    return None
