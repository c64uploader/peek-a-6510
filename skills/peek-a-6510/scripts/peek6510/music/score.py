"""Read the SID score language: one line is one bar, or one instrument.

Syntax: references/music-score.md and music-details.md.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .._text import Text
from .instrument import FIXED, Filter, Instrument, Sweep, Table, table
from .registers import FRAME
from .tune import Bar, Note, Play, Tune

WAVES = {"tri": 0x11, "saw": 0x21, "pulse": 0x41, "noise": 0x81}
PITCHES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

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


def load(path: str | Path) -> Tune:
    return parse(Path(path).read_text())


# 1. Instruments and filters -------------------------------------------------------------------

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
    """The words of an instrument by option, which come in any order."""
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
        if word in WAVES and not (name or wave):  # also after the options
            if "" in out:
                raise ValueError(f"`{out[''][0]}` and `{word}`: an instrument has one waveform")
            option, out[""] = "", [word]
            continue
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


# 2. Bars --------------------------------------------------------------------------------------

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
