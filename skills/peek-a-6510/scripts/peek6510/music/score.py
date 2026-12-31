"""Read the SID score language: one line is one bar, or one sound with its parts below it.

Syntax: references/music-score.md.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import groupby
from math import lcm
from pathlib import Path

from .._text import Text
from .instrument import FIXED, Filter, Instrument, Row, Sweep, Table, ramp
from .registers import FRAME
from .tune import Bar, Note, Play, Tune

PITCHES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
PARTS = ("wave", "adsr", "pitch", "width", "vib", "filter", "hr", "glide", "skip", "arp", "wait")
OWN = ("wave", "pitch", "width", "filter")  # each sound has its own, and there is no default
WAVES = "11 triangle, 21 saw, 41 pulse, 81 noise"

_NOTE = re.compile(r"([A-G])(#|b)?(-?\d)$")


class TuneError(ValueError):
    """The text has mistakes. `problems` lists all of them, each with its line."""

    def __init__(self, problems: Sequence[str]) -> None:
        more = [f"and {len(problems) - 10} more"] if len(problems) > 10 else []
        super().__init__("\n".join([*problems[:10], *more]))
        self.problems = list(problems)


class _LineError(ValueError):
    """A mistake in another line than the one that is read."""

    def __init__(self, line: int, problem: object) -> None:
        super().__init__(str(problem))
        self.line = line


def midi(name: str) -> int:
    """Number of a note: C4 = 60, A4 = 69."""
    m = _NOTE.match(name)
    if not m:
        raise ValueError(f"cannot read the note `{name}`; notes look like C4, Eb5 or F#3")
    return PITCHES[m[1]] + {"#": 1, "b": -1, None: 0}[m[2]] + 12 * (int(m[3]) + 1)


def load(path: str | Path) -> Tune:
    return parse(Path(path).read_text())


# 1. Lists of values ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Kind:
    """What the values of a list look like."""

    pattern: str
    example: str
    read: Callable[[str], int]
    limit: int = 0
    steps: bool = False  # `+20`: a step from the value before
    ramps: bool = False
    end: bool = False  # values after the star


def _bend(word: str) -> int:
    return FIXED + int(word[1:], 16) if word[0] == "=" else round(float(word) * 256)


def _hex(word: str) -> int:
    return int(word.replace("/", ""), 16)


_HEX = r"[0-9a-f]+"
_LISTS = {
    "wave": _Kind(_HEX, "`41`, `41*3` or `41*`", _hex, 0xFF, end=True),
    "adsr": _Kind(r"[0-9a-f]{2}/[0-9a-f]{2}", "`2a/c9`", _hex, 0xFFFF, end=True),
    "pitch": _Kind(
        r"=[0-9a-f]{1,4}|[+-]\d+(?:\.\d+)?", "`+12`, `-0.5` or `=1c00`", _bend, ramps=True
    ),
    "width": _Kind(_HEX, "`800`, `+20*30` or `800*`", _hex, 0xFFF, steps=True, ramps=True),
    "res": _Kind(r"[0-9a-f]", "`f` or `0*4 f*`", _hex, 0xF),
    "cutoff": _Kind(_HEX, "`600`, `-39*20` or `180*`", _hex, 0x7FF, steps=True, ramps=True),
}


@dataclass(frozen=True)
class _Item:
    """A value and its ticks, or a group of items."""

    value: int = 0
    ticks: int = 1  # or how many times a group comes
    how: str = "value"  # value, step, ramp, group
    star: bool = False
    parts: tuple[_Item, ...] = ()
    mode: int = 0  # the type of a filter


@dataclass(frozen=True)
class _List:
    """The start and the held part of a list, its end, and for a cutoff the types."""

    table: Table
    end: tuple[int, ...] = ()
    modes: Table | None = None


def _hint(word: str) -> str:
    plain = re.fullmatch(r"(?:0[xX]|\$)?([0-9a-fA-F]+)", word)
    return f": hex is written `{plain[1].lower()}`" if plain and plain[1].lower() != word else ""


def _count(word: str, what: str) -> int:
    if not re.fullmatch(r"\d+", word) or not 0 < int(word) < 0x10000:
        raise ValueError(f"`{what}`: 1 to 65535 ticks, in decimal")
    return int(word)


def _item(name: str, word: str) -> _Item:
    kind = _LISTS[name]
    if m := re.fullmatch(r"/([^:*]+)(?::(.*))?", word):
        if not kind.ramps:
            raise ValueError(f"`{name}` has no ramps")
        if m[2] is None:
            raise ValueError(f"a ramp needs its ticks, such as `{word}:12`")
        return _Item(_one(name, m[1]), _count(m[2], word), "ramp")
    value, star, ticks = word.partition("*")
    n = _count(ticks, word) if ticks else 1
    if kind.steps and re.fullmatch(rf"[+-]{_HEX}", value):
        if abs(int(value, 16)) > kind.limit:
            raise ValueError(f"a step in `{name}` goes up to {kind.limit:x}")
        return _Item(int(value, 16), n, "step", bool(star and not ticks))
    return _Item(_one(name, value), n, "value", bool(star and not ticks))


def _one(name: str, word: str) -> int:
    kind = _LISTS[name]
    if word in (".", "...") or "--" in word:
        raise ValueError(
            f"`{word}` in `{name}` is a part that a transcript does not tell: write a value"
        )
    if not re.fullmatch(kind.pattern, word):
        example = kind.example
        if old := re.fullmatch(r"([^:]+):(\d+)", word):
            example = f"`{old[1]}*{old[2]}`"
        raise ValueError(f"cannot read `{word}` in `{name}`; use {example}{_hint(word)}")
    if kind.limit and kind.read(word) > kind.limit:
        raise ValueError(f"values of `{name}` go from 0 to {kind.limit:x}")
    return kind.read(word)


def _items(name: str, text: str) -> list[_Item]:
    """The items of a list, with groups in groups."""
    stack: list[list[_Item]] = [[]]
    mode = 0
    words = re.findall(r"\(|\)[^\s()]*|[^\s()]+", text)
    for n, word in enumerate(words):
        if word == "(":
            stack.append([])
        elif word[0] == ")":
            m = re.fullmatch(r"\)(?:(\*)|x(\d+))", word)
            if len(stack) < 2:
                raise ValueError(f"`)` without `(` in `{name}`")
            if not m:
                raise ValueError(f"cannot read `{word}`: a group ends with `)*` or `)x3`")
            if not (group := stack.pop()):
                raise ValueError(f"an empty group in `{name}`")
            times = _count(m[2], word) if m[2] else 1
            stack[-1].append(_Item(0, times, "group", bool(m[1]), tuple(group)))
        elif name == "cutoff" and (types := _type(word)):
            mode = types
            if n + 1 == len(words) or words[n + 1][0] == ")":
                raise ValueError(f"`{word}` needs a cutoff after it")
        else:
            stack[-1].append(replace(_item(name, word), mode=mode))
    if len(stack) > 1:
        raise ValueError(f"`(` without `)` in `{name}`")
    if not stack[0]:
        raise ValueError(f"`{name}` needs a value, such as {_LISTS[name].example}")
    return stack[0]


_Rows = list[tuple[Row, int]]  # each with the type of a filter


def _play(name: str, items: Sequence[_Item], now: int | None) -> tuple[_Rows, int | None]:
    """The rows of these items after the value `now`, and the last value."""
    out: _Rows = []
    for x in items:
        if x.how == "group":
            if x.star or any(part.star for part in x.parts):
                raise ValueError(f"`{name}` has a star inside of a group")
            for _ in range(x.ticks):
                rows, now = _play(name, x.parts, now)
                out += rows
            if len(out) > 10_000:
                raise ValueError(f"`{name}` is too long")
        elif x.how == "value":
            out.append((Row(x.value, x.ticks), x.mode))
            now = x.value
        elif now is None:
            raise ValueError(f"`{name}` starts with a value, not with a step or a ramp")
        elif x.how == "step":
            out.append((Row(x.value, x.ticks, True), x.mode))
            now += x.value * x.ticks
            if not 0 <= now <= _LISTS[name].limit:
                raise ValueError(f"the steps in `{name}` go past 0 or {_LISTS[name].limit:x}")
        else:
            if (now >= FIXED) != (x.value >= FIXED):
                raise ValueError(f"a ramp in `{name}` has `=` at both ends, or at none")
            out += [(row, x.mode) for row in ramp(now, x.value, x.ticks)]
            now = x.value
    return out, now


def _list(name: str, text: str) -> _List:
    """`81 41* 40*3`: a start, a part that is held, and an end."""
    items = _items(name, text)
    stars = [n for n, x in enumerate(items) if x.star]
    if len(stars) > 1:
        raise ValueError(f"`{name}` has two stars: only one part can be held")
    held = stars[0] if stars else len(items)
    rows, now = _play(name, items[:held], None)
    loop = None
    if stars:
        x = items[held]
        ticks = 62 if x.how == "step" else 1  # a row of player.s has up to 62
        round_ = x.parts if x.how == "group" else (replace(x, star=False, ticks=ticks),)
        try:
            first, after = _play(name, round_, now)
            again, _ = _play(name, round_, after)
        except ValueError:
            if x.how != "step":
                raise
            # a held step goes on from the other limit, in a player too
            first = again = [(Row(x.value, ticks, True), x.mode)]
        if again != first and not all(part.how == "step" for part in round_):
            rows += first  # a ramp starts from another value the second time
            first = again
        if len(first) > 1 or first[0][0].step or first[0][0].ticks > 1:
            loop = len(rows)
        rows += first
    end: list[int] = []
    if last := items[held + 1 :]:
        if not _LISTS[name].end:
            raise ValueError(f"`{name}` ends with its star: only `wave` and `adsr` have an end")
        for row, _ in _play(name, last, None)[0]:
            end += [row.value] * row.ticks
        if len(end) > 255:
            raise ValueError(f"the end of `{name}` takes up to 255 ticks")
        if name == "wave" and end[-1] & 1:
            raise ValueError(
                f"`wave` ends with `{end[-1]:x}`: this last value must be even, with the gate off, "
                "or the next note has no attack"
            )
    modes = Table(tuple(Row(mode, row.ticks) for row, mode in rows), loop)
    return _List(Table(tuple(row for row, _ in rows), loop), tuple(end), modes)


# 2. Sounds and filters ------------------------------------------------------------------------

_MODES = {"low": 0x10, "band": 0x20, "high": 0x40}


def _type(word: str) -> int:
    """Bits of a filter type such as `low+high`; 0 if the word is not one."""
    names = set(word.split("+"))
    return sum(_MODES[name] for name in names) if names <= set(_MODES) else 0


def _parse_filter(name: str, words: Sequence[str]) -> Filter:
    """`low res a voices 1 2 cutoff 600 -39*20`"""
    if not _type(words[0]):
        raise ValueError("a filter starts with low, band or high, or some of them: `low+high`")
    options: dict[str, list[str]] = {"": []}
    target = options[""]
    for word in words[1:]:
        if word in ("res", "voices", "mute3", "fm", "cutoff"):
            if word in options:
                raise ValueError(f"`{word}` is there twice")
            target = options[word] = []
        else:
            target.append(word)
    if options[""]:
        raise ValueError(f"cannot read `{options[''][0]}`; the list of values is `cutoff 600 ...`")
    if not options.get("cutoff"):
        raise ValueError("the cutoff is missing: `low cutoff 480`, from 000 to 7ff")
    res = _list("res", " ".join(options.get("res", ["0"]))).table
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
    made = _list("cutoff", " ".join([words[0], *options["cutoff"]]))
    assert made.modes
    modes = _together(made.modes, res, mute)
    bits = sum(1 << int(v) - 1 for v in set(voices))
    return Filter(name, modes, made.table, bits, int(fm[0], 16))


def _together(modes: Table, res: Table, mute: int) -> Table:
    """The type and the resonance of a filter in one table."""
    start = max(modes.back, res.back)
    size = lcm(*(len(x.values) - x.back for x in (modes, res)))
    if size > 240:
        raise ValueError("the loops in `res` and `cutoff` come together only after 240 ticks")
    rows, loop = [], 0
    for part in (range(start), range(start, start + size)):
        loop = len(rows)
        both = (modes[j] | mute | res[j] for j in part)
        rows += [Row(value, len(list(same))) for value, same in groupby(both)]
    return Table(tuple(rows), loop if len(rows) - loop > 1 else None)


@dataclass(frozen=True)
class _Vib:
    swing: tuple[int, float, int, int] | None
    step: int = 0


def _pairs(name: str, words: Sequence[str], flags: Sequence[str], known: Sequence[str]) -> dict:
    """`after 20 rise 20 reset` as names and values."""
    out: dict[str, str] = {}
    rest = list(words)
    while rest:
        word = rest.pop(0)
        if word in out:
            raise ValueError(f"`{word}` is there twice")
        if word in flags:
            out[word] = ""
        elif word in known and rest:
            out[word] = rest.pop(0)
        else:
            raise ValueError(f"cannot read `{word}` in `{name}`; after it: {', '.join(known)}")
    return out


def _decimal(name: str, word: str, least: int = 0) -> int:
    if not re.fullmatch(r"\d+", word) or int(word) < least:
        raise ValueError(f"`{name}` takes a decimal number from {least}, such as `{name} 12`")
    return int(word)


def _width(name: str, word: str) -> int:
    if not re.fullmatch(_HEX, word) or int(word, 16) > 0xFFF:
        raise ValueError(f"`{name}` is hex, up to fff{_hint(word)}")
    return int(word, 16)


def _sweep(words: Sequence[str]) -> Sweep:
    """`380..c80 +20 from 800 every 2 reset`"""
    limits = re.fullmatch(r"([0-9a-f]{3})\.\.([0-9a-f]{3})", words[0])
    if not limits:
        raise ValueError("a sweep has two limits of three digits: `width 380..c80 +12`")
    low, high = (int(x, 16) for x in limits.groups())
    if low >= high:
        raise ValueError("a sweep goes from a low to a high width: `380..c80`")
    if len(words) < 2 or not (m := re.fullmatch(r"([+-])([0-9a-f]+)", words[1])):
        raise ValueError(f"a sweep needs its step: `width {words[0]} +12`")
    more = _pairs("width", words[2:], ("reset",), ("from", "every"))
    down = m[1] == "-"
    if down and "reset" not in more:
        raise ValueError(f"only a sweep with `reset` starts down: `+{m[2]}`, or add `reset`")
    sweep = Sweep(
        low,
        high,
        int(m[2], 16),
        _decimal("every", more.get("every", "1"), 1),
        _width("from", more.get("from", limits[2] if down else limits[1])),
        0 if "reset" not in more else 2 if down else 1,
    )
    if not 0 < sweep.step <= 0x100:
        raise ValueError("a sweep needs a step from 1 to 100")
    if min(low, sweep.start) - sweep.step < -1 or max(high, sweep.start) + sweep.step > 0x1000:
        raise ValueError("this step can go past 000 or fff: use a smaller step or range")
    return sweep


def _vib(words: Sequence[str]) -> _Vib:
    """`10 0.2 after 24 rise 24`, or `8 =c after 24` with a step of the frequency register."""
    if list(words) == ["0"]:
        return _Vib(None)
    if len(words) < 2 or not re.fullmatch(r"\d*\.?\d+|=[0-9a-f]{1,3}", words[1]):
        raise ValueError("`vib` needs its ticks and its depth: `vib <TICKS> <DEPTH>`")
    ticks, depth = _decimal("vib", words[0]), words[1]
    if ticks < 2:
        raise ValueError("a vibrato swing takes 2 ticks or more")
    more = _pairs("vib", words[2:], (), ("after", "rise"))
    after, rise = (_decimal(key, more.get(key, "10")) for key in ("after", "rise"))
    if depth[0] != "=":
        return _Vib((ticks, float(depth), after, rise))
    if ticks % 2 or depth.strip("=0") == "":
        raise ValueError("`vib` with a step needs an even number of ticks and a step: `vib 8 =c`")
    if "rise" in more:
        raise ValueError("`rise` needs a depth in semitones, `vib <TICKS> <DEPTH> rise <TICKS>`")
    return _Vib((ticks, 0.0, after, 0), int(depth[1:], 16))


def _parse_part(name: str, words: Sequence[str]) -> object:
    """The value of one part of a sound."""
    if not words:
        raise ValueError(f"`{name}` needs a value")
    if name == "width" and ".." in words[0]:
        return _sweep(words)
    if name == "width" and re.fullmatch(r"\w+-\w+", words[0]):
        raise ValueError(f"a sweep is written `width {words[0].replace('-', '..')} +12`")
    if name == "adsr" and re.fullmatch(r"[0-9a-f]{2} [0-9a-f]{2}", " ".join(words)):
        raise ValueError(f"write `adsr {'/'.join(words)}`: attack-decay / sustain-release")
    if name in _LISTS:
        return _list(name, " ".join(words))
    if name == "vib":
        return _vib(words)
    if name == "glide":
        if not re.fullmatch("[0-7]", words[0]):
            raise ValueError("`glide` goes from 1, fast, to 7, slow; 0 is none")
        if words[1:] not in ([], ["now"]):
            raise ValueError("after its speed, `glide` takes only `now`: `glide 1 now`")
        return int(words[0]), len(words) > 1 and words[0] != "0"
    if name == "arp":
        ticks = tuple(_decimal("arp", word, 1) for word in words)
        if sum(ticks) > 240:
            raise ValueError("`arp` counts the ticks of each tone, such as `arp 2`")
        return ticks
    if len(words) > 1:
        raise ValueError(f"`{name}` takes one value; cannot read `{words[1]}`")
    if name == "skip":
        if words[0] not in ("row", "none"):
            raise ValueError("write `skip row`, or `skip none`")
        return words[0] == "row"
    if name == "wait":
        if words not in (["sid"], ["0"]):
            raise ValueError("use `wait sid`, or `wait 0` to switch it off")
        return words == ["sid"]
    if name == "hr":
        if _decimal("hr", words[0]) > 255:
            raise ValueError("`hr` takes up to 255 ticks")
        return int(words[0])
    return words[0]  # the name of a filter


Parts = dict[str, object]


def _split(words: Sequence[str]) -> list[tuple[str, list[str]]]:
    """The parts in a line. A name after `filter` is no keyword."""
    out: list[tuple[str, list[str]]] = []
    for word in words:
        if word in PARTS and not (out and out[-1] == ("filter", [])):
            out.append((word, []))
        elif out:
            out[-1][1].append(word)
        elif word in ("tri", "saw", "pulse", "noise"):
            raise ValueError(f"`{word}` is written as a number: `wave 41*`; {WAVES}")
        else:
            raise ValueError(f"unknown part `{word}`; parts: {', '.join(PARTS)}")
    return out


def _over(base: Parts, own: Parts) -> Parts:
    """The parts of a sound over those it takes from the defaults or another sound."""
    ends = [name for name in ("wave", "adsr") if getattr(own.get(name), "end", ())]
    if ends and "hr" in own:
        raise ValueError(f"write the end in `{ends[0]}`, or `hr`, not both")
    base = dict(base)
    if ends:
        base.pop("hr", None)
    if "hr" in own:
        for name in ("wave", "adsr"):
            if isinstance(old := base.get(name), _List):
                base[name] = replace(old, end=())
    return {**base, **own}


def _make_sound(name: str, parts: Parts, filters: Mapping[str, Filter]) -> Instrument:
    for need, example in (("wave", f"`wave 41*`; {WAVES}"), ("adsr", "`adsr 2d/58`")):
        if need not in parts:
            raise ValueError(f"`{need}` is missing, such as {example}")
    wave, adsr = parts["wave"], parts["adsr"]
    width, pitch = parts.get("width"), parts.get("pitch")
    assert isinstance(wave, _List) and isinstance(adsr, _List)
    chosen = parts.get("filter", "none")
    if chosen != "none" and chosen not in filters:
        known = ", ".join(filters) or "none yet"
        raise ValueError(f"`filter` needs the name of a filter: {known}")
    ends = wave.end, adsr.end
    if ends == ((), ()):
        restart = parts.get("hr", 3)
        assert isinstance(restart, int)
        ends = (wave.table.values[-1] & 0xFE,) * restart, (0,) * restart
    vib = parts.get("vib", _Vib(None))
    glide, arp = parts.get("glide", (0, False)), parts.get("arp", ())
    assert isinstance(vib, _Vib) and isinstance(glide, tuple) and isinstance(arp, tuple)
    wait = parts.get("wait", False)
    assert isinstance(wait, bool)
    return Instrument(
        name,
        wave.table,
        adsr.table,
        width.table
        if isinstance(width, _List)
        else width
        if isinstance(width, Sweep)
        else Table((Row(0x800),)),
        pitch.table if isinstance(pitch, _List) else Table((Row(0),)),
        *ends,
        vib.swing,
        vib.step,
        bool(parts.get("skip")),
        filters.get(str(chosen)),
        *glide,
        arp,
        wait,
    )


# 3. Bars --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Event:
    kind: str  # note, tied, slide, filter, > or .
    pitch: int
    rows: int
    which: Instrument | Filter | None = None
    tones: tuple[int, ...] = ()  # of a chord, in semitones from `pitch`
    degrees: tuple[int, ...] = ()  # in a figure: the number of a note, or those of a chord


Cell = list[_Event]


@dataclass
class _Line:
    volume: int
    cells: list[Cell]
    label: str
    line: int
    tempo: tuple[float, ...] | None = None  # a change before this bar


@dataclass
class _Block:
    """A sound, and its parts so far."""

    name: str
    base: Parts
    line: int
    parts: Parts = field(default_factory=dict)
    wrong: bool = False  # a mistake in it is reported already


_ZERO = Table((Row(0),))
UNKNOWN = Instrument("", _ZERO, _ZERO, _ZERO, _ZERO, arp=(1,))
_NO_FILTER = Filter("", _ZERO, _ZERO)  # stands in for a sound with a mistake
_WORD = re.compile(r"[~/]*\[[^\]]*\]\S*|[^\s()@:]+\([^)]*\)(?::\d+)?|\S+")


class _Parser:
    def __init__(self) -> None:
        self.tempo: tuple[float, ...] = (3.0,)
        self.bar, self.tick, self.tuning = 32, FRAME, 0
        self.title = ""
        self.fade = False
        self.defaults: Parts = {}
        self.block: _Block | None = None  # the sound above
        self.parts: dict[str, Parts] = {}  # of each sound
        self.instruments: dict[str, Instrument] = {}
        self.chords: dict[str, list[int]] = {}
        self.filters: dict[str, Filter] = {}
        self.figures: dict[str, Cell] = {}
        self.sections: dict[str, list[_Line]] = {}
        self.section = ""
        self.volume = 15
        self.change: tuple[float, ...] | None = None
        self.current: list[Instrument | None] = [None, None, None]

    def line(self, text: str, number: int, indented: bool = False) -> None:
        words = text.split()
        head = words[0]
        if found := re.search(r"<[A-Z][A-Z_\d]*>", text):
            raise ValueError(f"`{found[0]}` is a placeholder: put your own value there")
        if indented and self.block and "|" not in text:
            try:
                self.add_parts(words)
            except ValueError:
                self.block.wrong = True
                raise
            return
        self.finish()
        if head == "title" and len(words) > 1:
            self.title = text.split(None, 1)[1]
        elif "|" in text:
            self.music(text, number)
        elif head == "tempo" and len(words) > 1:
            for word in words[1:]:
                if not re.fullmatch(r"\d+(\.\d+)?", word):
                    raise ValueError(f"`tempo` takes a number, not `{word}`")
            tempo = tuple(float(word) for word in words[1:])
            if len(tempo) not in (1, 2, 4):
                raise ValueError(
                    "`tempo` takes one number, or 2 or 4 for rows that take turns: `tempo 8 6`"
                )
            if min(tempo) < 1:
                raise ValueError("`tempo` is too small")
            if any(self.sections.values()):
                self.change = tempo  # for the next bar
            else:
                self.tempo = tempo
        elif head in ("bar", "tick") and len(words) == 2:
            if self.sections:
                raise ValueError(f"`{head}` must come before the music")
            if not re.fullmatch(r"\d+", words[1]):
                raise ValueError(f"`{head}` takes a number, not `{words[1]}`")
            value = int(words[1])
            if value < (2000 if head == "tick" else 1):  # the writes of a tick need 1724 cycles
                raise ValueError(f"`{head}` is too small")
            setattr(self, head, value)
        elif head == "tuning":
            if len(words) != 2 or not re.fullmatch(r"[+-]\d{1,2}", words[1]):
                raise ValueError("`tuning` needs its cents, such as `tuning +35` or `tuning -20`")
            if self.sections:
                raise ValueError("`tuning` must come before the music")
            self.tuning = int(words[1])
        elif words in (["end", "fade"], ["end", "cut"]):
            self.fade = words[1] == "fade"
        elif head == "default" and len(words) > 1:
            self.default(words[1:])
        elif head == "sound" and len(words) > 1:
            self.sound(words[1:], number)
        elif head == "filter" and len(words) > 2:
            name = self.new(words[1], self.filters)
            if name in (*PARTS, "none"):
                raise ValueError(f"`{name}` is a keyword: give the filter another name")
            self.filters[name] = _NO_FILTER
            self.filters[name] = _parse_filter(name, words[2:])
        elif head == "chord" and len(words) > 2:
            self.chords[self.new(words[1], self.chords)] = [midi(word) for word in words[2:]]
        elif head == "fig" and len(words) > 3 and words[2] == "=":
            name = self.new(words[1], self.figures)
            if re.search(r"[()@:|~/\[\]]", name):
                raise ValueError(f"`{name}` is no name for a figure: use letters and numbers")
            self.figures[name] = []
            self.figures[name] = self.events(text.split("=", 1)[1], None)
        elif re.fullmatch(r"\w+:", text):
            self.section = self.new(text[:-1], self.sections)
            self.sections[self.section] = []
        elif head in PARTS:
            raise ValueError(
                f"`{head}` belongs to a sound: indent the line below its `sound NAME`, "
                f"or write `default {head} ...` for all sounds"
            )
        elif len(words) >= 3 and words[1] == "=":
            self.copy(head, words[2], words[3:], number)
        else:
            raise ValueError(f"cannot read `{text[:50]}`")

    def new(self, name: str, names: Mapping) -> str:
        if name in names:
            raise ValueError(f"`{name}` exists already")
        return name

    # Sounds

    def default(self, words: Sequence[str]) -> None:
        for name, values in _split(words):
            if name in OWN:
                raise ValueError(f"`{name}` belongs in a sound: `sound NAME {name} ...`")
            if name in self.defaults:
                raise ValueError(f"`{name}` is there twice")
            if self.instruments:
                raise ValueError(f"write `default {name}` before the first `sound`")
            self.defaults[name] = _parse_part(name, values)

    def sound(self, words: list[str], number: int) -> None:
        name = self.new(words.pop(0), self.instruments)
        self.instruments[name] = UNKNOWN  # so that a mistake here is reported only here
        self.block = _Block(name, self.defaults, number, wrong=True)
        if words[:1] == ["="]:
            if len(words) < 2 or words[1] == name:
                raise ValueError("`=` needs another sound: `sound NAME = OTHER adsr 0a/89`")
            if self.instrument(words[1]) is UNKNOWN:
                return  # its mistake is reported there
            self.block.base, words = self.parts[words[1]], words[2:]
        self.add_parts(words)
        self.block.wrong = False

    def add_parts(self, words: Sequence[str]) -> None:
        assert self.block
        for name, values in _split(words):
            if name in self.block.parts:
                raise ValueError(f"`{name}` is there twice")
            self.block.parts[name] = _parse_part(name, values)

    def finish(self) -> None:
        """Make the sound above, which has all of its parts now."""
        block, self.block = self.block, None
        if block and not block.wrong:
            try:
                self.parts[block.name] = _over(block.base, block.parts)
                made = _make_sound(block.name, self.parts[block.name], self.filters)
                self.instruments[block.name] = made
            except ValueError as e:
                raise _LineError(block.line, e) from None

    def instrument(self, name: str) -> Instrument:
        if name not in self.instruments:
            raise ValueError(f"unknown sound `@{name}`; sounds: {', '.join(self.instruments)}")
        return self.instruments[name]

    # Sections and bars

    def copy(self, name: str, source: str, words: list[str], number: int) -> None:
        self.new(name, self.sections)
        if source not in self.sections:
            raise ValueError(f"there is no section {source} yet")
        lines, louder, higher = self.sections[source], 0, 0
        for word in words:
            if m := re.fullmatch(r"(\d+)(?:-(\d+))?", word):
                first, last = int(m[1]), int(m[2] or m[1])
                if not 1 <= first <= last <= len(self.sections[source]):
                    raise ValueError(f"{source} has bars 1 to {len(self.sections[source])}")
                lines = self.sections[source][first - 1 : last]
            elif re.fullmatch(r"v[+-]\d+", word):
                louder = int(word[1:])
            elif re.fullmatch(r"[+-]\d+", word):
                higher = int(word)
            else:
                raise ValueError(f"cannot read `{word}`; use `{name} = {source} 3-6 v-2 +5`")

        def moved(cell: Cell) -> Cell:
            return [
                replace(x, pitch=x.pitch + higher) if x.kind in ("note", "tied", "slide") else x
                for x in cell
            ]

        self.sections[name] = [
            _Line(
                max(0, min(15, x.volume + louder)),
                [moved(cell) for cell in x.cells],
                f"{name}.{n}",
                number,
                x.tempo,
            )
            for n, x in enumerate(lines, 1)
        ]
        if self.sections[name]:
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
        silence = [_Event(".", 0, self.bar)]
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
            label = f"{self.section}.{len(lines) + 1}"
            # silent if there is a mistake
            lines.append(_Line(self.volume, [silence] * 4, label, number))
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
            cells.append(old.cells[3] if old else silence)
        if old:
            old.cells, old.line = cells, number
            old.volume = old.volume if volume is None else volume
        else:
            lines[-1].cells = cells

    def rows(self, length: str) -> int:
        if int(length) < 1:
            raise ValueError("a length is 1 row or more")
        return int(length)

    def cell(self, text: str, voice: int) -> Cell:
        """One voice of one bar."""
        if text in ("", ".", ">"):
            return [_Event(text or ".", 0, self.bar)]
        return self.full(self.events(text, voice))

    def events(self, text: str, voice: int | None) -> Cell:
        """The notes of a voice in a bar, or of a figure if `voice` is None: numbers there count
        the notes that the figure gets, and a note without a sound takes that of the voice."""
        out: Cell = []
        length: int | None = None
        own: Instrument | None = None  # the sound in a figure
        for word in _WORD.findall(text):
            if word[0] == "@":
                own = self.instrument(word[1:])
                if voice is not None:
                    self.current[voice] = own
            elif re.fullmatch(r":\d+", word):
                length = self.rows(word[1:])
            elif re.fullmatch(r"[.>]\d+", word):
                raise ValueError(f"write `{word[0]}:{word[1:]}` instead of `{word}`")
            elif re.fullmatch(r"\S+\(.*\):\d+", word):
                raise ValueError(f"`{word}`: leave out the last length; a figure has its own")
            elif m := re.fullmatch(r"([^\s()@:]+)\((.*)\)", word):
                if voice is None:
                    raise ValueError(f"`{word}`: a figure cannot use another one")
                out += self.figure(m[1], m[2].split(), voice)
            else:
                name, colon, own_length = word.partition(":")
                if colon and not re.fullmatch(r"\d+", own_length):
                    raise ValueError(f"cannot read the length in `{word}`: it counts rows")
                rows = self.rows(own_length) if colon else length
                if name in self.figures and voice is not None:
                    if not colon and not any(x.degrees for x in self.figures[name]):
                        out += self.figure(name, [], voice)
                        continue
                    raise ValueError(f"`{name}` needs its notes: `{name}(Am)` or `{name}(C3 G3)`")
                if rows is None:
                    raise ValueError(f"`{word}` has no length; write `{word}:2`, or `:2` before it")
                if name in (".", ">"):
                    out.append(_Event(name, 0, rows))
                    continue
                which = own if voice is None else self.current[voice]
                if which is None and voice is not None:
                    self.current = [now or UNKNOWN for now in self.current]  # say it once
                    raise ValueError("no sound chosen yet; start with `@NAME`")
                out.append(self.note(name, rows, which, voice is None))
        return out

    def note(self, name: str, rows: int, which: Instrument | None, figure: bool) -> _Event:
        """`C4`, `~C4`, `/C4`, `[A3 C4 E4]`, and in a figure also `1`."""
        if name.startswith("//"):
            raise ValueError(f"write `{name[1:]}:{rows}`: it reaches the note after {rows} rows")
        kind = {"~": "tied", "/": "slide"}.get(name[0], "note")
        plain = name[1:] if kind != "note" else name
        if m := re.fullmatch(r"\[(.*)\]", plain):
            if kind == "slide":
                raise ValueError(f"`{name}`: a chord cannot slide; use `~{plain}`")
            words = m[1].split()
            if figure and words and all(re.fullmatch(r"[1-9]", word) for word in words):
                numbers = tuple(map(int, words))
                if len(numbers) > 1:
                    self.check_arp(which, numbers, name)
                return _Event(kind, 0, rows, which, degrees=numbers)
            tones = self.tones(words)
            if len(tones) > 1:
                self.check_arp(which, tones, name)
            return _Event(kind, tones[0], rows, which, tuple(tone - tones[0] for tone in tones))
        if figure and re.fullmatch(r"[1-9]", plain):
            return _Event(kind, 0, rows, which, degrees=(int(plain),))
        return _Event(kind, midi(plain), rows, which)

    def check_arp(self, which: Instrument | None, tones: Sequence[int], name: str) -> None:
        if which and which is not UNKNOWN:
            if not which.arp:
                raise ValueError(f"`{name}` needs a sound with `arp 2`, ticks for each tone")
            if len(which.arp) not in (1, len(tones)):
                raise ValueError(
                    f"`{name}` has {len(tones)} tones, but the `arp` of `{which.name}` "
                    f"has {len(which.arp)}: write one number for all"
                )

    def tones(self, words: list[str]) -> list[int]:
        """Notes, or the name of one chord."""
        if len(words) == 1 and words[0] in self.chords:
            return self.chords[words[0]]
        if not words:
            raise ValueError("no notes in the brackets")
        try:
            return [midi(word) for word in words]
        except ValueError as e:
            known = f"; chords: {', '.join(self.chords)}" if self.chords else ""
            raise ValueError(f"{e}{known}") from None

    def figure(self, name: str, words: list[str], voice: int) -> Cell:
        if name not in self.figures:
            known = ", ".join(self.figures) or "none yet"
            raise ValueError(f"there is no figure `{name}`; figures: {known}")
        fixed = not any(x.degrees for x in self.figures[name])
        notes, out = [] if fixed and not words else self.tones(words), []
        for x in self.figures[name]:
            if x.degrees and max(x.degrees) > len(notes):
                raise ValueError(f"`{name}` uses note {max(x.degrees)}, but gets {len(notes)}")
            if x.degrees:
                first, *_ = tones = [notes[n - 1] for n in x.degrees]
                chord = tuple(tone - first for tone in tones)
                x = replace(x, pitch=first, tones=chord if len(chord) > 1 else (), degrees=())
            if x.kind not in (".", ">"):
                which = x.which or self.current[voice]
                if which is None:
                    self.current[voice] = UNKNOWN
                    raise ValueError(f"no sound chosen yet for `{name}`; start with `@NAME`")
                if not x.which and len(x.tones) > 1 and isinstance(which, Instrument):
                    self.check_arp(which, x.tones, name)
                x = replace(x, which=which)
            out.append(x)
        if self.current[voice] is None:  # the first sound of this voice
            sounds = (x.which for x in out if isinstance(x.which, Instrument))
            self.current[voice] = next(sounds, None)
        return out

    def full(self, cell: Cell) -> Cell:
        total = sum(event.rows for event in cell)
        if total != self.bar:
            raise ValueError(f"{total} long, but a bar is {self.bar}")
        return cell

    def filter_cell(self, text: str) -> Cell:
        """The fourth column of one bar: `choir:16 .:8 >:8`."""
        if text in ("", ".", ">"):
            return [_Event(text or ".", 0, self.bar)]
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
                _Event(name, 0, rows)
                if name in (".", ">")
                else _Event("filter", 0, rows, self.filters[name])
            )
        return self.full(out)


def _notes(
    lines: Sequence[_Line], voice: int, problems: list[str], at_tick: Callable[[int], int]
) -> list[Note]:
    """The notes of a voice, with the tied notes and slides that belong to them."""
    out: list[Note] = []
    row, last = 0, None
    chord = False  # the last pitch is one
    begun = 0  # the first tick of its arpeggio, which goes on in tied chords
    for line in lines:

        def wrong(problem: object, line: _Line = line) -> None:
            problems.append(f"line {line.line}: voice {voice + 1}: {problem}")

        for x in line.cells[voice]:
            if x.kind == ".":
                last = None
            elif x.kind == "note" and isinstance(x.which, Instrument):
                last = Note(voice, row, x.rows, x.pitch, x.which)
                out.append(last)
            elif last is None and x.kind != ">":  # else a rest goes on
                wrong("no note to go on from")
                last, chord = Note(voice, row, x.rows, 60, UNKNOWN), False
            elif last:
                at = row - last.row
                if x.kind != ">":
                    last.ties.append((at, x.pitch))
                if x.kind == "slide":
                    last.slides[at] = x.rows
                    if chord:
                        wrong("a chord cannot slide to a note")
                last.rows += x.rows
            if last and x.kind in ("note", "tied"):
                was, chord = chord and x.kind == "tied", len(x.tones) > 1
                if chord and not last.instrument.arp:
                    wrong(f"`~[...]` goes on with `{last.instrument.name}`, which has no `arp`")
                elif chord or was:
                    begun = begun if was else at_tick(row)
                    since = at_tick(row) - begun if x.kind == "tied" else None
                    try:
                        table = last.instrument.chord(x.tones or (0,), since)
                        last.tables[row - last.row] = table
                    except ValueError as e:
                        wrong(e)
            row += x.rows
    return out


def parse(text: str) -> Tune:
    """Read a tune. Raises `TuneError` with all mistakes at once."""
    parser, problems = _Parser(), []

    def report(number: int, step: Callable[[], None]) -> None:
        try:
            step()
        except _LineError as e:
            problems.append(f"line {e.line}: {e}")
        except ValueError as e:
            problems.append(f"line {number}: {e}")

    number = 0
    for number, raw in enumerate(text.splitlines(), 1):
        plain = _plain(raw)
        if plain.strip():
            indented = plain[0].isspace()
            if not indented:  # so that its mistakes do not hide those of this line
                report(number, parser.finish)
            report(number, lambda: parser.line(plain.strip(), number, indented))  # noqa: B023
    report(number, parser.finish)
    lines = [line for section in parser.sections.values() for line in section]
    if not lines and not problems:
        problems.append("there is no music: a bar looks like `| C4:8 | . | C2:8`")
    if problems:
        raise TuneError(sorted(problems, key=lambda x: int((re.findall(r"\d+", x) or [0])[0])))
    bars, tempo = [], parser.tempo
    for line in lines:
        tempo = line.tempo or tempo
        bars.append(Bar(line.label, line.volume, line.line, tempo))
    at = Tune(parser.tempo, parser.bar, {}, bars, []).at
    notes = [note for voice in range(3) for note in _notes(lines, voice, problems, at)]
    plays: list[Play] = []
    row, sounds = 0, False
    for line in lines:
        for x in line.cells[3]:
            if isinstance(x.which, Filter):
                plays.append(Play(row, x.rows, x.which))
            elif x.kind == ">" and sounds:
                plays[-1] = Play(plays[-1].row, plays[-1].rows + x.rows, plays[-1].filter)
            sounds = x.kind == "filter" or x.kind == ">" and sounds
            row += x.rows
    if parser.change is not None:
        problems.append("the last `tempo` has no bar after it")
    turns = max(len(tempo) for tempo in (parser.tempo, *(x.tempo or () for x in lines)))
    if parser.bar % turns:
        problems.append(
            f"a `tempo` with {turns} numbers needs a `bar` that is a multiple of {turns}, "
            f"not {parser.bar}"
        )
    if problems:
        raise TuneError(problems)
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
        parser.title,
    )


def _plain(line: str) -> str:
    """Without its comment."""
    return re.sub(r"(^|\s)#(\s.*)?$", "", line).rstrip()


# 4. Parts of a score --------------------------------------------------------------------------


def show(tune: Tune, names: Sequence[str]) -> str:
    """The lines of these sections, sounds, filters, chords or figures."""
    lines = tune.text.splitlines()
    wanted: set[int] = set()

    def block(start: str) -> set[int]:
        """The lines that start like this, and the indented ones below them."""
        found: set[int] = set()
        for n, line in enumerate(lines, 1):
            if re.match(start, line) or n - 1 in found and re.match(r"\s+[^\s|]+", line):
                found.add(n)
        return found if any(re.match(start, lines[n - 1]) for n in found) else set()

    for name in names:
        found = {b.line for b in tune.bars if b.label.rsplit(".", 1)[0] == name}
        found |= block(rf"(chord|fig|filter)\s+{re.escape(name)}\s|{re.escape(name)}:\s*$")
        base: str | None = name
        while base:  # what a sound is made from
            start = rf"sound\s+{re.escape(base)}(\s|$)"
            found |= block(start)
            head = next((line for line in lines if re.match(start, line)), "")
            made = re.match(r"sound\s+\S+\s+=\s+(\S+)", head)
            base = made and made[1]
        if not found:
            raise ValueError(f"nothing is called `{name}`")
        wanted |= found
    return "\n".join(_whole_steps(lines[n - 1]) for n in sorted(wanted))


def _whole_steps(line: str) -> str:
    """`600 /180:20` as `600 -3a*12 -39*8`, which is what plays."""
    name, now = "", None

    def change(m: re.Match) -> str:
        nonlocal name, now
        word = m[0]
        if word in (*PARTS, "cutoff"):
            name, now = word, None
        elif name in ("width", "cutoff") and re.fullmatch(
            rf"[+-]?{_HEX}(\*\d*)?|/{_HEX}:\d+", word
        ):
            x = _item(name, word)
            if x.how == "ramp" and now is not None:
                steps = ramp(now, x.value, x.ticks)
                word = " ".join(f"{r.value:+x}" + f"*{r.ticks}" * (r.ticks > 1) for r in steps)
            now = x.value if x.how != "step" else None if now is None else now + x.value * x.ticks
        elif word[0] in "()":
            now = None  # a group can come from another value
        return word

    plain = _plain(line)
    return re.sub(r"\)\S*|[^\s()]+|\(", change, plain) + line[len(plain) :]
