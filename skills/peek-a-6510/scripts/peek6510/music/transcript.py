"""Music from anywhere, as short text to read and learn from.

    print(transcribe("a.sid"))                     # its tempo, sounds and notes
    transcribe("demo.prg").export("a.txt", "a.mp3")  # recorded in VICE

A song is the list of its writes to the SID, so it does not matter where it comes from. The text
groups, counts and folds repeats. It does not say what a sound or a note is for.
How to read it: references/music.md.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Literal

from .. import sound
from .._text import Text
from ..sound import Dump, SidRun, np
from . import score
from .registers import FRAME, cutoff, from_dump, note_name, pitch
from .tune import Tune

FRAMES = {sound.PAL: FRAME, sound.NTSC: sound.NTSC_FRAME}  # cycles
FILTERS = ("off", "low", "band", "low+band", "high", "low+high", "band+high", "low+band+high")
ALIKE = 12  # ticks in which two notes must have the same waveforms to count as one sound
START = 24  # ticks from the start of a note in which the sounds view compares notes


# 1. The speed of the player -------------------------------------------------------------------


def _quiet(dump: Dump, tick: float) -> tuple[float, int]:
    """The longest part of a tick with hardly any writes: its share of the tick, and its middle."""
    gates = (cycle for cycle, reg, value in dump if reg in (4, 11, 18) and value & 1)
    start = next(gates, None)  # before the first note, the player only sets up the SID
    if start is None:
        raise ValueError("no note is ever played: nothing to read")
    cycles = np.array([cycle for cycle, reg, _ in dump if reg < 21 and cycle >= start]) % tick
    count = np.bincount((cycles * 100 // tick).astype(int), minlength=100)
    busy = np.flatnonzero(count > 0.01 * len(cycles))
    size, start = max(
        (b - a - 1, a + 1) for a, b in zip(busy, [*busy[1:], busy[0] + 100], strict=True)
    )
    return size / 100, int((start + size / 2) * tick / 100 % tick)


def _speed(dump: Dump) -> tuple[float, int, int]:
    """Cycles in a tick, where to cut, and the clock: a player writes in bursts, one in a tick."""
    choices = [
        (*_quiet(dump, tick), tick, clock)
        for clock, frame in FRAMES.items()
        for n in range(1, 9)
        for tick in {frame // n, frame / n}  # for a timer, or a part of a frame by the raster
    ]
    share, phase, tick, clock = max(choices)
    if share < 0.3:
        raise ValueError("cannot tell how often the player runs: give `tick`, the cycles between")
    return tick, phase, clock


def _grid(starts: list[int]) -> tuple[float, float, float]:
    """Ticks in a row, tick of the first row, and the share of notes that are on a row."""
    at = np.array(starts, float)
    gaps = np.diff(at)
    best = (0.0, 1.0, at[0])
    for guess in np.arange(24, 1.45, -0.02):
        if np.mean(np.abs(gaps - np.round(gaps / guess) * guess) <= 1) < 0.85:
            continue
        rows = np.concatenate([[0], np.cumsum(np.round(gaps / guess))])
        if rows[-1] == 0:
            continue
        size, first = np.polyfit(rows, at, 1)
        for _ in range(4):  # long gaps can be a row off with the first guess
            rows = np.round((at - first) / size)
            near = np.abs(at - first - rows * size) <= 1
            if np.ptp(rows[near]) == 0:
                break
            size, first = np.polyfit(rows[near], at[near], 1)
        # A step of `size` ticks can only be proven by notes that would miss it.
        near = np.mean(np.abs(at - first - rows * size) <= min(1.0, size / 5))
        if near > best[0] + 0.02:
            best = (float(near), float(size), float(first))
        if near >= 0.97:
            break
    near, size, first = best
    first += round((at[0] - first) / size) * size  # row 0 is the first note
    if abs(size - round(size)) < 0.004:
        size = float(round(size))
        first = float(np.median(at - np.round((at - first) / size) * size))
    return size, first, near


@dataclass(frozen=True)
class Tempo:
    """From a row on, each row takes `size` ticks."""

    row: int
    start: float  # tick of this row
    size: float


STEPS = sorted({*range(2, 25), *(n + part / 12 for n in range(2, 9) for part in (3, 4, 6, 8, 9))})
CHANGE = 30.0  # what a change of tempo costs: a few odd notes are cheaper, a new tempo is not


def _length_costs(most: int) -> np.ndarray:
    """What a distance of n rows costs: 1, 2, 4, 8 are usual, 3, 6, 12 less, 5 or 7 are rare."""
    rows = np.arange(1, most + 1)
    odd = rows // (rows & -rows)
    more = np.select([odd == 1, odd == 3], [0.0, 1.5], 3 + 0.5 * np.log2(odd))
    return np.concatenate([[14.0], 1 + 0.5 * np.log2(rows) + more])


def _parts(at: np.ndarray, sizes: np.ndarray) -> list[tuple[int, float]]:
    """The cheapest way to explain all distances between notes: first note and row of each part."""
    gaps = np.diff(at)
    rows = np.clip(np.round(gaps / sizes[:, None]), 0, 399).astype(int)
    off = np.abs(gaps - rows * sizes[:, None])
    whole = (sizes % 1 == 0)[:, None]
    late = np.where(whole, np.where(off < 0.01, 0, np.where(off <= 1, 7, 12)), 0)
    cost = _length_costs(399)[rows] + np.where(whole, late, np.where(off < 1, 1.2, 12))
    total, back = cost[:, 0], []
    for column in cost.T[1:]:
        best = int(total.argmin())
        stay = total <= total[best] + CHANGE
        back.append(np.where(stay, np.arange(len(sizes)), best))
        total = np.where(stay, total, total[best] + CHANGE) + column
    path = [int(total.argmin())]
    for before in reversed(back):
        path.append(int(before[path[-1]]))
    path.reverse()
    return [(i, float(sizes[x])) for i, x in enumerate(path) if i == 0 or x != path[i - 1]]


def _joined(parts: list[tuple[int, float]], notes: int) -> list[tuple[int, float]]:
    """Without parts of a few notes, and without those that only play twice as many notes."""
    parts = list(parts)
    while len(parts) > 1:
        ends = [first for first, _ in parts[1:]] + [notes]
        counts = [end - first for (first, _), end in zip(parts, ends, strict=True)]
        short = counts.index(min(counts))
        if counts[short] < 8:
            del parts[short]
            parts[0] = (0, parts[0][1])
            continue
        for i, ((first, a), (_, b)) in enumerate(zip(parts, parts[1:], strict=False)):
            ratio = max(a, b) / min(a, b)
            if abs(ratio / round(ratio) - 1) < 0.04:
                parts[i : i + 2] = [(first, min(a, b))]
                break
        else:
            break
    return parts


def _fit(at: np.ndarray, guess: float) -> tuple[float, float, float]:
    """The best row length near `guess`, the tick of a row, and the share of notes on a row."""
    best = (guess, float(at[0]), 0.0)
    for start in sorted(guess * np.arange(0.92, 1.085, 0.01), key=lambda x: abs(x - guess)):
        size, first = float(start), float(at[0])
        for _ in range(4):
            rows = np.round((at - first) / size)
            near = np.abs(at - first - rows * size) <= 1
            if np.ptp(rows[near]) == 0:
                break
            size, first = map(float, np.polyfit(rows[near], at[near], 1))
        if abs(size - round(size)) < 0.02:
            size = float(round(size))
            first = float(np.median(at - np.round((at - first) / size) * size))
        share = float(np.mean(np.abs(_beside(at, size, first)) <= min(1.0, size / 5)))
        if share > best[2] + 0.02 and abs(size / guess - 1) < 0.1:
            best = (size, first, share)
    return best


def _beside(at: np.ndarray, size: float, first: float) -> np.ndarray:
    """Ticks from the next row."""
    return at - first - np.round((at - first) / size) * size


def _change(at: np.ndarray, i: int, old: Tempo, size: float, first: float, bar: int) -> Tempo:
    """Where near note i a new tempo starts: on a row of both, if possible on a bar line."""
    low, high = (int((at[k] - old.start) / old.size + 0.5) for k in (max(i - 1, 0), i + 1))
    best = (99.0, 0, 0.0)
    for row in range(low, high + 1):
        time = old.start + row * old.size
        after = at[max(i - 1, 0) : i + 2]
        off = np.abs(_beside(np.array([time, *after[after >= time - 1]]), size, first)).max()
        place = next(k for k, n in enumerate((bar, 8, 4, 2, 1)) if (old.row + row) % n == 0)
        best = min(best, (place + 10.0 * (off > 1), old.row + row, time))
    _, row, time = best
    return Tempo(row, first + round((time - first) / size) * size, size)


def _tempos(starts: list[int], bar: int) -> tuple[list[Tempo], float]:
    """Each tempo of a song, and the share of the notes that are on a row."""
    size, first, near = _grid(starts)
    one = [Tempo(0, first, size)], near
    at = np.array(starts, float)
    own = [size * n for n in range(1, 9) if 2 <= size * n <= 24]
    sizes = np.array(sorted({*STEPS, *(own if near >= 0.97 else [])}), float)
    parts = _joined(_parts(at, sizes), len(at))
    if len(parts) == 1:
        return one
    while True:
        ends = [i + 1 for i, _ in parts[1:]] + [len(at)]
        fits: list[tuple[float, float, float]] = []
        for (a, guess), b in zip(parts, ends, strict=True):
            # the first distance of a part can hold the change itself
            some = at[a + (a > 0) : b]
            fit = _fit(some, guess)
            if fits:  # The same notes also fit rows of half the size: as long as the rows before
                old = fits[-1][0]
                more = [_fit(some, fit[0] * n) for n in (0.25, 0.5, 2, 4)]
                good = [fit, *(x for x in more if x[2] >= max(0.97, fit[2]) and x[0] > 1)]
                fit = min(good, key=lambda x: abs(np.log2(x[0] / old)) + 0.2 * (x is not fit))
            fits.append(fit)
        same = [i for i in range(1, len(fits)) if abs(fits[i][0] / fits[i - 1][0] - 1) < 0.03]
        if not same:
            break
        del parts[same[0]]
    share = sum(x[2] * (b - a) for x, (a, _), b in zip(fits, parts, ends, strict=True)) / len(at)
    apart = [x / size - round(x / size) for x, *_ in fits]  # rows that one short row could explain
    if len(parts) == 1 or share < near - 0.02 or near >= 0.97 and max(map(abs, apart)) > 0.1:
        return one
    for i in range(len(fits) - 1, 0, -1):  # 12 and 5 are 6 and 5
        while fits[i - 1][0] > 1.6 * fits[i][0]:
            fits[i - 1] = (fits[i - 1][0] / 2, *fits[i - 1][1:])
    size, first, _ = fits[0]
    out = [Tempo(0, first + round((at[0] - first) / size) * size, size)]
    for (i, _), (size, first, _) in zip(parts[1:], fits[1:], strict=True):
        out.append(_change(at, i, out[-1], size, first, bar))
    return out, min(1.0, share)


# 2. Fold ---------------------------------------------------------------------------------------


def _groups(parts: list[str], least: int) -> list[str]:
    """Parts that come several times in a row, as `(a b)x3`. `least`: parts that this must save."""
    out, i = [], 0
    while i < len(parts):
        best = (0, 1, 1)
        for size in range(1, min(48, (len(parts) - i) // 2) + 1):
            n = 1
            while parts[i + n * size : i + (n + 1) * size] == parts[i : i + size]:
                n += 1
            best = max(best, ((n - 1) * size, -size, n))
        saved, size, n = best[0], abs(best[1]), best[2]
        if saved >= least:
            out.append(f"({' '.join(_groups(parts[i : i + size], least))})x{n}")
            i += size * n
        else:
            out.append(parts[i])
            i += 1
    return out


def fold(values: Sequence[str], most: int = 40) -> str:
    """Equal values as `x*n`, parts that come again as `(...)xn`. Of a long list, start and end."""
    runs: list[list] = []
    for value in values:
        if runs and runs[-1][0] == value:
            runs[-1][1] += 1
        else:
            runs.append([value, 1])
    parts = _groups([value + (f"*{n}" if n > 1 else "") for value, n in runs], 2)
    if len(parts) > most + 4:
        parts = [*parts[:most], "...", *parts[-4:]]
    return " ".join(parts)


# 3. Bars ---------------------------------------------------------------------------------------

# What a bar has: a note, its sound and its rows; or None, `>` (hold) or `.` (rest), and rows.
Bar = list[tuple[int | None, str, int]]


def _bar_text(bar: Bar) -> str:
    """A bar as in a score: `:4 @S1 C4 E4 G4:8`."""
    if len(bar) == 1 and bar[0][0] is None:
        return bar[0][1]
    lengths = [rows for *_, rows in bar if rows]
    common = max(sorted(set(lengths)), key=lengths.count)
    if lengths.count(common) == 1:
        common = 0  # each note has its own length
    out, sound = [f":{common}"] if common else [], ""
    for note, name, rows in bar:
        if note is not None and name != sound:
            out.append(f"@{name}")
            sound = name
        out.append(
            (name if note is None else note_name(note))
            + ("" if common and rows == common else f":{rows}")
        )
    return " ".join(out)


def _shift(bar: Bar, old: Bar) -> int | None:
    """Semitones from an old bar to this one, 0 for bars without notes; None: another bar."""
    if [x[1:] for x in bar] != [x[1:] for x in old]:
        return None
    pairs = [(a[0], b[0]) for a, b in zip(bar, old, strict=True)]
    if any((a is None) != (b is None) for a, b in pairs):
        return None
    shifts = {a - b for a, b in pairs if a is not None and b is not None}
    return None if len(shifts) > 1 else shifts.pop() if shifts else 0


def _repeats(bars: list[Bar], tempos: dict[int, str]) -> list[str]:
    """A line for each bar, or for several that are the same as earlier ones. `tempos`: lines that
    stand before a bar."""
    lines, i = [], 0
    while i < len(bars):
        if i in tempos:
            lines.append(tempos[i])
        end = min([x for x in tempos if x > i] + [len(bars)])
        best = (0, 0, 0)  # bars, the first old bar, semitones
        for old in range(i):
            shift = _shift(bars[i], bars[old])
            if shift is None:
                continue
            n = 1
            # a moved copy cannot go on into itself: it would move again
            most = end - i if shift == 0 else min(end - i, i - old)
            while n < most and _shift(bars[i + n], bars[old + n]) == shift:
                n += 1
            if n > i - old:
                n -= n % (i - old)  # whole copies
            if (n, shift == 0) > (best[0], best[2] == 0):
                best = (n, old, shift)
        n, old, shift = best
        rests = 0
        while i + rests < end and len(bars[i]) == 1 and bars[i][0][0] is None:
            if bars[i + rests] != bars[i]:
                break
            rests += 1
        if n > rests:
            size = min(n, i - old)
            text = f"= bar{'s' if size > 1 else ''} {_span(old, size)}"
            text += f" x{n // size}" if n > size else f" {shift:+d}" if shift else ""
        else:
            n, text = max(rests, 1), _bar_text(bars[i])
        lines.append(f"{_span(i, n)}: {text}")
        i += n
    return lines


def _span(first: int, count: int) -> str:
    return f"{first + 1}" + (f"-{first + count}" if count > 1 else "")


# 4. A transcript --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Hit:
    """One attack of a voice, in ticks."""

    voice: int
    start: int
    stop: int  # the next attack
    off: int  # first tick without gate, or `stop`


@dataclass(frozen=True, repr=False)
class Transcript:
    """What a song does. `print(transcript)` shows all of it but the single notes.

    Rows and bars count from the first note."""

    title: str
    dump: Dump
    tick: float  # cycles between two calls of the player
    clock: int
    chip: int
    bar: int  # rows in a bar

    def __post_init__(self) -> None:
        if sum(map(len, self.hits)) < 4:
            raise ValueError("fewer than four notes: nothing to read")

    def __repr__(self) -> str:
        return self.overview()

    def __str__(self) -> str:
        parts = (self.overview(), "SOUNDS", self.sounds(), "MUSIC", self.music())
        return "\n\n".join(map(str, parts))

    def export(self, *paths: str | Path) -> Transcript:
        """Write files, by the end of the name: .txt (as `print`), .dump, .wav or .mp3."""
        for path in map(Path, paths):
            if path.suffix == ".txt":
                path.write_text(f"{self}\n", encoding="utf-8")
            elif path.suffix == ".dump":
                sound.save_dump(path, self.dump, self.tick, self.clock, self.title)
            elif path.suffix in (".wav", ".mp3"):
                sound.save(path, sound.render(self.dump, self.chip, clock=self.clock))
            else:
                raise ValueError(f"{path}: use .txt, .dump, .wav or .mp3")
        return self

    @cached_property
    def _table(self) -> tuple[np.ndarray, list[list[int]]]:
        return from_dump(self.dump, self.tick)

    @property
    def states(self) -> np.ndarray:
        """25 registers per tick."""
        return self._table[0]

    @cached_property
    def hits(self) -> list[list[Hit]]:
        """The attacks of each voice."""
        out = []
        for voice, starts in enumerate(self._table[1]):
            gate = self.states[:, 7 * voice + 4] & 1
            hits = []
            for a, b in zip(starts, [*starts[1:], len(gate)], strict=False):
                closed = np.flatnonzero(gate[a:b] == 0)
                hits.append(Hit(voice, a, b, a + int(closed[0]) if len(closed) else b))
            out.append(hits)
        return out

    @cached_property
    def _grid(self) -> tuple[list[Tempo], float]:
        return _tempos(sorted({hit.start for hits in self.hits for hit in hits}), self.bar)

    @property
    def tempos(self) -> list[Tempo]:
        """The tempo of the song, and each change of it."""
        return self._grid[0]

    def _rows(self, tick: float) -> float:
        now = next((x for x in reversed(self.tempos) if tick >= x.start - 1), self.tempos[0])
        return now.row + (tick - now.start) / now.size

    def _tick(self, row: int) -> int:
        now = next(x for x in reversed(self.tempos) if row >= x.row)
        return round(now.start + (row - now.row) * now.size)

    def row(self, start: int) -> int:
        return round(self._rows(start))

    def place(self, start: int) -> str:
        bar, row = divmod(self.row(start), self.bar)
        return f"{bar + 1}.{row}"

    def _columns(self, hit: Hit) -> tuple[int, dict[str, list[str]]]:
        """The note that is heard longest, and what moves in each tick."""
        a, b, o = hit.start, min(hit.stop, hit.start + 400), 7 * hit.voice
        part = self.states[a:b]
        control = part[:, o + 4]
        line = pitch(part, hit.voice, self.clock)
        tone = (control & 0x70 > 0) & (control & 0x88 == 0)
        base = Counter(np.round(line[tone if tone.any() else slice(None)]).tolist())
        note = int(base.most_common(1)[0][0])
        frequency = part[:, o] | part[:, o + 1] << 8
        relative = [f"{round(x - note, 1) + 0:+g}" for x in line]
        out = {
            "wave": [f"{x:02x}" for x in control],
            "adsr": [f"{x:02x}/{y:02x}" for x, y in part[:, o + 5 : o + 7]],
            "pitch": [
                "." if c & 8 else f"={q:04x}" if c & 0x80 else x
                for x, c, q in zip(relative, control, frequency, strict=True)
            ],
            "relative": ["." if c & 8 else x for x, c in zip(relative, control, strict=True)],
        }
        if (control & 0x40).any():
            width = part[:, o + 2] | (part[:, o + 3] & 15) << 8
            out["width"] = [f"{width[0]:03x}"] + [
                f"{x:03x}" if abs(d) > 0x100 else f"{'-' if d < 0 else '+'}{abs(d):x}"
                for x, d in zip(width[1:].tolist(), np.diff(width).tolist(), strict=True)
            ]
        if (part[:, 23] >> hit.voice & 1).any():
            out["cutoff"] = [f"{x:03x}" for x in cutoff(part)]
            out["filter"] = [
                f"{FILTERS[mode >> 4 & 7]} res {res >> 4:x}" for res, mode in part[:, 23:25]
            ]
        return note, out

    @cached_property
    def _sounds(self) -> list[tuple[str, list[tuple[Hit, int, dict[str, list[str]]]]]]:
        """Notes that start alike, as S1, S2 and so on: by voice, the most frequent first."""
        found = defaultdict(list)
        for hit in (hit for hits in self.hits for hit in hits):
            note, columns = self._columns(hit)
            adsr = columns["adsr"]
            waves = tuple(dict.fromkeys(columns["wave"][:ALIKE]))
            found[hit.voice, waves, adsr[min(2, len(adsr) - 1)]].append((hit, note, columns))
        for notes in found.values():
            self._noise([columns for _, _, columns in notes])
        order = sorted(found.items(), key=lambda x: (x[0][0], -len(x[1])))
        return [(f"S{n}", notes) for n, (_, notes) in enumerate(order, 1)]

    @staticmethod
    def _noise(notes: list[dict[str, list[str]]]) -> None:
        """Keep the pitch of the noise in a sound as `=1f04`, or relative to the note: what is the
        same in more of its notes."""
        fixed, relative = set(), set()
        for columns in notes:
            for i, (x, y) in enumerate(
                zip(columns["pitch"][:START], columns["relative"], strict=False)
            ):
                if x[0] == "=":
                    fixed.add((i, x))
                    relative.add((i, y))
        for columns in notes:
            line = columns.pop("relative")
            if len(relative) < len(fixed):
                columns["pitch"] = line

    @cached_property
    def _named(self) -> list[list[tuple[Hit, int, str, dict[str, list[str]]]]]:
        """By voice: each note with its pitch, the name of its sound, and what moves."""
        out: list[list] = [[], [], []]
        for name, notes in self._sounds:
            for hit, note, columns in notes:
                out[hit.voice].append((hit, note, name, columns))
        return [sorted(notes, key=lambda x: x[0].start) for notes in out]

    def _frequency(self, hit: Hit, i: int) -> int:
        low, high = self.states[hit.start + i, 7 * hit.voice : 7 * hit.voice + 2]
        return int(low | high << 8)

    def _fixed(self, notes: list[tuple[Hit, int, dict[str, list[str]]]]) -> dict[int, int]:
        """Ticks in which notes of different pitch have the same frequency, as in most drums."""
        out = {}
        for i in range(1, START):  # the first tick can have the pitch of the note before
            rows = [(hit, note) for hit, note, _ in notes if hit.start + i < hit.stop]
            if not rows:
                break
            values = [self._frequency(hit, i) for hit, _ in rows]
            value, n = Counter(values).most_common(1)[0]
            same = {note for (_, note), x in zip(rows, values, strict=True) if x == value}
            if len(same) > 1 and n >= 0.8 * len(rows):
                out[i] = value
        return out

    # As text

    def overview(self) -> Text:
        near = self._grid[1]
        bars = self.row(max(hit.start for hits in self.hits for hit in hits)) // self.bar + 1
        lines = [
            f"{self.title or 'no title'}: {len(self.states) * self.tick / self.clock:.0f} s, "
            f"{bars} bars of {self.bar} rows, {self.tick:g} cycles per tick; "
            f"{near:.0%} of the notes start on a row"
        ]
        if near < 0.9:
            lines.append("The tempo changes, or notes start between rows: bars and rows can be off")
        for voice, hits in enumerate(self.hits):
            if not hits:
                lines.append(f"voice {voice + 1}: no notes")
                continue
            control = self.states[:, 7 * voice + 4]
            waves = Counter((control & 0xF6).tolist()).most_common(7)
            share = ", ".join(f"{x:02x} {n / len(control):.0%}" for x, n in waves)
            filtered = np.mean(self.states[:, 23] >> voice & 1)
            lines.append(
                f"voice {voice + 1}: {len(hits)} notes; wave {share}; filtered {filtered:.0%}"
            )
            for bit, name in ((2, "sync"), (4, "ring modulation")):
                if (control & bit).any():
                    lines.append(f"voice {voice + 1} uses {name} from voice {(voice + 2) % 3 + 1}")
        edges = [0, *(self._tick(i * self.bar) for i in range(1, bars)), len(self.states)]
        for name, x, base in (
            ("volume", self.states[:, 24] & 15, "d"),  # as in a score
            ("cutoff", cutoff(self.states), "x"),
        ):
            if not x.any():
                continue
            top = [
                f"{x[a:b].max():{base}}" for a, b in zip(edges, edges[1:], strict=False) if a < b
            ]
            lines.append(f"highest {name} in each bar: {fold(top)}")
        return Text("\n".join(lines))

    def sounds(self, voice: int | None = None) -> Text:
        """Each sound, with a long note of it tick by tick."""
        lines = []
        for name, notes in self._sounds:
            # the longest, but not the last of the song, which holds through the silence after it
            end = len(self.states)
            hit, _, columns = max(notes, key=lambda x: (x[0].stop < end, x[0].stop - x[0].start))
            if voice and hit.voice != voice - 1:
                continue
            low, high = (note_name(f(note for _, note, _ in notes)) for f in (min, max))
            lines += [
                "",
                f"{name} voice {hit.voice + 1}: {len(notes)} notes, "
                f"{low if low == high else f'{low} to {high}'}; shown: {self.place(hit.start)}",
            ]
            fixed = self._fixed(notes)

            def heard(hit: Hit, values: list[str], fixed: dict[int, int] = fixed) -> list[str]:
                """With the frequency register where the notes of the sound share it."""
                out = list(values)
                for i, value in fixed.items():
                    if i < len(out) and out[i] != "." and self._frequency(hit, i) == value:
                        out[i] = f"={value:04x}"
                return out

            for key, values in columns.items():
                lines.append(f"  {key:7}{fold(heard(hit, values) if key == 'pitch' else values)}")
            for key in ("pitch", "cutoff"):
                other: Counter[str] = Counter()
                for one, _, moves in notes:
                    a, b = moves.get(key, [])[:START], columns.get(key, [])
                    if key == "pitch":
                        a, b = heard(one, a), heard(hit, b)
                    if a[1:] != b[1 : len(a)]:  # the first tick often has the value of before
                        other[fold(a, 14)] += 1
                lines += [f"  {key} of {n} others: {x}" for x, n in other.most_common(4)]
        return Text("\n".join(lines[1:]))

    def music(self, voice: int | None = None) -> Text:
        """The notes of each voice, bar by bar, as in a score. `@S1` is a sound."""
        lines, tempos = [], {}
        for x in self.tempos:
            bar, row = divmod(x.row, self.bar)
            place = f" from row {row}" if row else ""
            if x.row:
                place += f" at {x.start * self.tick / self.clock:.1f} s"
            long = x.size * self.bar * self.tick / self.clock
            tempos[bar] = (
                f"tempo {x.size:.4g}  #{place}{',' if place else ''} a bar is {long:.3g} s"
            )
        for v, notes in enumerate(self._named):
            if notes and voice in (None, v + 1):
                lines += [f"voice {v + 1}", *_repeats(self._bars(notes), tempos)]
        return Text("\n".join(lines))

    def _bars(self, notes: list[tuple[Hit, int, str, dict[str, list[str]]]]) -> list[Bar]:
        """The bars of a voice, up to its last note."""
        rows = [self.row(hit.start) for hit, *_ in notes]
        last = notes[-1][0]
        end = -(-(rows[-1] + 1) // self.bar) * self.bar  # the last note fills its bar
        ends = [*rows[1:], max(end, self.row(last.off))]
        bars: list[Bar] = [[] for _ in range(-(-ends[-1] // self.bar))]
        before, rest = divmod(rows[0], self.bar)
        for i in range(before):
            bars[i].append((None, ".", self.bar))
        if rest:
            bars[before].append((None, ".", rest))
        for (hit, note, name, _), start, stop in zip(notes, rows, ends, strict=True):
            bar, row = divmod(start, self.bar)
            bars[bar].append((note, name, min(stop - start, self.bar - row)))
            for later in range((bar + 1) * self.bar, stop, self.bar):
                sign = ">" if self.row(hit.off) > later else "."
                bars[later // self.bar].append((None, sign, min(stop - later, self.bar)))
        return bars

    def notes(self, first: int = 1, last: int | None = None, voice: int | None = None) -> Text:
        """Every note of some bars: `bar.row`, voice, length, gate, waveforms and pitch."""
        lines = []
        for v, notes in enumerate(self._named):
            for hit, note, name, columns in notes:
                bar = self.row(hit.start) // self.bar + 1
                if bar < first or last and bar > last or voice and v != voice - 1:
                    continue
                rows = self._rows(hit.stop) - self._rows(hit.start)
                text = (
                    f"{self.place(hit.start)} v{v + 1} {note_name(note)}/{name} "
                    f"rows {rows:.3g} gate {hit.off - hit.start} | "
                    f"{' '.join(dict.fromkeys(columns['wave'][:16]))} | {fold(columns['pitch'], 8)}"
                )
                lines.append((bar, v, hit.start, text))
        return Text("\n".join(text for *_, text in sorted(lines)))


SECONDS = 180  # of a source that has no end
EMULATORS = {  # that can play a kind of file, the default first
    ".sid": ("py65", "vsid"),
    ".prg": ("x64sc",),
    ".d64": ("x64sc",),
    ".crt": ("x64sc",),
}


def transcribe(
    source: str | Path | Tune | SidRun | Dump,
    seconds: float | None = None,
    *,
    subtune: int | None = None,
    emulator: Literal["py65", "vsid", "x64sc"] | None = None,
    bar: int | None = None,
    tick: float | None = None,
) -> Transcript:
    """Music from anywhere: a .sid, .tune or .dump, a program for VICE (.prg, .d64, .crt),
    a `Tune`, or what `run_sid` and `read_dump` return.

    `seconds`: default 180, or all of a tune or a dump. `subtune`: of a .sid, from 1. `bar`: rows
    in a bar, default 16. `tick`: cycles between two calls of the player, if they are not found.
    `emulator`: for a .sid "py65", the default, only a CPU and fast, or "vsid", a whole C64 from
    VICE. Programs always use "x64sc"."""
    kind = Path(source).suffix.lower() if isinstance(source, str | Path) else ""
    fitting = EMULATORS.get(kind, ())
    if emulator and emulator not in fitting:
        use = " or ".join(fitting) or "no emulator"
        raise ValueError(f"emulator {emulator!r} does not fit: {kind or 'this source'} uses {use}")
    title, chip, clock, found = "", None, sound.PAL, None
    if isinstance(source, str | Path):
        path = Path(source)
        title = path.stem
        if kind == ".tune":
            source = score.load(path)
        elif kind == ".dump":
            about = sound.dump_header(path)
            title = about.get("title", title)
            clock = int(about.get("clock", clock))
            found = float(about["tick"]) if "tick" in about else None
            source = sound.read_dump(path, 0 if found else None)
        elif kind == ".sid":
            *about, chip = sound.sid_about(path)
            title = ", ".join(filter(None, about))
            if emulator == "vsid":
                source = _record(path, seconds or SECONDS, subtune)
            else:
                source = sound.run_sid(path, subtune, seconds or SECONDS)
        elif kind in EMULATORS:
            source = _record(path, seconds or SECONDS)
        else:
            raise ValueError(f"{path}: use .sid, .tune, .dump, .prg, .d64 or .crt")
    if isinstance(source, SidRun):
        title = ", ".join(filter(None, (source.title, source.author, source.released)))
        dump, chip, clock, found = source.dump, source.chip, source.clock, source.tick
    elif isinstance(source, Tune):
        title = source.title or title
        dump, found, bar = source.dump(), source.tick, bar or source.rows_per_bar
    else:
        dump = source
    if tick or not found:  # a recording: cut it where the player is silent
        if tick:
            _, phase = _quiet(dump, tick)
        else:
            tick, phase, clock = _speed(dump)
        dump = [(int(cycle - phase + tick), reg, value) for cycle, reg, value in dump]
    else:
        tick = found
    if seconds:
        dump = [write for write in dump if write[0] < seconds * clock]
    return Transcript(title, dump, tick, clock, chip or 8580, bar or 16)


def _record(path: Path, seconds: float, subtune: int | None = None) -> Dump:
    """What a program or a .sid file writes in VICE, faster than real time."""
    emulator = "vsid" if path.suffix.lower() == ".sid" else "x64sc"
    if not shutil.which(emulator):
        raise FileNotFoundError(f"{path.name} needs VICE, and `{emulator}` is not on the PATH")
    wait = 1 if emulator == "vsid" else 8  # until the program has loaded
    options = ["-tune", str(subtune)] if subtune else []
    options += ["-autostartprgmode", "1", "-autostart"] if emulator == "x64sc" else []
    with tempfile.TemporaryDirectory() as folder:
        dump = Path(folder, "x.dump")
        command = [emulator, "-default", "-console", "-warp", "-sounddev", "dump", "-soundarg"]
        command += [str(dump), "-limitcycles", str(round((seconds + wait) * sound.PAL))]
        # VICE ends with an error code at the limit
        subprocess.run([*command, *options, str(path.resolve())], capture_output=True)
        if not dump.exists() or not dump.stat().st_size:
            raise RuntimeError(f"{path.name} played nothing in VICE")
        return sound.read_dump(dump)
