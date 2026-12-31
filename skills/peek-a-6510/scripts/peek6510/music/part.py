"""A part of a song, and what the notes do in it.

    p = t.part("0:07.6", "0:07.8", voice=1)   # times; or ticks: t.part(381, 391)
    p                                         # the same part in seconds, ticks and bars
    p.look(), p.ticks(), p.spectrum()
    a.part(sound="S5").compare(t.part(bars=(5, 8), sound="lead"))

It only describes. Pitch, pulse width and filter are from the registers, so they are exact;
loudness and colour are heard, from each voice alone."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from typing import TYPE_CHECKING, NamedTuple

from .. import sound
from .._text import Text
from ..sound import OCTAVES, RATE, np
from . import patterns
from .check import _alone, _render, _steady
from .notes import Hit
from .registers import cutoff, note_name
from .registers import pitch as pitch_of

if TYPE_CHECKING:
    from .transcript import Transcript

LONG = 20  # ticks of a note in which a vibrato has time to be heard
LINES = 80  # in a text, before it says how to ask for less
FILTERS = ("off", "low", "band", "low+band", "high", "low+high", "band+high", "low+band+high")


# 1. What moves ----------------------------------------------------------------------------------


class Wobble(NamedTuple):
    """A regular movement up and down."""

    period: float  # ticks
    depth: float  # from the middle to the top
    after: int  # ticks before it starts
    grows: bool
    sure: bool = True  # not if it only starts: two turns can be too few for the period


def _turns(line: np.ndarray, least: float) -> list[int]:
    """Where the values turn back by at least this much: the highest and lowest places."""
    out: list[int] = []
    low = high = 0
    way = 0
    for i, x in enumerate(line):
        if x > line[high]:
            high = i
        if x < line[low]:
            low = i
        if way >= 0 and line[high] - x >= least:
            if way or high:
                out.append(high)
            way, low = -1, i
        elif way <= 0 and x - line[low] >= least:
            if way or low:
                out.append(low)
            way, high = 1, i
    return out


def wobble(line: np.ndarray, least: float, turns: int = 2) -> Wobble | None:
    """The vibrato in the values of a note, tick by tick: they turn at least so many times, at
    even distances and by similar amounts. A slide, a step or a fade does not turn."""
    at = np.array(_turns(line, least))
    if len(at) < turns:
        return None
    gaps, swings = np.diff(at), np.abs(np.diff(line[at])) / 2
    even = np.abs(gaps - np.median(gaps)) <= np.maximum(1, 0.35 * np.median(gaps))
    even[1:] &= np.minimum(swings[1:], swings[:-1]) >= 0.4 * np.maximum(swings[1:], swings[:-1])
    runs = np.split(np.arange(len(even)), np.flatnonzero(~even))
    run = max(([i for i in x if even[i]] for x in runs), key=len)
    if len(run) < turns - 1:
        return None
    settled = gaps[run][1:] if len(run) > 1 else gaps[run]  # the first swing can be a short one
    period = 2 * float(settled.mean())
    depth = float(np.median(swings[run][-4:]))
    if depth < least:
        return None
    after = max(0, round(at[run[0]] - period / 4))
    return Wobble(period, depth, after, bool(swings[run[0]] < 0.67 * depth), len(run) > 1)


class Glide(NamedTuple):
    tick: int
    start: float  # semitones
    stop: float
    ticks: int
    curve: str


def glides(line: np.ndarray, least: float = 0.8) -> list[Glide]:
    """Where a pitch goes one way for some ticks: slides, portamento, falling drums."""
    out: list[Glide] = []
    way = np.sign(np.where(np.abs(np.diff(line)) < 0.005, 0, np.diff(line)))
    i = 0
    while i < len(way):
        if not way[i]:
            i += 1
            continue
        end = last = i
        while end < len(way) and way[end] in (0, way[i]) and end - last <= 2:
            last = end if way[end] else last
            end += 1
        size, ticks = float(line[last + 1] - line[i]), last + 1 - i
        steps = np.abs(np.diff(line[i : last + 2]))
        # one jump with a little drift around it is a new pitch, not a glide; so are steps of a
        # semitone or more that wait between them
        notes = steps.max() >= 0.85 * abs(size) or steps.min() < 0.005 and steps.max() > 0.9
        if abs(size) >= least and ticks >= 2 and not notes:
            half = abs(float(line[i + ticks // 2] - line[i]) / size) if ticks >= 4 else 0.5
            curve = "fast at first" if half > 0.65 else "slow at first" if half < 0.35 else "even"
            out.append(Glide(i, float(line[i]), float(line[last + 1]), ticks, curve))
        i = last + 1
    return out


def _way(values: np.ndarray, show: Callable[[float], str]) -> str:
    """`300 > 480`, or `300..900, turns 2 times`."""
    if values.min() == values.max():
        return show(values[0])
    step = np.sign(np.diff(values))
    step = step[step != 0]
    turns = int(np.count_nonzero(np.diff(step)))
    if turns:
        return f"{show(values.min())}..{show(values.max())}, turns {turns}x"
    moved = int(np.flatnonzero(np.diff(values))[-1]) + 1
    return f"{show(values[0])} > {show(values[-1])}" + (
        f" in {moved} ticks" if moved < len(values) - 1 else ""
    )


# 2. One note ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Facts:
    """What one note does. `None`: it does not have this, or it cannot be measured."""

    hit: Hit
    gate: int  # ticks until the gate goes off
    off: int | None  # ticks without gate before it
    vibrato: Wobble | None
    glides: list[Glide]
    peak: float | None  # dB, next to the loudest tick of the song
    end: float | None  # dB when the gate goes off
    rings: int  # ticks after that
    dip: float | None  # dB just before it: how well it is separated from the note before
    pulse: Wobble | None  # of the loudness
    colour: tuple[float, float] | None  # Hz, at the start and when the gate goes off
    width: np.ndarray | None
    filter: tuple[str, np.ndarray] | None


def _colour(x: float) -> float:
    return float(125 * 2 ** (x / 2))


def facts(a: Transcript, hit: Hit, before: Hit | None) -> Facts:
    """They are measured once for each note of a song."""
    if (hit.voice, hit.start) not in a._facts:
        a._facts[hit.voice, hit.start] = _measure(a, hit, before)
    return a._facts[hit.voice, hit.start]


def _measure(a: Transcript, hit: Hit, before: Hit | None) -> Facts:
    o = 7 * hit.voice
    part = a.states[hit.start : hit.stop]
    closed = np.flatnonzero((part[1:, o + 4] & 1) < (part[:-1, o + 4] & 1))
    gate = int(closed[0]) + 1 if len(closed) else max(1, hit.stop - hit.start - hit.rest)
    line = np.array(hit.line)
    noise = part[:, o + 4] & 0x80 > 0
    vibrato, found = None, []
    if not hit.chords:
        vibrato = _swings(hit, line, gate)
        edges = [0, *(np.flatnonzero(np.diff(noise)) + 1).tolist(), len(line)]
        for x, y in zip(edges, edges[1:], strict=False):
            found += [g._replace(tick=g.tick + x) for g in glides(line[x:y])]
        if vibrato:  # its own swings are no glides, and no part of one
            found = [_without(vibrato, g, line) for g in found]
            found = [
                g
                for g in found
                if g.tick + g.ticks / 2 < vibrato.after
                or abs(g.stop - g.start) > 2.6 * vibrato.depth
            ]
    peak = end = dip = colour = pulse = None
    rings = 0
    if a._measured:
        loud, bright = (x[hit.voice] for x in a._measured)
        mine = loud[hit.start : hit.stop]
        skip = min(2, gate - 1)  # these can still be the note before
        peak = 3 * float(mine[skip:].max() - 15)
        end = 3 * float(mine[gate - 1] - 15)
        still = np.flatnonzero(mine[gate:] < 3)
        rings = int(still[0]) if len(still) else len(mine) - gate
        pulse = wobble(mine[skip:gate], 0.6, turns=4)
        if before:
            dip = 3 * float(loud[max(0, hit.start - 2) : hit.start + 2].min() - 15)
        shine = bright[hit.start : hit.stop]
        heard = np.flatnonzero(mine[:gate] >= 3)
        if len(heard):
            early = heard[1:4] if len(heard) > 1 else heard
            ends = [_colour(float(np.median(shine[x]))) for x in (early, heard[-3:])]
            colour = None if np.isnan(ends).any() else (ends[0], ends[1])
    pulsed = (part[:gate, o + 4] & 0x40 > 0).any()
    width = None
    if pulsed:
        width = (part[:gate, o + 2] | (part[:gate, o + 3] & 15) << 8)[
            _late(a, hit, gate, o + 2, 2) :
        ]
    own = None
    if (part[:gate, 23] >> hit.voice & 1).mean() >= 0.5:
        mine = part[_late(a, hit, gate, 21, 4) : gate]
        kinds = [f"{FILTERS[m >> 4 & 7]} res {r >> 4:x}" for r, m in mine[:, 23:25].tolist()]
        runs = [(kind, len(list(same))) for kind, same in groupby(kinds)]
        words = [f"{kind} for {n}" for kind, n in runs[:-1]] + [runs[-1][0]]
        own = " then ".join(words), cutoff(mine)
    off = None
    if before:
        open_ = a.states[before.start : hit.start, o + 4] & 1
        off = len(open_) - int(np.flatnonzero(open_)[-1]) - 1 if open_.any() else len(open_)
    return Facts(
        hit, gate, off, vibrato, found, peak, end, rings, dip, pulse, colour, width, own
    )  # fmt: skip


def _swings(hit: Hit, line: np.ndarray, gate: int) -> Wobble | None:
    """The vibrato in the longest part of a note that has one: before or after a slide."""
    if hit.bend is None:
        return None
    ends = [*(x.tick for x in hit.parts[1:]), len(line)]
    held = np.concatenate(
        [np.full(y - x.tick, float(x.pitch)) for x, y in zip(hit.parts, ends, strict=True)]
    )
    away = line - held if len(held) == len(line) else hit.bend
    slid = np.arange(len(line)) >= (hit.parts[1].tick if len(hit.parts) > 1 else len(line))
    bend = np.where(np.isnan(hit.bend) & slid & (np.abs(away) < 0.9), away, hit.bend)[:gate]
    free = np.flatnonzero(~np.isnan(bend))
    if not len(free):
        return None
    pieces = np.split(free, np.flatnonzero(np.diff(free) > 1) + 1)
    for piece in sorted(pieces, key=len, reverse=True):
        if len(piece) > 8 and abs(bend[piece[1]] - bend[piece[0]]) > 0.5:
            piece = piece[1:]
        if found := wobble(bend[piece], 0.03):
            return found._replace(after=found.after + int(piece[0]))
    return None


def _without(vibrato: Wobble, g: Glide, line: np.ndarray) -> Glide:
    """A glide without the last swing before it and the first one after it."""
    steps = np.abs(np.diff(line[g.tick : g.tick + g.ticks + 1]))
    fast = np.flatnonzero(steps > 1.3 * 4 * vibrato.depth / vibrato.period)
    if not len(fast):
        return g
    first, last = g.tick + int(fast[0]), g.tick + int(fast[-1]) + 1
    return g._replace(
        tick=first, start=float(line[first]), stop=float(line[last]), ticks=last - first
    )


def _late(a: Transcript, hit: Hit, gate: int, register: int, count: int) -> int:
    """1 if the first tick of a note still has these registers from the note before."""
    if not hit.start or gate < 2:
        return 0
    old, new = a.states[hit.start - 1 : hit.start + 1, register : register + count]
    return int((old == new).all())


def _name(semitones: float) -> str:
    """`C5`, or `C5+30` with cents."""
    cents = round(100 * (semitones - round(semitones)))
    return note_name(round(semitones)) + (f"{cents:+d}" if abs(cents) >= 10 else "")


def _khz(hz: float) -> str:
    return f"{hz / 1000:.1f}k" if hz >= 1000 else f"{hz:.0f}"


def _vibrato(x: Wobble, hz: float) -> str:
    return (
        f"vib {'' if x.sure else '~'}{x.period:.0f} {x.depth:.2f} after {x.after}"
        f" ({hz / x.period:.1f} Hz, {100 * x.depth:.0f} cents{', grows' if x.grows else ''})"
    )


def _glide(g: Glide, gate: int) -> str:
    left = gate - g.tick - g.ticks
    then = f", {left} before gate off" if left > 0 else ""
    text = f"glides {_name(g.start)} > {_name(g.stop)} in {g.ticks} ticks from {g.tick}{then}"
    return f"{text}, {g.curve}"


def _about(a: Transcript, f: Facts) -> list[str]:
    hz = a.clock / a.tick
    out = [f"gate {f.gate}"]
    if f.vibrato:
        out.append(_vibrato(f.vibrato, hz))
    out += [_glide(g, f.gate) for g in f.glides[:4]]
    if len(f.glides) > 4:
        out.append(f"{len(f.glides) - 4} more glides")
    if f.hit.chords:
        out.append(f"chord, {' '.join(map(str, f.hit.arp))} ticks a tone")
    if f.peak is not None and f.end is not None:
        rings = f", rings {f.rings}" if f.rings else ""
        out.append(f"loud {f.peak:z.0f} dB, {f.end:z.0f} at gate off{rings}")
    if f.pulse:
        out.append(f"loudness swings {hz / f.pulse.period:.1f} Hz, {3 * f.pulse.depth:.0f} dB")
    if f.colour:
        first, last = map(_khz, f.colour)
        out.append(f"colour {first}" + (f" > {last}" if first != last else "") + " Hz")
    if f.width is not None:
        out.append(f"width {_way(f.width, lambda x: f'{int(x):03x}')}")
    if f.filter:
        out.append(f"filter {f.filter[0]} cutoff {_way(f.filter[1], lambda x: f'{int(x):03x}')}")
    return out


# 3. A part of a song -----------------------------------------------------------------------------

At = int | str  # a tick, or a time such as "0:07.6"


@dataclass(frozen=True)
class Part:
    """Some ticks of a song, in all voices or one, with all sounds or one."""

    song: Transcript
    first: int
    last: int  # the tick after it
    voices: tuple[int, ...] = (0, 1, 2)
    sound: str = ""
    has: str = ""

    @classmethod
    def of(
        cls,
        song: Transcript,
        start: At | None,
        end: At | None,
        bars: int | tuple[int, int] | None,
        voice: int | None,
        sound: str | None,
        has: str | None,
    ) -> Part:
        """See `Transcript.part`."""
        first, last = 0, len(song.states)
        whole = cls(song, first, last)
        if bars is not None:
            if start is not None or end is not None:
                raise ValueError("use a start and an end, or `bars`, not both")
            if not song.tune:
                raise ValueError("only a tune of your own has bars: use times or ticks")
            one, two = (bars, bars) if isinstance(bars, int) else bars
            if not 1 <= one <= two <= len(song.tune.bars):
                raise ValueError(f"bars={bars}: the song has bars 1 to {len(song.tune.bars)}")
            first, last = (song.tune.at(n * song.tune.rows_per_bar) for n in (one - 1, two))
        elif start is not None or end is not None:
            first = 0 if start is None else _tick(song, start)
            last = first + 1 if end is None else _tick(song, end)
            if isinstance(end, str) and last == first:
                last += 1  # both times are in one tick
        if not 0 <= first < last or first >= len(song.states):
            raise ValueError(f"{start!r} to {end!r}: the song is {whole}")
        if voice not in (None, 1, 2, 3):
            raise ValueError(f"voice={voice!r}: use 1, 2 or 3")
        voices = (0, 1, 2) if voice is None else (voice - 1,)
        if sound and not any(whole._called(h, sound) for hits in song._hits for h in hits):
            names = " ".join(sorted({x for x, _ in song._own.values()}))
            more = f" and, in the score, {names}" if names else ""
            raise ValueError(f"no sound {sound!r}: there are S1 to S{len(song._sounds)}{more}")
        if has not in (None, "glide", "vibrato"):
            raise ValueError(f"has={has!r}: use 'glide' or 'vibrato'")
        return cls(song, first, min(last, len(song.states)), voices, sound or "", has or "")

    # What is in it

    def _called(self, hit: Hit, name: str) -> bool:
        return name in (hit.sound, self.song._own.get((hit.voice, hit.start), ("",))[0])

    def _has(self, hit: Hit, before: Hit | None) -> bool:
        if not self.has:
            return True
        found = facts(self.song, hit, before)
        return bool(found.glides if self.has == "glide" else found.vibrato)

    def _found(self) -> list[tuple[Hit, Hit | None]]:
        """The notes that sound in it, voice by voice, each with the note before it."""
        out = []
        for v in self.voices:
            hits = self.song._hits[v]
            out += [
                (h, hits[i - 1] if i else None)
                for i, h in enumerate(hits)
                if h.start < self.last and self._reached(h)
                if not self.sound or self._called(h, self.sound)
                if self._has(h, hits[i - 1] if i else None)
            ]
        return out

    def _reached(self, hit: Hit) -> bool:
        """Whether a note is still heard when the part starts, or begins in it."""
        if hit.start >= self.first or hit.stop <= self.first:
            return hit.start >= self.first
        if not self.song._measured:
            return hit.stop - hit.rest > self.first
        return bool(self.song._measured[0][hit.voice, self.first : hit.stop].max() >= 1)

    def _states(self) -> np.ndarray:
        return self.song.states[self.first : self.last]

    # As text

    def __str__(self) -> str:
        a = self.song
        text = f"{a._clock(self.first)}-{a._clock(self.last)} = ticks {self.first}-{self.last}"
        if a.tune:
            rows = a.tune.rows_per_bar
            total = len(a.tune.bars) * rows
            starts = [a.tune.at(row) for row in range(total)]
            ends = [
                int(np.searchsorted(starts, x, "right")) - 1 for x in (self.first, self.last - 1)
            ]
            one, two = (f"bar {x // rows + 1} row {x % rows}" for x in ends)
            text += f" = {one}" + (f" - {two}" if one != two else "")
        if len(self.voices) < 3:
            text += f", voice {'-'.join(str(v + 1) for v in self.voices)}"
        text += f" @{self.sound}" if self.sound else ""
        return text + (f", notes with {self.has}" if self.has else "")

    __repr__ = __str__

    def notes(self) -> Text:
        """A short line for each note: tick, voice, sound, pitches and lengths, ticks with the
        gate on, waveforms."""
        lines = []
        for hit, _ in sorted(self._found(), key=lambda x: (x[0].start, x[0].voice)):
            control = self.song.states[hit.start : hit.stop, 7 * hit.voice + 4]
            waves = " ".join(dict.fromkeys(f"{x:02x}" for x in control[:16]))
            text = f"{hit.start} v{hit.voice + 1} @{hit.sound} {_pitches(hit)}"
            lines.append(f"{text} gate {(control & 1).sum()} | {waves}")
        return Text("\n".join(lines))

    def look(self) -> Text:
        """What each note does: gate, vibrato, glides, loudness, colour, pulse width, filter."""
        a, told = self.song, {}
        found = sorted(self._found(), key=lambda x: (x[0].start, x[0].voice))
        lines = [str(self)]
        if (self._states()[:, 23] & 7).any():
            lines.append(_filter(self))
        for h, before in found[:LINES]:
            f = facts(a, h, before)
            name, bar = a._own.get((h.voice, h.start), (h.sound, ""))
            gap = "" if f.off is None else f"gap {f.off}"
            if f.off is not None and f.dip is not None:
                gap += f" ({f.dip:z.0f} dB)"
            about = "; ".join(_about(a, f))
            same = told.setdefault((h.voice, name, about), h.start)
            words = [f"{a._clock(h.start)} {h.start} v{h.voice + 1} @{name} {_pitches(h)}", bar]
            words += [gap, about if same == h.start else f"as {same}"]
            if self.has:
                words.append(self._around(h, before))
            lines.append(" | ".join(filter(None, words)))
        return self._text(lines, len(found))

    def _around(self, hit: Hit, before: Hit | None) -> str:
        """The notes beside it in its voice."""
        hits = self.song._hits[hit.voice]
        after = next((h for h in hits if h.start >= hit.stop), None)
        one, two = (_pitches(x) if x else "nothing" for x in (before, after))
        return f"after {one}, before {two}"

    def ticks(self) -> Text:
        """The registers and the sound of each voice, a line for each tick."""
        shown = replace(self, last=min(self.last, self.first + LINES))
        lines = [str(self), *(_ticks(shown, v) for v in self.voices)]
        return self._text(lines, self.last - self.first)

    def _text(self, lines: list[str], total: int) -> Text:
        if total > LINES:
            lines.append(f"... only {LINES} of {total}: ask for a shorter part, or for one voice")
        return Text("\n".join(lines))

    def summary(self) -> Text:
        """What its notes have in common. In brackets: where 8 of 10 of them are."""
        return Text("\n".join([str(self), *(f"{k:14}{x}" for k, x in _summary(self).items())]))

    def compare(self, other: Part) -> Text:
        """The summary beside that of another part, also of another song."""
        one, two = _summary(self), _summary(other)
        wide = max(map(len, one.values())) + 2
        keys = [*one, *(k for k in two if k not in one)]
        lines = [f"A = {self.song.title}: {self}", f"B = {other.song.title}: {other}"]
        lines += [f"{'':14}{'A':{wide}}B"]
        lines += [f"{k:14}{one.get(k, '-'):{wide}}{two.get(k, '-')}" for k in keys]
        return Text("\n".join(lines))

    def spectrum(self) -> Text:
        """How loud each voice is in each octave, and the overtones of its longest note."""
        return _spectrum(self)


def _tick(song: Transcript, at: At) -> int:
    if isinstance(at, int):
        return at
    found = re.fullmatch(r"(\d+):(\d\d(?:\.\d+)?)", at) if isinstance(at, str) else None
    if not found:
        raise ValueError(f'{at!r}: use a time, "0:07.6", or a tick, 381')
    return song._tick(60 * int(found[1]) + float(found[2]))


def _pitches(hit: Hit) -> str:
    ends = [*(x.tick for x in hit.parts[1:]), hit.stop - hit.start]
    return " ".join(
        f"{x.how}{patterns.pitch_name(x.pitch, x.tones)}:{end - x.tick}"
        for x, end in zip(hit.parts, ends, strict=True)
    )


def _filter(p: Part) -> str:
    """What the one filter does, whichever voice moves it."""
    part = p._states()
    line = cutoff(part)
    kinds = Counter(
        f"{FILTERS[m >> 4 & 7]} res {r >> 4:x}, voices "
        + (" ".join(str(v + 1) for v in range(3) if r >> v & 1) or "-")
        for r, m in part[:, 23:25].tolist()
    ).most_common(3)
    jumps = np.flatnonzero(np.abs(np.diff(line)) > 0x80) + 1 + p.first
    text = " / ".join(kind for kind, _ in kinds)
    text = f"filter {text}; cutoff {_way(line, lambda x: f'{int(x):03x}')}"
    if len(jumps):
        more = " ..." if len(jumps) > 8 else ""
        text += f"; jumps at {' '.join(map(str, jumps[:8]))}{more}"
    return text


def _ticks(p: Part, voice: int) -> str:
    """A line for each tick of a short part."""
    a, o, part = p.song, 7 * voice, p._states()
    line = pitch_of(part, voice, a.clock)
    cut = cutoff(part)
    lines = [f"voice {voice + 1}: tick wave adsr pitch Hz width cutoff loud colour"]
    for i, row in enumerate(part.tolist()):
        at = p.first + i
        hz = (row[o] | row[o + 1] << 8) * a.clock / 2**24
        words = [f"{at}", f"{row[o + 4]:02x}", f"{row[o + 5]:02x}/{row[o + 6]:02x}"]
        words += [_name(float(line[i])), f"{hz:.0f}"]
        words.append(f"{row[o + 2] | (row[o + 3] & 15) << 8:03x}" if row[o + 4] & 0x40 else "-")
        words.append(f"{cut[i]:03x}" if row[23] >> voice & 1 else "-")
        if a._measured:
            loud, bright = (x[voice, at] for x in a._measured)
            words += [f"{3 * (loud - 15):z.0f}" if loud > 0 else "-"]
            words += [_khz(_colour(bright)) if loud >= 3 else "-"]
        lines.append(" ".join(words))
    return "\n".join(lines)


# 4. A sound -------------------------------------------------------------------------------------


def _middle(values: Sequence[float], form: str = "z.0f") -> str:
    """The middle, and in brackets where 8 of 10 are, if they differ."""
    low, middle, high = np.percentile(values, [10, 50, 90])
    text = [f"{x:{form}}" for x in (low, middle, high)]
    return text[1] if text[0] == text[2] else f"{text[1]} ({text[0]} to {text[2]})"


def _glides(p: Part) -> dict[str, str]:
    """How the notes glide, and where in them. What nearly each note of a sound does is apart: a
    drum that falls, or an attack from below."""
    sounds: dict[str, list[Facts]] = {}
    for h, before in replace(p, has="")._found():
        name = p.song._own.get((h.voice, h.start), (h.sound,))[0]
        sounds.setdefault(name, []).append(facts(p.song, h, before))
    single, always = [], []
    for name, notes in sounds.items():
        slid = [f for f in notes if f.glides]
        if len(notes) > 2 and len(slid) >= 0.9 * len(notes):
            size = _middle([abs(f.glides[0].stop - f.glides[0].start) for f in slid], "z.1f")
            ticks, first = (_middle([f.glides[0][i] for f in slid]) for i in (3, 0))
            way = "up" if slid[0].glides[0].stop > slid[0].glides[0].start else "down"
            always.append(f"{name} glides {size} {way} in {ticks} ticks from {first}")
        else:
            single += slid
    out = {}
    if sirens := [f for f in single if len(f.glides) > 6]:
        single = [f for f in single if len(f.glides) <= 6]
        size = _middle([abs(g.stop - g.start) for f in sirens for g in f.glides], ".1f")
        out["up and down"] = f"in {len(sirens)} notes again and again, {size} semitones"
    if single:
        pairs = [(f, g) for f in single for g in f.glides]
        ups = sum(g.stop > g.start for _, g in pairs)
        out["glides"] = f"in {len(single)} notes, {ups} up, {len(pairs) - ups} down"
        out["glide size"] = f"{_middle([abs(g.stop - g.start) for _, g in pairs], '.1f')}"
        out["glide size"] += f" semitones in {_middle([g.ticks for _, g in pairs])} ticks"
        out["glide starts"] = f"tick {_middle([g.tick for _, g in pairs])}"
        left = [max(0, f.gate - g.tick - g.ticks) for f, g in pairs]
        out["glide ends"] = f"{_middle(left)} ticks before gate off"
    for i, text in enumerate(always[:4], 1):
        out[f"always {i}"] = text
    if len(always) > 4:
        out["always"] = f"{len(always) - 4} more sounds"
    return out


def _summary(p: Part) -> dict[str, str]:
    a = p.song
    found, hz = [facts(a, h, before) for h, before in p._found()], a.clock / a.tick
    if not found:
        return {"notes": "0"}
    n = len(found)
    count = str(n)
    if p.has:
        count = f"{n} of {len(replace(p, has='')._found())}"
    long = [f for f in found if f.gate >= LONG and not f.hit.chords]
    out = {"notes": f"{count}, of these {len(long)} with {LONG} ticks or more"}
    out["gate"] = f"{_middle([f.gate for f in found])} ticks"
    if gaps := [f for f in found if f.off is not None]:
        out["gap before"] = f"{_middle([f.off or 0 for f in gaps])} ticks"
        if dips := [f.dip for f in gaps if f.dip is not None]:
            out["gap before"] += f", down to {_middle(dips)} dB"
    vib = [f.vibrato for f in long if f.vibrato]
    if long:
        out["vibrato"] = f"in {len(vib)} of {len(long)} long notes"
    if vib:
        out["starts at"] = f"tick {_middle([x.after for x in vib])}"
        periods = [x.period for x in vib if x.sure] or [x.period for x in vib]
        out["speed"] = f"{_middle([hz / x for x in periods], '.1f')} Hz, "
        out["speed"] += f"{_middle(periods)} ticks"
        out["depth"] = f"{_middle([100 * x.depth for x in vib])} cents"
        if grows := sum(x.grows for x in vib):
            out["depth"] += f", grows in {grows}"
    out |= _glides(p)
    if peaks := [f.peak for f in found if f.peak is not None]:
        out["loud"] = f"{_middle(peaks)} dB"
        falls = [(f.end or 0) - (f.peak or 0) for f in found if f.peak is not None]
        out["at gate off"] = f"{_middle(falls)} dB from there"
        out["rings"] = f"{_middle([f.rings for f in found])} ticks"
    if swings := [f.pulse for f in long if f.pulse]:
        out["loud swings"] = (
            f"in {len(swings)}, {_middle([hz / x.period for x in swings], '.1f')} Hz"
        )
    if colours := [f.colour for f in found if f.colour]:
        first, last = (_middle([x[i] for x in colours]) for i in (0, 1))
        out["colour"] = f"{first} Hz"
        out["colour at end"] = f"{last} Hz"
    if widths := [f.width for f in found if f.width is not None]:
        out["width"] = f"{min(map(np.min, widths)):03x} to {max(map(np.max, widths)):03x}"
        out["width moves"] = f"{_middle([float(np.ptp(x)) for x in widths])} in a note"
    if cuts := [f.filter for f in found if f.filter]:
        lines = [x for _, x in cuts]
        kind = Counter(kind for kind, _ in cuts).most_common(1)[0][0]
        out["filter"] = f"in {len(cuts)} of {n} notes, {kind}"
        starts, stops = ([int(x[i]) for x in lines] for i in (0, -1))
        out["cutoff"] = f"starts at {int(np.median(starts)):03x}, ends at "
        out["cutoff"] += f"{int(np.median(stops)):03x}, in all "
        out["cutoff"] += f"{min(map(np.min, lines)):03x} to {max(map(np.max, lines)):03x}"
    return out


# 5. The spectrum --------------------------------------------------------------------------------


def _spectrum(p: Part) -> Text:
    a = p.song
    end = int((a._at[-1] + 1) * a.tick)  # as `heard` has rendered them
    spans = [(p.first, p.last)]
    if p.sound:  # only while it plays
        spans = [(max(h.start, p.first), min(h.stop, p.last)) for h, _ in p._found()]
    ticks = a.tick / a.clock * RATE
    cuts = [(int(a._at[x] * ticks), int((a._at[y - 1] + 1) * ticks)) for x, y in spans]
    voices = _render([(_alone(a.dump, v), a.chip, end) for v in range(3)])
    power = []
    for x in voices:
        steady = _steady(x)
        part = np.concatenate([steady[x:y] for x, y in cuts] or [steady[:0]]).astype(float)
        part = np.pad(part, (0, max(0, 8192 - len(part))))
        f, y = sound.spectrum(part)
        power.append([y[(f >= lo) & (f < hi)].sum() for lo, hi in _pairs(OCTAVES)])
    db = 10 * np.log10(np.array(power) + 1e-9)
    db -= db.max()
    lines = [str(p), "dB from each Hz up, next to the loudest; * the voice that is loudest there"]
    lines.append("Hz      " + "".join(f"{_khz(x):>7}" for x in OCTAVES[:-1]))
    for v in p.voices:
        cells = [
            f"{x:z.0f}{'*' if x == db[:, i].max() else ''}" if x > -60 else "-"
            for i, x in enumerate(db[v])
        ]
        lines.append(f"voice {v + 1} " + "".join(f"{x:>7}" for x in cells))
    for v in p.voices:
        found = [
            (min(h.stop - h.rest, p.last) - max(h.start, p.first), h)
            for h, _ in p._found()
            if h.voice == v and not h.chords
        ]
        if not found or max(found, key=lambda x: x[0])[0] < 12:
            continue
        lines.append(_overtones(a, voices[v], max(found, key=lambda x: x[0])[1]))
    return Text("\n".join(lines))


def _pairs(edges: Sequence[int]) -> list[tuple[int, int]]:
    return list(zip(edges, edges[1:], strict=False))


def _overtones(a: Transcript, x: np.ndarray, hit: Hit) -> str:
    """dB of the first 10 overtones at the start, in the middle and at the end of a note."""
    size, stop = 4096, hit.stop - hit.rest  # 85 ms
    wide = size / RATE * a.clock / a.tick
    out = []
    for name, tick in (
        ("start", hit.start + 1),
        ("middle", int((hit.start + stop - wide) / 2)),
        ("end", int(stop - wide - 3)),
    ):
        tick = max(hit.start, tick)
        at = int(a._at[tick] * a.tick / a.clock * RATE)
        part = np.pad(x[at : at + size], (0, max(0, size - len(x[at : at + size]))))
        y = np.abs(np.fft.rfft((part - part.mean()) * np.hanning(size), 4 * size))
        base = 440 * 2 ** ((np.median(hit.line[tick - hit.start :][:4]) - 69) / 12)
        step = RATE / (4 * size)
        tones = []
        for n in range(1, 11):
            middle = int(n * base / step)
            if middle < len(y):
                near = max(3, int(0.3 * base / step))
                tones.append(float(y[max(0, middle - near) : middle + near + 1].max()))
        if max(tones, default=0) < 1e-6:
            out.append(f"{name} silent")
            continue
        db = 20 * np.log10(np.array(tones) / max(tones) + 1e-6)
        out.append(f"{name} " + " ".join(f"{v:z.0f}" for v in db))
    pitch = note_name(hit.parts[0].pitch)
    return f"voice {hit.voice + 1}, overtones 1 to 10 of {pitch} at {hit.start}: {'; '.join(out)}"
