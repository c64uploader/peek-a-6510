"""Music from anywhere, as short text to read and learn from.

    print(transcribe("a.sid"))                       # its sounds, patterns and song
    transcribe("demo.prg").export("a.txt", "a.mp3")  # recorded in VICE

A song is the list of its writes to the SID, so it does not matter where it comes from. The text
has only facts from this list: times are in ticks, the calls of the player, and parts that come
again are patterns. Tempo, rows and bars are not in the list, so they are not in the text.
How to read it: references/music.md.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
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
from . import notes as reader
from . import patterns, score
from .registers import FRAME, cutoff, from_dump, note_name
from .tune import Tune

FRAMES = {sound.PAL: FRAME, sound.NTSC: sound.NTSC_FRAME}  # cycles
FILTERS = ("off", "low", "band", "low+band", "high", "low+high", "band+high", "low+band+high")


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
        if (whole or not start) and set(end) == {held[0]}:
            end = []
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

    def __post_init__(self) -> None:
        if sum(map(len, self._table[1])) < 4:
            raise ValueError("fewer than four notes: nothing to read")

    def __repr__(self) -> str:
        return self.overview()

    def __str__(self) -> str:
        parts = [self.overview(), "SOUNDS", self.sounds(), self._patterns.text()]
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
        lines.append(f"volume {self._changes(self.states[:, 24] & 15, 'x')}")
        if (self.states[:, 23] & 7).any():
            modes = [f"{FILTERS[m >> 4 & 7]} res {r >> 4:x}" for r, m in self.states[:, 23:25]]
            lines.append(f"filter {self._changes(modes)}")
            lines.append(f"cutoff {self._changes(cutoff(self.states), '03x')}")
        return Text("\n".join(lines))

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

    def sounds(self, voice: int | None = None) -> Text:
        """Each sound: its registers, tick by tick from the start of a note."""
        known = reader.registers(self._sounds, self.states)
        lines: list[str] = []
        full: list[tuple[str, dict[str, str]]] = []  # the sounds with all of their lines
        for s in self._sounds:
            voices = sorted({hit.voice + 1 for hit in s.hits})
            if voice and voice not in voices:
                continue
            tones = [number for hit in s.hits for _, number, _ in hit.parts]
            low, high = note_name(min(tones)), note_name(max(tones))
            count = len(s.hits)
            head = (
                f"{s.name} voice {'+'.join(map(str, voices))}: {count} note{'s' * (count > 1)}, "
                + (low if low == high else f"{low} to {high}")
            )
            shape = (s.shape.start, s.shape.held, s.shape.end)
            short = min(hit.stop - hit.start - hit.rest - hit.late for hit in s.hits)
            wave, adsr = (
                _held(*([text.format(*known[x]) for x in part] for part in shape), short)
                for text in ("{0:02x}", "{1:02x}/{2:02x}")
            )
            about = {"wave": wave, "adsr": adsr, "pitch": self._pitch(s, known)}
            if late := sum(hit.late for hit in s.hits):
                about["late"] = f"the end is a tick longer in {late} of the notes"
            about |= self._bend(s) | self._sweeps(s)
            # as an earlier sound, if that has the same kinds of lines, and two or more are equal
            alike = [
                (sum(len(about[k]) for k in both), -i)
                for i, (_, other) in enumerate(full)
                if other.keys() <= about.keys()
                and len(both := [k for k in other if other[k] == about[k] != "+0*"]) > 1
            ]
            if alike:
                name, before = full[-max(alike)[1]]
                head += f"; as {name}, but"
            else:
                before = {"pitch": "+0*"}
                full.append((s.name, about))
            lines += ["", head]
            lines += [f"  {k:7}{x}" for k, x in about.items() if before.get(k) != x]
        return Text("\n".join(lines[1:]))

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

    @staticmethod
    def _bend(s: reader.Sound) -> dict[str, str]:
        """How far a vibrato goes, in the notes that have one."""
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

    def _sweeps(self, s: reader.Sound) -> dict[str, str]:
        """Pulse width and filter: tick by tick if all notes have the same, or how far they go."""
        out: dict[str, str] = {}
        pulse, filtered = [], []
        for hit in s.hits:
            o, part = 7 * hit.voice, self.states[hit.start : hit.stop]
            if (part[:, o + 4] & 0x40).any():
                pulse.append(part[:, o + 2] | (part[:, o + 3] & 15) << 8)
            if (part[:, 23] >> hit.voice & 1).any():
                filtered.append(cutoff(part))
        for name, found in (("width", pulse), ("cutoff", filtered)):
            if not found:
                continue
            long = max(found, key=len)
            low, high = min(x.min() for x in found), max(x.max() for x in found)
            some = f"; in {len(found)} of the notes" if len(found) < len(s.hits) else ""
            if low == high:
                text = f"{low:03x}"
            elif (
                all((x == long[: len(x)]).all() for x in found)
                and len(ramp := _ramp(long.tolist())) <= 60
            ):
                text = ramp
            else:
                first = {int(x[0]) for x in found}
                text = f"{low:03x} to {high:03x}{_steps(long)}"
                text += f", starts at {first.pop():03x}" if len(first) == 1 else ""
            out[name] = text + some
        return out

    def music(self) -> Text:
        """The patterns, and what each voice plays."""
        return Text(self._patterns.text())

    def notes(self, first: int = 0, last: int | None = None, voice: int | None = None) -> Text:
        """The notes from one tick to another, without patterns: tick, voice, sound, pitches and
        length, ticks with the gate on, waveforms."""
        lines = []
        for hit in (hit for s in self._sounds for hit in s.hits):
            if hit.stop <= first or last is not None and hit.start > last:
                continue
            if voice and hit.voice != voice - 1:
                continue
            control = self.states[hit.start : hit.stop, 7 * hit.voice + 4]
            ends = [*(x[0] for x in hit.parts[1:]), hit.stop - hit.start]
            pitches = " ".join(
                f"{how}{note_name(number)}:{end - tick}"
                for (tick, number, how), end in zip(hit.parts, ends, strict=True)
            )
            waves = " ".join(dict.fromkeys(f"{x:02x}" for x in control[:16]))
            text = f"{hit.start} v{hit.voice + 1} @{hit.sound} {pitches} gate {(control & 1).sum()}"
            lines.append((hit.start, hit.voice, f"{text} | {waves}"))
        return Text("\n".join(text for *_, text in sorted(lines)))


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
    title, chip, clock, found, pauses = "", None, sound.PAL, None, range(0)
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
        title = source.title or title
        dump, found = source.dump(), source.tick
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
    return Transcript(title, dump, tick, clock, chip or 8580, pauses)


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
