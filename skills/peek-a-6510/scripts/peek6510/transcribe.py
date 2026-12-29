"""Any SID music as the text of `peek6510.tune`: tempo, notes and instruments.

It looks only at what reaches the SID, so it works with every player. The result is a reading,
not a copy: `Reading.match` says how much of the original its own registers reproduce.
Guide and limits: references/tune.md.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import sound, tune
from ._text import Text
from .sound import Log, SidRun, np
from .tune import Tune

HEAD = 32  # ticks of a note that go into the tables of its instrument
LONG = 96  # the same if they repeat
SWEEP = 600  # the same for the pulse width


@dataclass
class _Hit:
    """One attack of a voice, in tempo."""

    voice: int
    start: int
    stop: int  # the next attack
    off: int  # first tick without gate, or `stop`
    row: int = 0
    rows: int = 0
    base: int = 60
    ties: list[tuple[int, int]] = field(default_factory=list)
    slides: dict[int, int] = field(default_factory=dict)  # row of a tie -> rows of its slide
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
    states, attacks = _ticks(log, tick, phase)
    if clock != sound.PAL:  # the same sound with the clock of a PAL machine
        tick = round(tick * sound.PAL / clock)
        for voice in range(3):
            q = (states[:, 7 * voice] | states[:, 7 * voice + 1] << 8) * clock // sound.PAL
            states[:, 7 * voice], states[:, 7 * voice + 1] = q & 255, q >> 8 & 255
    hits = [hit for voice in range(3) for hit in _hits(states, attacks[voice], voice)]
    if len(hits) < 4:
        raise ValueError("fewer than four notes: nothing to read")
    tempo, first, steady = _grid(sorted({hit.start for hit in hits}))
    bar = bar or (32 if tempo * tick / sound.PAL < 0.08 else 16)
    warnings = []
    if steady < 0.9:
        warnings.append(
            f"only {steady:.0%} of the notes are on a steady beat: does the speed vary?"
        )
    total = len(hits)
    lost = _place(hits, tempo, first)
    if lost:
        warnings.append(f"{lost} notes shorter than a row are left out")
    pitches = [_pitch(states, voice) for voice in range(3)]
    for hit in hits:
        _melody(hit, pitches[hit.voice], states, tempo, first, bar)
    instruments = _instruments(hits, states, pitches)
    instruments = _filters(hits, states, _split(hits, states, instruments))
    if any(states[hit.start, 7 * hit.voice + 4] & 6 for hit in hits):
        warnings.append("sync or ring modulation: the pitch of the voice before matters too")

    count = max(hit.row + hit.rows for hit in hits)
    volumes = []
    for n in range(math.ceil(count / bar)):
        at = min(len(states) - 1, round(first + (n + 0.5) * bar * tempo))
        volumes.append(int(states[at, 24] & 15))
    head = [f"# {title}"] if title.strip(", ") else []
    head += [f"tempo {tempo:.6g}", f"bar {bar}"]
    head += [f"tick {tick}"] if tick != tune.FRAME else []
    body = "\n".join(head + _compact(instruments) + _music(hits, bar, volumes)) + "\n"
    match = _match(tune.parse(body), states, round(first), hits, total)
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


def _place(hits: list[_Hit], tempo: float, first: float) -> int:
    """Give every note its row. Returns how many notes had to go."""
    lost = 0
    for voice in range(3):
        mine = [hit for hit in hits if hit.voice == voice]
        for hit in mine:
            hit.row = max(0, round((hit.start - first) / tempo))
        for hit, following in zip(mine, mine[1:] + [None], strict=False):
            end = following.row if following else max(hit.row + 1, _row(hit.stop, tempo, first))
            hit.rows = end - hit.row
            if hit.rows < 1:
                hits.remove(hit)
                lost += 1
    return lost


def _row(tick: int, tempo: float, first: float) -> int:
    return round((tick - first) / tempo)


def _melody(
    hit: _Hit, pitch: np.ndarray, states: np.ndarray, tempo: float, first: float, bar: int
) -> None:
    """The written pitch of a note, and later pitches without an attack."""
    line = pitch[hit.start : hit.off]
    tone = states[hit.start : hit.off, 7 * hit.voice + 4] & 0x80 == 0
    if not tone.any() or np.mean(tone) < 0.4:
        hit.base = 60  # a drum; its instrument has fixed frequencies
        return
    steady: list[tuple[int, int]] = []
    ends: list[int] = []  # the row after each of them
    for n in range(hit.rows):
        a, b = (round(first + (hit.row + n + k) * tempo) - hit.start for k in (0, 1))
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
            a, b = (round(first + (hit.row + k) * tempo) - hit.start for k in (left, n))
            way = np.diff(line[max(a, 0) : b]) * (1 if value > before else -1)
            inside = (hit.row + left) // bar == (hit.row + n - 1) // bar
            if n > left and inside and len(way) > 1 and way.min() > -0.1 and way.max() < 3:
                hit.slides[left] = n - left
                n = left
            hit.ties.append((n, value))


# 2. Instruments -------------------------------------------------------------------------------


def _instruments(hits: list[_Hit], states: np.ndarray, pitches: list[np.ndarray]) -> list[str]:
    """Group the notes by instrument, name the instruments in `hits`, and return their lines."""
    broad: dict[tuple, dict[tuple, list[_Hit]]] = defaultdict(lambda: defaultdict(list))
    for hit in hits:
        r = 7 * hit.voice
        head = states[hit.start : hit.start + 3, r + 4]
        after = min(hit.start + 1, hit.stop - 1)  # some players set the envelope a tick late
        envelope = tuple(states[after if after < hit.off else hit.start, r + 5 : r + 7].tolist())
        waves = tuple((head[: max(1, hit.off - hit.start)] & 0xF6).tolist())
        moves = pitches[hit.voice][hit.start : min(hit.start + 4, hit.off)] - hit.base
        shape = tuple(round(float(x)) for x in moves)
        broad[envelope][waves, shape].append(hit)
    groups: list[tuple[tuple, list[_Hit]]] = []
    for envelope, shapes in broad.items():
        big = [group for group in shapes.values() if len(group) >= 4]
        big = big or [max(shapes.values(), key=len)]
        for group in shapes.values():
            if not any(group is x for x in big):
                wave = states[group[0].start, 7 * group[0].voice + 4] & 0xF0
                same = [
                    x for x in big if states[x[0].start, 7 * x[0].voice + 4] & 0xF0 == wave
                ]  # rare shapes join the largest instrument that starts alike
                max(same or big, key=len).extend(group)
        groups += [(envelope, group) for group in big]
    lines, used = [], Counter()
    for envelope, group in sorted(groups, key=lambda item: -len(item[1])):
        kind, words = _describe(envelope, group, states, pitches)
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


def _short(pieces: list[str], end: bool = True) -> str:
    """Pieces of a table as text. `a>b*n` is a ramp: n ticks from a, and b comes after them.

    In the text the last tick of a ramp is already b. `end`: the last value stays."""
    pieces = list(pieces)
    while end and len(pieces) > 1 and pieces[-1] == pieces[-2] and ">" not in pieces[-1]:
        pieces.pop()
    out: list[tuple[str, int]] = []  # value, or ramp to it, and ticks
    reached = ""  # by a ramp, for one tick
    closing = ""  # value that the last ramp of the loop gives to its first one

    def leave() -> None:
        """What follows is not the end of the last ramp: stop it one tick before."""
        value, ticks = out.pop()
        if ticks > 1:
            before = next(word for word, _ in reversed(out) if word != "loop")
            start = _number(before.removeprefix("/"))
            size = (_number(value[1:]) - start) * (ticks - 1) / ticks
            out.append(("/" + _like(value[1:], start + size), ticks - 1))

    for n, piece in enumerate(pieces):
        if piece == "loop":
            first, last = pieces[n + 1], pieces[-1]
            start = first.split(">")[0]
            closes = ">" in first and ">" in last and last.split(">")[1].split("*")[0] == start
            if reached and not (closes and reached == start):
                leave()
                reached = ""
            if closes:
                if not reached:
                    out.append((start, 1))
                reached = closing = start
            out.append(("loop", 1))
        elif ">" in piece:
            a, b, ticks = re.split(r"[>*]", piece)
            if reached != a:
                if reached:
                    leave()
                out.append((a, 1))
            out.append(("/" + b, int(ticks)))
            reached = b
        elif reached == piece:
            reached = ""
        else:
            if reached:
                leave()
                reached = ""
            out.append((piece, 1))
    if reached and not end and reached != closing:
        leave()
    words: list[tuple[str, int]] = []
    for value, ticks in out:
        if words and words[-1][0] == value and value[0] != "/":
            words[-1] = value, words[-1][1] + ticks
        else:
            words.append((value, ticks))
    return " ".join(f"{v}:{n}" if n > 1 or v[0] == "/" else v for v, n in words)


def _number(word: str) -> float:
    if word[0] in "+-":
        return float(word)
    return int(word.removeprefix("="), 16)


def _like(word: str, value: float) -> str:
    """This value, written like `word`."""
    if word[0] in "+-":
        return f"{round(value, 2) + 0.0:+g}"
    return f"={round(value):04x}" if word[0] == "=" else f"{round(value):03x}"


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


def _steps(values: list[str]) -> str:
    """The values of a table, with a loop if they repeat."""
    if found := _loop(values):
        start, size = found
        again = _slides(values[start : start + size])
        return _short([*_slides(values[:start]), "loop", *again], end=False)
    return _short(_slides(values[:HEAD], stay=True))


def _slides(values: list[str], stay: bool = False) -> list[str]:
    """Values of `pitch` with ramps for the slides of five ticks or more."""
    out, at = [], 0
    while at < len(values):
        fixed = values[at][0] == "="
        ticks = 1
        if values[at][0] in "=+-":
            line = []
            for value in values[at:]:
                if (value[0] == "=") != fixed:
                    break
                line.append(int(value[1:], 16) if fixed else float(value))
            part = np.array(line)
            near = 0.01 * max(part[0], 1) if fixed else 0.06
            while ticks < len(part):
                rise = (part[ticks] - part[0]) / ticks
                miss = part[: ticks + 1] - part[0] - rise * np.arange(ticks + 1)
                if np.abs(miss).max() > near:
                    break
                ticks += 1
            arrived = ticks < len(part) and part[ticks] == part[ticks - 1]
            if ticks > 1 and (arrived or stay and at + ticks == len(values)):
                ticks -= 1  # the end stays
                end = part[ticks]
            else:  # a ramp ends after its last tick
                end = part[ticks - 1] + (part[ticks - 1] - part[0]) / max(1, ticks - 1)
            if ticks >= 5 and abs(end - part[0]) > 4 * near and (not fixed or 0 <= end < 0xFFFF):
                end = round(end) if fixed or abs(end - round(end)) < 0.15 else round(end, 2)
                last = f"={end:04x}" if fixed else f"{end + 0.0:+g}"
                out.append(f"{values[at]}>{last}*{ticks}")
                at += ticks
                continue
        out.append(values[at])
        at += 1
    return out


def _lines(values: list[int], near: int, top: int = 0xFFF) -> list[str]:
    """The values of `_lines`, up to a last one that stays."""
    return _pieces(values, near, top, True)


def _pieces(values: list[int], near: int, top: int = 0xFFF, stay: bool = False) -> list[str]:
    """Pulse widths or cutoffs as values and ramps that are at most `near` away."""
    line, out, at = np.array(values), [], 0
    while at < len(line):
        ticks = 1
        while at + ticks < len(line):
            rise = (line[at + ticks] - line[at]) / ticks
            miss = line[at : at + ticks + 1] - line[at] - rise * np.arange(ticks + 1)
            if np.abs(miss).max() > near:
                break
            ticks += 1
        last = at + ticks == len(line)
        end = line[at + ticks - 1]
        if last and stay and ticks > 1:
            ticks -= 1  # the end stays
        elif ticks > 1:  # the end of a ramp comes after its last tick
            end += round((end - line[at]) / (ticks - 1))
        end = min(top, max(0, int(end)))
        if ticks < 3 and not last or abs(end - line[at]) <= near // 2:
            count = 1 if ticks < 3 and not last else ticks
            out += [f"{line[at]:03x}"] * count
        else:
            out.append(f"{line[at]:03x}>{end:03x}*{ticks}")
            count = ticks
        at += count
    return out


def _describe(
    envelope: tuple, group: list[_Hit], states: np.ndarray, pitches: list[np.ndarray]
) -> tuple[str, str]:
    held = Counter(hit.off - hit.start for hit in group if hit.off < hit.stop)
    before = Counter(hit.stop - hit.off for hit in group)
    n = len(group)
    restart = next((k for k, c in before.most_common(1) if c >= 0.4 * n and k <= 8), 0)
    fixed = next((k for k, c in held.most_common(1) if c >= 0.6 * n and not restart), None)
    if not restart and fixed is None:
        restart = min(8, min(before)) if min(before) > 1 else 0
    cells = []
    for hit in group:
        stop = hit.stop - restart if fixed is not None else hit.off
        cells.append(states[hit.start : max(hit.start + 1, stop), 7 * hit.voice + 4].tolist())
    control, _ = _majority(cells, LONG)
    control = [value | 1 if j == 0 else value for j, value in enumerate(control)]
    noise = sum(value & 0x80 > 0 for value in control[:8])
    wave = max(control[: max(3, len(control))], key=control.count)
    kind = {0x80: "noise", 0x40: "pulse", 0x20: "saw"}.get(wave & 0xF0, "tri")
    if wave & 0xF0 not in (0x80, 0x40, 0x20, 0x10):
        kind = "pulse" if wave & 0x40 else "tri"
    drum = noise > 2 or control[0] & 0x80 and wave & 0x80
    words = [kind]
    waves = _steps([f"{value:02x}" for value in control])
    if any(value & 0x40 for value in control):
        words[0] = kind = "pulse"
        words.append(_width(group, states))
    waves, off = _gate_off(waves)
    if waves != f"{tune.WAVES[kind]:x}":
        words = words if kind == "pulse" else []  # the table says it
        words.append(f"wave {waves}")
        words.append(f"adsr {envelope[0]:02x} {envelope[1]:02x}")
    else:
        words.append(f"adsr {envelope[0]:02x} {envelope[1]:02x}")
    words += off
    words += _bend(group, pitches, states)
    if restart != 3:
        words.append(f"hr {restart}")
    for hit in group:  # a long silence after the gate is a rest
        if restart and hit.stop - hit.off > restart + 1 or (not restart and fixed is None):
            per_row = (hit.stop - hit.start) / hit.rows
            hit.rows = max(1, min(hit.rows, math.ceil((hit.off - hit.start) / per_row)))
            hit.ties = [tie for tie in hit.ties if tie[0] < hit.rows]
    return "drum" if drum else kind, " ".join(words)


def _gate_off(waves: str) -> tuple[str, list[str]]:
    """`41:9 40` is `41` with `gateoff 9`."""
    words = [word.partition(":") for word in waves.split()]
    if len(words) < 2 or "loop" in waves or int(words[-1][0], 16) != int(words[-2][0], 16) & 0xFE:
        return waves, []
    *before, last, _ = words
    if not int(last[0], 16) & 1 or any(not int(word[0], 16) & 1 for word in before):
        return waves, []
    ticks = sum(int(n or 1) for _, _, n in [*before, last])
    return " ".join(["".join(word) for word in before] + [last[0]]), [f"gateoff {ticks}"]


def _bend(group: list[_Hit], pitches: list[np.ndarray], states: np.ndarray) -> list[str]:
    """The `pitch` and `vib` options."""
    relative, fixed, long = [], [], []
    for hit in group:
        stop = hit.off
        if hit.ties:
            share = hit.ties[0][0] / max(1, hit.rows)
            stop = min(stop, hit.start + max(1, int(share * (hit.stop - hit.start))))
            if hit.ties[0][0] in hit.slides:  # it can begin some ticks before its row
                line = pitches[hit.voice]
                first = max(hit.start + 1, stop - (hit.stop - hit.start) // hit.rows)
                while stop > first and line[stop - 1] != line[stop - 2]:
                    stop -= 1
        r = 7 * hit.voice
        line = pitches[hit.voice][hit.start : stop] - hit.base
        line = np.where(np.abs(line) < 0.1, 0, line)  # a slightly different frequency table
        relative.append([f"{round(float(x) * 20) / 20 + 0.0:+g}" for x in line])
        q = states[hit.start : stop, r] | states[hit.start : stop, r + 1] << 8
        fixed.append([f"={x:04x}" for x in q.tolist()])
        if len(line) >= 24:
            long.append(line)
    length = sorted(map(len, relative))[len(relative) // 2]
    count = min(LONG, max(1, length))
    cells = []
    for j in range(count):
        a, b = (Counter(row[j] for row in rows if j < len(row)) for rows in (relative, fixed))
        (x, n), (y, m) = a.most_common(1)[0], b.most_common(1)[0]
        cells.append(y if m > n * 1.2 else x)
    words = []
    swing = _vibrato(long)
    if swing:
        after = swing[2]
        cells = [x if x[0] == "=" or abs(float(x)) >= 1 else "+0" for x in cells[:after]] + ["+0"]
        words = [f"vib {swing[0]} {swing[1]:g} after {after} rise {swing[3]}"]
    table = _steps(cells)
    return ([] if table == "+0" else [f"pitch {table}"]) + words


def _vibrato(lines: list[np.ndarray]) -> tuple[int, float, int, int] | None:
    """Period, depth, start and rise of a small regular swing, from the long notes."""
    found = []
    for line in lines:
        late = line[len(line) // 3 :]
        late = late - (late.max() + late.min()) / 2
        depth = float(np.ptp(late)) / 2
        if not 0.03 < depth < 1 or len(late) < 16:
            continue
        lags = range(3, min(40, len(late) // 2))
        match = [_alike(late[:-k], late[k:]) for k in lags]
        good = [k for k, c in zip(lags, match, strict=True) if c > 0.8 and c >= max(match) - 0.05]
        if good:
            swings = np.nonzero(np.abs(line - round(float(np.median(line)))) > depth / 2)[0]
            found.append((good[0], depth, int(swings[0]) if len(swings) else 0))
    if len(found) < max(1, len(lines) // 3):
        return None
    period, depth, after = (float(np.median([x[k] for x in found])) for k in range(3))
    return round(period), round(depth, 2), round(after), 1


def _alike(a: np.ndarray, b: np.ndarray) -> float:
    """Correlation; 0 if one of them stands still."""
    size = float(np.std(a) * np.std(b))
    return float(np.mean((a - a.mean()) * (b - b.mean()))) / size if size > 1e-9 else 0.0


def _width(group: list[_Hit], states: np.ndarray) -> str:
    """A table that starts again with each note, or a sweep that goes on: the nearer one."""
    rows = []
    for hit in group:
        r = 7 * hit.voice
        part = states[hit.start : hit.off]
        rows.append((part[:, r + 2] | (part[:, r + 3] & 15) << 8).tolist())
    table, _ = _majority(rows, SWEEP)
    choices = [f"{Counter(value for row in rows for value in row).most_common(1)[0][0]:03x}"]
    if found := _loop(table, near=16):
        start, size = found
        lines = [*_pieces(table[:start], 16), "loop", *_pieces(table[start : start + size], 16)]
        choices.append(_short(lines, end=False))
    # late ticks come from a few long notes, so a shorter table can be nearer
    choices += [_short(_lines(table[:size], 16)) for size in (HEAD, LONG, SWEEP)]
    choices = [words for words in choices if len(words) < 120]
    near, _, words = max((round(_near(x, group, rows), 2), -len(x), x) for x in choices)
    steps = Counter(
        abs(b - a) for row in rows for a, b in zip(row, row[1:], strict=False) if a != b
    )
    if steps:
        step = steps.most_common(1)[0][0]
        still = sum(a == b for row in rows for a, b in zip(row, row[1:], strict=False))
        every = max(1, round(1 + still / sum(steps.values())))
        values = np.array([value for row in rows for value in row])
        low, high, start = int(values.min()) >> 8, int(values.max()) >> 8, rows[0][0]
        if low < high and 0 < step <= 0x100 and step - 1 <= start <= 0x1000 - step:
            pace = f" every {every}" if every > 1 else ""
            sweep = f"{low:x}ff-{high:x}00 step {step:x}{pace} start {start:03x}"
            # In a tune other instruments turn a sweep too, so alone it can look wrong
            # A long table is rather a sweep that began at many places
            if near - len(words) / 1000 < max(0.5, _near(sweep, group, rows) - 0.05):
                return sweep
    return words


def _cutoff(states: np.ndarray) -> np.ndarray:
    return states[:, 21] & 7 | (states[:, 22] & 255) << 3


def _routed(hit: _Hit, states: np.ndarray) -> bool:
    return bool(states[min(hit.start + 1, hit.stop - 1), 23] >> hit.voice & 1)


def _split(hits: list[_Hit], states: np.ndarray, instruments: list[str]) -> list[str]:
    """Two instruments for one that has a filter only on some notes, such as on one voice."""
    out = []
    for line in instruments:
        ins, name, words = line.split(" ", 2)
        group = [hit for hit in hits if hit.instrument == name]
        dry = [hit for hit in group if not _routed(hit, states)]
        out.append(line)
        if 0.1 * len(group) <= len(dry) <= 0.9 * len(group):
            for hit in dry:
                hit.instrument = f"{name}dry"
            out.append(f"{ins} {name}dry {words}")
    return out


def _filters(hits: list[_Hit], states: np.ndarray, instruments: list[str]) -> list[str]:
    """Lines of the filters, and the instruments with the filter that their notes start.

    The newest filtered note moves the cutoff, so each note counts until the next one."""
    cutoff = _cutoff(states)
    groups: dict[str, list[_Hit]] = defaultdict(list)
    for hit in hits:
        groups[hit.instrument].append(hit)
    chosen: dict[str, list[_Hit]] = {}
    which: dict[str, str] = {}  # instrument -> filter
    for name, group in groups.items():
        if sum(_routed(hit, states) for hit in group) >= 0.5 * len(group):
            chosen[name] = group
    starts = sorted((hit.start, -hit.voice) for group in chosen.values() for hit in group)
    ends = {a: b[0] for a, b in zip(starts, starts[1:], strict=False)}
    names: dict[str, str] = {}
    lines, used = [], Counter()
    for name, group in chosen.items():
        rows, modes = [], Counter()
        for hit in group:
            stop = min(hit.stop, ends.get((hit.start, -hit.voice), hit.stop))
            if stop > hit.start:
                rows.append(cutoff[hit.start : stop].tolist())
            at = slice(hit.start, max(stop, hit.start + 1))
            modes.update((states[at, 24] & 0xF0 | (states[at, 23] >> 4 & 15)).tolist())
        mode = modes.most_common(1)[0][0]
        kinds = [kind for kind, bit in tune._MODES.items() if mode & bit]
        if not kinds:
            continue  # routed into a filter that lets nothing through
        if not rows:  # always behind a note of another voice
            rows = [[int(cutoff[hit.start])] for hit in group]
        words = f"{'+'.join(kinds)} {_moves(rows)} res {mode & 15:x}"
        words += " mute3" if mode & 0x80 else ""
        if words not in names:
            kind = kinds[0]
            used[kind] += 1
            names[words] = f"{kind}{used[kind]}"
            lines.append(f"filter {names[words]} {words}")
        which[name] = names[words]
    for line in instruments:
        name = line.split()[1]
        lines.append(f"{line} filter {which[name]}" if name in which else line)
    return lines


def _moves(rows: list[list[int]]) -> str:
    """The cutoff of the notes as a table; one value if it does not start again with them."""
    table, _ = _majority(rows, SWEEP)
    choices = [f"{int(np.median([value for row in rows for value in row])):03x}"]
    if found := _loop(table, near=8):
        start, size = found
        lines = [
            *_pieces(table[:start], 8, 0x7FF),
            "loop",
            *_pieces(table[start : start + size], 8, 0x7FF),
        ]
        choices.append(_short(lines, end=False))
    choices += [_short(_lines(table[:size], 8, 0x7FF)) for size in (HEAD, LONG, SWEEP)]

    def near(words: str) -> float:
        made = tune._table("cutoff", words.split(), 0x7FF)
        good = [abs(made[j] - value) <= 0x20 for row in rows for j, value in enumerate(row)]
        return round(sum(good) / len(good), 2)

    return max((x for x in choices if len(x) < 120), key=lambda words: (near(words), -len(words)))


def _near(words: str, group: list[_Hit], rows: list[list[int]]) -> float:
    """Share of the ticks in which these pulse widths are near the ones in `rows`."""
    ins = tune._parse_instrument("x", tune._options(["pulse", *words.split(), "adsr", "0", "0"]))
    spans = [(hit.start, hit.stop, tune.Note(hit.voice, 0, 1, 60, ins)) for hit in group]
    made = tune._widths(spans)
    good = [
        abs(made[hit.start + j, hit.voice] - value) <= 0x80
        for hit, row in zip(group, rows, strict=True)
        for j, value in enumerate(row)
    ]
    return sum(good) / max(1, len(good))


def _compact(lines: list[str]) -> list[str]:
    """The same instruments, shorter: the usual `hr` for all, and one made from another."""
    made = [line.split() for line in lines]
    every = [tune._options(words[2:]) for words in made if words[0] == "ins"]
    restarts = Counter(options.setdefault("hr", ["3"])[0] for options in every)
    usual = restarts.most_common(1)[0][0] if restarts else "3"
    out = [f"hr {usual}"] if usual != "3" else []
    done: dict[str, tune.Options] = {}
    for line, words in zip(lines, made, strict=True):
        if words[0] != "ins":
            out.append(line)
            continue
        options = every[len(done)]
        choices = [(_write(options, {"hr": [usual]}), "")]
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


def _music(hits: list[_Hit], bar: int, volumes: list[int], part: int = 4) -> list[str]:
    """The bars, in sections of `part` bars. A section that comes again is a copy."""
    count = len(volumes)
    cells = [[_cell_events(hits, voice, bar, n) for voice in range(3)] for n in range(count)]
    out: list[str] = []
    seen: dict[tuple, tuple[str, int]] = {}  # bars -> section and its first volume
    for n in range(0, count, part):
        block = cells[n : n + part]
        loud = volumes[n : n + part]
        key = (tuple(tuple(map(tuple, row)) for row in block), tuple(v - loud[0] for v in loud))
        k = n // part
        name = (chr(64 + k // 26) if k >= 26 else "") + chr(65 + k % 26)
        if key in seen:
            source, base = seen[key]
            change = f" v{loud[0] - base:+d}" if loud[0] != base else ""
            out.append(f"{name} = {source}{change}")
            continue
        seen[key] = name, loud[0]
        out.append(f"{name}:")
        current = ["", "", ""]
        for row, volume in zip(block, loud, strict=True):
            texts = []
            for voice, events in enumerate(row):
                words = []
                for which, word in events:
                    if which and which != current[voice]:
                        words.append(f"@{which}")
                        current[voice] = which
                    words.append(word)
                texts.append(_shorten(words, bar))
            out.append(f"v{volume} | " + " | ".join(texts))
    return out


def _shorten(words: list[str], bar: int) -> str:
    """`C4:3 D4:3 E4:3` -> `:3 C4 D4 E4`"""
    if words in ([f".:{bar}"], [f">:{bar}"]):
        return words[0][0]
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
                tie = ("/" if x in hit.slides else "~") if x else ""
                size = min(stop - start, hit.slides.get(x, stop - start))
                out.append((hit.instrument, f"{tie}{tune.note_name(pitch)}:{size}"))
                if size < stop - start:
                    out.append(("", f">:{stop - start - size}"))
            row = stop
    if row < b:
        out.append(("", f".:{b - row}"))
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
