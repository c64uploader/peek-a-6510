"""SID music as short text: read it, play it, change it.

One line of a SID score is one bar, or one instrument. `parse` turns the score into a `Tune`,
which gives the SID registers of every tick, a register dump for `peek6510.sound`, or sound.
Syntax: references/tune.md. Composing with it: references/compose.md.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache, cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from . import sound
from ._text import Text
from .sound import Dump, np

if TYPE_CHECKING:
    from .check import Report

FM_PERIOD = 160  # cycles between two samples of a filter with `fm`
BEND = 0.08  # seconds that `/G4` takes to its pitch
FRAME = 19656  # cycles of a PAL frame, the time between two player calls unless a tune has its own
WAVES = {"tri": 0x11, "saw": 0x21, "pulse": 0x41, "noise": 0x81}
PITCHES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B")

_NOTE = re.compile(r"([A-G])(#|b)?(-?\d)$")
_OPTIONS = {  # option -> smallest and largest number of values
    "adsr": (2, 2), "step": (1, 1), "every": (1, 1), "start": (1, 1), "vib": (1, 2),
    "after": (1, 1), "rise": (1, 1), "gateoff": (1, 1), "pitch": (1, 999), "wave": (1, 999),
    "hr": (1, 3), "reset": (0, 0), "glide": (1, 2), "skip": (1, 1), "filter": (1, 1),
}  # fmt: skip
_BELONGS = {"step": "a sweep", "every": "a sweep", "start": "a sweep", "reset": "a sweep"}
_BELONGS |= {"after": "`vib`", "rise": "`vib`"}
_NO_DEFAULT = ("wave", "pitch", "start", "reset", "filter")  # each instrument has its own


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
def frequency(number: float, tuning: int = 0) -> int:
    """Value of the SID frequency register on a PAL machine. `tuning` is in cents."""
    number += tuning / 100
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
    mode: Table  # bits 4 to 7 of $D418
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
    vibrato_step: int = 0  # of the frequency register in each tick, instead of a depth
    hard_restart: int = 3  # ticks of hard restart before the next note
    restart_ad: int = 0  # envelope in the hard restart
    restart_sr: int = 0
    skip_row: bool = False  # width and vibrato stand still on the first tick of a row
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

    def frequency(self, pitch: int, j: int, tuning: int = 0) -> tuple[int, int]:
        """Frequency register in tick `j` of a note without vibrato, and how much higher the
        next semitone is: 0 for a fixed frequency. `pitch` counts 1/256 semitones.

        Only whole numbers and no division, so that player.s gets the same values."""
        value = self.pitch[j]
        if value >= FIXED:
            return value - FIXED, 0
        semitone, part = divmod(pitch + value, 256)
        low = frequency(semitone, tuning)
        step = frequency(semitone + 1, tuning) - low
        return low + (step * part + 128 >> 8), step


@cache
def triangle(period: int) -> list[int]:
    """One swing of a vibrato without its sign, 0 to 255."""
    quarters = [4 * n / period for n in range(period)]
    return [round(255 * min(q % 2, 2 - q % 2)) for q in quarters]


def _swing(ins: Instrument, ticks: int, swing: int) -> int:
    """How far the vibrato bends the frequency register after so many ticks of it.

    It starts at the pitch of the note: a quarter up, a half down, a quarter up."""
    assert ins.vibrato
    period = ins.vibrato[0]
    phase = ticks % period
    if ins.vibrato_step:
        up, down = period // 4, period // 2
        return ins.vibrato_step * (
            phase if phase <= up else 2 * up - phase if phase <= up + down else phase - period
        )
    bend = swing * triangle(period)[phase] + 128 >> 8
    return bend if 2 * phase < period else -bend


_HEX = r"[0-9a-f]+"
_BEND = r"=[0-9a-f]{1,4}|[+-]\d+(?:\.\d+)?"


def _bend(word: str) -> int:
    return FIXED + int(word[1:], 16) if word[0] == "=" else round(float(word) * 256)


def _value(option: str, word: str, limit: int) -> int:
    """One value of a table: hex up to `limit`, or a bend of the pitch if that is 0."""
    if not re.fullmatch(_HEX if limit else _BEND, word):
        example = "`41`, `41:3`" if limit else "`+12`, `-0.5` or `=1c00`"
        if old := re.fullmatch(r"([^*>]+)(?:>([^*>]+))?\*(\d+)", word):
            example = f"`{old[1]} /{old[2]}:{old[3]}`" if old[2] else f"`{old[1]}:{old[3]}`"
        raise ValueError(f"cannot read {option} `{word}`; use {example}{_hint(word)}")
    if not limit:
        return _bend(word)
    if int(word, 16) > limit:
        raise ValueError(f"values go from 0 to {limit:x}")
    return int(word, 16)


def _hint(word: str) -> str:
    plain = re.fullmatch(r"(?:0[xX]|\$)?([0-9a-fA-F]+)", word)
    return f": hex is written `{plain[1].lower()}`" if plain and plain[1].lower() != word else ""


def _table(option: str, words: Sequence[str], limit: int = 0) -> Table:
    """`41 40:3 loop /200:100`: a value and its ticks, a ramp to a value, and where to go back to.

    A ramp takes the ticks after the value before it, and arrives in its last one."""
    parts: list[tuple[int, int, int]] = []
    now: tuple[int, int] | None = None  # the last value, and its ticks that are not in `parts` yet
    loop = again = None  # first part of the loop; its first ramp, and the value that it starts from

    def hold(less: int = 0) -> None:
        if now and now[1] > less:
            parts.append((now[0], now[0], now[1] - less))

    for n, word in enumerate(words):
        if word == "loop":
            if loop is not None:
                raise ValueError(f"`{option}` has two loops")
            if n + 1 == len(words):
                raise ValueError(f"`loop` in `{option}` needs values after it")
            ramp_first = words[n + 1][0] == "/"
            if ramp_first and now:
                hold(1)
                now, again = (now[0], 1), now[0]
            else:
                hold()
                now = None if ramp_first else now and (now[0], 0)
            loop = len(parts)
            continue
        value, colon, count = word.removeprefix("/").partition(":")
        to = _value(option, value, limit)
        if colon and not (re.fullmatch(r"\d+", count) and 0 < int(count) < 0x10000):
            raise ValueError(f"`{word}`: a value takes 1 to 65535 ticks")
        if word[0] != "/":
            hold()
            now = to, int(count or 1)
            continue
        if option == "wave":
            raise ValueError("`wave` has no ramps: its values are switches")
        if not colon:
            raise ValueError(f"a ramp needs its ticks, such as `{word}:12`")
        if now is None:
            raise ValueError(f"`{word}` needs a value to start from before it")
        if (now[0] >= FIXED) != (to >= FIXED):
            raise ValueError(f"`{word}`: both ends of a ramp need `=`, or none")
        hold(1)
        parts.append((now[0], to, int(count)))
        now = to, 1
    assert now
    if again is None or loop is None:
        hold()
        return table(parts, loop)
    hold(1)  # the first tick of the ramp takes its last one
    if now[0] != again:  # the second time, the ramp starts from another value
        if (now[0] >= FIXED) != (parts[loop][1] >= FIXED):
            raise ValueError("a loop cannot go from its last value into its first ramp")
        first, size = parts[loop], len(parts)
        parts += [(now[0], *first[1:]), *parts[loop + 1 :]]
        loop = size
    return table(parts, loop)


def _reset(sweep: Sweep) -> Table:
    """The sweep as a table, which starts again with each note."""

    def way(a: int, b: int) -> tuple[int, int, int]:
        return a, b, max(1, round(abs(b - a) * sweep.every / sweep.step))

    top, low = sweep.high, sweep.low
    if sweep.start > top:
        return table([way(sweep.start, low), way(low, top), way(top, low)], 1)
    first = (way(sweep.start, top),) if sweep.start < top else ()
    return table([*first, way(top, low), way(low, top)], len(first))


_MODES = {"low": 0x10, "band": 0x20, "high": 0x40}


def _type(word: str) -> int:
    """Bits of a filter type such as `low+high`; 0 if the word is not one."""
    names = set(word.split("+"))
    return sum(_MODES[name] for name in names) if names <= set(_MODES) else 0


def _parse_filter(name: str, words: Sequence[str]) -> Filter:
    if not _type(words[0]):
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
    mute = 0x80 if "mute3" in options else 0
    cutoffs, types = [], []  # a type holds until the next one in the score
    now = _type(words[0])
    for n, word in enumerate(options["cutoff"]):
        if _type(word):
            now = _type(word)
            if n + 1 == len(options["cutoff"]):
                raise ValueError(f"`{word}` needs a cutoff after it")
            continue
        cutoffs.append(word)
        ticks = "".join(word.partition(":")[1:])
        types.append(word if word == "loop" else f"{now | mute:02x}{ticks}")
    cutoff = _table("cutoff", cutoffs, 0x7FF)
    mode = _table("wave", types, 0xFF)
    bits = sum(1 << int(v) - 1 for v in set(voices))
    return Filter(name, mode, cutoff, int(res[0], 16), bits, int(fm[0], 16))


Options = dict[str, list[str]]  # option -> its values; "" has the waveform word and the width


def _options(words: Sequence[str]) -> Options:
    """The words of an instrument by option."""
    out: Options = {}
    option = ""
    for n, word in enumerate(words):
        if word in _OPTIONS:
            if word in out:
                raise ValueError(f"`{word}` is there twice")
            option, out[word] = word, []
            continue
        name = option in ("filter", "skip") and not out[option]  # or `none`
        wave = n == 0 and word in WAVES
        number = re.fullmatch(r"loop|(0x)?[0-9a-fA-F]+([->*:][0-9a-f]+)*", word)
        if word in WAVES and not (name or wave):
            raise ValueError(f"write `{word}` first, before the options")
        if word[0].isalpha() and not (name or wave or number or (option, word) == ("glide", "now")):
            raise ValueError(f"unknown option `{word}`; options: {', '.join(_OPTIONS)}")
        out.setdefault(option, []).append(word)
    for option, values in out.items():
        least, most = _OPTIONS.get(option, (1, 999))
        if not least <= len(values) <= most:
            need = f"needs {least} value{'s' if least > 1 else ''}" if most else "takes no value"
            raise ValueError(f"`{option}` {need}")
    if out.get("", ["tri"])[0] not in WAVES:
        raise ValueError(f"an instrument starts with {', '.join(WAVES)}, `wave` or `= NAME`")
    return out


def _is_sweep(options: Options) -> bool:
    return "-" in "".join(options.get("", [])[1:2])


def _over(base: Options, own: Options) -> Options:
    """The options of an instrument over those it takes from the defaults or another one."""
    out = {**base, **own}
    if own.get("", [])[:1] != base.get("", [])[:1] and "" in own and "wave" not in own:
        out.pop("wave", None)  # another waveform
    has = {"a sweep": _is_sweep(out), "`vib`": out.get("vib", ["0"]) != ["0"]}
    for option, needs in _BELONGS.items():
        if option not in own and not has[needs]:
            out.pop(option, None)
    if "rise" not in own and out.get("vib", ["0"])[-1][0] == "=":
        out.pop("rise", None)
    return out


def _count(option: str, word: str) -> int:
    if not re.fullmatch(r"\d+", word):
        raise ValueError(f"`{option}` counts in decimal numbers, such as `{option} 12`")
    return int(word)


def _byte(option: str, word: str) -> int:
    if not re.fullmatch(_HEX, word) or int(word, 16) > 0xFF:
        raise ValueError(f"the bytes of `{option}` go from 0 to ff{_hint(word)}")
    return int(word, 16)


def _width(option: str, word: str) -> int:
    if not re.fullmatch(_HEX, word) or int(word, 16) > 0xFFF:
        raise ValueError(f"`{option}` is hex, up to fff{_hint(word)}")
    return int(word, 16)


def _control(options: Options) -> Table:
    """The control register tick by tick."""
    wave = f"{WAVES[options[''][0]]:x}" if "" in options else ""
    control = _table("wave", options.get("wave", [wave]), 0xFF)
    ticks = _count("gateoff", options.get("gateoff", ["0"])[0])
    if not ticks:
        return control
    if ticks > 0xFFFF:
        raise ValueError("`gateoff` takes up to 65535 ticks")
    parts: list[tuple[int, int, int]] = []
    for j in range(ticks):
        value = control[j]
        if parts and parts[-1][0] == value:
            parts[-1] = value, value, parts[-1][2] + 1
        else:
            parts.append((value, value, 1))
    off = parts[-1][0] & 0xFE
    return table([*parts, (off, off, 1)])


def _sweep(options: Options) -> Table | Sweep:
    limits = re.fullmatch(r"([0-9a-f]{3})-([0-9a-f]{3})", options[""][1])
    if not limits or len(options[""]) > 2:
        raise ValueError("a sweep has two limits of three digits: `pulse 380-c80 step 12`")
    low, high = (int(x, 16) for x in limits.groups())
    if low >= high:
        raise ValueError("a sweep goes from a low to a high width: `380-c80`")
    width = Sweep(
        low,
        high,
        step=_width("step", options.get("step", ["4"])[0]),
        every=_count("every", options.get("every", ["1"])[0]),
        start=_width("start", options.get("start", [limits[1]])[0]),
    )
    if not 0 < width.step <= 0x100 or width.every < 1:
        raise ValueError("a sweep needs step 1-100, every 1 or more")
    if min(low, width.start) - width.step < -1 or max(high, width.start) + width.step > 0x1000:
        raise ValueError("this step can go past 000 or fff: use a smaller step or range")
    return _reset(width) if "reset" in options else width


def _vib(options: Options) -> tuple[tuple[int, float, int, int] | None, int]:
    """Period, depth, after, rise; and the step, if it has one instead of a depth."""
    period, *depth = options.get("vib", ["0"])
    if period == "0" and not depth:
        return None, 0
    ticks = _count("vib", period)
    if len(depth) != 1 or not re.fullmatch(r"\d*\.?\d+|=[0-9a-f]{1,3}", depth[0]):
        raise ValueError("`vib` needs its ticks and its depth: `vib 8 .1`, or `vib 8 =c`")
    if ticks < 2:
        raise ValueError("a vibrato swing takes 2 ticks or more")
    after, rise = (_count(key, options.get(key, ["20"])[0]) for key in ("after", "rise"))
    if depth[0][0] != "=":
        return (ticks, float(depth[0]), after, rise), 0
    if ticks % 2 or depth[0].strip("=0") == "":
        raise ValueError("`vib` with a step needs an even number of ticks and a step: `vib 8 =c`")
    if "rise" in options:
        raise ValueError("`rise` needs a depth in semitones, such as `vib 8 .1`")
    return (ticks, 0.0, after, 0), int(depth[0][1:], 16)


def _parse_instrument(
    name: str, options: Options, filters: Mapping[str, Filter] | None = None
) -> Instrument:
    if "" not in options and "wave" not in options:
        raise ValueError(f"an instrument starts with {', '.join(WAVES)}, `wave` or `= NAME`")
    if "adsr" not in options:
        raise ValueError(
            "`adsr` is missing: attack-decay and sustain-release, such as `adsr 2d 58`"
        )
    for option, needs in _BELONGS.items():
        if option in options and needs == "a sweep" and not _is_sweep(options):
            raise ValueError(f"`{option}` needs a sweep, such as `pulse 380-c80 step 4`")
        if option in options and needs == "`vib`" and options.get("vib", ["0"]) == ["0"]:
            raise ValueError("`after` and `rise` belong to `vib`")
    ad, sr = (_byte("adsr", word) for word in options["adsr"])
    shape = options.get("", ["tri"])[1:]
    if shape and options[""][0] != "pulse":
        raise ValueError(f"only `pulse` has a width, not `{options[''][0]}`")
    chosen = options.get("filter", ["none"])[0]
    if chosen != "none" and chosen not in (filters or {}):
        known = ", ".join(filters or {}) or "none yet"
        raise ValueError(f"`filter` needs the name of a filter: {known}")
    vibrato, step = _vib(options)
    restart, *envelope = options.get("hr", ["3"])
    if len(envelope) == 1:
        raise ValueError("`hr` needs its ticks, or also two bytes as in `adsr`: `hr 2 0f 00`")
    restart_ad, restart_sr = (_byte("hr", word) for word in envelope or ("0", "0"))
    glide, *now = options.get("glide", ["0"])
    if not re.fullmatch("[0-7]", glide):
        raise ValueError("`glide` goes from 1, fast, to 7, slow; 0 is none")
    if now not in ([], ["now"]):
        raise ValueError("after its speed, `glide` takes only `now`: `glide 1 now`")
    if options.get("skip", ["none"])[0] not in ("row", "none"):
        raise ValueError("write `skip row`, or `skip none`")
    return Instrument(
        name,
        _control(options),
        ad,
        sr,
        _sweep(options) if _is_sweep(options) else _table("pulse", shape or ["800"], 0xFFF),
        _table("pitch", options.get("pitch", ["+0"])),
        vibrato,
        step,
        _count("hr", restart),
        restart_ad,
        restart_sr,
        options.get("skip") == ["row"],
        (filters or {}).get(chosen),
        int(glide),
        bool(now) and glide != "0",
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
    # Ties that slide: rows after `row`, and rows of the slide, or None for a quick bend
    slides: dict[int, int | None] = field(default_factory=dict)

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
    label: str  # "Hymn.3": section and bar, as in the score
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
    tuning: int = 0  # cents
    fade: bool = False  # the last notes fade after the end of the tune

    def __repr__(self) -> str:
        places = ", ".join(f"{name} {n}" for name, n in self.sections.items())
        return (
            f"<Tune {self.seconds:.0f} s, {len(self.bars)} bars of {self.rows_per_bar} rows, "
            f"tempo {self._tempos}; first bars: {places}; "
            f"instruments: {' '.join(self.instruments)}; C64: {self.size}>"
        )

    @property
    def title(self) -> str:
        """The first line, if it is a comment."""
        first = self.text.lstrip().split("\n")[0]
        return first.removeprefix("#").strip() if first.startswith("#") else ""

    @cached_property
    def size(self) -> str:
        """What the data takes on a C64, or why the player cannot play it."""
        from . import player

        return player.size(self)

    @property
    def _tempos(self) -> str:
        out = [f"{self.bars[0].tempo:g}"]
        out += [f"{self.bars[r // self.rows_per_bar].tempo:g}" for r in self.tempo_changes]
        return " ".join(out[:6]) + (" ..." if len(out) > 6 else "")

    def show(self, *names: str) -> Text:
        """The lines of these sections, instruments, filters, chords or arpeggio patterns.

        An instrument made from another comes with that one."""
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
            base: str | None = name
            while base:  # what an instrument is made from
                start = rf"ins\s+{re.escape(base)}\s"
                at = next((n for n, line in enumerate(lines, 1) if re.match(start, line)), 0)
                found |= {at} - {0}
                made = re.match(start + r"+=\s+(\S+)", lines[at - 1]) if at else None
                base = made and made[1]
            wanted |= found
        return Text("\n".join(lines[n - 1] for n in sorted(wanted)))

    def edit(self, *changes: str) -> Tune:
        """The tune with another score: `edit(old, new)`, or `edit(old, new, old, new)` in one go.

        Each `old` must be in the score exactly once."""
        text = self.text
        for old, new in zip(changes[::2], changes[1::2], strict=True):
            if (count := text.count(old)) != 1:
                raise ValueError(f"`{old}` is in the score {count} times, not once")
            text = text.replace(old, new)
        return parse(text)

    def export(self, *paths: str | Path, first: int = 1, last: int | None = None) -> Tune:
        """Write files, by the end of the name: the score (.tune), sound (.wav, .mp3, .dump),
        or a program for a C64 (.prg, .sid, or .inc: the data for player.s).

        `first`, `last`: only these bars, for sound."""
        for path in map(Path, paths):
            kind = path.suffix
            if kind in (".wav", ".mp3"):
                sound.save(path, self.render(first, last))
            elif kind == ".dump":
                sound.save_dump(
                    path, self.dump(first, last), self.tick, title=self.title or path.stem
                )
            elif kind not in (".tune", ".prg", ".sid", ".inc"):
                raise ValueError(f"{path}: use .tune, .wav, .mp3, .dump, .prg, .sid or .inc")
            elif first != 1 or last:
                raise ValueError(f"a {kind} holds all bars")
            elif kind == ".tune":
                path.write_text(self.text)
            else:
                from . import player

                if kind == ".inc":
                    path.write_text(player.data(self))
                else:
                    player.build(self, path)
        return self

    def check(
        self, first: int = 1, last: int | None = None, chip: int = 6581, every: int = 4
    ) -> Report:
        """Loudness, late notes, clashes and other faults of these bars, as numbers to read."""
        from .check import check

        return check(self, first, last, chip, every)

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

    @property
    def bend_ticks(self) -> int:
        """Ticks of a quick bend, if its note is not shorter."""
        return max(1, round(BEND * sound.PAL / self.tick))

    def slide_steps(self, note: Note) -> dict[int, int]:
        """The slides of a note: rows after its start, and `_slide_step`."""
        points = [(0, note.pitch), *note.ties, (note.rows, 0)]
        out = {}
        for (_, before), (at, pitch), (stop, _) in zip(
            points, points[1:], points[2:], strict=False
        ):
            if at in note.slides:
                rows = note.slides[at]
                most = self.bend_ticks if rows is None else None
                out[at] = self._slide_step(note.row + at, rows or stop - at, pitch - before, most)
        return out

    def _slide_step(self, row: int, rows: int, way: int, most: int | None) -> int:
        """What a slide adds in a tick, in 1/65536 semitones. It arrives in the last tick of these
        rows, or after `most` ticks."""
        time = self._time(row + rows) - self._time(row)
        ticks = time >> 16
        if time & 0xFFFF == 0 and any(b.row_time & 0xFFFF for b in self.bars):
            ticks -= 1  # the rounding of `at` can take one
        ticks = max(1, ticks if most is None else min(ticks, most))
        size = -(-(abs(way) << 16) // ticks)
        return size if way >= 0 else -size

    def at(self, row: int) -> int:
        """First tick of a row, from the start of the tune: rounded, and a half to even."""
        time = self._time(row) + 0x8000
        tick = time >> 16
        return tick - 1 if time & 0xFFFF == 0 and tick & 1 else tick

    @cached_property
    def row_ticks(self) -> frozenset[int]:
        """The ticks that start a row."""
        return frozenset(self.at(row) for row in range(len(self.bars) * self.rows_per_bar))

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
        widths = _widths(spans, self.row_ticks)
        for voice in range(3):
            mine = [span for span in spans if span[2].voice == voice]
            nexts = [start for start, _, _ in mine][1:] + [end + ring]
            was = 0  # frequency of the tick before, without vibrato
            part = table[:, 7 * voice : 7 * voice + 7]
            for (start, stop, note), following in zip(mine, nexts, strict=False):
                s, length = note.instrument, stop - start
                moves = {self.at(note.row + rows) - start: end for rows, end in note.ties}
                slides = {
                    self.at(note.row + rows) - start: step
                    for rows, step in self.slide_steps(note).items()
                }
                changes = [
                    self.at(r) - start for r in self.tempo_changes if note.row < r < note.end
                ]
                # not before the last tie or change of the tempo
                restart = min(s.hard_restart, length - max([0, *moves, *changes]))
                if self.fade and stop == end - 1:  # no note follows: this one keeps its release
                    restart = 0
                pitch, target, slide = note.pitch << 16, note.pitch << 16, 0
                swing = swung = 0  # of the vibrato: steps of the frequency register, and its ticks
                made = None
                left = 0  # of a glide, in steps of the frequency register
                for j in range(length):
                    jumps = j in moves and j not in slides and pitch != moves[j] << 16
                    if j in moves:
                        target, slide = moves[j] << 16, slides.get(j, 0)
                        pitch = pitch if j in slides else target
                    if pitch != target:
                        pitch += slide
                        if pitch >= target if slide > 0 else pitch <= target:
                            pitch = target
                    q, step = s.frequency(pitch >> 8, j, self.tuning)
                    if s.glide and was and (j == 0 or jumps):
                        left = max(-0x8000, min(0x7FFF, q - was))
                    if j == 0 and not s.glide_now:
                        q = was if left else q
                    elif left:
                        left -= left >> s.glide or 1
                        q -= left
                    was = q = q & 0xFFFF
                    if s.vibrato and j > s.vibrato[2]:
                        swung += not (s.skip_row and start + j in self.row_ticks)
                        full, shift, growth = s.swing
                        grown = min(full * 256, swung * growth) >> 8
                        # the player has time for one voice per tick
                        if made != (step, grown) and (start + j) % 3 == voice:
                            made = step, grown
                            swing = (step * grown + 128 >> 8) << shift
                        if s.pitch[j] < FIXED:
                            q += _swing(s, swung, swing)
                    q &= 0xFFFF
                    w = widths[start + j, voice]
                    control, ad, sr = s.control[j], s.ad, s.sr
                    if j > 0 and length - j <= restart:
                        control = s.control.values[-1] & 0xFE
                        ad, sr = s.restart_ad, s.restart_sr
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
            tick = 0 if began is None else f - began
            cutoff = now.cutoff[tick]
            table[f, 21:24] = (
                0 if now.fm else cutoff & 7,
                now.upper(cutoff),
                now.res << 4 | (now.voices if alone else voices),
            )
            table[f, 24] |= now.mode[tick]
            depth[f] = now.fm
        return depth

    def dump(self, first: int = 1, last: int | None = None) -> Dump:
        """Register writes of bars `first` to `last`, for everything in `peek6510.sound`."""
        bars, last = len(self.bars), last or len(self.bars)
        if not 1 <= first <= last <= bars:
            raise ValueError(f"the tune has bars 1 to {bars}")
        table, depth = self._registers()
        stop = len(table) if last == bars else self.at(last * self.rows_per_bar)
        part = slice(self.at((first - 1) * self.rows_per_bar), stop)
        dump = to_dump(table[part], self.tick)
        return _fm(dump, table[part], depth[part], self.tick) if depth[part].any() else dump

    def render(self, first: int = 1, last: int | None = None, chip: int = 6581) -> np.ndarray:
        """Samples of bars `first` to `last`, as from `sound.render`. With `end fade` the last
        notes go on until their release is over."""
        dump = self.dump(first, last)
        end = (dump[-1][0] // self.tick + 1) * self.tick
        if (last or len(self.bars)) == len(self.bars):
            stop, start = (self.at(bar * self.rows_per_bar) for bar in (len(self.bars), first - 1))
            end = max((stop - start) * self.tick, sound.fade_end(dump))
        return sound.render(dump, chip=chip, end=end)


def _widths(
    spans: Sequence[tuple[int, int, Note]], rows: Collection[int] = ()
) -> dict[tuple[int, int], int]:
    """Pulse width by (tick, voice). `rows`: ticks in which an instrument with `skip row` waits.

    A sweep belongs to its instrument and goes on in the next note, also in another voice.
    Its direction and its wait belong to the voice."""
    out: dict[tuple[int, int], int] = {}
    moving: dict[int, list[tuple[int, bool, str, Sweep]]] = {}
    for start, stop, note in spans:
        width, moved = note.instrument.width, 0
        for f in range(start, stop):
            moves = f > start and not (note.instrument.skip_row and f in rows)
            moved += moves
            if isinstance(width, Sweep):
                moving.setdefault(f, []).append((-note.voice, moves, note.instrument.name, width))
            else:
                out[f, note.voice] = width[moved]
    value: dict[str, int] = {}
    direction, wait = [1, 1, 1], [0, 0, 0]
    for f in sorted(moving):
        for minus, moves, name, sweep in sorted(moving[f], key=lambda item: item[0]):
            voice = -minus
            now = value.setdefault(name, sweep.start)
            if moves:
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


def to_dump(registers: np.ndarray, tick: int = FRAME) -> Dump:
    """The changes in a table of 25 registers per tick, as a list of register writes."""
    dump: Dump = []
    last = [-1] * 25
    for f, row in enumerate(registers.tolist()):
        for reg, value in enumerate(row):
            if value != last[reg]:
                voice, part = divmod(reg, 7)
                delay = 300 + 400 * voice + 14 * part if voice < 3 else 1700 + reg
                dump.append((f * tick + delay, reg, value))
                last[reg] = value
    return dump


def _fm(dump: Dump, registers: np.ndarray, depth: np.ndarray, tick: int) -> Dump:
    """The dump with the fast cutoff of the ticks in which `fm` is on."""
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
    slow = [w for w in dump if w[1] != 22 or not depth[w[0] // tick]]
    off = np.flatnonzero((depth[1:] == 0) & (depth[:-1] > 0)) + 1  # back to the plain cutoff
    slow += [(int(f) * tick + 1722, 22, int(registers[f, 22])) for f in off]
    return sorted({*slow, *fast})


def load(path: str | Path) -> Tune:
    return parse(Path(path).read_text())


# 3. The text ----------------------------------------------------------------------------------

Event = tuple[
    str, int, int, Instrument | Filter | None
]  # note, tied, bend, slide, filter, > or .; pitch; rows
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
_NO_FILTER = Filter("", _ZERO, _ZERO)  # stands in for an instrument with a mistake


class _Parser:
    def __init__(self) -> None:
        self.tempo, self.bar, self.tick, self.tuning = 3.0, 32, FRAME, 0
        self.fade = False
        self.defaults: Options = {}
        self.options: dict[str, Options] = {}  # of each instrument
        self.instruments: dict[str, Instrument] = {}
        self.chords: dict[str, list[int]] = {}
        self.filters: dict[str, Filter] = {}
        self.arps: dict[str, tuple[Instrument | None, list[tuple[int | None, int]]]] = {}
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
        elif head in ("tempo", "bar", "tick") and len(words) == 2:
            if self.sections and head != "tempo":
                raise ValueError(f"`{head}` must come before the music")
            value = float(words[1]) if head == "tempo" else int(words[1])
            if value < (2000 if head == "tick" else 1):  # the writes of a tick need 1724 cycles
                raise ValueError(f"`{head}` is too small")
            if any(self.sections.values()):
                self.change = float(value)  # for the next bar
            else:
                setattr(self, head, value)
        elif head == "tuning":
            if len(words) != 2 or not re.fullmatch(r"[+-]\d{1,2}", words[1]):
                raise ValueError("`tuning` needs its cents, such as `tuning +35` or `tuning -20`")
            if self.sections:
                raise ValueError("`tuning` must come before the music")
            self.tuning = int(words[1])
        elif words in (["end", "fade"], ["end", "cut"]):
            self.fade = words[1] == "fade"
        elif head in _OPTIONS and not (head == "filter" and len(words) > 2):
            for option, values in _options(words).items():
                if option in _NO_DEFAULT:
                    raise ValueError(f"`{option}` belongs in an instrument: `ins NAME ...`")
                if option in self.defaults:
                    raise ValueError(f"`{option}` is there twice")
                if self.instruments:
                    raise ValueError(f"write `{option}` for all instruments before the first `ins`")
                self.defaults[option] = values
        elif head == "ins" and len(words) > 2:
            name = self.new(words[1], self.instruments)
            self.instruments[name] = UNKNOWN  # so that a mistake here is reported only here
            base, words = self.defaults, words[2:]
            if words[0] == "=":
                source = self.instrument(words[1]) if len(words) > 1 else UNKNOWN
                if source is UNKNOWN and words[1:2] != [name] and words[1:2]:
                    return  # its mistake is reported there
                if source is UNKNOWN:
                    raise ValueError("`=` needs another instrument: `ins NAME = OTHER adsr 0a 89`")
                base, words = self.options[words[1]], words[2:]
            self.options[name] = _over(base, _options(words))
            self.instruments[name] = _parse_instrument(name, self.options[name], self.filters)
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

    def arp(self, words: list[str]) -> tuple[Instrument | None, list[tuple[int | None, int]]]:
        which = self.instrument(words.pop(0)[1:]) if words[0][0] == "@" else None
        length, steps = 0, []
        for word in words:
            if re.fullmatch(r":\d+", word):
                length = int(word[1:])
            else:
                m = re.fullmatch(r"([1-9.])(?::(\d+))?", word)
                if not m or not (m[2] or length):
                    raise ValueError(
                        f"cannot read `{word}`; an `arp` counts the notes of a chord: `.:2 1:1 2:1`"
                    )
                steps.append((None if m[1] == "." else int(m[1]), self.rows(m[2] or length)))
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

    def rows(self, length: str | int) -> int:
        if int(length) < 1:
            raise ValueError("a length is 1 row or more")
        return int(length)

    def cell(self, text: str, voice: int) -> Cell:
        """One voice of one bar."""
        words = text.split()
        if words in ([], ["."], [">"]):
            return [(">" if words == [">"] else ".", 0, self.bar, None)]
        out: Cell = []
        length: int | None = None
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
                for n, rows in steps:
                    if n is None:
                        out.append((".", 0, rows, None))
                    elif n > len(chord):
                        raise ValueError(f"`{word}` uses note {n}, but {name} has {len(chord)}")
                    else:
                        out.append(self.note("note", chord[n - 1], rows, which))
                self.current[voice] = self.current[voice] or own
            elif re.fullmatch(r":\d+", word):
                length = self.rows(word[1:])
            elif re.fullmatch(r"[.>]\d+", word):
                raise ValueError(f"write `{word[0]}:{word[1:]}` instead of `{word}`")
            else:
                name, colon, own_length = word.partition(":")
                if colon and not re.fullmatch(r"\d+", own_length):
                    raise ValueError(f"cannot read the length in `{word}`: it counts rows")
                rows = self.rows(own_length) if colon else length
                if rows is None:
                    raise ValueError(f"`{word}` has no length; write `{word}:2`, or `:2` before it")
                if name in (".", ">"):
                    out.append((name, 0, rows, None))
                else:
                    sign = "//" if name.startswith("//") else name[0]
                    kind = {"~": "tied", "/": "bend", "//": "slide"}.get(sign, "note")
                    pitch = midi(name.removeprefix(sign) if kind != "note" else name)
                    out.append(self.note(kind, pitch, rows, self.current[voice]))
        return self.full(out)

    def full(self, cell: Cell) -> Cell:
        total = sum(event[2] for event in cell)
        if total != self.bar:
            raise ValueError(f"{total} long, but a bar is {self.bar}")
        return cell

    def filter_cell(self, text: str) -> Cell:
        """The fourth column of one bar: `choir:16 .:8 >:8`."""
        if text in ("", ".", ">"):
            return [(text or ".", 0, self.bar, None)]
        out: Cell = []
        for word in text.split():
            m = re.fullmatch(r"([.>]|\w+):(\d+)", word)
            name = m and m[1]
            if not m or not (name in (".", ">") or name in self.filters):
                raise ValueError(
                    f"cannot read `{word}`; use `NAME:8`, `.:8` or `>:8`; "
                    f"filters: {', '.join(self.filters) or 'none'}"
                )
            rows = self.rows(m[2])
            out.append(
                (name, 0, rows, None)
                if name in (".", ">")
                else ("filter", 0, rows, self.filters[name])
            )
        return self.full(out)

    def note(self, kind: str, pitch: int, rows: int, which: Instrument | None) -> Event:
        if which is None:
            self.current = [now or UNKNOWN for now in self.current]  # say it once
            raise ValueError("no instrument chosen yet; start with `@NAME`")
        return kind, pitch, rows, which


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
                elif last is None and kind == ">":
                    pass  # a rest goes on
                elif last is None:
                    problems.append(f"line {line.line}: voice {voice + 1}: no note to go on from")
                    last = Note(voice, row, rows, 60, UNKNOWN)
                else:
                    if kind != ">":
                        last.ties.append((row - last.row, pitch))
                    if kind in ("bend", "slide"):
                        last.slides[row - last.row] = rows if kind == "slide" else None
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
            sounds = kind == "filter" or kind == ">" and sounds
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
        parser.tuning,
        parser.fade,
    )
