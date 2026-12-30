"""Music from anywhere, as short text to read and learn from.

    print(transcribe("a.sid"))                     # its tempo, sounds and notes
    transcribe("demo.prg").export("a.txt", "a.mp3")  # recorded in VICE

A song is the list of its writes to the SID, so it does not matter where it comes from. The text
groups, counts and folds repeats. It does not say what a sound or a note is for.
How to read it: references/compose.md.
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

from . import sound, tune
from ._text import Text
from .sound import Dump, SidRun, np
from .tune import Tune

FRAMES = {sound.PAL: tune.FRAME, sound.NTSC: sound.NTSC_FRAME}  # cycles
FILTERS = ("off", "low", "band", "low+band", "high", "low+high", "band+high", "low+band+high")
ALIKE = 12  # ticks in which two notes must have the same waveforms to count as one sound
START = 24  # ticks from the start of a note in which the sounds view compares notes


# 1. Writes to registers per tick --------------------------------------------------------------


def registers(dump: Dump, tick: float) -> tuple[np.ndarray, list[list[int]]]:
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


# 3. A transcript --------------------------------------------------------------------------------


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
        return registers(self.dump, self.tick)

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
    def grid(self) -> tuple[float, float, float]:
        """Ticks in a row, tick of row 0, share of the notes on a row."""
        return _grid(sorted({hit.start for hits in self.hits for hit in hits}))

    def row(self, start: int) -> int:
        size, first, _ = self.grid
        return round((start - first) / size)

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
        out = {
            "wave": [f"{x:02x}" for x in control],
            "adsr": [f"{x:02x}/{y:02x}" for x, y in part[:, o + 5 : o + 7]],
            "pitch": [
                "." if c & 8 else f"={q:04x}" if c & 0x80 else f"{round(x - note, 1) + 0:+g}"
                for x, c, q in zip(line, control, frequency, strict=True)
            ],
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
        order = sorted(found.items(), key=lambda x: (x[0][0], -len(x[1])))
        return [(f"S{n}", notes) for n, (_, notes) in enumerate(order, 1)]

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
        size, _, near = self.grid
        seconds = len(self.states) * self.tick / self.clock
        last = max(hit.start for hits in self.hits for hit in hits)
        lines = [
            f"{self.title or 'no title'}: {seconds:.0f} s, "
            f"{self.row(last) // self.bar + 1} bars of {self.bar} rows, {size:.4g} ticks per row, "
            f"{self.tick:g} cycles per tick; {near:.0%} of the notes start on a row"
        ]
        if near < 0.9:
            lines.append("The tempo changes, or notes start between rows: bars and rows can be off")
        for voice, hits in enumerate(self.hits):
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
        step = max(1, round(size * self.bar))
        for name, x, base in (
            ("volume", self.states[:, 24] & 15, "d"),  # as in the text of a tune
            ("cutoff", cutoff(self.states), "x"),
        ):
            top = [f"{x[i : i + step].max():{base}}" for i in range(0, len(x), step)]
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
            played = Counter(tune.note_name(note) for _, note, _ in notes).most_common(8)
            rows = Counter(max(1, self.row(h.stop) - self.row(h.start)) for h, _, _ in notes)
            lines += [
                "",
                f"{name} voice {hit.voice + 1}: {len(notes)} notes: "
                f"{' '.join(f'{x}*{n}' for x, n in played)}; rows: "
                f"{' '.join(f'{x}*{n}' for x, n in rows.most_common(5))}; "
                f"shown: {self.place(hit.start)}",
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
        """The notes of each voice, bar by bar, as `row:note/sound`."""
        lines = []
        for v, notes in enumerate(self._named):
            if not notes or voice and v != voice - 1:
                continue
            lines.append(f"voice {v + 1}")
            bars = defaultdict(list)
            for hit, note, name, _ in notes:
                bar, row = divmod(self.row(hit.start), self.bar)
                bars[bar + 1].append((row, note, name))
            seen: dict[tuple, tuple[int, int]] = {}
            for bar in range(1, max(bars) + 1):
                cells = bars[bar]
                first = cells[0][1] if cells else 0
                shape = tuple((row, note - first, name) for row, note, name in cells)
                if cells and shape in seen:
                    old, base = seen[shape]
                    moved = f" {first - base:+d}" if first != base else ""
                    lines.append(f"{bar}: = bar {old}{moved}")
                    continue
                seen[shape] = bar, first
                text = " ".join(f"{row}:{tune.note_name(note)}/{name}" for row, note, name in cells)
                lines.append(f"{bar}: {text or '-'}")
        return Text("\n".join(lines))

    def notes(self, first: int = 1, last: int | None = None, voice: int | None = None) -> Text:
        """Every note of some bars: `bar.row`, voice, length, gate, waveforms and pitch."""
        lines = []
        for v, notes in enumerate(self._named):
            for hit, note, name, columns in notes:
                bar = self.row(hit.start) // self.bar + 1
                if bar < first or last and bar > last or voice and v != voice - 1:
                    continue
                rows = (hit.stop - hit.start) / self.grid[0]
                text = (
                    f"{self.place(hit.start)} v{v + 1} {tune.note_name(note)}/{name} "
                    f"rows {rows:.3g} gate {hit.off - hit.start} | "
                    f"{' '.join(dict.fromkeys(columns['wave'][:16]))} | {fold(columns['pitch'], 8)}"
                )
                lines.append((bar, v, hit.start, text))
        return Text("\n".join(text for *_, text in sorted(lines)))


SECONDS = 180  # of a source that has no end


def transcribe(
    source: str | Path | Tune | SidRun | Dump,
    seconds: float | None = None,
    *,
    subtune: int | None = None,
    bar: int | None = None,
    tick: float | None = None,
) -> Transcript:
    """Music from anywhere: a .sid, .tune or .dump, a program for VICE (.prg, .d64, .crt),
    a `Tune`, or what `run_sid` and `read_dump` return.

    `seconds`: default 180, or all of a tune or a dump. `subtune`: of a .sid, from 1. `bar`: rows
    in a bar, default 16. `tick`: cycles between two calls of the player, if they are not found."""
    title, chip, clock, found = "", None, sound.PAL, None
    if isinstance(source, str | Path):
        path = Path(source)
        title, kind = path.stem, path.suffix.lower()
        if kind == ".tune":
            source = tune.load(path)
        elif kind == ".dump":
            about = sound.dump_header(path)
            title = about.get("title", title)
            clock = int(about.get("clock", clock))
            found = float(about["tick"]) if "tick" in about else None
            source = sound.read_dump(path, 0 if found else None)
        elif kind == ".sid":
            try:
                source = sound.run_sid(path, subtune, seconds or SECONDS)
            except sound.UnsupportedSid:  # it needs a whole C64
                source = _record(path, seconds or SECONDS, subtune)
        elif kind in (".prg", ".d64", ".crt"):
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
