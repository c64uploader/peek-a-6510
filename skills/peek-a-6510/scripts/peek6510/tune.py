"""SID music as short text: read it, play it, change it.

One line of text is one bar, or one instrument. `parse` turns the text into a `Tune`,
which gives the SID registers of every tick, a register log for `peek6510.sound`, or sound.
`peek6510.transcribe` writes the same text from a .sid file. Syntax: references/tune.md.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache, cached_property
from pathlib import Path

from . import sound
from ._text import Text
from .sound import Log, np

FM_PERIOD = 160  # cycles between two samples of a filter with `fm`
FRAME = 19656  # cycles of a PAL frame, the time between two player calls unless a tune has its own
WAVES = {"tri": 0x11, "saw": 0x21, "pulse": 0x41, "noise": 0x81}
PITCHES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B")

_NOTE = re.compile(r"([A-G])(#|b)?(-?\d)$")
_LENGTH = r"(?:\d+\.?\d*|\.\d+)"
_OPTIONS = {  # option -> smallest and largest number of values
    "adsr": (2, 2), "step": (1, 1), "every": (1, 1), "start": (1, 1), "vib": (2, 2),
    "after": (1, 1), "rise": (1, 1), "gateoff": (1, 1), "pitch": (1, 999), "wave": (1, 999),
    "hr": (1, 1), "reset": (0, 0), "glide": (1, 2),
}  # fmt: skip


class TuneError(ValueError):
    """The text has mistakes. `problems` lists all of them, each with its line."""

    def __init__(self, problems: Sequence[str]) -> None:
        more = [f"and {len(problems) - 10} more"] if len(problems) > 10 else []
        super().__init__("\n".join([*problems[:10], *more]))
        self.problems = list(problems)


def midi(name: str) -> int:
    """Number of a note: C4 = 60, A4 = 69."""
    m = _NOTE.match(name)
    if not m:
        raise ValueError(f"cannot read the note `{name}`; notes look like C4, Eb5 or F#3")
    return PITCHES[m[1]] + {"#": 1, "b": -1, None: 0}[m[2]] + 12 * (int(m[3]) + 1)


def note_name(number: int) -> str:
    return f"{NAMES[number % 12]}{number // 12 - 1}"


@cache
def frequency(number: float) -> int:
    """Value of the SID frequency register on a PAL machine."""
    return min(65535, round(440 * 2 ** ((number - 69) / 12) * 2**24 / sound.PAL))


# 1. Instruments -------------------------------------------------------------------------------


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
    mode: int  # bits 4 to 7 of $D418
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
    hard_restart: int = 3  # ticks of hard restart before the next note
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

    def frequency(self, pitch: int, j: int) -> tuple[int, int]:
        """Frequency register in tick `j` of a note without vibrato, and how much higher the
        next semitone is: 0 for a fixed frequency. `pitch` counts 1/256 semitones.

        Only whole numbers and no division, so that player.s gets the same values."""
        value = self.pitch[j]
        if value >= FIXED:
            return value - FIXED, 0
        semitone, part = divmod(pitch + value, 256)
        low = frequency(semitone)
        step = frequency(semitone + 1) - low
        return low + (step * part + 128 >> 8), step


@cache
def sine(period: int) -> list[int]:
    """One swing of a vibrato without its sign, 0 to 255."""
    return [round(255 * abs(math.sin(2 * math.pi * n / period))) for n in range(period)]


def _wave(period: int, clock: int, swing: int) -> int:
    phase = clock % period
    bend = swing * sine(period)[phase] + 128 >> 8
    return bend if 2 * phase < period else -bend


_HEX = r"[0-9a-f]+"
_BEND = r"=[0-9a-f]{1,4}|[+-]\d+(?:\.\d+)?"


def _bend(word: str) -> int:
    return FIXED + int(word[1:], 16) if word[0] == "=" else round(float(word) * 256)


def _table(option: str, words: Sequence[str], limit: int = 0) -> Table:
    """`41 40*3 loop 200>a00*100`: values, ramps, and where to go back to."""
    parts: list[tuple[int, int, int]] = []
    loop = end = None
    for word in words:
        if word == "loop":
            if loop is not None:
                raise ValueError(f"`{option}` has two loops")
            loop = len(parts)
            continue
        value = _HEX if limit else _BEND
        found = re.fullmatch(rf"({value})(?:>({value}))?(?:\*(\d+))?", word)
        if not found:
            example = "`41`, `41*3`" if limit else "`+12`, `-0.5` or `=1c00`"
            raise ValueError(f"cannot read {option} `{word}`; use {example}")
        first, last, count = found.groups()
        a, b = ((int(x, 16) if limit else _bend(x)) if x else None for x in (first, last))
        assert a is not None
        if limit and max(a, b or 0) > limit:
            raise ValueError(f"values go from 0 to {limit:x}")
        ticks = int(count or 1)
        if not 0 < ticks < 0x10000:
            raise ValueError(f"`{word}`: a value takes 1 to 65535 ticks")
        if b is None:
            parts.append((a, a, ticks))
        elif option == "wave":
            raise ValueError("`wave` has no ramps: its values are switches")
        elif not count:
            raise ValueError(f"a ramp needs its ticks, such as `{word}*12`")
        elif (a >= FIXED) != (b >= FIXED):
            raise ValueError(f"`{word}`: both ends need `=`, or none")
        else:
            parts.append((a, b, ticks))
        end = b
    if loop == len(parts):
        raise ValueError(f"`loop` in `{option}` needs values after it")
    if loop is None and end is not None:
        parts.append((end, end, 1))
    return table(parts, loop)


def _reset(sweep: Sweep) -> Table:
    """The sweep as a table, which starts again with each note."""

    def glide(a: int, b: int) -> tuple[int, int, int]:
        return a, b, max(1, round(abs(b - a) * sweep.every / sweep.step))

    top, low = sweep.high, sweep.low
    if sweep.start > top:
        return table([glide(sweep.start, low), glide(low, top), glide(top, low)], 1)
    first = (glide(sweep.start, top),) if sweep.start < top else ()
    return table([*first, glide(top, low), glide(low, top)], len(first))


_MODES = {"low": 0x10, "band": 0x20, "high": 0x40}


def _parse_filter(name: str, words: Sequence[str]) -> Filter:
    modes = words[0].split("+")
    if not set(modes) <= set(_MODES):
        raise ValueError("a filter starts with low, band or high, or some of them: `low+high`")
    options: dict[str, list[str]] = {"cutoff": []}
    target = options["cutoff"]
    for word in words[1:]:
        if word in ("res", "voices", "mute3", "fm"):
            target = options[word] = []
        else:
            target.append(word)
    if not options["cutoff"]:
        raise ValueError("the cutoff is missing: `low 480`, from 000 to 7ff")
    res = options.get("res", ["0"])
    if len(res) != 1 or not re.fullmatch(r"[0-9a-f]", res[0]):
        raise ValueError("`res` needs one digit, 0 to f")
    voices = options.get("voices", ["1", "2", "3"])
    if not voices or not set(voices) <= {"1", "2", "3"}:
        raise ValueError("`voices` needs some of 1 2 3")
    if options.get("mute3"):
        raise ValueError("`mute3` takes no value")
    fm = options.get("fm", ["0"])
    if (
        len(fm) != 1
        or not re.fullmatch(r"[0-9a-f]{1,2}", fm[0])
        or ("fm" in options) != (int(fm[0], 16) > 0)
    ):
        raise ValueError("`fm` needs its depth, 1 to ff: how far voice 3 moves the cutoff")
    mode = sum(_MODES[word] for word in set(modes)) | (0x80 if "mute3" in options else 0)
    cutoff = _table("cutoff", options["cutoff"], 0x7FF)
    bits = sum(1 << int(v) - 1 for v in set(voices))
    return Filter(name, mode, cutoff, int(res[0], 16), bits, int(fm[0], 16))


def _parse_instrument(
    name: str, words: Sequence[str], filters: Mapping[str, Filter] | None = None
) -> Instrument:
    if not words or words[0] not in WAVES:
        raise ValueError(f"an instrument starts with {', '.join(WAVES)}")
    wave, shape, options = WAVES[words[0]], [], {}
    target = shape
    words = list(words[1:])
    chosen = None
    if "filter" in words:
        at = words.index("filter")
        known = filters or {}
        if words[at + 1 : at + 2] == [] or words[at + 1] not in known:
            raise ValueError(
                f"`filter` needs the name of a filter: {', '.join(known) or 'none yet'}"
            )
        chosen = known[words[at + 1]]
        del words[at : at + 2]
    for word in words:
        if word in _OPTIONS:
            if word in options:
                raise ValueError(f"`{word}` is there twice")
            target = options[word] = []
        elif word == "now" and target is options.get("glide"):
            target.append(word)
        elif word[0].isalpha() and not re.fullmatch(
            r"loop|[0-9a-f]+([->][0-9a-f]+)?(\*\d+)?", word
        ):
            raise ValueError(f"unknown option `{word}`; options: {', '.join(_OPTIONS)}")
        else:
            target.append(word)
    for option, values in options.items():
        least, most = _OPTIONS[option]
        if not least <= len(values) <= most:
            need = f"needs {least} value{'s' if least > 1 else ''}" if most else "takes no value"
            raise ValueError(f"`{option}` {need}")
    if "adsr" not in options:
        raise ValueError(
            "`adsr` is missing: attack-decay and sustain-release, such as `adsr 2d 58`"
        )
    for option, base in {
        "step": "sweep",
        "every": "sweep",
        "start": "sweep",
        "reset": "sweep",
    }.items():
        if option in options and not (shape and "-" in shape[0]):
            raise ValueError(f"`{option}` needs a {base}, such as `pulse 5-8 step 4`")
    if ("after" in options or "rise" in options) and "vib" not in options:
        raise ValueError("`after` and `rise` belong to `vib`")
    if "gateoff" in options and "wave" in options:
        raise ValueError("use `gateoff` or `wave`, not both: `wave` can switch the gate off too")
    ad, sr = (int(word, 16) if re.fullmatch(_HEX, word) else -1 for word in options["adsr"])
    if not (0 <= ad <= 0xFF and 0 <= sr <= 0xFF):
        raise ValueError("the two values of `adsr` go from 0 to ff")

    control = _table("wave", options.get("wave", [f"{wave:x}"]), 0xFF)
    if "gateoff" in options:
        control = _table("wave", [f"{wave:x}*{options['gateoff'][0]}", f"{wave & 0xFE:x}"], 0xFF)
    width: Table | Sweep
    limit = "([0-9a-f]|[0-9a-f]{3})"
    if shape and (sweep := re.fullmatch(f"{limit}-{limit}", shape[0])):
        low, high = (int(x if len(x) == 3 else f"{x}00", 16) for x in sweep.groups())
        if low >= high:
            raise ValueError("a sweep goes from a low to a high width: `5-8` or `380-c80`")
        first, last = low, high | (0xFF if len(sweep[2]) == 1 else 0)
        low |= 0xFF if len(sweep[1]) == 1 else 0  # `5` is all of 500 to 5ff
        width = Sweep(
            low,
            high,
            step=int(options.get("step", ["4"])[0], 16),
            every=int(options.get("every", ["1"])[0]),
            start=int(options.get("start", [f"{first:x}"])[0], 16),
        )
        if not 0 < width.step <= 0x100 or width.every < 1 or not first <= width.start <= last:
            raise ValueError("a sweep needs step 1-100, every 1 or more, start inside its range")
        if low - width.step < -1 or high + width.step > 0x1000:
            raise ValueError("this step can go past 000 or fff: use a smaller step or range")
        if "reset" in options:
            width = _reset(width)
    else:
        width = _table("pulse", shape or ["800"], 0xFFF)
    pitch = _table("pitch", options.get("pitch", ["+0"]))
    vibrato = None
    if "vib" in options:
        period, depth = options["vib"]
        after, rise = (int(options.get(key, ["20"])[0]) for key in ("after", "rise"))
        vibrato = int(period), float(depth), after, rise
        if vibrato[0] < 2:
            raise ValueError("a vibrato swing takes 2 ticks or more")
    restart = int(options.get("hr", ["3"])[0])
    glide, *now = options.get("glide", ["0"])
    if "glide" in options and not re.fullmatch("[1-7]", glide):
        raise ValueError("`glide` goes from 1, fast, to 7, slow")
    if now not in ([], ["now"]):
        raise ValueError("after its speed, `glide` takes only `now`: `glide 1 now`")
    return Instrument(
        name, control, ad, sr, width, pitch, vibrato, restart, chosen, int(glide), bool(now)
    )


# 2. The tune ----------------------------------------------------------------------------------


@dataclass(repr=False)
class Note:
    """One attack. Pitches that follow without an attack are in `ties`."""

    voice: int  # 0..2
    row: int  # from the start of the tune
    rows: int
    pitch: int  # as in `midi`
    instrument: Instrument
    ties: list[tuple[int, int]] = field(default_factory=list)  # (rows after `row`, pitch)
    slides: dict[int, int] = field(
        default_factory=dict
    )  # ties that slide: rows after `row`, length

    @property
    def end(self) -> int:
        return self.row + self.rows

    def __repr__(self) -> str:
        name = f"@{self.instrument.name} {note_name(self.pitch)}:{self.rows}"
        return f"<voice {self.voice + 1} row {self.row} {name}>"


@dataclass(frozen=True)
class Play:
    """A filter in the fourth column of the bars."""

    row: int
    rows: int
    filter: Filter


@dataclass(frozen=True)
class Bar:
    label: str  # "Hymn.3": section and bar, as in the text
    volume: int
    line: int
    tempo: float  # ticks per row

    @property
    def row_time(self) -> int:
        """Ticks per row times 65536, as player.s counts them. Compare this, not `tempo`."""
        return round(self.tempo * 65536)


@dataclass(frozen=True, repr=False)
class Tune:
    tempo: float
    rows_per_bar: int
    instruments: dict[str, Instrument]
    bars: list[Bar]
    notes: list[Note]
    tick: int = FRAME  # cycles from one tick to the next; shorter in a multispeed tune
    text: str = field(default=Text(), compare=False)
    plays: list[Play] = field(default_factory=list)

    def __repr__(self) -> str:
        places = ", ".join(f"{name} {n}" for name, n in self.sections.items())
        return (
            f"<Tune {self.seconds:.0f} s, {len(self.bars)} bars of {self.rows_per_bar} rows, "
            f"tempo {self._tempos}; first bars: {places}; "
            f"instruments: {' '.join(self.instruments)}>"
        )

    @property
    def _tempos(self) -> str:
        out = [f"{self.bars[0].tempo:g}"]
        out += [f"{self.bars[r // self.rows_per_bar].tempo:g}" for r in self.tempo_changes]
        return " ".join(out[:6]) + (" ..." if len(out) > 6 else "")

    def show(self, *names: str) -> Text:
        """The lines of these sections, instruments, filters, chords or arpeggio patterns."""
        lines, wanted = self.text.splitlines(), set()
        for name in names:
            found = {b.line for b in self.bars if b.label.rsplit(".", 1)[0] == name}
            found |= {
                n
                for n, line in enumerate(lines, 1)
                if re.match(
                    rf"(ins|chord|arp|filter)\s+{re.escape(name)}\s|{re.escape(name)}:\s*$", line
                )
            }
            if not found:
                raise ValueError(f"nothing is called `{name}`")
            wanted |= found
        return Text("\n".join(lines[n - 1] for n in sorted(wanted)))

    def edit(self, *changes: str) -> Tune:
        """The tune with other text: `edit(old, new)`, or `edit(old, new, old, new)` in one go.

        Each `old` must be in the text exactly once."""
        text = self.text
        for old, new in zip(changes[::2], changes[1::2], strict=True):
            if (count := text.count(old)) != 1:
                raise ValueError(f"`{old}` is in the text {count} times, not once")
            text = text.replace(old, new)
        return parse(text)

    def save(self, path: str | Path, first: int = 1, last: int | None = None) -> None:
        """Write the text (.tune), sound (.wav, .sidlog; also for some bars only), or a program
        for a C64 (.prg, .sid, or .inc: the data for player.s)."""
        path = Path(path)
        if path.suffix == ".tune":
            if first != 1 or last:
                raise ValueError("a .tune holds all bars")
            path.write_text(self.text)
        elif path.suffix == ".wav":
            x = self.render(first, last)
            sound.write_wav(path, x / max(float(abs(x).max()), 1e-9) * 0.9)
        elif path.suffix == ".sidlog":
            log = self.log(first, last)
            before = [0] + [cycle for cycle, _, _ in log]
            path.write_text(
                "".join(f"{c - b} {reg} {v}\n" for b, (c, reg, v) in zip(before, log, strict=False))
            )
        elif path.suffix in (".prg", ".sid", ".inc"):
            from . import player

            if first != 1 or last:
                raise ValueError(f"a {path.suffix} holds all bars")
            if path.suffix == ".inc":
                path.write_text(player.data(self))
            else:
                player.build(self, path)
        else:
            raise ValueError(f"{path}: use .tune, .wav, .sidlog, .prg, .sid or .inc")

    @cached_property
    def _starts(self) -> list[int]:
        """Start of each bar, and the end: ticks times 65536, as player.s counts them."""
        out = [0]
        for bar in self.bars:
            out.append(out[-1] + self.rows_per_bar * bar.row_time)
        return out

    def _time(self, row: int) -> int:
        n = min(row // self.rows_per_bar, len(self.bars) - 1)
        rows = row - n * self.rows_per_bar
        return self._starts[n] + rows * self.bars[n].row_time

    @cached_property
    def tempo_changes(self) -> list[int]:
        """Rows with another tempo than before."""
        pairs = enumerate(zip(self.bars, self.bars[1:], strict=False), 1)
        return [n * self.rows_per_bar for n, (a, b) in pairs if a.row_time != b.row_time]

    def slide_step(self, row: int, rows: int, start: int, end: int) -> int:
        """What a slide adds in a tick, in 1/65536 semitones. It arrives in its last tick."""
        time = self._time(row + rows) - self._time(row)
        ticks = time >> 16
        if time & 0xFFFF == 0 and any(b.row_time & 0xFFFF for b in self.bars):
            ticks -= 1  # the rounding of `at` can take one
        size = -(-(abs(end - start) << 16) // max(1, ticks))
        return size if end >= start else -size

    def at(self, row: int) -> int:
        """First tick of a row, from the start of the tune: rounded, and a half to even."""
        time = self._time(row) + 0x8000
        tick = time >> 16
        return tick - 1 if time & 0xFFFF == 0 and tick & 1 else tick

    @property
    def seconds(self) -> float:
        return self.at(len(self.bars) * self.rows_per_bar) * self.tick / sound.PAL

    @property
    def sections(self) -> dict[str, int]:
        """Name of each section and its first bar, from 1."""
        return {
            bar.label.rsplit(".", 1)[0]: n
            for n, bar in enumerate(self.bars, 1)
            if bar.label.endswith(".1")
        }

    def registers(self, ring: int = 25) -> np.ndarray:
        """All 25 registers of every tick. `ring` ticks follow, in which the last notes fade.

        While a filter with `fm` plays, $D416 is its value with voice 3 at its lowest."""
        return self._registers(ring)[0]

    def _registers(self, ring: int = 25) -> tuple[np.ndarray, np.ndarray]:
        """The registers, and the depth of `fm` in each tick."""
        end = self.at(len(self.bars) * self.rows_per_bar) + 1
        table = np.zeros((end + ring, 25), np.int64)
        for n, bar in enumerate(self.bars):  # from the first whole tick in the bar
            table[-(-self._starts[n] >> 16) :, 24] = bar.volume
        spans = [(self.at(note.row), self.at(note.row + note.rows), note) for note in self.notes]
        widths = _widths(spans)
        clocks = [0, 0, 0]  # vibrato clock of each voice; stands still on the first tick of notes
        for voice in range(3):
            mine = [span for span in spans if span[2].voice == voice]
            nexts = [start for start, _, _ in mine][1:] + [end + ring]
            was = 0  # frequency of the tick before, without vibrato
            part = table[:, 7 * voice : 7 * voice + 7]
            for (start, stop, note), following in zip(mine, nexts, strict=False):
                s, length = note.instrument, stop - start
                moves = {self.at(note.row + rows) - start: end for rows, end in note.ties}
                slides = {
                    self.at(row) - start: self.slide_step(row, rows, a, b)
                    for row, rows, a, b in note_slides(note)
                }
                changes = [
                    self.at(r) - start for r in self.tempo_changes if note.row < r < note.end
                ]
                # not before the last tie or change of the tempo
                restart = min(s.hard_restart, length - max([0, *moves, *changes]))
                pitch, target, slide = note.pitch << 16, note.pitch << 16, 0
                swing = 0  # of the vibrato, in steps of the frequency register
                made = None
                left = 0  # of a glide, in steps of the frequency register
                for j in range(length):
                    clocks[voice] += j > 0
                    jumps = j in moves and j not in slides and pitch != moves[j] << 16
                    if j in moves:
                        target, slide = moves[j] << 16, slides.get(j, 0)
                        pitch = pitch if j in slides else target
                    if pitch != target:
                        pitch += slide
                        if pitch >= target if slide > 0 else pitch <= target:
                            pitch = target
                    q, step = s.frequency(pitch >> 8, j)
                    if s.glide and was and (j == 0 or jumps):
                        left = max(-0x8000, min(0x7FFF, q - was))
                    if j == 0 and not s.glide_now:
                        q = was if left else q
                    elif left:
                        left -= left >> s.glide or 1
                        q -= left
                    was = q = q & 0xFFFF
                    if s.vibrato and j > s.vibrato[2]:
                        full, shift, growth = s.swing
                        grown = min(full * 256, (j - s.vibrato[2]) * growth) >> 8
                        # the player has time for one voice per tick
                        if made != (step, grown) and (start + j) % 3 == voice:
                            made = step, grown
                            swing = (step * grown + 128 >> 8) << shift
                        if s.pitch[j] < FIXED:
                            q += _wave(s.vibrato[0], clocks[voice], swing)
                    q &= 0xFFFF
                    w = widths[start + j, voice]
                    control, ad, sr = s.control[j], s.ad, s.sr
                    if j > 0 and length - j <= restart:
                        control, ad, sr = s.control.values[-1] & 0xFE, 0, 0
                    if j > 0 and j == length - 1:
                        control &= 0xFE
                    part[start + j] = q & 255, q >> 8, w & 255, w >> 8, control, ad, sr
                part[stop:following] = part[stop - 1]
                part[stop:following, 4] &= 0xFE
        return table, self._filter(table)

    @property
    def first_filtered(self) -> int:
        """Bits of the voices whose first note has a filter."""
        first = {note.voice: note for note in reversed(self.notes)}
        return sum(1 << voice for voice, note in first.items() if note.instrument.filter)

    def _filter(self, table: np.ndarray) -> np.ndarray:
        """Write the filter registers of every tick, and return the depth of `fm`.

        A filter in the fourth column decides alone. Otherwise the newest note with a filter
        moves the cutoff, and each voice is filtered if its last note has a filter."""
        starts: dict[int, list[Note]] = {}
        for note in sorted(self.notes, key=lambda note: -note.voice):  # voice 1 comes last
            starts.setdefault(self.at(note.row), []).append(note)
        plays = {self.at(play.row): play.filter for play in self.plays}
        ends = {self.at(play.row + play.rows) for play in self.plays}
        firsts = [(f, 0, x) for f, x in plays.items()] + [
            (f, 1, note.instrument.filter)
            for f, notes in starts.items()
            for note in notes
            if note.instrument.filter
        ]
        depth = np.zeros(len(table), np.int64)
        if not firsts:
            return depth
        # type, resonance and voices before the first note: a change of them can click
        now = min(reversed(firsts), key=lambda item: item[:2])[2]
        began, voices, alone = None, self.first_filtered, False
        for f in range(len(table)):
            alone = alone and f not in ends
            for note in starts.get(f, []):
                bit = 1 << note.voice
                voices = voices | bit if note.instrument.filter else voices & ~bit
                if note.instrument.filter and not alone and f not in plays:
                    now, began = note.instrument.filter, f
            if f in plays:
                now, began, alone = plays[f], f, True
            cutoff = now.cutoff[0 if began is None else f - began]
            table[f, 21:24] = (
                0 if now.fm else cutoff & 7,
                now.upper(cutoff),
                now.res << 4 | (now.voices if alone else voices),
            )
            table[f, 24] |= now.mode
            depth[f] = now.fm
        return depth

    def log(self, first: int = 1, last: int | None = None) -> Log:
        """Register writes of bars `first` to `last`, for everything in `peek6510.sound`."""
        bars, last = len(self.bars), last or len(self.bars)
        if not 1 <= first <= last <= bars:
            raise ValueError(f"the tune has bars 1 to {bars}")
        table, depth = self._registers()
        stop = len(table) if last == bars else self.at(last * self.rows_per_bar)
        part = slice(self.at((first - 1) * self.rows_per_bar), stop)
        log = to_log(table[part], self.tick)
        return _fm(log, table[part], depth[part], self.tick) if depth[part].any() else log

    def render(self, first: int = 1, last: int | None = None, chip: int = 6581) -> np.ndarray:
        """Samples of bars `first` to `last`, as from `sound.render`."""
        log = self.log(first, last)
        return sound.render(log, chip=chip, end=(log[-1][0] // self.tick + 1) * self.tick)


def note_slides(note: Note) -> list[tuple[int, int, int, int]]:
    """Row, rows, first and last pitch of the slides in a note."""
    points = [(0, note.pitch), *note.ties]
    return [
        (note.row + at, note.slides[at], before, pitch)
        for (_, before), (at, pitch) in zip(points, points[1:], strict=False)
        if at in note.slides
    ]


def _widths(spans: Sequence[tuple[int, int, Note]]) -> dict[tuple[int, int], int]:
    """Pulse width by (tick, voice).

    A sweep belongs to its instrument and goes on in the next note, also in another voice.
    Its direction and its wait belong to the voice."""
    out: dict[tuple[int, int], int] = {}
    moving: dict[int, list[tuple[int, int, str, Sweep]]] = {}
    for start, stop, note in spans:
        width = note.instrument.width
        for j in range(stop - start):
            if isinstance(width, Sweep):
                moving.setdefault(start + j, []).append(
                    (-note.voice, j, note.instrument.name, width)
                )
            else:
                out[start + j, note.voice] = width[j]
    value: dict[str, int] = {}
    direction, wait = [1, 1, 1], [0, 0, 0]
    for f in sorted(moving):
        for minus, j, name, sweep in sorted(moving[f], key=lambda item: item[0]):
            voice = -minus
            now = value.setdefault(name, sweep.start)
            if j > 0:
                if wait[voice] > 0:
                    wait[voice] -= 1
                else:
                    wait[voice] = sweep.every - 1
                    now = (now + direction[voice] * sweep.step) & 0xFFF
                    if direction[voice] > 0 and now >= sweep.high:
                        direction[voice] = -1
                    elif direction[voice] < 0 and now <= sweep.low:
                        direction[voice] = 1
                    value[name] = now
            out[f, voice] = now
    return out


def to_log(registers: np.ndarray, tick: int = FRAME) -> Log:
    """The changes in a table of 25 registers per tick, as a list of register writes."""
    log: Log = []
    last = [-1] * 25
    for f, row in enumerate(registers.tolist()):
        for reg, value in enumerate(row):
            if value != last[reg]:
                voice, part = divmod(reg, 7)
                delay = 300 + 400 * voice + 14 * part if voice < 3 else 1700 + reg
                log.append((f * tick + delay, reg, value))
                last[reg] = value
    return log


def _fm(log: Log, registers: np.ndarray, depth: np.ndarray, tick: int) -> Log:
    """The log with the fast cutoff of the ticks in which `fm` is on."""
    begin = np.arange(len(registers)) * tick + 1200  # when the values of a tick reach voice 3
    speed = registers[:, 14] | registers[:, 15] << 8
    phase, phases = 0, []  # of its oscillator, at `begin`
    for step, control in zip(speed.tolist(), registers[:, 18].tolist(), strict=True):
        phase = 0 if control & 8 else phase
        phases.append(phase)
        phase = 0 if control & 8 else (phase + step * tick) % (1 << 24)
    on = np.flatnonzero(depth)
    time = np.arange(on[0] * tick, (on[-1] + 1) * tick, FM_PERIOD)
    time = time[depth[time // tick] > 0]
    at = np.maximum(0, (time - 1200) // tick)
    control = registers[at, 18]
    now = np.array(phases)[at] + np.where(control & 8, 0, speed[at] * (time - begin[at]))
    now %= 1 << 24
    tri = np.where(now >> 23, ~(now >> 15), now >> 15) & 0xFF
    width = registers[at, 16] | registers[at, 17] << 8
    out = np.full(len(time), 0xFF)  # combined waves: about the bits that all of them have
    for bit, wave in ((0x10, tri), (0x20, now >> 16), (0x40, (now >> 12 >= width) * 0xFF)):
        out &= np.where(control & bit, wave, 0xFF)
    out = np.where(control & 0x70, out, 0)
    values = registers[time // tick, 22] + (out * depth[time // tick] >> 8)
    fast = [(int(c), 22, int(v)) for c, v in zip(time, values, strict=True)]
    slow = [w for w in log if w[1] != 22 or not depth[w[0] // tick]]
    off = np.flatnonzero((depth[1:] == 0) & (depth[:-1] > 0)) + 1  # back to the plain cutoff
    slow += [(int(f) * tick + 1722, 22, int(registers[f, 22])) for f in off]
    return sorted({*slow, *fast})


def load(path: str | Path) -> Tune:
    return parse(Path(path).read_text())


# 3. The text ----------------------------------------------------------------------------------

Event = tuple[
    str, int, int, Instrument | Filter | None
]  # note, tied, slide, filter, > or .; pitch; rows
Cell = list[Event]


@dataclass
class _Line:
    volume: int
    cells: list[Cell]
    label: str
    line: int
    tempo: float | None = None  # a change before this bar


_ZERO = Table(((0, 1, 0),))
UNKNOWN = Instrument("", _ZERO, 0, 0, _ZERO, _ZERO)
_NO_FILTER = Filter("", 0, _ZERO)  # stands in for an instrument with a mistake


class _Parser:
    def __init__(self) -> None:
        self.tempo, self.bar, self.unit, self.tick = 3.0, 32, 1, FRAME
        self.instruments: dict[str, Instrument] = {}
        self.chords: dict[str, list[int]] = {}
        self.filters: dict[str, Filter] = {}
        self.arps: dict[str, tuple[Instrument | None, list[tuple[int | None, float]]]] = {}
        self.sections: dict[str, list[_Line]] = {}
        self.section = ""
        self.volume = 15
        self.change: float | None = None
        self.current: list[Instrument | None] = [None, None, None]

    def line(self, text: str, number: int) -> None:
        words = text.split()
        head = words[0]
        if "|" in text:
            self.music(text, number)
        elif head in ("tempo", "bar", "unit", "tick") and len(words) == 2:
            if self.sections and head != "tempo":
                raise ValueError(f"`{head}` must come before the music")
            value = float(words[1]) if head == "tempo" else int(words[1])
            if value < (2000 if head == "tick" else 1):  # the writes of a tick need 1724 cycles
                raise ValueError(f"`{head}` is too small")
            if any(self.sections.values()):
                self.change = float(value)  # for the next bar
            else:
                setattr(self, head, value)
        elif head == "ins" and len(words) > 2:
            name = self.new(words[1], self.instruments)
            self.instruments[name] = UNKNOWN  # so that a mistake here is reported only here
            self.instruments[name] = _parse_instrument(name, words[2:], self.filters)
        elif head == "filter" and len(words) > 2:
            name = self.new(words[1], self.filters)
            self.filters[name] = _NO_FILTER
            self.filters[name] = _parse_filter(name, words[2:])
        elif head == "chord" and len(words) > 2:
            self.chords[self.new(words[1], self.chords)] = [midi(word) for word in words[2:]]
        elif head == "arp" and len(words) > 2:
            self.arps[self.new(words[1], self.arps)] = self.arp(words[2:])
        elif re.fullmatch(r"\w+:", text):
            self.section = self.new(text[:-1], self.sections)
            self.sections[self.section] = []
        elif len(words) >= 3 and words[1] == "=":
            self.copy(head, words[2], words[3:], number)
        else:
            raise ValueError(f"cannot read `{text[:50]}`")

    def new(self, name: str, names: dict) -> str:
        if name in names:
            raise ValueError(f"`{name}` exists already")
        return name

    def instrument(self, name: str) -> Instrument:
        if name not in self.instruments:
            raise ValueError(
                f"unknown instrument `@{name}`; instruments: {', '.join(self.instruments)}"
            )
        return self.instruments[name]

    def arp(self, words: list[str]) -> tuple[Instrument | None, list[tuple[int | None, float]]]:
        which = self.instrument(words.pop(0)[1:]) if words[0][0] == "@" else None
        length, steps = None, []
        for word in words:
            if re.fullmatch(":" + _LENGTH, word):
                length = float(word[1:])
            elif re.fullmatch(r"\." + _LENGTH, word):
                steps.append((None, float(word[1:])))
            else:
                m = re.fullmatch(rf"([1-9])(?::({_LENGTH}))?", word)
                if not m or not (m[2] or length):
                    raise ValueError(
                        f"cannot read `{word}`; an `arp` counts the notes of a chord: `.2 1:1 2:1`"
                    )
                steps.append((int(m[1]), float(m[2] or length or 0)))
        return which, steps

    def copy(self, name: str, source: str, words: list[str], number: int) -> None:
        self.new(name, self.sections)
        if source not in self.sections:
            raise ValueError(f"there is no section {source} yet")
        lines, louder = self.sections[source], 0
        for word in words:
            if m := re.fullmatch(r"(\d+)(?:-(\d+))?", word):
                first, last = int(m[1]), int(m[2] or m[1])
                if not 1 <= first <= last <= len(self.sections[source]):
                    raise ValueError(f"{source} has bars 1 to {len(self.sections[source])}")
                lines = self.sections[source][first - 1 : last]
            elif re.fullmatch(r"v[+-]\d+", word):
                louder = int(word[1:])
            else:
                raise ValueError(f"cannot read `{word}`; use `{name} = {source} 3-6 v-2`")
        self.sections[name] = [
            _Line(max(0, min(15, x.volume + louder)), list(x.cells), f"{name}.{n}", number, x.tempo)
            for n, x in enumerate(lines, 1)
        ]
        self.next_tempo(self.sections[name][0])
        self.section = name

    def next_tempo(self, line: _Line) -> None:
        """Give a `tempo` line to the bar after it."""
        if self.change is not None:
            line.tempo, self.change = self.change, None

    def music(self, text: str, number: int) -> None:
        head, rest = text.split("|", 1)
        volume, target = None, None
        for word in head.split():
            if re.fullmatch(r"v\d+", word) and int(word[1:]) < 16:
                volume = int(word[1:])
            elif re.fullmatch(r"\w+\.\d+", word):
                target = word
            else:
                raise ValueError(f"cannot read `{word}`; before the first | comes `v0` to `v15`")
        fields = [cell.strip() for cell in rest.split("|")]
        if len(fields) not in (3, 4):
            raise ValueError(
                f"a bar has three voices and can have filters, `one | two | three | filter`; "
                f"found {len(fields)}"
            )
        old = None
        if target:
            name, index = target.split(".")
            if not 1 <= int(index) <= len(self.sections.get(name, [])):
                raise ValueError(f"there is no bar {target}")
            if self.change is not None:
                self.change = None
                raise ValueError(f"`tempo` cannot change {target}: write it before a new bar")
            old = self.sections[name][int(index) - 1]
        else:
            if not self.section:
                self.section = "A"
                self.sections["A"] = []
            self.volume = self.volume if volume is None else volume
            lines = self.sections[self.section]
            silent: list[Cell] = [[(".", 0, self.bar, None)]] * 4  # stays if there is a mistake
            label = f"{self.section}.{len(lines) + 1}"
            lines.append(_Line(self.volume, silent, label, number))
            self.next_tempo(lines[-1])
        cells: list[Cell] = []
        for voice, cell in enumerate(fields[:3]):
            if cell == "=":
                if not old:
                    raise ValueError("`=` only works when you change a bar of a section")
                cells.append(old.cells[voice])
                continue
            try:
                cells.append(self.cell(cell, voice))
            except ValueError as e:
                raise ValueError(f"voice {voice + 1}: {e}") from None
        if len(fields) == 4 and fields[3] != "=":
            try:
                cells.append(self.filter_cell(fields[3]))
            except ValueError as e:
                raise ValueError(f"filter: {e}") from None
        else:
            cells.append(old.cells[3] if old else [(".", 0, self.bar, None)])
        if old:
            old.cells, old.line = cells, number
            old.volume = old.volume if volume is None else volume
        else:
            lines[-1].cells = cells

    def rows(self, length: float) -> int:
        rows = length * self.unit
        if rows != int(rows) or rows < 1:
            raise ValueError(f"length {length:g} is not a whole number of rows")
        return int(rows)

    def cell(self, text: str, voice: int) -> Cell:
        """One voice of one bar."""
        words = text.split()
        if words in ([], ["."], [">"]):
            return [(">" if words == [">"] else ".", 0, self.bar, None)]
        out: Cell = []
        length: float | None = None
        while words:
            word = words.pop(0)
            if word[0] == "@":
                self.current[voice] = self.instrument(word[1:])
            elif word in self.arps:
                if not words or words[0] not in self.chords:
                    raise ValueError(f"`{word}` needs a chord; chords: {', '.join(self.chords)}")
                name = words.pop(0)
                chord, (own, steps) = self.chords[name], self.arps[word]
                which = own or self.current[voice]
                for n, beats in steps:
                    if n is None:
                        out.append((".", 0, self.rows(beats), None))
                    elif n > len(chord):
                        raise ValueError(f"`{word}` uses note {n}, but {name} has {len(chord)}")
                    else:
                        out.append(self.note("note", chord[n - 1], beats, which))
                self.current[voice] = self.current[voice] or own
            elif re.fullmatch(":" + _LENGTH, word):
                length = float(word[1:])
            elif re.fullmatch(r"\." + _LENGTH, word):
                out.append((".", 0, self.rows(float(word[1:])), None))
            else:
                name, colon, own_length = word.partition(":")
                if colon and not re.fullmatch(_LENGTH, own_length):
                    raise ValueError(f"cannot read the length in `{word}`")
                beats = float(own_length) if colon else length
                if beats is None:
                    raise ValueError(f"`{word}` has no length; write `{word}:2`, or `:2` before it")
                if name in (".", ">"):
                    out.append((name, 0, self.rows(beats), None))
                else:
                    kind = {"~": "tied", "/": "slide"}.get(name[0], "note")
                    pitch = midi(name[1:] if kind != "note" else name)
                    out.append(self.note(kind, pitch, beats, self.current[voice]))
        return self.full(out)

    def full(self, cell: Cell) -> Cell:
        total = sum(event[2] for event in cell)
        if total != self.bar:
            have, want = total / self.unit, self.bar / self.unit
            raise ValueError(f"{have:g} long, but a bar is {want:g}")
        return cell

    def filter_cell(self, text: str) -> Cell:
        """The fourth column of one bar: `choir:16 .8 >:8`."""
        if text in ("", ".", ">"):
            return [(text or ".", 0, self.bar, None)]
        out: Cell = []
        for word in text.split():
            m = re.fullmatch(rf"(\.)({_LENGTH})|(>|\w+):({_LENGTH})", word)
            name = m and (m[1] or m[3])
            if not m or not (name in (".", ">") or name in self.filters):
                raise ValueError(
                    f"cannot read `{word}`; use `NAME:8`, `.8` or `>:8`; "
                    f"filters: {', '.join(self.filters) or 'none'}"
                )
            rows = self.rows(float(m[2] or m[4]))
            out.append(
                (name, 0, rows, None)
                if name in (".", ">")
                else ("filter", 0, rows, self.filters[name])
            )
        return self.full(out)

    def note(self, kind: str, pitch: int, beats: float, which: Instrument | None) -> Event:
        if which is None:
            self.current = [now or UNKNOWN for now in self.current]  # say it once
            raise ValueError("no instrument chosen yet; start with `@NAME`")
        return kind, pitch, self.rows(beats), which


def parse(text: str) -> Tune:
    """Read a tune. Raises `TuneError` with all mistakes at once."""
    parser, problems = _Parser(), []
    for number, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"(^|\s)#(\s.*)?$", "", raw).strip()
        if not line:
            continue
        try:
            parser.line(line, number)
        except ValueError as e:
            problems.append(f"line {number}: {e}")
    lines = [line for section in parser.sections.values() for line in section]
    if not lines and not problems:
        problems.append("there is no music: a bar looks like `| C4:8 | . | C2:8`")
    if problems:
        raise TuneError(problems)
    notes: list[Note] = []
    for voice in range(3):
        row, last = 0, None
        for line in lines:
            for kind, pitch, rows, which in line.cells[voice]:
                if kind == ".":
                    last = None
                elif kind == "note" and isinstance(which, Instrument):
                    last = Note(voice, row, rows, pitch, which)
                    notes.append(last)
                elif last is None:
                    problems.append(f"line {line.line}: voice {voice + 1}: no note to hold on to")
                    last = Note(voice, row, rows, 60, UNKNOWN)
                else:
                    if kind in ("tied", "slide"):
                        last.ties.append((row - last.row, pitch))
                    if kind == "slide":
                        last.slides[row - last.row] = rows
                    last.rows += rows
                row += rows
    plays: list[Play] = []
    row, sounds = 0, False
    for line in lines:
        for kind, _, rows, which in line.cells[3]:
            if isinstance(which, Filter):
                plays.append(Play(row, rows, which))
            elif kind == ">" and sounds:
                plays[-1] = Play(plays[-1].row, plays[-1].rows + rows, plays[-1].filter)
            elif kind == ">":
                problems.append(f"line {line.line}: filter: no filter to hold on to")
            sounds = kind != "."
            row += rows
    if parser.change is not None:
        problems.append("the last `tempo` has no bar after it")
    if problems:
        raise TuneError(problems)
    bars, tempo = [], parser.tempo
    for line in lines:
        tempo = line.tempo or tempo
        bars.append(Bar(line.label, line.volume, line.line, tempo))
    return Tune(
        parser.tempo,
        parser.bar,
        parser.instruments,
        bars,
        sorted(notes, key=lambda note: (note.row, note.voice)),
        parser.tick,
        Text(text),
        plays,
    )
