"""Any SID music as the text of `peek6510.tune`: tempo, notes and instruments.

It looks only at what reaches the SID, so it works with every player. The result is a reading,
not a copy: `Reading.match` says how much of the original its own registers reproduce.
Guide and limits: references/tune.md.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path

from . import sound, tune
from ._text import Text
from .sound import Log, SidRun, np
from .tune import Tune

HEAD = 32  # ticks of a note that go into the tables of its instrument
LONG = 96  # the same if they repeat
SWEEP = 600  # the same for the pulse width
NEAR_CUTOFF = 4  # of 2048 steps: cutoffs that count as the same
SHORTEST = 2000  # cycles: the least that `tick` can be
# PAL frames until a voice is silent after its gate, by the last digit of `adsr`
RELEASE = (1, 2, 3, 4, 6, 9, 11, 12, 15, 38, 75, 120, 150, 450, 750, 1200)
NOTES = range(12, 108)  # C0 to B7, which the C64 player has
NEAR_PITCH = 3  # cents: the same for pitches
BARS = (32, 16, 24)  # rows in a bar to try if the tempo changes
BAR, CHANGE, MISSED = 15, 30, 60  # characters: a bar, another tempo, a note between the rows
# How often a tick counts that sounds clearly wrong, against one that is only a little off
WRONG_NOTE, WRONG_WAVE, WRONG_WIDTH = 20, 5, 5
FAR_WIDTH = 0x100  # from here on a pulse width sounds clearly wrong
FILTER = 50000  # characters that a wrong filter is worth, if it is wrong all the time
NEAR_WIDTH = 8  # of 4096 steps: the same for pulse widths


@dataclass
class _Hit:
    """One attack of a voice, in tempo."""

    voice: int
    start: int
    stop: int  # the next attack
    off: int  # first tick without gate, or `stop`
    late: int = 0  # ticks from the start, on the row, to the attack
    end: int = 0  # the tick in which it is no longer heard
    envelope: tuple[int, int] = (0, 0)
    glide: int = 0  # that it seems to have
    row: int = 0
    rows: int = 0
    base: int = 60
    ties: list[tuple[int, int]] = field(default_factory=list)
    slides: dict[int, int] = field(default_factory=dict)  # row of a tie -> rows of its slide
    bends: set[int] = field(default_factory=set)  # those of them that are quick bends
    instrument: str = ""


@dataclass(frozen=True, repr=False)
class Reading:
    text: str
    match: dict[str, float]  # percent of the sounding ticks, and of the notes, that are right
    warnings: list[str]

    @property
    def tune(self) -> Tune:
        """The text as a tune, to show, edit, play or save."""
        return tune.parse(self.text)

    def __repr__(self) -> str:
        found = ", ".join(f"{name} {value:.0f}%" for name, value in self.match.items())
        return "\n".join([f"<Reading {self.tune!r}", f"right: {found}", *self.warnings]) + ">"


def read(
    music: str | Path | SidRun | Log,
    bar: int | None = None,
    tick: int | None = None,
    song: int | None = None,
    seconds: float = 60,
) -> Reading:
    """Write music as text: a .sid or .sidlog file, or the result of `run_sid` or `read_log`.

    `song` and `seconds` are for .sid files, as in `sound.run_sid`.

    `bar`: rows in a bar, if the guess is wrong. `tick`: cycles between two calls of the player,
    needed for a log of a program that does not play once per PAL frame."""
    if isinstance(music, str | Path):
        path = Path(music)
        log_file = path.suffix == ".sidlog"
        music = sound.read_log(path) if log_file else sound.run_sid(path, song, seconds)
    title, clock = "", sound.PAL
    if isinstance(music, SidRun):
        title, clock, tick = f"{music.title}, {music.author}", music.clock, music.tick
        log, phase = music.log, 0
    else:
        log = music
        phase = _quiet(log, tick or tune.FRAME)
    tick = tick or tune.FRAME
    tick *= math.ceil(SHORTEST / tick)  # of a faster player, only every second or third call
    states, attacks = _ticks(log, tick, phase)
    warnings = []
    if clock != sound.PAL:  # the same sound with the clock of a PAL machine
        tick = round(tick * sound.PAL / clock)
        for voice in range(3):
            q = (states[:, 7 * voice] | states[:, 7 * voice + 1] << 8) * clock // sound.PAL
            if (q[states[:, 7 * voice + 4] & 1 > 0] > 0xFFFF).any():
                warnings.append(f"voice {voice + 1} is too high for a PAL machine in places")
            q = np.minimum(q, 0xFFFF)
            states[:, 7 * voice], states[:, 7 * voice + 1] = q & 255, q >> 8
    hits = [hit for voice in range(3) for hit in _hits(states, attacks[voice], voice)]
    if len(hits) < 4:
        raise ValueError("fewer than four notes: nothing to read")
    starts = sorted({hit.start for hit in hits})
    size, about, steady = _grid(starts)
    # without the first note of a voice: some players only switch the voices on
    pairs = [(b.start, b.stop) for a, b in zip(hits, hits[1:], strict=False) if a.voice == b.voice]
    pairs = [pair for pair in pairs if pair[1] < len(states)]
    tempo, first, parts = _exact_grid(starts, size, about, pairs)
    tempo = float(f"{tempo:.6g}")  # as in the text
    rows = bar or (32 if size * tick / sound.PAL < 0.08 else 16) * parts
    time = _Time(rows, first, [tempo], len(states))
    if changes := _changes(hits, states, time, [bar] if bar else BARS):
        time, steady = changes
    bar = time.bar
    if steady < 0.9:
        warnings.append(
            f"only {steady:.0%} of the notes are on a steady beat: does the speed vary?"
        )
    total = len(hits)
    lost = _place(hits, time)
    if lost:
        warnings.append(f"{lost} notes shorter than a row are left out")
    tuning = _tuning(hits, states)
    pitches = [_pitch(states, voice) - tuning / 100 for voice in range(3)]
    for hit in hits:
        line = pitches[hit.voice]
        if aims := _aims(line[hit.start : hit.off]):
            line = line.copy()
            hit.glide, line[hit.start : hit.off] = aims
        _melody(hit, line, states, time, tune.BEND * sound.PAL / tick)
        if not {hit.base, *(pitch for _, pitch in hit.ties)} <= set(NOTES):
            hit.base, hit.ties, hit.slides = 60, [], {}  # an effect; its table has the pitch
    count = max(hit.row + hit.rows for hit in hits)
    grid = [max(0, time.at(row)) for row in range(count)]
    _rests(hits, states, grid)
    instruments = _instruments(hits, states, tuning, grid, tune.FRAME / tick)
    instruments, plays = _filters(hits, states, instruments, grid)
    if any(states[hit.start, 7 * hit.voice + 4] & 6 for hit in hits):
        warnings.append("sync or ring modulation: the pitch of the voice before matters too")

    volumes = []
    for n in range(math.ceil(count / bar)):
        at = min(len(states) - 1, max(0, time.at(n * bar + bar // 2)))
        volumes.append(int(states[at, 24] & 15))
    head = [f"# {title}"] if title.strip(", ") else []
    head += [f"tempo {time.tempo(0):.8g}", f"bar {bar}"]
    head += [f"tick {tick}"] if tick != tune.FRAME else []
    head += [f"tuning {tuning:+d}"] if tuning else []
    body = "\n".join(head + _compact(instruments) + _music(hits, time, volumes, plays)) + "\n"
    match = _match(tune.parse(body), states, time.first, hits, total)
    notes = [f"# {name}: {value:.0f}% right" for name, value in match.items()]
    notes += [f"# warning: {text}" for text in warnings]
    return Reading(Text("\n".join(notes) + "\n" + body), match, warnings)


# 1. Registers to notes ------------------------------------------------------------------------


def _quiet(log: Log, tick: int) -> int:
    """The time in a tick that is farthest from any write, to cut the log there."""
    busy = sorted({cycle % tick for cycle, _, _ in log})
    gaps = [(b - a, a) for a, b in zip(busy, busy[1:] + [busy[0] + tick], strict=True)]
    size, start = max(gaps)
    return (start + size // 2) % tick


def _ticks(log: Log, tick: int, phase: int) -> tuple[np.ndarray, list[list[int]]]:
    """Registers at the end of every tick, and the ticks in which each voice has an attack."""
    count = (log[-1][0] - phase) // tick + 2
    table = np.zeros((count, 25), np.int64)
    attacks: list[list[int]] = [[], [], []]
    now, f = [0] * 25, 0
    for cycle, reg, value in log:
        g = max(0, (cycle - phase) // tick + (phase > 0))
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


def _hits(states: np.ndarray, attacks: list[int], voice: int) -> list[_Hit]:
    out = []
    for start, stop in zip(attacks, attacks[1:] + [len(states)], strict=False):
        gate = states[start:stop, 7 * voice + 4] & 1
        closed = np.nonzero(gate == 0)[0]
        off = start + int(closed[0]) if len(closed) else stop
        out.append(_Hit(voice, start, stop, max(off, start + 1)))
    return out


def _pitch(states: np.ndarray, voice: int) -> np.ndarray:
    q = np.maximum(states[:, 7 * voice] | states[:, 7 * voice + 1] << 8, 1)
    return 69 + 12 * np.log2(q * sound.PAL / 2**24 / 440)


def _tuning(hits: list[_Hit], states: np.ndarray) -> int:
    """How many cents most notes are above a tuning of A4 = 440 Hz; 0 if they do not agree."""
    parts = []
    for hit in hits:
        tone = states[hit.start : hit.off, 7 * hit.voice + 4] & 0x70 > 0
        cents = 100 * _pitch(states[hit.start : hit.off], hit.voice)[tone]
        parts.append(cents[:-1][np.abs(np.diff(cents)) < 0.5])  # where it stands still
    cents = np.concatenate(parts) if parts else np.zeros(0)
    if not len(cents):
        return 0
    cents = (cents + 50) % 100 - 50
    share = [np.mean(np.abs((cents - x + 50) % 100 - 50) <= NEAR_PITCH) for x in range(-50, 50)]
    best = int(np.argmax(share))
    return best - 50 if share[best] > max(0.4, 1.3 * share[50]) else 0


def _grid(starts: list[int]) -> tuple[float, float, float]:
    """Tempo, tick of the first row, and the share of notes that are on a row."""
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


def _exact_grid(
    starts: list[int], size: float, first: float, pairs: list[tuple[int, int]]
) -> tuple[float, int, int]:
    """Tempo and tick of row 0 that put the most notes exactly on their tick, as `Tune.at` rounds.

    With a fraction in the tempo, rows of rest before the first note bring the pattern of long and
    short rows into step. The third number: in how many rows an earlier one was cut, because some
    notes lie between the rows, or because both notes of one of the `pairs` are on the same row."""
    at = np.array(starts)

    def fit(size: float) -> tuple[int, float, int, np.ndarray]:
        rows = np.round((at - first) / size)
        slack = 1.5 / max(1.0, float(np.ptp(rows)))
        near = {Fraction(size).limit_denominator(q) for q in range(1, 33)}
        choices = [(x.denominator, float(x)) for x in near if abs(float(x) - size) <= slack]
        best = (-1, size, 0, at)
        for turn, tempo in [*sorted(choices), (16, size)]:
            for before in range(turn):
                miss = at - np.round((rows + before) * tempo).astype(int)
                zero, count = Counter(miss.tolist()).most_common(1)[0]
                if count > best[0]:
                    best = (count, tempo, zero, miss - zero)
        return best

    count, tempo, zero, miss = fit(size)
    between = np.abs(miss) > 1
    lost = any(round((a - zero) / tempo) == round((b - zero) / tempo) for a, b in pairs)
    if between.sum() >= (1 if lost else 3):
        for parts in (2, 3, 4):
            if size / parts < 2:
                break
            again = fit(size / parts)
            if (np.abs(again[3]) > 1).sum() < 0.2 * between.sum() and again[0] >= count:
                return again[1], again[2], parts
    return tempo, zero, 1


class _Time:
    """When the rows are: ticks per row for each bar, the last one for all that follow."""

    def __init__(self, bar: int, first: int, tempos: list[float], ticks: int) -> None:
        self.bar, self.first, self.tempos = bar, first, tempos
        steps = [round(tempo * 65536) for tempo in tempos]  # as `Tune.at` counts them
        more = max(0, ticks - first - (bar * sum(steps) >> 16)) * 65536 // (bar * steps[-1]) + 2
        steps += [steps[-1]] * more
        self._times = np.concatenate([[0], np.cumsum(np.repeat(steps, bar))])
        # rounded, and a half to even
        self._ticks = np.round(self._times / 65536).astype(int) + first

    def at(self, row: int) -> int:
        """First tick of a row."""
        return int(self._ticks[min(row, len(self._ticks) - 1)])

    def row(self, tick: int) -> int:
        """The row that is nearest to a tick."""
        return round(
            float(np.interp((tick - self.first) * 65536, self._times, range(len(self._times))))
        )

    def tempo(self, bar: int) -> float:
        return self.tempos[min(bar, len(self.tempos) - 1)]


def _changes(
    hits: list[_Hit], states: np.ndarray, steady: _Time, bars: Sequence[int]
) -> tuple[_Time, float] | None:
    """The tempo of every bar, and the share of notes on a row, for music that changes its tempo.

    The best way through the music costs the least text: a price for each bar, for each change and
    for each note that is not on the first tick of a row, and half of that for another pitch in it.
    None if one tempo is as good."""
    ticks = len(states)
    at = np.array([hit.start for hit in hits])
    rows = [steady.at(row) for row in range(steady.row(ticks) + 2)]
    fits = np.isin(at, rows)
    late = at - [steady.at(steady.row(tick)) for tick in at.tolist()]
    if np.mean((late >= 0) & (late <= min(2, steady.tempo(0) / 3))) > 0.97:  # as in `_place`
        return None
    more = np.array(_turns(hits, states), int)
    between = (~fits).sum() + 0.5 * (~np.isin(more, rows)).sum()
    alone = MISSED * between + BAR * (steady.row(int(at.max())) // steady.bar + 1)
    weights = np.concatenate([np.ones(len(at)), np.full(len(more), 0.5)])
    ways = [_way(np.concatenate([at, more]), weights, bar, odd) for bar in bars for odd in (0, 1)]
    cost, bar, start, tempos = min(ways, key=lambda way: way[0])
    if cost > 0.7 * alone or len(set(tempos)) == 1:
        return None
    time = _Time(bar, start, tempos, ticks)
    near = [abs(time.at(time.row(tick)) - tick) <= 1 for tick in at.tolist()]
    return time, float(np.mean(near))


def _turns(hits: list[_Hit], states: np.ndarray) -> list[int]:
    """The ticks in which a note leaves a pitch where it stood for at least 6 ticks, or where a
    slide has ended: 3 ticks or more with the same step."""
    out = []
    for hit in hits:
        tone = states[hit.start : hit.off, 7 * hit.voice + 4] & 0x80 == 0
        if not tone.all():
            continue
        step = np.diff(_pitch(states[hit.start : hit.off], hit.voice))
        still, n, slides = 0, 0, False  # `slides`: the last move was a slide
        while n < len(step):
            if abs(step[n]) <= 0.2:
                still, n = still + 1, n + 1
                continue
            end = n + 1
            while end < len(step) and abs(step[end] - step[n]) <= 0.03:
                end += 1
            if leaves := still >= 6 or slides:
                out.append(hit.start + n + 1)
            slides = leaves and end - n >= 3
            still, n = 0, end
    return out


def _way(
    at: np.ndarray, weights: np.ndarray, bar: int, odd: int
) -> tuple[float, int, int, list[float]]:
    """Cost, rows in a bar, first tick and the tempo of every bar, for `_changes`.

    A row in the middle of a tick goes to the even one, counted from row 0. So there are two ways:
    row 0 in the even or in the odd places."""
    parts = max(n for n in range(1, 17) if bar % n == 0)  # a bar has a whole number of ticks
    choices = [Fraction(n, parts) for n in range(parts, 24 * parts + 1)]
    longest = 24 * bar
    begin, end = int(at.min()), int(at.max()) + 1
    count = np.bincount(at - begin, weights, end - begin + longest + 1)
    count = np.concatenate([np.zeros(longest), count])  # index 0 is `begin - longest`
    before = np.concatenate([[0], np.cumsum(count)])
    size = end - begin + longest  # places where a bar can start
    places = np.arange(size)
    price = np.zeros((len(choices), size))  # of a bar with this tempo from this place
    for n, tempo in enumerate(choices):
        length = int(tempo * bar)
        ticks = [tempo * row for row in range(bar)]
        on = np.zeros(size)
        for turn in (0, 1):  # bars that start in an even tick, and in an odd one
            some = places[(odd + turn) % 2 :: 2]
            for tick in ticks:
                on[some] += count[some + round(tick + turn) - turn]
        price[n] = MISSED * (before[places + length] - before[places] - on)
        price[n] += BAR + 0.5 * math.log2(tempo.denominator)
    lengths = np.array([int(tempo * bar) for tempo in choices])
    # From the end to the start: what it costs from here on, with this tempo in the next bar
    ahead = np.zeros((len(choices), size + longest + 1))
    least = np.zeros(size + longest + 1)
    each = np.arange(len(choices))
    for place in range(size - 1, -1, -1):
        to = place + lengths
        ahead[:, place] = price[:, place] + np.minimum(ahead[each, to], least[to] + CHANGE)
        least[place] = ahead[:, place].min()
    # Row 0 is the first note, or up to a bar earlier
    early = least[: longest + 1] + float(CHANGE) * (np.arange(longest + 1) < longest)
    early[1 - odd :: 2] = np.inf
    place = int(np.argmin(early))
    cost, start = float(early[place]), place - longest + begin
    now, tempos = int(ahead[:, place].argmin()), []
    while place < size:
        tempos.append(float(choices[now]))
        place += lengths[now]
        if ahead[now, place] > least[place] + CHANGE:
            now = int(ahead[:, place].argmin())
    return cost, bar, start, tempos


def _place(hits: list[_Hit], time: _Time) -> int:
    """Give every note its row. Returns how many notes had to go.

    A note can open its gate a little after its row. It starts on the row all the same."""
    lost = 0
    for voice in range(3):
        mine = [hit for hit in hits if hit.voice == voice]
        for hit in mine:
            hit.row = time.row(hit.start)
            late = hit.start - time.at(hit.row)
            if 0 < late <= min(2, time.tempo(hit.row // time.bar) / 3, hit.start):
                hit.start, hit.late = hit.start - late, late
        for hit, following in zip(mine, mine[1:] + [None], strict=False):
            end = following.row if following else max(hit.row + 1, time.row(hit.stop))
            hit.rows = end - hit.row
            if hit.rows < 1:
                hits.remove(hit)
                lost += 1
            elif following:
                hit.stop = following.start
                hit.off = min(hit.off, hit.stop)
    return lost


def _rests(hits: list[_Hit], states: np.ndarray, grid: list[int]) -> None:
    """Set the envelope of every note, and end it where its voice stands still until the next one.

    The hard restart has another envelope. Where that comes earlier than usual, a rest follows."""
    rows = {tick: row for row, tick in enumerate(grid)}
    early: dict[int, int] = {}
    for n, hit in enumerate(hits):
        r = 7 * hit.voice
        # some players set the envelope a tick late
        after = min(hit.start + hit.late + 1, hit.stop - 1)
        ad, sr = states[after if after < hit.off else hit.start, r + 5 : r + 7].tolist()
        hit.envelope = ad, sr
        own = (states[hit.off : hit.stop, r + 5 : r + 7] == hit.envelope).all(1).nonzero()[0]
        early[n] = hit.stop - hit.off - (int(own[-1]) + 1 if len(own) else 0)
    usual = Counter(ticks for ticks in early.values() if ticks).most_common(1)
    for n, ticks in early.items():
        hit = hits[n]
        end = hit.stop - ticks + (usual[0][0] if usual else 0)
        r = 7 * hit.voice
        if not ticks or end >= hit.stop or rows.get(end, 0) <= hit.row:
            continue
        if (states[end : hit.stop, r : r + 4] == states[end - 1, r : r + 4]).all():
            hit.rows, hit.stop = rows[end] - hit.row, end
            hit.off = min(hit.off, end)
            hit.ties = [tie for tie in hit.ties if tie[0] < hit.rows]


def _aims(line: np.ndarray) -> tuple[int, np.ndarray] | None:
    """`glide` and the pitches that it goes to, tick by tick; None for a note without one.

    A glide goes a fixed part of the way that is left in each tick. So every step tells where it
    ends, and with the right part that place stands still while the pitch moves. A slide, with the
    same step in each tick, is no glide."""
    if len(line) < 6:
        return None
    q = 2 ** (line / 12)
    step = np.diff(line)
    slide = np.concatenate([[False], np.abs(np.diff(step)) < np.abs(step[1:]) / 20])
    slide[:-1] |= slide[1:]
    choices = []
    for glide in range(5):
        aim = q[:-1] + np.diff(q) * 2**glide
        aim = 12 * np.log2(np.maximum(aim, 1e-3))
        aim[slide] = line[1:][slide]
        jumps = int(((np.abs(np.diff(aim)) > 0.4) & ~slide[1:]).sum())
        way = float(np.abs(np.diff(aim)).sum())
        choices.append((jumps, way, glide, np.concatenate([aim[:1], aim])))
    jumps, _, glide, aim = min(choices, key=lambda choice: choice[:2])
    return (glide, aim) if glide and jumps <= 0.4 * choices[0][0] and choices[0][0] >= 3 else None


def _melody(hit: _Hit, pitch: np.ndarray, states: np.ndarray, time: _Time, bend: float) -> None:
    """The written pitch of a note, and later pitches without an attack. `bend`: ticks of a
    quick bend."""
    line = pitch[hit.start : hit.off]
    tone = states[hit.start : hit.off, 7 * hit.voice + 4] & 0x80 == 0
    if not tone.any() or np.mean(tone) < 0.4:
        hit.base = 60  # a drum; its instrument has fixed frequencies
        return
    steady: list[tuple[int, int]] = []
    ends: list[int] = []  # the row after each of them
    for n in range(hit.rows):
        a, b = (time.at(hit.row + n + k) - hit.start for k in (0, 1))
        part = line[max(a, 0) : b][tone[max(a, 0) : b]]
        if len(part) >= max(2, (b - a) * 0.7) and np.ptp(part) < 0.8:
            value = round(float(np.median(part)))
            if not steady or steady[-1][1] != value:
                steady.append((n, value))
                ends.append(n)
            ends[-1] = n + 1
    counts = Counter(np.round(line[tone]).astype(int).tolist())
    common = max(counts.values())
    hit.base = min(value for value, n in counts.items() if n >= 0.7 * common)
    moving = len(steady) > 1 and len({value for _, value in steady}) > 1
    if moving and len(steady) <= max(2, hit.rows // 2) and steady[0][0] == 0:
        hit.base = steady[0][1]
        for (_, before), left, (n, value) in zip(steady, ends, steady[1:], strict=False):
            a, b = (time.at(hit.row + k) - hit.start for k in (left, n))
            way = np.diff(line[max(a, 0) : b]) * (1 if value > before else -1)
            inside = (hit.row + left) // time.bar == (hit.row + n - 1) // time.bar
            if n > left and inside and len(way) > 1 and way.min() > -0.1 and way.max() < 3:
                hit.slides[left] = n - left
                moves = np.abs(np.diff(line[max(a, 1) - 1 : b + 1])) > 0.05  # can end after its row
                ticks = int(np.flatnonzero(moves).max(initial=0)) + 1
                if abs(ticks - bend) <= abs(b - a - ticks):
                    hit.bends.add(left)
                n = left
            hit.ties.append((n, value))


# 2. Instruments -------------------------------------------------------------------------------


def _instruments(
    hits: list[_Hit], states: np.ndarray, tuning: float, grid: list[int], speed: float
) -> list[str]:
    """Group the notes by instrument, name the instruments in `hits`, and return their lines.

    Notes are alike in the envelope, then in the waveform, then in pitch, then in pulse width."""
    broad: dict[tuple, list[_Hit]] = defaultdict(list)
    on = tone = pulse = 0
    for hit in hits:
        r = 7 * hit.voice
        ad, sr = hit.envelope
        hit.end = min(hit.stop, hit.off + round(RELEASE[sr & 15] * speed))
        broad[ad, sr].append(hit)
        control = states[hit.start : hit.end, r + 4]
        on += len(control)
        tone += int((control & 0xF0 > 0).sum())
        pulse += int((control & 0x40 > 0).sum())
    rows = set(grid)
    split = []
    for alike in broad.values():
        for wave, group in _wave_parts(alike, states, 10000 / on):
            for bends, notes in _pitch_parts(
                _tones(group, states, tuning, grid), 10000 / max(1, tone)
            ):
                ways = [("", notes)]
                if any((states[h.start : h.end, 7 * h.voice + 4] & 0x40).any() for h in notes):
                    ways = _widths(notes, states, rows, 10000 / pulse).parts
                for width, some in ways:
                    for gate, few in _gate_parts(some, states, 10000 / on):
                        split.append((few, wave, width, bends, gate))
    lines, used = [], Counter()
    for group, wave, width, bends, gate in sorted(split, key=lambda item: -len(item[0])):
        kind, words = _describe(group[0].envelope, wave, width, bends, gate)
        used[kind] += 1
        name = f"{kind}{used[kind]}"
        for hit in group:
            hit.instrument = name
        lines.append(f"ins {name} {words}")
    return lines


def _majority(rows: list[list], count: int) -> tuple[list, float]:
    """Most common value in each column, and how often a cell has it."""
    out, hit, total = [], 0, 0
    for j in range(count):
        cells = Counter(row[j] for row in rows if j < len(row))
        if not cells:
            break
        value, n = cells.most_common(1)[0]
        out.append(value)
        hit, total = hit + n, total + sum(cells.values())
    return out, hit / max(1, total)


Step = tuple[int, int, bool]  # place of a value, ticks, and if they are a ramp to it


def _walk(line: np.ndarray, near: float, least: int) -> list[Step]:
    """Values and ramps of `least` ticks or more that are at most `near` away from this line."""
    out: list[Step] = [(0, 1, False)]
    at = 0
    while at + 1 < len(line):
        ticks = 1
        while at + ticks + 1 < len(line):
            rise = (line[at + ticks + 1] - line[at]) / (ticks + 1)
            miss = line[at : at + ticks + 2] - line[at] - rise * np.arange(ticks + 2)
            if np.abs(miss).max() > near:
                break
            ticks += 1
        if abs(line[at + ticks] - line[at]) <= near / 2:
            out.append((at, ticks, False))  # it stays
            line = np.concatenate([line[: at + ticks], [line[at]], line[at + ticks + 1 :]])
            at += ticks
        elif ticks >= least:
            at += ticks
            out.append((at, ticks, True))
        else:
            at += 1
            out.append((at, 1, False))
    return out


def _words(values: list, steps: list[Step]) -> list[str]:
    """`values` are text. Equal ones that follow each other are one."""
    out: list[tuple[str, int]] = []
    for at, ticks, ramp in steps:
        value = values[at]
        if ramp:
            out.append(("/" + value, ticks))
        elif out and out[-1][0] == value:
            out[-1] = value, out[-1][1] + ticks
        else:
            out.append((value, ticks))
    return [f"{value}:{n}" if n > 1 or value[0] == "/" else value for value, n in out]


def _table(values: list, steps: Callable[[list], list[Step]], text: Callable, near: int = 0) -> str:
    """The shortest table with these values, which stays on the last one or repeats."""
    names = [text(value) for value in values]
    plain = _words(names, steps(values))
    if plain[-1][0] != "/":
        plain[-1] = plain[-1].partition(":")[0]  # the last one stays
    choices = [" ".join(plain)]
    # the last ticks of a long note can leave the pattern
    ends = (len(values) - k for k in (0, 1, 2, 4, 8) if 12 * k < len(values))
    if found := next(filter(None, (_loop(values[:end], near) for end in ends)), None):
        start, size = found
        before, again = values[:start], values[start : start + size]
        turn = steps([*again, again[0]])
        if len(turn) > 2 and turn[1][2] and turn[-1][2]:  # it ends where its first ramp begins
            head = _words(names, steps([*before, again[0]])) if before else [names[start]]
            tail = _words([*names[start : start + size], names[start]], turn[1:])
        else:
            head = _words(names, steps(before)) if before else []
            tail = _words(names[start:], steps(again))
        choices.append(" ".join([*head, "loop", *tail]))
    return min(choices, key=len)


def _numbers(values: list[int], near: int) -> str:
    """Pulse widths or cutoffs as a table."""
    return _table(
        values, lambda part: _walk(np.array(part, float), near, 3), lambda x: f"{x:03x}", near
    )


def _loop(values: list, near: int = 0) -> tuple[int, int] | None:
    """Start and length of a pattern that repeats to the end, at least twice."""
    n, best = len(values), None
    line = np.array(values) if near else None
    for size in range(2, n // 2 + 1):
        if line is not None:
            wrong = np.nonzero(np.abs(line[size:] - line[:-size]) > near)[0]
            start = int(wrong[-1]) + 1 if len(wrong) else 0
        else:
            start = n - size
            while start and values[start - 1] == values[start - 1 + size]:
                start -= 1
        if n - start >= 2 * size + 1 and (best is None or start + size < sum(best)):
            best = start, size
    if best and all(value == values[best[0]] for value in values[best[0] :]):
        return None
    return best


FIXED = 1e6  # added to the cents of a pitch that is the same for every note


def _steps(values: list[str]) -> str:
    """Values of `wave` as a table, with a loop if they repeat."""
    return _table(values, lambda part: [(n, 1, False) for n in range(len(part))], str)


def _bends(values: list[float]) -> str:
    """Pitches in cents as a table."""
    return _table(values, _slides, _bend_word, NEAR_PITCH)


def _bend_word(cents: float) -> str:
    if cents >= FIXED / 2:
        return f"={_register(cents - FIXED):04x}"
    near = round(cents / 100) * 100
    return f"{(near if abs(cents - near) <= NEAR_PITCH else round(cents)) / 100 + 0.0:+g}"


def _register(cents: float) -> int:
    """The frequency register of a pitch, in cents above MIDI note 0."""
    return min(65535, round(440 * 2 ** ((cents / 100 - 69) / 12) * 2**24 / sound.PAL))


def _slides(values: list[float]) -> list[Step]:
    """Steps of a table of pitches. A ramp of fixed ones is even in the register."""
    out: list[Step] = []
    at = 0
    while at < len(values):
        fixed, stop = values[at] >= FIXED / 2, at + 1
        while stop < len(values) and (values[stop] >= FIXED / 2) == fixed:
            stop += 1
        line = np.array(values[at:stop])
        near: float = NEAR_PITCH
        if fixed:
            line = np.array([_register(x - FIXED) for x in line], float)
            near = max(1.0, 0.0018 * float(line.min()))
        out += [(at + n, ticks, ramp) for n, ticks, ramp in _walk(line, near, 4)]
        at = stop
    return out


def _describe(
    envelope: tuple[int, int], control: list[int], width: str, bends: str, gate: str
) -> tuple[str, str]:
    """A name for the kind of instrument, and its options."""
    option, _, rest = gate.partition(" ")
    if option == "gateoff":  # the last waveform stays, but a table can go on without its gate
        ticks, _, restart = rest.partition(" ")
        size = int(ticks)
        after = [value & 0xFE for value in control[size:]]
        if any(value != control[size - 1] & 0xFE for value in after):
            control, gate = [*control[:size], *after], restart
    noise = sum(value & 0x80 > 0 for value in control[:8])
    wave = max(control, key=control.count)
    kind = {0x80: "noise", 0x40: "pulse", 0x20: "saw"}.get(wave & 0xF0, "tri")
    if wave & 0xF0 not in (0x80, 0x40, 0x20, 0x10):
        kind = "pulse" if wave & 0x40 else "tri"
    drum = noise > 2 or control[0] & 0x80 and wave & 0x80
    words = [kind]
    if any(value & 0x40 for value in control):
        kind = "pulse"
        words = [f"pulse {width or '800'}"]
    waves = _steps([f"{value:02x}" for value in control])
    if waves != f"{tune.WAVES[kind]:x}":
        words = words if kind == "pulse" else []  # the table says it
        words.append(f"wave {waves}")
    words.append(f"adsr {envelope[0]:02x} {envelope[1]:02x}")
    return "drum" if drum else kind, " ".join([*words, *gate.split(), *bends.split()])


Gate = tuple[int, int, tuple[int, int]]  # `gateoff` or 0, and `hr` with its envelope


def _gate_parts(group: list[_Hit], states: np.ndarray, tick: float) -> list[tuple[str, list[_Hit]]]:
    """The notes by how they end: `gateoff` and `hr`."""
    choices: dict[int, set[Gate]] = {}
    for n, hit in enumerate(group):
        size = hit.stop - hit.start
        if hit.stop == len(states):  # we did not hear how it ends
            choices[n] = set()
            continue
        shut = states[hit.off : hit.stop, 7 * hit.voice + 5 : 7 * hit.voice + 7]
        other = (shut != hit.envelope).any(1)
        own = np.nonzero(~other)[0]
        ticks = len(shut) - (int(own[-1]) + 1 if len(own) else 0)  # with another envelope
        restart = tuple(shut[-1].tolist()) if ticks else (0, 0)
        length = hit.off - hit.start
        if ticks == len(shut) and 0 < ticks <= 15:
            choices[n] = {(0, ticks, restart)}
        elif ticks:
            choices[n] = {(length, min(ticks, 15), restart)}
        else:
            choices[n] = {(length if size - length > 1 else 0, 0, (0, 0))}
            if 0 < size - length <= 15:
                choices[n].add((0, size - length, hit.envelope))

    def miss(hit: _Hit, gate: Gate) -> int:
        """Ticks with another gate or envelope."""
        length, ticks, restart = gate
        size, r = hit.stop - hit.start, 7 * hit.voice
        j = np.arange(size)
        cut = (j > 0) & (j >= size - ticks)
        shut = cut | (j == size - 1) | (j >= length if length else False)
        real = states[hit.start : hit.stop, r + 4 : r + 7]
        wrong = (real[:, 0] & 1 > 0) == shut
        ours = np.where(cut[:, None], restart, hit.envelope)
        wrong |= (real[:, 1:] != ours).any(1) & (j > hit.late)
        # a gate that stays open too long is heard until the next note
        long = not shut[min(hit.off - hit.start, size - 1)]
        return int(wrong[: size if long else hit.end + 2 - hit.start].sum())

    left = {n for n, some in choices.items() if some}
    parts: list[tuple[Gate, list[int]]] = []
    while left:
        votes = Counter(gate for n in left for gate in choices[n])
        gate = max(votes, key=lambda gate: (votes[gate], gate[1]))
        parts.append((gate, [n for n in left if gate in choices[n]]))
        left -= set(parts[-1][1])
    if not parts:
        parts = [((0, 0, (0, 0)), [])]
    for part in reversed(list(parts)):
        others = [x for x in parts if x is not part]
        if not others:
            break
        best = {n: min(others, key=lambda x: miss(group[n], x[0])) for n in part[1]}
        more = sum(miss(group[n], x[0]) - miss(group[n], part[0]) for n, x in best.items())
        if more * tick < 25:  # not worth an instrument of its own
            parts = others
            for n, x in best.items():
                x[1].append(n)
    for n, some in choices.items():
        if not some:
            min(parts, key=lambda x: miss(group[n], x[0]))[1].append(n)
    out = []
    for (length, ticks, (ad, sr)), some in parts:
        words = (f"gateoff {length} " if length else "") + f"hr {ticks}"
        words += f" {ad:02x} {sr:02x}" if ticks and (ad or sr) else ""
        out.append((words, [group[n] for n in sorted(some)]))
    return out


SEMITONE = 2 ** (1 / 12) - 1


@dataclass(frozen=True)
class _Vib:
    period: int
    depth: float  # semitones, or 0
    step: int  # of the register in each tick, or 0
    after: int
    rise: int = 1

    def words(self) -> str:
        size = f"{self.depth:.2g}" if self.depth else f"={self.step:x}"
        return f"vib {self.period} {size} after {self.after}" + (
            f" rise {self.rise}" if self.depth else ""
        )

    def bend(self, line: np.ndarray, turn: int) -> np.ndarray:
        """How far it moves the register in each tick of a note with these registers.

        `turn`: ticks from the start of the note until the player looks after its depth, which it
        does every third tick."""
        ticks = np.maximum(np.arange(len(line)) - self.after, 0)
        phase = ticks % self.period
        up, down = self.period // 4, self.period // 2
        if self.step:
            way = np.where(phase <= up, phase, np.where(phase <= up + down, 2 * up - phase, 0))
            return self.step * np.where(phase > up + down, phase - self.period, way)
        table = np.array(tune.triangle(self.period)) / 255
        size = table[phase] * np.where(2 * phase < self.period, 1, -1)
        last = np.maximum(ticks - (np.arange(len(line)) - turn) % 3, 0)
        return size * np.minimum(last / self.rise, 1) * self.depth * line * SEMITONE


@dataclass
class _Tone:
    """The pitch of a note, tick by tick."""

    hit: _Hit
    line: np.ndarray  # frequency register, without a glide
    note: np.ndarray  # the written pitch, in cents
    heard: np.ndarray
    before: int  # the register in the tick before the note, or 0
    turn: int  # see `_Vib.bend`

    def cents(self, vib: _Vib | None) -> np.ndarray:
        """Above MIDI note 0, without the vibrato."""
        return _cents(self.line - vib.bend(self.line, self.turn) if vib else self.line)

    def glided(self, glide: int, now: bool) -> np.ndarray:
        """The registers without this glide."""
        target = np.array([_register(x) for x in self.note.tolist()])
        out, left, was = self.line.copy(), 0, self.before
        for j, q in enumerate(target.tolist()):
            if was and (j == 0 or q != target[j - 1]):
                left = q - was
            if (j or now) and left:
                left -= left >> glide or 1
            out[j] += left
            was = q - left
        return out

    def settle(self, glide: int, now: bool) -> None:
        """Take this glide out. A short note can end before it reaches its pitch, so that the one
        written for it is too near to the note before."""
        choices = []
        for more in (0,) if self.hit.ties else (0, 1, -1, 2, -2):
            tone = replace(self, note=self.note + 100 * more)
            line = tone.glided(glide, now)
            away = np.abs(_cents(line) - tone.note)[not now :]
            choices.append((round(float(away.mean()) if len(away) else 0.0), abs(more), more, line))
        _, _, more, self.line = min(choices, key=lambda choice: choice[:2])
        self.note = self.note + 100 * more
        self.hit.base += more


def _cents(line: np.ndarray) -> np.ndarray:
    return 6900 + 1200 * np.log2(np.maximum(line, 1) * sound.PAL / 2**24 / 440)


@dataclass
class _Bends:
    """A pitch table with its vibrato, and the notes that have it."""

    vibs: list[_Vib | None]  # all that fit so far
    fixed: np.ndarray  # cents of the register, or nan
    moving: np.ndarray  # cents above the note, or nan
    notes: list[_Tone]
    words: str = ""
    table: np.ndarray = field(default_factory=lambda: np.zeros(0))

    def fits(self, tone: _Tone) -> bool:
        """If the note has this table. It then belongs to it."""
        vibs, found = [], []
        for vib in self.vibs:
            cents, size = tone.cents(vib), len(tone.line)
            a = np.abs(self.fixed[:size] - cents) <= NEAR_PITCH
            b = np.abs(self.moving[:size] - (cents - tone.note)) <= NEAR_PITCH
            new = np.isnan(self.fixed[:size]) & np.isnan(self.moving[:size])
            if (~(a | b | new) & tone.heard).sum() <= 0.03 * size:
                vibs.append(vib)
                found.append((cents, a, b, new))
        if not vibs:
            return False
        self.vibs = vibs
        cents, a, b, new = found[0]
        size = len(tone.line)
        self.fixed[:size][b & ~a & tone.heard] = np.nan
        self.moving[:size][a & ~b & tone.heard] = np.nan
        fill = new & tone.heard
        self.fixed[:size][fill] = cents[fill]
        self.moving[:size][fill] = (cents - tone.note)[fill]
        self.notes.append(tone)
        return True

    def write(self) -> None:
        """Set the words, and what they play."""
        values, last = [], 0.0
        lowest = min(float(tone.note.min()) for tone in self.notes)
        highest = max(float(tone.note.max()) for tone in self.notes)
        for a, b in zip(self.fixed.tolist(), self.moving.tolist(), strict=True):
            between = math.isnan(b) or abs(b - 100 * round(b / 100)) > NEAR_PITCH
            far = math.isnan(b) or between and (abs(b) > 250 or last > FIXED / 2)
            far |= lowest + b < 100 * NOTES[0] or highest + b > 100 * NOTES[-1]
            if math.isnan(a) and math.isnan(b):
                values.append(last)
                continue
            last = a + FIXED if far and not math.isnan(a) else b
            values.append(last)
        known = np.nonzero(~(np.isnan(self.fixed) & np.isnan(self.moving)))[0]
        values = [values[known[0]]] * int(known[0]) + values[known[0] : known[-1] + 1]
        text = _bends(values)
        played = tune._table("pitch", text.split())
        row = np.array([played[j] for j in range(len(self.fixed))], float)
        registers = np.maximum(row - tune.FIXED, 1)
        self.table = np.where(row >= tune.FIXED, FIXED + _cents(registers), row * 100 / 256)
        vib = self.vibs[0]
        self.words = " ".join(
            ([] if text == "+0" else [f"pitch {text}"]) + ([vib.words()] if vib else [])
        )

    def wrong(self, tone: _Tone) -> int:
        """Ticks with another pitch. One that sounds like another note counts `WRONG_NOTE` times."""
        size = len(tone.line)
        table = self.table[np.minimum(np.arange(size), len(self.table) - 1)]
        cents = tone.cents(self.vibs[0])
        real = np.where(table >= FIXED / 2, cents + FIXED, cents - tone.note)
        off = np.abs(real - table)[tone.heard]
        return int((off > 5).sum() + (WRONG_NOTE - 1) * (off > 50).sum())


def _vibratos(tone: _Tone) -> list[_Vib | None]:
    """The swing of a note: with the same steps, or with the same depth, for every pitch."""
    line = tone.line
    way = np.diff(line)
    runs: list[list[int]] = []  # step, first tick, ticks
    for j, step in enumerate(way.tolist()):
        if runs and abs(runs[-1][0] - step) <= abs(step) // 40:
            runs[-1][2] += 1
        else:
            runs.append([step, j + 1, 1])
    for n in range(len(runs) - 2):
        (a, first, _), (b, _, half), (c, _, _) = runs[n : n + 3]
        if not (0 < a < 0.03 * line[first]) or abs(a + b) > a // 40 or abs(a - c) > a // 40:
            continue
        if half < 2:
            continue
        shapes = [_Vib(2 * half, 0, a, first - 1)]
        depth = float(f"{a * (half / 2) / (float(line[first - 1]) * SEMITONE):.2g}")
        if depth >= 0.005:
            shapes.append(_Vib(2 * half, depth, 0, first - 1))
        return shapes
    return [_swell(tone)]


def _swell(tone: _Tone) -> _Vib | None:
    """A vibrato that grows, from the places where the pitch crosses its middle upwards."""
    size = len(tone.line)
    if size < 16 or not tone.heard[size // 2 :].all():
        return None
    cents = tone.cents(None)
    late = cents[size // 2 :]
    depth = float(np.ptp(late)) / 2
    if not 2 < depth < 100:
        return None
    swing = cents - (float(late.max()) + float(late.min())) / 2
    at = np.nonzero((swing[:-1] <= 0) & (swing[1:] > 0) & (np.arange(size - 1) > size // 3))[0]
    if len(at) < 2:
        return None
    rises = swing[at + 1] - swing[at]
    zero = at - swing[at] / rises
    period = round(float((zero[-1] - zero[0]) / (len(zero) - 1)))
    if not 3 <= period <= 60 or np.abs(np.diff(zero) - period).max() > 1:
        return None
    phase = round(float(np.median((zero - zero[-1] + period / 2) % period - period / 2 + zero[-1])))
    best: tuple[float, _Vib | None] = (NEAR_PITCH, None)
    first = np.nonzero(np.abs(swing) > max(1.5, depth / 8))[0]
    begins = int(first[0]) if len(first) else 0
    for after in range(phase % period, min(size, begins + period), period):
        for rise in (1, *range(4, min(80, size), 2)):
            full = np.minimum(np.arange(size)[size // 2 :] - after, rise).max() / rise
            if full <= 0:
                break
            vib = _Vib(period, float(f"{depth / full / 100:.2g}"), 0, after, rise)
            left = tone.cents(vib) - tone.note
            off = np.abs(left[begins:] - np.median(left[begins:]))
            far = float(np.mean(off)) + 0.01 * (rise > 1)
            if far < best[0] and np.mean(off > NEAR_PITCH) < 0.15:
                best = far, vib
    return best[1]


def _glide(tones: list[_Tone]) -> tuple[int, bool] | None:
    """`glide` of these notes: how fast they go from the pitch before to their own."""
    far = [
        tone
        for tone in tones
        if tone.before
        and tone.heard[:8].all()
        and len(tone.line) >= 8
        and 40 < abs(float(_cents(np.array([tone.before]))[0]) - tone.note[0]) < 3000
    ]
    if not far:
        return None
    # what the notes seem to have needs less proof
    seen = Counter(tone.hit.glide for tone in tones if tone.hit.glide)
    usual = seen.most_common(1)[0][0] if seen else 0
    best: tuple[float, tuple[int, bool] | None] = (0.4 if usual else 0.7, None)
    for glide in (usual,) if usual else range(1, 8):
        for now in (False, True):
            good = []
            for tone in far:
                left = _cents(tone.glided(glide, now))[1:8] - tone.note[1:8]
                moved = np.ptp(_cents(tone.line)[not now : 8]) > 20
                good.append(np.ptp(left) < 12 and moved)
            if np.mean(good) > best[0]:
                best = float(np.mean(good)), (glide, now)
    return best[1]


def _tones(group: list[_Hit], states: np.ndarray, tuning: float, grid: list[int]) -> list[_Tone]:
    out = []
    for hit in group:
        r, size = 7 * hit.voice, hit.end - hit.start
        part = states[hit.start : hit.end]
        note = np.full(size, 100.0 * hit.base + tuning)
        heard = part[:, r + 4] & 0xF0 > 0
        for row, pitch in hit.ties:
            at = max(0, grid[hit.row + row] - hit.start)
            note[at:] = 100.0 * pitch + tuning
            if row in hit.slides:
                end = hit.row + row + hit.slides[row]
                heard[at : grid[end] - hit.start if end < len(grid) else size] = False
        line = part[:, r] | part[:, r + 1] << 8
        q = states[hit.start - 1] if hit.start else np.zeros(25, np.int64)
        before = int(q[r] | q[r + 1] << 8) if q[r + 4] & 0xF0 else 0
        turn = (hit.voice - hit.start + grid[0]) % 3
        out.append(_Tone(hit, line, note, heard, before, turn))
    return out


def _pitch_parts(tones: list[_Tone], tick: float) -> list[tuple[str, list[_Hit]]]:
    """The notes by the words of their pitch table and vibrato. The longest note comes first, and
    shorter ones that go the same way join it."""
    found: list[_Bends] = []
    glides = ""
    if glide := _glide(tones):
        glides = f" glide {glide[0]}" + " now" * glide[1]
        for tone in tones:
            tone.settle(*glide)
    for tone in sorted(tones, key=lambda tone: -len(tone.line)):
        if any(bends.fits(tone) for bends in found):
            continue
        vibs = _vibratos(tone)
        cents = np.where(tone.heard, tone.cents(vibs[0]), np.nan)
        found.append(_Bends(vibs, cents, cents - tone.note, [tone]))
    quiet = [bends for bends in found if not any(tone.heard.any() for tone in bends.notes)]
    found = [bends for bends in found if not any(bends is x for x in quiet)]
    if not found:
        return [("", [tone.hit for tone in tones])]
    for bends in found:
        bends.write()
    left = sorted(found, key=lambda bends: sum(len(tone.line) for tone in bends.notes))
    for bends in list(left):
        others = [x for x in left if x is not bends]
        if not others:
            break
        best = [min(others, key=lambda x: x.wrong(tone)) for tone in bends.notes]
        more = sum(
            x.wrong(tone) - bends.wrong(tone) for x, tone in zip(best, bends.notes, strict=True)
        )
        if more * tick < len(bends.words) + 30:  # not worth an instrument of its own
            left = others
            for x, tone in zip(best, bends.notes, strict=True):
                x.notes.append(tone)
    left[-1].notes += [tone for bends in quiet for tone in bends.notes]
    return [(bends.words + glides, [tone.hit for tone in bends.notes]) for bends in left]


def _wave_parts(
    group: list[_Hit], states: np.ndarray, tick: float
) -> list[tuple[list[int], list[_Hit]]]:
    """The notes by what they do in the control register, apart from the end of the gate."""
    pieces = []
    for hit in group:
        pieces.append(states[hit.start : hit.end, 7 * hit.voice + 4] | 1)
    which, tables = _alike_pieces(pieces, 0, 0)
    mine = [[n for n, x in enumerate(which) if x == k] for k in range(len(tables))]
    made = [np.array(table) for table in tables]

    def miss(n: int, k: int) -> int:
        at = np.minimum(np.arange(len(pieces[n])), len(made[k]) - 1)
        return WRONG_WAVE * int((made[k][at] != pieces[n]).sum())

    left = set(range(len(tables)))
    for k in sorted(left, key=lambda k: sum(len(pieces[n]) for n in mine[k])):
        if len(left) == 1:
            break
        best = {n: min(left - {k}, key=lambda m: miss(n, m)) for n in mine[k]}
        if sum(miss(n, m) for n, m in best.items()) * tick < 40:
            left.remove(k)
            for n, m in best.items():
                mine[m].append(n)
    return [(tables[k], [group[n] for n in mine[k]]) for k in sorted(left)]


def _width_line(states: np.ndarray, voice: int) -> np.ndarray:
    return states[:, 7 * voice + 2] | (states[:, 7 * voice + 3] & 15) << 8


@dataclass
class _Widths:
    """One way to write the pulse widths of some notes."""

    parts: list[tuple[str, list[_Hit]]]  # `400 /700:20`, and the notes that have it
    wrong: int  # ticks

    def price(self, tick: float) -> float:
        """In characters. A wrong tick costs `tick`, another instrument about 30."""
        return self.wrong * tick + sum(len(words) + 30 for words, _ in self.parts)


def _widths(group: list[_Hit], states: np.ndarray, rows: set[int], tick: float) -> _Widths:
    """The cheapest way: tables that start again with each note, or a sweep that goes on."""
    group = sorted(group, key=lambda hit: (hit.start, -hit.voice))
    real = [_width_line(states, hit.voice)[hit.start : hit.stop] for hit in group]
    heard = [states[hit.start : hit.stop, 7 * hit.voice + 4] & 0x40 > 0 for hit in group]
    for hit, on in zip(group, heard, strict=True):
        on[hit.end - hit.start :] = False
    before = np.diff(_width_line(states, group[0].voice)[: group[0].start])
    moved = before[(before != 0) & (np.abs(before) <= 0x100)]
    falling = len(moved) > 0 and moved[-1] < 0
    choices = []
    for skip in (False, True):
        moves = []  # how often the width has moved in each tick
        for hit in group:
            ticks = range(hit.start, hit.stop)
            moves.append(np.cumsum([t > hit.start and not (skip and t in rows) for t in ticks]))
        for lag in range(3):
            choices.append(_width_tables(group, real, heard, moves, lag, tick))
            if skip:
                choices[-1].parts = [(f"{w} skip row", hits) for w, hits in choices[-1].parts]
        choices += _width_sweeps(group, real, heard, rows, skip, falling)
    return min(choices, key=lambda way: way.price(tick))


def _width_tables(
    group: list[_Hit],
    real: list[np.ndarray],
    heard: list[np.ndarray],
    moves: list[np.ndarray],
    lag: int,
    tick: float,
) -> _Widths:
    """Notes that begin alike have the same table. In the first `lag` ticks they can differ."""
    pieces = []
    for line, on, move in zip(real, heard, moves, strict=True):
        piece = np.full(int(move[-1]) + 1, -1)
        piece[move[on]] = line[on]
        pieces.append(piece)
    which, tables = _alike_pieces(pieces, lag, NEAR_WIDTH)
    texts = [_numbers(table, NEAR_WIDTH) for table in tables]
    longest = max(map(len, pieces))
    made = []
    for text in texts:
        played = tune._table("pulse", text.split(), 0xFFF)
        made.append(np.array([played[j] for j in range(longest)]))

    def miss(n: int, k: int) -> int:
        off = np.abs(made[k][moves[n]] - real[n])[heard[n]]
        return int((off > 2 * NEAR_WIDTH).sum() + (WRONG_WIDTH - 1) * (off > FAR_WIDTH).sum())

    left = set(range(len(texts)))
    mine = [[n for n, x in enumerate(which) if x == k] for k in range(len(texts))]
    for k in sorted(left, key=lambda k: sum(len(pieces[n]) for n in mine[k])):
        if len(left) == 1:
            break
        best = {n: min(left - {k}, key=lambda m: miss(n, m)) for n in mine[k]}
        more = sum(miss(n, m) - miss(n, k) for n, m in best.items())
        if more * tick < len(texts[k]) + 30:  # not worth a table of its own
            left.remove(k)
            for n, m in best.items():
                mine[m].append(n)
    parts = [(texts[k], [group[n] for n in sorted(mine[k])]) for k in sorted(left)]
    return _Widths(parts, sum(miss(n, k) for k in left for n in mine[k]))


def _alike_pieces(
    pieces: list[np.ndarray], lag: int, near: int
) -> tuple[list[int], list[list[int]]]:
    """Pieces that are the beginning of a longer one are the same. -1: any value will do.

    Returns the number of the table of each piece, and the tables."""
    which = [-1] * len(pieces)
    tables: list[np.ndarray] = []
    for n in sorted(range(len(pieces)), key=lambda n: -len(pieces[n])):
        piece = pieces[n]
        for k, table in enumerate(tables):
            part = table[: len(piece)]
            both = (part >= 0) & (piece >= 0)
            both[:lag] = False
            if not both.any() or np.abs(part - piece)[both].max() <= near:
                which[n] = k
                part[part < 0] = piece[part < 0]
                break
        else:
            which[n] = len(tables)
            tables.append(piece.copy())
    out = []
    for k, table in enumerate(tables):
        for j in range(min(lag, len(table))):
            here = [pieces[n][j] for n, x in enumerate(which) if x == k and len(pieces[n]) > j]
            table[j] = Counter(int(x) for x in here).most_common(1)[0][0]
        known = np.nonzero(table >= 0)[0]
        if not len(known):
            out.append([0x800])
            continue
        filled = np.maximum.accumulate(np.where(table >= 0, np.arange(len(table)), 0))
        filled = np.maximum(filled, known[0])
        out.append(table[filled][: known[-1] + 1].tolist())
    return which, out


def _width_sweeps(
    group: list[_Hit],
    real: list[np.ndarray],
    heard: list[np.ndarray],
    rows: set[int],
    skip: bool,
    falling: bool,
) -> list[_Widths]:
    """Sweeps between two limits that go on from note to note."""
    steps: Counter = Counter()
    peaks: dict[bool, Counter] = {True: Counter(), False: Counter()}
    still = 0
    for hit, line in zip(group, real, strict=True):
        before = 0
        for j, way in enumerate(np.diff(line).tolist(), 1):
            if way:
                steps[abs(way)] += 1
                if before and (way > 0) != (before > 0):
                    peaks[before > 0][int(line[j - 1])] += 1
                before = way
            else:
                still += not (skip and hit.start + j in rows)
    if not steps:
        return []
    step = steps.most_common(1)[0][0]
    if step > 0x100:
        return []
    every = max(1, round(1 + still / sum(steps.values())))
    low, high = min(int(x.min()) for x in real), max(int(x.max()) for x in real)
    tops = {min(peaks[True]), peaks[True].most_common(1)[0][0]} if peaks[True] else {high}
    ends = {max(peaks[False]), peaks[False].most_common(1)[0][0]} if peaks[False] else {low}
    spans = [(hit.start, hit.stop, hit.voice) for hit in group]
    first = np.nonzero(np.diff(real[0]))[0]
    # Up at first. Down if the sweep of the note before in this voice went down
    down = len(first) and real[0][first[0] + 1] < real[0][0] and falling
    out = []
    for top in tops:
        for end in ends:
            if end >= top or not step - 1 <= end or top > 0x1000 - step:
                continue
            start = int(real[0][0])
            words = f"{end:03x}-{top:03x} step {step:x}" + (f" every {every}" if every > 1 else "")
            words += f" start {start:03x}" + (" skip row" if skip else "")
            try:
                options = tune._options(["pulse", *words.split(), "adsr", "0", "0"])
                ins = tune._parse_instrument("x", options)
            except ValueError:  # a step that can go past the ends
                continue
            if down:  # upside down
                sweep = tune.Sweep(0x1000 - top, 0x1000 - end, step, every, 0x1000 - start)
                ins = replace(ins, width=sweep)
            notes = [(a, b, tune.Note(voice, 0, 1, 60, ins)) for a, b, voice in spans]
            made = tune._widths(notes, rows)
            wrong = 0
            for (a, b, voice), line, on in zip(spans, real, heard, strict=True):
                ours = np.array([made[t, voice] for t in range(a, b)])
                ours = 0x1000 - ours if down else ours
                off = np.abs(ours - line)[on]
                wrong += int((off > 2 * NEAR_WIDTH).sum())
                wrong += int((WRONG_WIDTH - 1) * (off > FAR_WIDTH).sum())
            out.append(_Widths([(words, group)], wrong))
    return out


def _cutoff(states: np.ndarray) -> np.ndarray:
    return states[:, 21] & 7 | (states[:, 22] & 255) << 3


def _routed(hit: _Hit, states: np.ndarray) -> bool:
    return bool(states[min(hit.start + 1, hit.stop - 1), 23] >> hit.voice & 1)


@dataclass
class _Moves:
    """One way to write the filter: programs of the cutoff, and where each starts."""

    lines: list[str]  # `low 400 /200:20 res f`, one for each program
    starts: list[tuple[int, int]]  # tick, and number of the program or -1
    wrong: float  # share of the ticks in which the filter is heard
    chars: int


def _typed(cutoff: np.ndarray, mode: np.ndarray) -> np.ndarray:
    """Cutoff and type in one number: above the 11 bits of the cutoff, one bit for each type.

    So no ramp goes through two types. Without a type (nothing is heard) it is the one before."""
    kind = mode >> 4 & 7
    known = np.nonzero(kind)[0]
    if len(known):
        last = np.searchsorted(known, np.arange(len(kind)), "right") - 1
        kind = kind[known[np.maximum(last, 0)]]
    return cutoff + (1 << kind + 11)


def _with_types(values: list[int]) -> str:
    """A cutoff table with types, from numbers as `_typed` makes them."""
    out: list[str] = []
    now = ""
    for word in _numbers(values, NEAR_CUTOFF).split():
        if word == "loop":
            out.append(word)
            continue
        value, _, ticks = word.removeprefix("/").partition(":")
        bit, cutoff = divmod(int(value, 16), 1 << 11)
        kind = bit.bit_length() - 1
        name = "+".join(name for name, mode in tune._MODES.items() if kind << 4 & mode)
        if name != now:
            # a filter starts with its type
            out.insert(len(out) if now else 0, name)
            now = name
        ramp = "/" if word[0] == "/" else ""
        out.append(f"{ramp}{cutoff:03x}" + (f":{ticks}" if ticks else ""))
    return " ".join(out)


def _programs(
    cutoff: np.ndarray, mode: np.ndarray, keys: list[str], cuts: list[int], lag: int
) -> tuple[list[str], list[int], np.ndarray]:
    """Text of the shortest set of programs, which one each piece plays, and what they play.

    A piece that is the beginning of a longer one is the same program. In its first `lag` ticks
    it can still have the end of the one before: many players write the filter a tick late."""
    ends = [*cuts[1:], len(cutoff)]
    pieces = [_typed(cutoff[a:b], mode[a:b]) for a, b in zip(cuts, ends, strict=True)]
    kept: list[int] = []
    which = [-1] * len(pieces)
    for n in sorted(range(len(pieces)), key=lambda n: -len(pieces[n])):
        if not keys[n]:
            continue  # not heard
        piece = pieces[n]
        for k, m in enumerate(kept):
            miss = np.abs(pieces[m][lag : len(piece)] - piece[lag:])
            if keys[m] == keys[n] and (not len(miss) or miss.max() <= NEAR_CUTOFF):
                which[n] = k
                break
        else:
            which[n] = len(kept)
            kept.append(n)
    lines, made = [], np.zeros(len(cutoff), np.int64)
    for k, m in enumerate(kept):
        values = pieces[m].tolist()
        for j in range(min(lag, len(values))):
            here = (pieces[n][j] for n, x in enumerate(which) if x == k and len(pieces[n]) > j)
            values[j] = int(Counter(here).most_common(1)[0][0])
        words = _with_types(values)
        lines.append(f"{words} {keys[m]}")
        played = tune._parse_filter("", words.split())
        ticks = range(len(pieces[m]))
        moves = _typed(*(np.array([x[j] for j in ticks]) for x in (played.cutoff, played.mode)))
        for n, x in enumerate(which):
            if x == k:
                made[cuts[n] : ends[n]] = moves[: len(pieces[n])]
    return lines, which, made


def _filters(
    hits: list[_Hit], states: np.ndarray, instruments: list[str], grid: list[int]
) -> tuple[list[str], list[tuple[int, str]]]:
    """Lines of filters and instruments, and the fourth column: row and filter, `` for none.

    The filter is a track of its own. It starts again with the notes of some voices, so each choice
    of voices is tried. If the notes of all filtered voices start it, the instruments get it.
    Otherwise the fourth column does. `grid`: the tick of each row."""
    size = len(states)
    route, kind = states[:, 23] & 7, states[:, 24] & 0x80 | states[:, 23] >> 4 & 15
    cutoff, mode = _cutoff(states), states[:, 24] & 0x70
    moving = _typed(cutoff, mode)
    heard = (route > 0) & (states[:, 24] & 0x70 > 0)
    if not heard.any():
        return instruments, []

    def key(a: int, b: int, voices: bool) -> str:
        on = heard[a:b]
        if np.mean(on) < 0.5:
            return ""
        common = Counter(zip(kind[a:b][on].tolist(), route[a:b][on].tolist(), strict=True))
        (shape, used), _ = common.most_common(1)[0]
        words = f"res {shape & 15:x}"
        if voices and used != 7:
            words += " voices " + " ".join(str(v + 1) for v in range(3) if used >> v & 1)
        return words + (" mute3" if shape & 0x80 else "")

    def way(cuts: list[int], routed: np.ndarray | None, per_start: float) -> _Moves:
        ends = [*cuts[1:], size]
        keys = [key(a, b, routed is None) for a, b in zip(cuts, ends, strict=True)]
        best = None
        for lag in range(3):
            lines, which, made = _programs(cutoff, mode, keys, cuts, lag)
            if routed is None:
                right = np.zeros(size, np.int64)
                for a, b, k in zip(cuts, ends, which, strict=True):
                    _, _, voices = lines[k].partition(" voices ") if k >= 0 else ("", "", "")
                    bits = sum(1 << int(v) - 1 for v in voices.split() if v.isdigit())
                    right[a:b] = (bits or 7) if k >= 0 else 0
            else:
                right = routed
            miss = (np.abs(made - moving) > 2 * NEAR_CUTOFF) | (right != route)
            chars = sum(len(line) + 20 for line in lines) + round(per_start * len(cuts))
            moves = _Moves(lines, list(zip(cuts, which, strict=True)), 0.0, chars)
            moves.wrong = float(np.mean(miss[heard]))
            if best is None or _price(moves) < _price(best):
                best = moves
        assert best
        return best

    wet = [hit for hit in hits if _routed(hit, states)]
    owners = {hit.start: hit for hit in sorted(wet, key=lambda hit: -hit.voice)}
    choices: list[tuple[float, _Moves, bool]] = []
    if owners:
        routed = np.zeros(size, np.int64)
        for hit in hits:
            routed[hit.start : hit.stop] |= (hit in wet) << hit.voice
        moves = way(sorted(owners), routed, 0)
        pairs = {(owners[at].instrument, k) for at, k in moves.starts}
        moves.chars += 30 * (len(pairs) - len({name for name, _ in pairs}))
        choices.append((_price(moves), moves, True))
    rows = {tick: row for row, tick in reversed(list(enumerate(grid)))}
    flips = np.nonzero(np.diff(heard.astype(int)))[0] + 1
    sides = {grid[max(0, int(np.searchsorted(grid, at, "right")) - 1)] for at in flips}
    tried = set()
    for voices in range(8):
        cuts = {hit.start for hit in wet if voices >> hit.voice & 1 and hit.start in rows}
        cuts = tuple(sorted({grid[0]} | sides | cuts))
        if cuts not in tried:
            tried.add(cuts)
            moves = way(list(cuts), None, 4)
            choices.append((_price(moves), moves, False))
    _, best, by_notes = min(choices, key=lambda choice: choice[0])
    if not best.lines:  # it is on for less than half of every piece
        return instruments, []
    if not by_notes:
        names, lines = _name_filters(best.lines)
        plays = [(rows[at], names[k] if k >= 0 else "") for at, k in best.starts]
        return lines + instruments, plays
    return _on_instruments(hits, wet, owners, best, instruments), []


def _price(moves: _Moves) -> float:
    """In characters."""
    return moves.chars + FILTER * moves.wrong


def _name_filters(programs: list[str]) -> tuple[list[str], list[str]]:
    names, used = [], Counter()
    for words in programs:
        kind = words.split()[0].split("+")[0]
        used[kind] += 1
        names.append(f"{kind}{used[kind]}")
    return names, [f"filter {name} {words}" for name, words in zip(names, programs, strict=True)]


def _on_instruments(
    hits: list[_Hit], wet: list[_Hit], owners: dict[int, _Hit], best: _Moves, instruments: list[str]
) -> list[str]:
    """An instrument with several filters becomes several instruments."""
    names, lines = _name_filters(best.lines)
    starts = dict(best.starts)
    chosen: dict[int, str] = {id(hit): "" for hit in hits}
    usual: dict[str, Counter] = defaultdict(Counter)
    for hit in wet:
        if owners[hit.start] is hit and starts[hit.start] >= 0:
            chosen[id(hit)] = names[starts[hit.start]]
            usual[hit.instrument][chosen[id(hit)]] += 1
    for hit in wet:  # behind a note of another voice that starts together with it
        if not chosen[id(hit)]:
            some = usual[hit.instrument] or Counter({names[0]: 1})
            chosen[id(hit)] = some.most_common(1)[0][0]
    for line in instruments:
        _, name, words = line.split(" ", 2)
        mine = [hit for hit in hits if hit.instrument == name]
        for n, (which, _) in enumerate(Counter(chosen[id(hit)] for hit in mine).most_common()):
            new = name + ("" if n == 0 else chr(96 + n) if n < 27 else f"x{n}")
            for hit in mine:
                if chosen[id(hit)] == which:
                    hit.instrument = new
            lines.append(f"ins {new} {words}" + (f" filter {which}" if which else ""))
    return lines


def _compact(lines: list[str]) -> list[str]:
    """The same instruments, shorter: the usual `hr` for all, and one made from another."""
    made = [line.split() for line in lines]
    every = [tune._options(words[2:]) for words in made if words[0] == "ins"]
    restarts = Counter(tuple(options.setdefault("hr", ["3"])) for options in every)
    usual = list(restarts.most_common(1)[0][0]) if restarts else ["3"]
    out = [f"hr {' '.join(usual)}"] if usual != ["3"] else []
    done: dict[str, tune.Options] = {}
    for line, words in zip(lines, made, strict=True):
        if words[0] != "ins":
            out.append(line)
            continue
        options = every[len(done)]
        choices = [(_write(options, {"hr": usual}), "")]
        for name, base in done.items():
            off = " filter none" if "filter" in base and "filter" not in options else ""
            base = {o: values for o, values in base.items() if o != "filter" or not off}
            text = _write(options, base)
            if set(base) <= set(options) and base.get("") == options.get(""):
                again = tune._over(base, tune._options(text.split()))
                choices += [(text + off, f"= {name} ")] if again == options else []
        text, start = min(choices, key=lambda choice: len(choice[0]) + 2 * len(choice[1]))
        out.append(f"ins {words[1]} {start}{text}".rstrip())
        done[words[1]] = options
    return out


def _write(options: tune.Options, known: tune.Options) -> str:
    """The options that are not `known`."""
    new = {option: values for option, values in options.items() if known.get(option) != values}
    if "vib" in new:
        new |= {option: options[option] for option in ("after", "rise") if option in options}
    order = ["", *(option for option in new if option)]
    return " ".join(
        word for option in order if option in new for word in (option, *new[option]) if word
    )


# 3. Notes to text -----------------------------------------------------------------------------


def _music(
    hits: list[_Hit], time: _Time, volumes: list[int], plays: list[tuple[int, str]], part: int = 4
) -> list[str]:
    """The bars, in sections of `part` bars. A section that comes again is a copy.

    Another tempo begins a new section."""
    bar, count = time.bar, len(volumes)
    cells = [[_cell_events(hits, voice, bar, n) for voice in range(3)] for n in range(count)]
    if plays:
        cells = [[*row, _filter_events(plays, bar, n)] for n, row in enumerate(cells)]
    out: list[str] = []
    seen: dict[tuple, tuple[str, int]] = {}  # bars -> section and its first volume
    own: dict[str, float] = {}  # sections that begin with a `tempo`, which their copies have too
    changes = [n for n in range(1, count) if time.tempo(n) != time.tempo(n - 1)]
    places = [
        n for a, b in zip([0, *changes], [*changes, count], strict=True) for n in range(a, b, part)
    ]
    for k, (n, end) in enumerate(zip(places, [*places[1:], count], strict=True)):
        block = cells[n:end]
        loud = volumes[n:end]
        tempo, was = time.tempo(n), time.tempo(max(0, n - 1))
        key = (tuple(tuple(map(tuple, row)) for row in block), tuple(v - loud[0] for v in loud))
        name = (chr(64 + k // 26) if k >= 26 else "") + chr(65 + k % 26)
        if key in seen:
            source, base = seen[key]
            if own.get(source, was) != tempo:
                out.append(f"tempo {tempo:.8g}")
            change = f" v{loud[0] - base:+d}" if loud[0] != base else ""
            out.append(f"{name} = {source}{change}")
            continue
        seen[key] = name, loud[0]
        if tempo != was:
            out.append(f"tempo {tempo:.8g}")
            own[name] = tempo
        out.append(f"{name}:")
        current = ["", "", "", ""]
        for row, volume in zip(block, loud, strict=True):
            texts = []
            for voice, events in enumerate(row):
                words = []
                for which, word in events:
                    if which and which != current[voice]:
                        words.append(f"@{which}")
                        current[voice] = which
                    words.append(word)
                texts.append(_shorten(words, bar, voice < 3))
            out.append(f"v{volume} | " + " | ".join(texts))
    return out


def _shorten(words: list[str], bar: int, together: bool = True) -> str:
    """`C4:3 D4:3 E4:3` -> `:3 C4 D4 E4`, if one length can stand for all."""
    if words in ([f".:{bar}"], [f">:{bar}"]):
        return words[0][0]
    if not together:
        return " ".join(words)
    lengths = Counter(word.split(":")[1] for word in words if word[0] != "@")
    for length, n in lengths.most_common(1):
        if n > 2:
            return " ".join([f":{length}"] + [word.removesuffix(f":{length}") for word in words])
    return " ".join(words)


def _cell_events(hits: list[_Hit], voice: int, bar: int, n: int) -> list[tuple[str, str]]:
    """(instrument, word) of one voice in one bar."""
    a, b = n * bar, (n + 1) * bar
    out: list[tuple[str, str]] = []
    row = a
    for hit in hits:
        if hit.voice != voice or hit.row >= b or hit.row + hit.rows <= a:
            continue
        points = [(0, hit.base)] + hit.ties + [(hit.rows, 0)]
        for (x, pitch), (y, _) in zip(points, points[1:], strict=False):
            start, stop = max(a, hit.row + x), min(b, hit.row + y)
            if start >= stop:
                continue
            if start > row:
                out.append(("", f".:{start - row}"))
            if hit.row + x < a:
                out.append(("", f">:{stop - start}"))
            else:
                tie = ("/" if x in hit.bends else "//" if x in hit.slides else "~") if x else ""
                size = stop - start
                if tie == "//":
                    size = min(size, hit.slides[x])
                out.append((hit.instrument, f"{tie}{tune.note_name(pitch)}:{size}"))
                if size < stop - start:
                    out.append(("", f">:{stop - start - size}"))
            row = stop
    if row < b:
        out.append(("", f".:{b - row}"))
    return out


def _filter_events(plays: list[tuple[int, str]], bar: int, n: int) -> list[tuple[str, str]]:
    """The fourth column in one bar."""
    a, b = n * bar, (n + 1) * bar
    out = []
    for (row, name), (stop, _) in zip(plays, [*plays[1:], (1 << 30, "")], strict=True):
        start, stop = max(a, row), min(b, stop)
        if start < stop:
            out.append(("", f"{(name if row >= a else '>') if name else '.'}:{stop - start}"))
    return out


def _match(
    made: tune.Tune, states: np.ndarray, first: int, hits: list[_Hit], total: int
) -> dict[str, float]:
    ours = made.registers()
    skip = max(0, -first)  # row 0 can lie just before the recording
    size = min(len(ours), len(states) - first)
    a, b = ours[skip:size], states[first + skip : first + size]
    good: dict[str, list[np.ndarray]] = defaultdict(list)
    for voice in range(3):
        x, y = a[:, 7 * voice : 7 * voice + 7], b[:, 7 * voice : 7 * voice + 7]
        on = y[:, 4] & 1 > 0
        p, q = _pitch(a, voice), _pitch(b, voice)
        good["pitch"].append((np.abs(p - q) < 0.5)[on])
        good["waveform"].append((x[:, 4] | 1 == y[:, 4] | 1)[on])
        good["envelope"].append((x[:, 5:] == y[:, 5:]).all(1)[on])
        pulse = on & (y[:, 4] & 0x40 > 0)
        wide = np.abs((x[:, 2] | x[:, 3] << 8) - (y[:, 2] | (y[:, 3] & 15) << 8)) <= 0x80
        good["pulse width"].append(wide[pulse])
    heard = (b[:, 23] & 7 > 0) & (b[:, 24] & 0x70 > 0)
    if heard.any():
        same = (a[:, 23] & 7 == b[:, 23] & 7) & (np.abs(_cutoff(a) - _cutoff(b)) <= 0x40)
        good["filter"].append(same[heard])
    ours_on = {(note.voice, made.at(note.row)) for note in made.notes}
    theirs = [(hit.voice, hit.start - first) for hit in hits if hit.start - first < size]
    near = [any((v, f + d) in ours_on for d in (-1, 0, 1)) for v, f in theirs]
    result = {"note starts": 100 * sum(near) / max(1, total - (len(hits) - len(theirs)))}
    for name, parts in good.items():
        joined = np.concatenate(parts)
        if len(joined):
            result[name] = 100 * float(np.mean(joined))
    return result
