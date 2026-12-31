"""Music from anywhere, as short text to read and learn from.

    print(transcribe("a.sid"))                       # its sounds, patterns and song
    transcribe("demo.prg").export("a.txt", "a.mp3")  # recorded in VICE

A song is the list of its writes to the SID, so it does not matter where it comes from. The text
has only facts from this list: times are in ticks, the calls of the player, and parts that come
again are patterns. Tempo, rows and bars are not in the list, so they are not in the text.
How to read it: references/music-compose.md.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from bisect import bisect
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from itertools import groupby
from pathlib import Path
from typing import Literal

from .. import sound
from .._text import Text
from ..sound import Dump, SidRun, np
from . import check, heard, melody, patterns, score
from . import notes as reader
from .instrument import Sweep
from .part import FILTERS, Facts, Part
from .registers import FRAME, cutoff, from_dump, note_name
from .tune import Tune

FRAMES = {sound.PAL: FRAME, sound.NTSC: sound.NTSC_FRAME}  # cycles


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


# 2. Text of register values ----------------------------------------------------------------------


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
    parts = [x + (f"*{n}" if n > 1 else "") for x, n in _runs(values)]
    parts = _groups(parts, 2)
    if len(parts) > most + 4:
        parts = [*parts[:most], "...", *parts[-4:]]
    return " ".join(parts)


def _runs(values: Sequence[str]) -> list[tuple[str, int]]:
    return [(value, len(list(same))) for value, same in groupby(values)]


def _held(start: Sequence[str], held: Sequence[str], end: Sequence[str], shortest: int = 0) -> str:
    """`81 41* 40*2`: the value with only a star lasts until the rest fits the note. `shortest`:
    ticks of the shortest note, which can have less than the whole start."""
    whole = shortest >= len(start) + len(end)
    if len(set(held)) == 1:
        held = held[:1]
    start, end = list(start), list(end)
    if len(held) == 1:  # the same value before it belongs to it
        while start and start[-1] == held[0]:
            start.pop()
        while end and end[0] == held[0] and (whole or len(start) < 2):
            end.pop(0)
    while len(held) > 1 and start[-len(held) :] == list(held):
        del start[-len(held) :]
    text = fold(held)
    return " ".join(filter(None, (fold(start), f"({text})*" if len(held) > 1 else f"{text}*",
                                  fold(end))))  # fmt: skip


def _loop(values: list[str]) -> str:
    """A list up to its last value or loop, which lasts until the next note."""
    n = len(values)
    best = (n, 1)
    for size in range(1, min(reader.LOOP, n // 2) + 1):
        first = n - size
        while first > 0 and values[first - 1] == values[first - 1 + size]:
            first -= 1
        if size == 1 or n - first >= 2 * size:
            best = min(best, (first + size, size))
    stop, size = best
    if stop == n and size == 1 and n > 1:
        return fold(values)
    return _held(values[: stop - size], values[stop - size : stop], [])


def _steps(values: np.ndarray) -> str:
    """The usual change in a tick."""
    steps = np.abs(np.diff(values))
    count = Counter(steps[steps > 0].tolist()).most_common(1)
    return f", step {count[0][0]:x}" if count else ""


# 3. A transcript --------------------------------------------------------------------------------


@dataclass(frozen=True, repr=False)
class Transcript:
    """What a song does. `print(transcript)` shows all of it. Ticks count from the start."""

    title: str
    dump: Dump
    tick: float  # cycles between two calls of the player
    clock: int
    chip: int
    pauses: range = range(0)  # ticks in which the player does nothing, left out of the text
    length: int = 0  # ticks, if they are known: the last writes can come before the end
    tune: Tune | None = None  # the score, if it is from one

    def __post_init__(self) -> None:
        if sum(map(len, self._table[1])) < 4:
            raise ValueError("fewer than four notes: nothing to read")

    def __repr__(self) -> str:
        return self.overview()

    def __str__(self) -> str:
        parts: list[str] = [self.overview(), "SOUNDS", self.sounds(), self._patterns.text()]
        if form := self._patterns.form():
            parts += ["FORM", form]
        return "\n\n".join(parts)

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
        states, attacks = from_dump(self.dump, self.tick)
        if self.length:
            more = max(0, self.length - len(states))
            states = np.concatenate([states[: self.length], np.repeat(states[-1:], more, axis=0)])
        for voice, starts in enumerate(attacks):  # and where the test bit stops an open voice
            on = states[:, 7 * voice + 4] & 9
            for a in (np.flatnonzero((on[1:] == 9) & (on[:-1] == 1)) + 1).tolist():
                # only if the voice then sounds again, still open: some players mute it like this
                after = next((x for x in states[a:, 7 * voice + 4].tolist() if x & 9 != 9), 0)
                if after & 9 == 1 and after & 0xF0:
                    starts.append(a)
            starts[:] = sorted({*starts})
        if self.pauses:
            stop = np.zeros(len(states), int)
            stop[[x for x in self.pauses if x < len(stop)]] = 1
            before = np.cumsum(stop)
            states = states[stop == 0]
            attacks = [[a - int(before[a]) for a in x] for x in attacks]
        return states, attacks

    @property
    def states(self) -> np.ndarray:
        """25 registers per tick, without pauses."""
        return self._table[0]

    @property
    def attacks(self) -> list[list[int]]:
        """The ticks in which each voice starts a note."""
        return self._table[1]

    @cached_property
    def _sounds(self) -> list[reader.Sound]:
        return reader.read(self.states, self.attacks, self.clock)

    @cached_property
    def _patterns(self) -> patterns.Patterns:
        return patterns.find(reader.items(self._sounds))

    @cached_property
    def _hits(self) -> list[list[reader.Hit]]:
        """The notes of each voice, one after the other."""
        hits = sorted((hit for s in self._sounds for hit in s.hits), key=lambda hit: hit.start)
        return [[hit for hit in hits if hit.voice == voice] for voice in range(3)]

    @cached_property
    def _facts(self) -> dict[tuple[int, int], Facts]:
        """What is measured of each note, by voice and tick."""
        return {}

    @cached_property
    def _own(self) -> dict[tuple[int, int], tuple[str, str]]:
        """In a tune: the sound of each note in the score, its bar and row; by voice and tick."""
        if not (t := self.tune):
            return {}
        rows = t.rows_per_bar
        return {
            (n.voice, t.at(n.row)): (
                n.instrument.name,
                f"bar {n.row // rows + 1} row {n.row % rows}",
            )
            for n in t.notes
        }

    def _tick(self, seconds: float) -> int:
        """The tick that plays at this time."""
        at = seconds * self.clock / self.tick + 0.5  # times are rounded
        if at >= self._at[-1] + 1:
            return len(self._at)
        return max(0, int(np.searchsorted(self._at, at, "right")) - 1)

    def _clock(self, tick: int) -> str:
        """The time of a tick, `0:07.60`."""
        past = max(0, tick - len(self._at) + 1)  # the end of the song
        at = round((self._at[tick - past] + past) * self.tick / self.clock, 2)
        return f"{int(at // 60)}:{at % 60:05.2f}"

    # As text

    def overview(self) -> Text:
        count, second = len(self.states), self.clock / self.tick
        if self.pauses:
            second *= 1 - 1 / self.pauses.step
        lines = [
            f"{self.title or 'no title'}: {count / second:.0f} s, {count} ticks, "
            f"{second:.4g} ticks per second"
        ]
        if self.pauses:
            step = self.pauses.step
            lines.append(f"the player does nothing in every {step}th tick: these are not counted")
        for voice, starts in enumerate(self.attacks):
            if not starts:
                lines.append(f"voice {voice + 1}: no notes")
                continue
            control = self.states[:, 7 * voice + 4]
            waves = Counter((control & 0xF6).tolist()).most_common(7)
            share = ", ".join(f"{x:02x} {n / count:.0%}" for x, n in waves)
            filtered = np.mean(self.states[:, 23] >> voice & 1)
            lines.append(
                f"voice {voice + 1}: {len(starts)} notes; wave {share}; filtered {filtered:.0%}"
            )
            for bit, name in ((2, "sync"), (4, "ring modulation")):
                if (control & bit).any():
                    lines.append(f"voice {voice + 1} uses {name} from voice {(voice + 2) % 3 + 1}")
        for v in range(3):
            if names := [s.name for s in self._sounds if s.noise and s.hits[0].voice == v]:
                some = " ".join(names[:6]) + (" ..." if len(names) > 6 else "")
                lines.append(f"voice {v + 1} also has a drum: ticks of noise go through {some}")
        lines.append(f"volume {self._changes(self.states[:, 24] & 15, 'x')}")
        if (self.states[:, 23] & 7).any():
            modes = [f"{FILTERS[m >> 4 & 7]} res {r >> 4:x}" for r, m in self.states[:, 23:25]]
            lines.append(f"filter {self._changes(modes)}")
            lines.append(f"cutoff {self._changes(cutoff(self.states), '03x')}")
            if names := self._starters():
                lines.append(f"cutoff jumps at the start of {' '.join(names)}")
        return Text("\n".join(lines))

    def _starters(self) -> list[str]:
        """The sounds at which the filter starts again, in most of their notes."""
        change = np.abs(np.diff(cutoff(self.states).astype(int), prepend=0))
        moving = change[change > 0]
        jumps = change > max(0x20, 3 * float(np.median(moving))) if len(moving) else change > 0
        near = jumps | np.append(jumps[1:], False) | np.append(jumps[2:], [False, False])
        return [
            s.name
            for s in self._sounds
            if s.name not in self._rare and np.mean([near[hit.start] for hit in s.hits]) >= 0.75
        ]

    @staticmethod
    def _changes(values: np.ndarray | list[str], base: str = "") -> str:
        """Each value with the tick from which it is there, or the range of many."""
        shown = [f"{x:{base}}" for x in values]
        runs, at, out = _runs(shown), 0, []
        if len(runs) > 12:
            if isinstance(values, np.ndarray):
                return f"{min(values):{base}} to {max(values):{base}}{_steps(values)}"
            most = Counter(shown).most_common(6)
            return ", ".join(f"{x} {n / len(shown):.0%}" for x, n in most)
        for x, n in runs:
            out.append(f"{at}: {x}" if at else x)
            at += n
        return ", ".join(out)

    def sounds(self, *numbers: int, voice: int | None = None) -> Text:
        """The registers of each sound, tick by tick from the start of a note. Sounds that few notes
        have get one line: `sounds(52)` has all of S52."""
        chosen = [
            s
            for s in self._sounds
            if (not numbers or int(s.name[1:]) in numbers)
            and (not voice or any(hit.voice == voice - 1 for hit in s.hits))
        ]
        lines: list[str] = []
        full: list[tuple[str, dict[str, str]]] = []  # the sounds with all of their lines
        rare = False
        for s in chosen:
            head, about = self._head(s), self._about(s)
            # an earlier sound with the same kinds of lines, of which two or more are equal
            alike = [
                (sum(len(about[k]) for k in both), -i)
                for i, (_, other) in enumerate(full)
                if other.keys() <= about.keys()
                and len(both := [k for k in other if other[k] == about[k] != "+0*"]) > 1
            ]
            if s.name in self._rare and not numbers:
                lines += [""] * (not rare)
                lines.append(f"{head}; {self._short(about, full)}")
                rare = True
                continue
            if alike and not numbers:
                name, before = full[-max(alike)[1]]
                head += f"; as {name}, but"
            else:
                before = {"pitch": "+0*"}
                full.append((s.name, about))
            lines += ["", head]
            lines += [f"  {k:7}{x}" for k, x in about.items() if before.get(k) != x]
        return Text("\n".join(lines).strip())

    @staticmethod
    def _short(about: dict[str, str], full: list[tuple[str, dict[str, str]]]) -> str:
        """`as S4, other pitch width`: the sound that is most alike, and which lines are not."""
        found = []
        for i, (name, other) in enumerate(full):
            differ = [
                k
                for k in {**other, **about}
                if k not in ("loud", "bright")  # two sounds are hardly ever the same there
                and other.get(k) != about.get(k)
                and not all(re.fullmatch(r"\w+\.\.\w+", x.get(k, "0..0")) for x in (other, about))
            ]
            same = [k for k in about if other.get(k) == about[k] and k in ("wave", "adsr", "pitch")]
            found.append((len(same), -len(differ), -i, name, differ))
        if not found or not max(found)[0]:
            return f"wave {about['wave']}"
        *_, name, differ = max(found)
        return f"as {name}" + (f", other {' '.join(differ)}" if differ else "")

    @cached_property
    def _rare(self) -> set[str]:
        """The sounds that are left when the others have 90% of the notes."""
        out, count = set(), 0
        for s in self._sounds:  # the most frequent first
            if count >= 0.9 * sum(map(len, self.attacks)):
                out.add(s.name)
            count += len(s.hits)
        return out

    @staticmethod
    def _head(s: reader.Sound) -> str:
        voices = "+".join(map(str, sorted({hit.voice + 1 for hit in s.hits})))
        count = len(s.hits)
        out = f"{s.name} voice {voices}: {count} {'chord' if s.arp else 'note'}{'s' * (count > 1)}"
        if s.arp:
            return out
        tones = [x.pitch for hit in s.hits for x in hit.parts]
        low, high = note_name(min(tones)), note_name(max(tones))
        return f"{out}, {low}" + (f" to {high}" if low != high else "")

    def _about(self, s: reader.Sound) -> dict[str, str]:
        """The lines of a sound."""
        known = self._registers
        shape = (s.shape.start, s.shape.held, s.shape.end)
        short = min(hit.stop - hit.start - hit.rest - hit.late for hit in s.hits)
        wave, adsr = (
            _held(*([text.format(*known[x]) for x in part] for part in shape), short)
            for text in ("{0:02x}", "{1:02x}/{2:02x}")
        )
        about = {"wave": wave, "adsr": adsr, "pitch": self._pitch(s, known)}
        if not any(re.search(r"\* \S+$", x) for x in (wave, adsr)):
            about["hr"] = "0"  # a score would close the gate and the envelope before the next note
        if np.mean([(hit.voice, hit.start) in self._late for hit in s.hits]) >= 0.9:
            about["wait"] = "sid"
        if s.arp:
            about["arp"] = " ".join(map(str, s.arp))
        if x := s.noise:
            about["noise"] = f"{x.wave | 1:02x} ={x.frequency:04x}, one tick in {x.every}"
            about["noise"] += f", from tick {x.first}"
        if late := sum(hit.late for hit in s.hits):
            about["late"] = f"the end is a tick longer in {late} of the notes"
        return about | self._bend(s) | self._sweeps(s) | self._sounding(s)

    @cached_property
    def _late(self) -> set[tuple[int, int]]:
        """Voice and tick of the notes whose envelope opens late, because the player writes `adsr`
        and then the gate: the ADSR delay of the SID."""
        at = np.arange(len(self.states) + len(self.pauses))
        place = {x: i for i, x in enumerate(at[~np.isin(at, self.pauses)].tolist())}
        writes = [
            [cycle for cycle, reg, _ in self.dump if reg in (o + 5, o + 6)] for o in (0, 7, 14)
        ]
        out = set()
        for voice, starts in enumerate(self.attacks):
            for cycle, ms, level in check.waits(self.dump, voice) if starts else ():
                tick, n = int(cycle // self.tick), bisect(writes[voice], cycle)
                before = n and writes[voice][n - 1] >= tick * self.tick
                if before and ms > 12 and level < 64 and tick in place:
                    out.add((voice, place[tick]))
        return out

    @cached_property
    def _measured(self) -> tuple[np.ndarray, np.ndarray] | None:
        """Loudness and brightness of each voice in each tick, if there is a SID to play it."""
        try:
            sound.require("residfp")
        except ImportError:
            return None
        return heard.measure(self.dump, self.states, self._at, self.tick, self.clock, self.chip)

    @cached_property
    def _at(self) -> np.ndarray:
        """The tick of each row of `states` with the pauses, for its time in seconds."""
        at = np.arange(len(self.states) + len(self.pauses))
        return at[~np.isin(at, self.pauses)][: len(self.states)]

    def _sounding(self, s: reader.Sound) -> dict[str, str]:
        """What is heard: until the gate goes off, and then after `|`."""
        if not self._measured:
            return {}
        cuts = []  # the start of each note, where its gate goes off, and its end
        for hit in s.hits:
            gate = self.states[hit.start : hit.stop, 7 * hit.voice + 4] & 1
            closed = np.flatnonzero(gate[1:] < gate[:-1])
            cuts.append((hit.start, hit.start + int(closed[0]) + 1 if len(closed) else hit.stop))

        def parts(values: np.ndarray) -> tuple[list[np.ndarray], list[np.ndarray]]:
            both = list(zip(s.hits, cuts, strict=True))
            return [values[h.voice, a:b] for h, (a, b) in both], [
                values[h.voice, b : h.stop] for h, (_, b) in both
            ]

        loud, bright = map(parts, self._measured)
        on, off = (heard.digits(heard.usual(x), 0.7) for x in loud)
        away = max(heard.differ(loud[0], on, 2), heard.differ(loud[1], off))
        while off[-2:] == ["0", "0"]:
            off.pop()
        # silence has no colour
        colour = (heard.digits(heard.usual(x), 0.9) for x in bright)
        colour = [x[: len(y)] for x, y in zip(colour, (on, off), strict=True)]
        out = {
            name: " | ".join(fold(x, 16) for x in both if x)
            for name, both in (("loud", (on, off)), ("bright", colour))
        }
        if away >= 3:
            out["loud"] += f"; notes differ by {away:.0f}"
        return out

    @cached_property
    def _registers(self) -> dict[str, tuple[int, int, int]]:
        return reader.registers(self._sounds, self.states)

    @staticmethod
    def _pitch(s: reader.Sound, known: dict[str, tuple[int, int, int]]) -> str:
        """What the pitch does around the note: `+7` semitones, or `=1f04`, the register, in noise
        and where notes of different pitch have the same."""
        if s.loop:
            return f"({fold(s.loop)})* from any place"
        values = []
        for x, code in zip(s.moves, s.shape.of(len(s.moves)), strict=True):
            ways = sorted(x)  # + and - come before =, and =48-- before =48c1
            fixed = "+0" not in x and (s.fixed or known[code][0] & 0x80)
            values.append((ways[-1] if fixed else ways[0]) if ways else ".")
        while len(values) > 1 and values[-1] == ".":
            values.pop()
        plain = set(values) <= {"+0", "."} and s.moves[0] != reader.VARIES
        return "+0*" if plain else _loop(values)

    def _bend(self, s: reader.Sound) -> dict[str, str]:
        """A vibrato as in a score if it is regular, or else how far the pitch moves."""
        if vib := self._vib(s):
            return {"vib": vib}
        depth, first, turns, count = 0.0, [], [], 0
        for hit in s.hits:
            assert hit.bend is not None
            held = np.flatnonzero(~np.isnan(hit.bend))
            if len(held) < reader.HELD:
                continue
            line = hit.bend[held]
            middle = float(np.median(line))
            away = np.flatnonzero(np.abs(line - line[0]) > 0.04)
            if not len(away) or np.ptp(line) < 0.08:
                continue
            count += 1
            depth = max(depth, float(np.abs(line - middle).max()))
            first.append(int(held[away[0]]))
            sign = np.sign(np.diff(line))
            sign = np.flatnonzero(sign)[1:][np.diff(sign[sign != 0]) != 0]
            turns += np.diff(sign).tolist()
        if not count:
            return {}
        usual = 2 * Counter(turns).most_common(1)[0][0] if len(turns) >= count else 0
        return {
            "bend": f"up to {depth:.1f} semitones, from tick {min(first)}"
            + (f", usually {usual} ticks up and down" if usual else "")
            + (f"; in {count} of the notes" if count < len(s.hits) else "")
        }

    def _vib(self, s: reader.Sound) -> str:
        """`10 0.2 after 24 rise 24`, if 9 of 10 notes that are long enough move like this."""
        notes = []
        for hit in s.hits:
            assert hit.bend is not None
            at = np.flatnonzero(~np.isnan(hit.bend))
            # the first tick can have the pitch of the note before, and a silent one does not move
            at = at[(at > 0) & (at < hit.stop - hit.start - hit.rest)]
            if len(at) >= reader.HELD:
                o = 7 * hit.voice
                registers = self.states[hit.start : hit.stop, o : o + 2].astype(int) @ [1, 256]
                notes.append((at, hit.bend[at], registers[at]))
        moving = [x for x in notes if np.ptp(x[1]) >= 0.08]
        if not moving:
            return ""
        moving.sort(key=lambda x: len(x[0]))
        at, line, registers = moving[len(moving) * 9 // 10]  # a long note, but not an odd one
        # steps of the frequency register, the same at every pitch
        steps = np.abs(np.diff(registers))
        step = Counter(steps[steps > 0].tolist()).most_common(1)[0][0]
        first = int(at[1:][steps > 0][0])
        for period in range(2, min(64, len(at)), 2):
            swing = _swing(at - first + 1, period)
            if (registers - registers[0] == step * swing).all():
                same = [
                    (x - x[0] == step * _swing(i - first + 1, period)).all() for i, _, x in notes
                ]
                if np.mean(same) >= 0.9 and len(at) > first + period:
                    return f"{period} ={step:x} after {first - 1}"
        found = []
        for after in range(max(0, first - 4), first + 2):
            for period in range(3, min(64, len(at) - after)):
                for rise in (0, 4, 8, 12, 16, 20, 24, 30, 36, 40, 50):
                    form = _vibrato(at, period, after, rise)
                    depth, middle = _fit(form, line)
                    miss = float(np.abs(line - middle - depth * form).max()) / max(depth, 0.01)
                    if depth > 0.03:
                        found.append((miss, rise, period, after, depth))
        if not found:
            return ""
        # in a short note, a deep vibrato that never gets there looks the same: the shorter rise
        close = sorted((x for x in found if x[0] <= min(found)[0] + 0.1), key=lambda x: x[1])
        for _, rise, period, after, depth in close[:50]:
            miss, same = [0.0], []
            for i, line, _ in notes:
                off = line - depth * _vibrato(i, period, after, rise)
                off = np.abs(off - np.median(off))
                miss.append(off.max())
                # our own player lets a vibrato grow in every third tick only
                grows = (
                    ((i > after) & (i < after + rise + 3)) * depth * (rise > 0) * 3 / max(rise, 3)
                )
                moved = np.abs(line - np.median(line)).max()
                brief = moved < 0.05 or i[-1] < after + period
                told = brief or off.max() <= 0.5 * moved  # else it only drifts
                same.append(told and (off <= max(0.03, 0.15 * depth) + grows).all())
            if at[-1] >= after + 1.5 * period and np.mean(same) >= 0.9 and max(miss) <= 0.5:
                return f"{period} {depth:.2g} after {after} rise {rise}"
        return ""

    def _sweeps(self, s: reader.Sound) -> dict[str, str]:
        """Pulse width and cutoff, where they can be copied: a list that all notes have, or a
        sweep that goes on from note to note."""
        pulse, filtered = [], []
        for hit in s.hits:
            # without the silence after a note, in which it can stand still
            o, part = 7 * hit.voice, self.states[hit.start : hit.stop - hit.rest]
            if (part[:, o + 4] & 0x40).any():
                pulse.append(part[:, o + 2] | (part[:, o + 3] & 15) << 8)
            if (part[:, 23] >> hit.voice & 1).any():
                filtered.append(cutoff(part))
        out = {}
        begin = min(range(len(s.hits)), key=lambda n: s.hits[n].start)  # the first note
        if own := self._filter(s):
            out["filter"] = own
        for name, found in (("width", pulse), ("cutoff", filtered)):
            if len(found) < len(s.hits) or name == "cutoff" and own:
                continue
            long, same = _alike(found)
            if same and long.min() == long.max():
                out[name] = f"{long[0]:03x}"
                continue
            ramp, sweep = _ramp(long.tolist()), _sweep(found, found[begin])
            # a loop that goes up and down is easier to read as a sweep, if that is exact
            turns = re.search(r"\([^()]*[+-]\w+\*\d+ [+-]\w+\*\d+", ramp)
            one = len(set(np.abs(np.diff(long[1:])).tolist()) - {0}) == 1
            if same and len(ramp) <= 60 and not (turns and one and " reset" in sweep):
                out[name] = ramp
            elif sweep:
                out[name] = sweep
            elif name == "width":  # the first tick can have the value of the note before
                all_ = np.concatenate([x[1:] if len(x) > 1 else x for x in found])
                low, high = f"{all_.min():03x}", f"{all_.max():03x}"
                out[name] = low if low == high else f"{low}..{high}"
        return out

    def _filter(self, s: reader.Sound) -> str:
        """What the filter does in the ticks of a note, as in a score: `low res a cutoff 600 -39*9`.
        Only if it is the same in nine of ten notes: else another voice moves it."""
        notes = []
        for hit in s.hits:
            part = self.states[hit.start : hit.stop - hit.rest]
            if (part[:, 23] >> hit.voice & 1).mean() < 0.5:
                return ""
            every = zip(part[:, 24] >> 4 & 7, part[:, 23] >> 4, cutoff(part), strict=True)
            notes.append([tuple(map(int, x)) for x in every])
        ticks: list[tuple[int, ...]] = []
        longest = max(map(len, notes))
        end = longest
        for i in range(longest):
            there = [x[i] for x in notes if len(x) > i]
            value, count = Counter(there).most_common(1)[0]
            if count >= 0.9 * len(there):
                ticks.append(value)
            elif i:
                end = i
                break
        if 0 < len(ticks) < end:  # the first tick still has the filter of the note before
            ticks.insert(0, ticks[0])
        if len(ticks) < min(6, longest - 1) or not all(kind for kind, *_ in ticks):
            return ""
        res = _loop([f"{x:x}" for _, x, _ in ticks]) if len({x for _, x, _ in ticks}) > 1 else ""
        res = res or f"{ticks[0][1]:x}"
        words, before = [], (ticks[0][0], None)
        for kind, _, value in ticks:
            old_kind, old = before
            if kind != old_kind:
                words.append(f"{FILTERS[kind]} {value:03x}")
            elif old is None or abs(value - old) > 0x100:
                words.append(f"{value:03x}")
            else:
                words.append(f"{'-' if value < old else '+'}{abs(value - old):x}")
            before = kind, value
        more = " ..." if end < longest else ""
        return f"{FILTERS[ticks[0][0]]} res {res} cutoff {_loop(words)}{more}"

    def melody(
        self,
        first: int = 0,
        last: int | None = None,
        *,
        voice: int | None = None,
        ticks: int | None = None,
    ) -> Text:
        """The voice that leads, in lines of `ticks`: what comes again, and what is changed. Both
        are guessed if you do not say them: `melody(1796, 3140, voice=2, ticks=224)`."""
        ticks = ticks or melody.length(self._sounds)
        if not first:  # where most voices start a pattern together, or the first note
            form = [int(x.split(":")[0]) for x in self._patterns.form().splitlines()]
            at = Counter(x % ticks for x in form).most_common(1)
            first = at[0][0] if at else min(x[0] for x in self.attacks if x)
        loud = self._measured[0] if self._measured else None
        end = min(last or len(self.states), len(self.states))
        found = melody.lines(
            self._sounds, ticks, first, end, loud, None if voice is None else voice - 1
        )
        if not found:
            return Text("")
        used = {x.touch for line in found for x in line.marks}
        known = {
            s.name: melody.touch(s, self.states, self._measured, bool(self._bend(s)))
            for s in self._sounds
            if s.name in used
        }
        found, legend = melody.touches(found, known)
        about = "\n".join(f"{letter}  {text}" for letter, text in legend)
        return Text(f"{about}\n\nlines of {ticks} ticks, {melody.text(found)}")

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
        """A part of the song, to look at closely, from a time "0:07.6" or a tick 381 to
        another; without an end, only this moment. `sound`: "S5". In your own
        tune also its name in the score, and `bars`: 5, or (5, 8). `has`: "glide" or
        "vibrato", only the notes with one, and what is beside them."""
        return Part.of(self, start, end, bars, voice, sound, has)

    def music(self) -> Text:
        """The patterns, and what each voice plays."""
        return Text(self._patterns.text())


def _swing(ticks: np.ndarray, period: int) -> np.ndarray:
    """A quarter up, a half down, a quarter up, in steps of 1. Nothing before tick 1."""
    phase, up = np.maximum(ticks, 0) % period, period // 4
    down = 2 * up - phase
    return np.where(phase <= up, phase, np.where(phase <= up + period // 2, down, phase - period))


def _vibrato(ticks: np.ndarray, period: int, after: int, rise: int) -> np.ndarray:
    """The same with a depth of 1, which it has after `rise` ticks."""
    swung = np.maximum(ticks - after, 0)
    q = 4 * (swung % period) / period
    form = np.where(q <= 1, q, np.where(q <= 3, 2 - q, q - 4))
    return form * np.minimum(1, swung / max(1, rise))


def _fit(form: np.ndarray, line: np.ndarray) -> tuple[float, float]:
    """The depth and the middle with which `form` is most like `line`."""
    a, b = form - form.mean(), line - line.mean()
    depth = float(a @ b / max(1e-9, a @ a))
    return depth, float(line.mean() - depth * form.mean())


def _alike(notes: list[np.ndarray]) -> tuple[np.ndarray, bool]:
    """The longest of these lists, and whether nine of ten are its start. The first tick can have
    the value of the note before, and the value can stand still at the end of a note."""
    long = max(notes, key=len)
    if all((x == long[: len(x)]).all() for x in notes):
        return long, True
    moving = []
    for x in notes:
        last = np.flatnonzero(np.diff(x[1:])) + 3
        moving.append(x[: last[-1]] if len(last) and last[-1] > len(x) / 2 else x)
    long = max(moving, key=len).copy()
    if len(long) > 1:
        long[0] = long[1]
    return long, np.mean([(x[1:] == long[1 : len(x)]).all() for x in moving]) >= 0.9


def _sweep(notes: list[np.ndarray], begin: np.ndarray) -> str:
    """`380..c80 +20 every 2`: the same step in 9 of 10 changes, or nothing."""
    steps, gaps = [], []
    for values in notes:
        change = np.diff(values[1:])  # the first tick can still have the value of the note before
        at = np.flatnonzero(change)
        steps += np.abs(change[at]).tolist()
        gaps += np.diff(at).tolist()
    if len(steps) < 16 or not gaps:
        return ""
    (step, often), (every, regular) = (Counter(x).most_common(1)[0] for x in (steps, gaps))
    if often < 0.9 * len(steps) or regular < 0.9 * len(gaps):
        return ""
    if sum(x > 4 * step for x in steps) > len(notes) / 2:  # each note jumps back
        return ""
    first = {int(x[0]) for x in notes}
    reset = len(first) == 1 and len(notes) > 1
    values = np.concatenate([x[not reset :] for x in notes])
    ways = {bool(x[np.flatnonzero(x != x[0])[0]] < x[0]) for x in notes if (x != x[0]).any()}
    low, high, down = int(values.min()), int(values.max()), reset and ways == {True}
    text = f"{low:03x}..{high:03x} {'-' if down else '+'}{step:x}"
    if reset:
        sweep = Sweep(low, high, int(step), int(every), first.pop(), 2 if down else 1)
        true = [np.array_equal(sweep.alone(len(x)), x) for x in notes]
        if np.mean(true) < 0.9:  # it stays somewhere, or turns at other places
            return ""
        text += f" from {sweep.start:03x} reset"
    else:  # where the first note starts, which can have an older value in its first tick
        near = low <= begin[0] <= high and abs(int(begin[0]) - int(begin[1])) in (0, step)
        text += f" from {begin[0] if near or len(begin) < 2 else begin[1]:03x}"
    return text + (f" every {every}" if every > 1 else "")


def _ramp(values: list[int]) -> str:
    """`800 +20*30 -20*4`: the first value, then steps, or new values after a jump."""
    out = [f"{values[0]:03x}"]
    for a, b in zip(values, values[1:], strict=False):
        out.append(f"{b:03x}" if abs(b - a) > 0x100 else f"{'-' if b < a else '+'}{abs(b - a):x}")
    return _loop(out)


def _pauses(run: SidRun) -> range:
    """Every 8th tick, if the player does nothing in these, to be slower: no write, and a call that
    is much shorter than the others. Ticks without writes alone can also be a sound that rests."""
    busy = {int(cycle // run.tick) for cycle, *_ in run.dump}
    calls = np.array(run.play_cycles)
    idle = [t for t in np.flatnonzero(calls < 0.3 * np.median(calls)).tolist() if t not in busy]
    gaps = Counter(np.diff(idle).tolist()).most_common(1)
    if not gaps or gaps[0][0] < 3 or gaps[0][1] < 8:
        return range(0)
    step = gaps[0][0]
    pauses = range(idle[-1] % step, len(calls), step)
    if pauses[0] not in idle:  # the first call is often another one
        pauses = pauses[1:]
    return pauses if set(pauses) <= set(idle) else range(0)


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
    tick: float | None = None,
) -> Transcript:
    """Music from anywhere: a .sid, .tune or .dump, a program for VICE (.prg, .d64, .crt),
    a `Tune`, or what `run_sid` and `read_dump` return.

    `seconds`: default 180, or all of a tune or a dump. `subtune`: of a .sid, from 1. `tick`: cycles
    between two calls of the player, if they are not found.
    `emulator`: for a .sid "py65", the default, only a CPU and fast, or "vsid", a whole C64 from
    VICE. Programs always use "x64sc"."""
    kind = Path(source).suffix.lower() if isinstance(source, str | Path) else ""
    fitting = EMULATORS.get(kind, ())
    if emulator and emulator not in fitting:
        use = " or ".join(fitting) or "no emulator"
        raise ValueError(f"emulator {emulator!r} does not fit: {kind or 'this source'} uses {use}")
    title, chip, clock, found, pauses, length = "", None, sound.PAL, None, range(0), 0
    tune = None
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
        pauses = range(0) if tick else _pauses(source)
    elif isinstance(source, Tune):
        title, tune = source.title or title, source
        dump, found = source.dump(), source.tick
        length = source.at(len(source.bars) * source.rows_per_bar)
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
        length = min(length, int(seconds * clock // tick))
    return Transcript(title, dump, tick, clock, chip or 8580, pauses, length, tune)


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
