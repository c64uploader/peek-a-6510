"""The melody of a song, line under line, so that it is seen what comes again and what is changed.

All lines have the same number of ticks. This is only a layout: it is a distance after which the
song often plays the same notes again, so parts that come again stand at the same place in a line.
Which voice leads is a guess, from how much each voice moves and how loud it is.

A letter before a note is its touch: how it is held, rings and fades. Sounds that are heard nearly
the same have one letter."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

from ..sound import np
from .heard import DB
from .notes import Sound
from .registers import note_name

LOW = 52  # E3: what is lower is a bass, or the bass notes between those of a melody
SHORT, LONG = 150, 320  # ticks in a line
SLACK = 1  # ticks: a player with a tempo that is no whole number, or with swing
ALIKE = 0.5  # of the notes, to be shown as a change of an earlier line


class Tone(NamedTuple):
    start: int
    stop: int
    pitch: int
    how: str  # `~`, `/`, or `>`: it goes on from the line before
    sound: str = ""


class Mark(NamedTuple):
    """A note or a rest in a line."""

    at: int  # ticks from the start of the line
    ticks: int
    pitch: int | None
    how: str
    touch: str = ""


@dataclass(frozen=True)
class Line:
    start: int
    voice: int
    marks: tuple[Mark, ...]


def tones(sounds: Sequence[Sound]) -> list[list[Tone]]:
    """The notes of each voice that can be a melody: no chords, no drums, no bass."""
    out: list[list[Tone]] = [[], [], []]
    for s in sounds:
        if s.arp or s.fixed:
            continue
        for hit in s.hits:
            ends = [*(x.tick for x in hit.parts[1:]), hit.stop - hit.start - hit.rest]
            for part, end in zip(hit.parts, ends, strict=True):
                if part.pitch >= LOW and end > part.tick and not part.tones:
                    a = hit.start + part.tick
                    out[hit.voice].append(Tone(a, hit.start + end, part.pitch, part.how, s.name))
    return [sorted(x) for x in out]


def length(sounds: Sequence[Sound]) -> int:
    """Ticks after which the most notes come again, of all voices."""
    played = {(h.voice, h.start, h.parts[0].pitch) for s in sounds for h in s.hits if h.parts}
    last = max(start for _, start, _ in played)

    def again(n: int) -> float:
        """The part of the notes that come again after n ticks. A tick beside it counts half, for
        tempos that are no whole number."""
        found = [
            max(w for x, w in ((0, 1.0), (-1, 0.5), (1, 0.5), (None, 0.0))
                if x is None or (v, start + n + x, p) in played)
            for v, start, p in played
            if start + n <= last
        ]  # fmt: skip
        return float(np.mean(found)) if found else 0.0

    scores = {n: again(n) for n in range(SHORT, LONG + 1)}
    best = max(scores.values())
    # the shortest one that is nearly as good: twice the distance is as good too
    n = next(n for n, x in scores.items() if x >= 0.85 * best)
    return max(range(n, min(n + 3, LONG + 1)), key=lambda x: scores[x])


def lines(
    sounds: Sequence[Sound],
    ticks: int,
    first: int,
    end: int,
    loud: np.ndarray | None = None,
    voice: int | None = None,
) -> list[Line]:
    """The voice that leads in each line. `loud`: steps by voice and tick, to choose it."""
    voices, out, before = tones(sounds), [], None
    for start in range(first, end, ticks):
        found, scores = {}, {}
        for v in range(3) if voice is None else [voice]:
            mine = [
                x if x.start >= start else x._replace(start=start, how=">")
                for x in voices[v]
                if x.start < start + ticks and x.stop > start + 2
            ]
            if not mine:
                continue
            count = Counter(x.pitch for x in mine)
            held = sum(min(x.stop, start + ticks) - x.start for x in mine)
            level = 1.0
            if loud is not None:  # twice for 9 dB: an accompaniment can have more notes
                level = float(np.mean([loud[v, x.start : x.stop].max() for x in mine]))
                level = 2 ** (level / 3)
            # one or two tones again and again are an effect or an accompaniment
            scores[v] = held * min(4, len(count)) * level * (1.4 if v == before else 1)
            found[v] = mine
        if not scores:
            continue
        before = max(scores, key=lambda v: scores[v])
        out.append(Line(start, before, tuple(_marks(found[before], start, ticks))))
    return out


def _marks(notes: list[Tone], start: int, ticks: int) -> list[Mark]:
    out, now = [], 0
    for i, x in enumerate(notes):
        after = notes[i + 1].start if i + 1 < len(notes) else start + ticks
        at, stop = x.start - start, min(x.stop, after) - start
        if at - now > 2:
            out.append(Mark(now, at - now, None, ""))
        elif out and at > now:  # a gap that is not a rest
            out[-1] = out[-1]._replace(ticks=at - out[-1].at)
        out.append(Mark(at, stop - at, x.pitch, x.how, x.sound))
        now = stop
    if ticks - now > 2:
        out.append(Mark(now, ticks - now, None, ""))
    return out


def _near(a: Mark, b: Mark) -> bool:
    return (
        abs(a.at - b.at) <= SLACK and abs(a.ticks - b.ticks) <= 2 * SLACK and a.how[:1] == b.how[:1]
    )


def _shift(a: Line, b: Line) -> int | None:
    """Semitones from `a` to `b`, if they have the same rhythm and shape."""
    if len(a.marks) != len(b.marks) or not all(map(_near, a.marks, b.marks)):
        return None
    if any((x.pitch is None) != (y.pitch is None) for x, y in zip(a.marks, b.marks, strict=True)):
        return None
    pairs = zip(a.marks, b.marks, strict=True)
    ways = {y.pitch - x.pitch for x, y in pairs if x.pitch is not None and y.pitch is not None}
    if any(x.touch != y.touch for x, y in zip(a.marks, b.marks, strict=True)):
        return None
    return ways.pop() if len(ways) == 1 else None


def _rhythm(a: Line, b: Line) -> bool:
    """If the notes and rests of both have the same lengths, with any pitches."""
    return len(a.marks) == len(b.marks) and all(
        _near(x, y) and (x.pitch is None) == (y.pitch is None)
        for x, y in zip(a.marks, b.marks, strict=True)
    )


def _same(a: Line, b: Line) -> list[bool]:
    """Which marks of `b` are also in `a`, at the same place and with the same touch."""
    return [
        any(_near(x, y) and (x.pitch, x.touch) == (y.pitch, y.touch) for x in a.marks)
        for y in b.marks
    ]


def _word(x: Mark, usual: int) -> str:
    name = "." if x.pitch is None else ">" if x.how == ">" else x.how + note_name(x.pitch)
    return name if x.ticks == usual else f"{name}:{x.ticks}"


@dataclass
class Touch:
    """What is heard of a sound, whatever its waveform and envelope registers are."""

    fixed: bool  # the gate closes after so many ticks, or so many ticks before the next attack
    gate: int
    level: float  # steps of 3 dB: at the start
    fade: float  # how much softer it is when the gate closes
    ring: int  # ticks from there until 6 dB less
    vibrato: bool
    bright: float

    def like(self, x: Touch) -> bool:
        return self.fixed == x.fixed and self.away(x) <= 1

    def away(self, x: Touch) -> float:
        return max(
            4 * (self.fixed != x.fixed),
            abs(self.gate - x.gate) / 2,
            abs(self.level - x.level) / 1.5,
            abs(self.fade - x.fade) / 1.5,
            abs(self.ring - x.ring) / 5 if min(self.ring, x.ring) < 10 else 0,
            1.1 * (self.vibrato != x.vibrato),
            abs(self.bright - x.bright) / 2,
        )

    def about(self, base: Touch | None) -> str:
        gate = f"gate {self.gate} ticks" if self.fixed else f"held to {self.gate} before the next"
        out = [gate, f"{self.ring}{'+' if self.ring >= RINGS else ''} ticks to 6 dB less"]
        if self.fade >= 1.5:
            out.append(f"fades {DB * self.fade:.0f} dB while held")
        if self.vibrato:
            out.append("the pitch moves")
        if base and abs(louder := self.level - base.level) >= 1.5:
            out.append(f"{'louder' if louder > 0 else 'softer'} by {DB * abs(louder):.0f} dB")
        if base and abs(brighter := self.bright - base.bright) >= 1.5:
            out.append("brighter" if brighter > 0 else "darker")
        return ", ".join(out)


RINGS = 24  # ticks, up to which a ring is measured
RARE = 0.04  # of the notes: these get the letter of the touch that is nearest


def touch(
    s: Sound, states: np.ndarray, measured: tuple[np.ndarray, np.ndarray] | None, moves: bool
) -> Touch:
    on, off, levels, fades, rings, colours = [], [], [], [], [], []
    for hit in s.hits:
        n = hit.stop - hit.start
        gate = states[hit.start : hit.stop, 7 * hit.voice + 4] & 1
        closed = np.flatnonzero(gate[1:] < gate[:-1])
        end = int(closed[0]) + 1 if len(closed) else n
        on.append(end)
        off.append(n - end)
        if measured:
            loud = measured[0][hit.voice, hit.start : hit.stop]
            top = loud[1:6].max() if n > 1 else loud[0]
            held = loud[max(0, end - 1)]
            levels.append(top)
            fades.append(top - held)
            low = np.flatnonzero(loud[end : end + RINGS] < held - 2)
            if len(low) or n - end >= RINGS:
                rings.append(int(low[0]) if len(low) else RINGS)
            else:  # the next note comes first: at least so long
                rings.append(n - end)
            colours.append(measured[1][hit.voice, hit.start + min(3, n - 1)])
    middle = [float(np.median(x)) if x else 0.0 for x in (levels, fades, colours)]
    end = "".join(s.shape.end)
    # the same number of ticks in notes of all lengths; with one length, a long part without gate
    fixed = np.ptp(on) <= 1 < np.ptp(off) if np.ptp(off) + np.ptp(on) > 2 else len(end) == 0
    fixed = bool(fixed) or float(np.median(off)) > 8
    ring = int(max(rings)) if rings and fixed else int(np.median(rings)) if rings else 0
    return Touch(
        fixed, int(np.median(on if fixed else off)), middle[0], max(0.0, middle[1]), ring, moves,
        middle[2],
    )  # fmt: skip


def touches(
    found: Sequence[Line], known: dict[str, Touch]
) -> tuple[list[Line], list[tuple[str, str]]]:
    """The lines with letters for the sounds, and what each letter means."""
    notes = [x for line in found for x in line.marks if x.pitch is not None and x.how != ">"]
    count = Counter(x.touch for x in notes)
    kinds: list[tuple[str, Touch]] = []  # letter and the most frequent sound with it
    letters: dict[str, str] = {}
    groups: list[list[str]] = []
    for name, _ in count.most_common():
        near = [i for i, x in enumerate(groups) if known[x[0]].like(known[name])]
        if near:
            groups[near[0]].append(name)
        else:
            groups.append([name])
    size = {x[0]: sum(count[y] for y in x) for x in groups}
    large = [x for x in groups if size[x[0]] >= RARE * len(notes)] or groups[:1]
    for x in groups:
        if x not in large:
            min(large, key=lambda y: known[y[0]].away(known[x[0]])).extend(x)
    large.sort(key=lambda x: -sum(count[y] for y in x))
    for letter, x in zip("abcdefghijklmnopqrstuvwxyz", large, strict=False):
        kinds.append((letter, known[x[0]]))
        letters |= dict.fromkeys(x, letter)
    marked = [
        Line(x.start, x.voice, tuple(m._replace(touch=letters.get(m.touch, "")) for m in x.marks))
        for x in found
    ]
    legend = []
    for letter, kind in kinds:
        mine, again = [], 0
        for line in marked:
            before = None
            for m in line.marks:
                if m.pitch is not None and m.touch == letter and not m.how:
                    mine.append(m.ticks)
                    again += before == m.pitch
                before = m.pitch if m.pitch is not None else before
        low, high = (int(x) for x in np.percentile(mine or [0], [10, 90]))
        text = f"{len(mine)} notes of {low}" + (f" to {high}" if high > low else "") + " ticks: "
        text += kind.about(kinds[0][1] if letter != "a" else None)
        if mine and again >= 0.5 * len(mine):
            text += "; mostly after a note of the same pitch"
        legend.append((letter, text))
    return marked, legend


def text(found: Sequence[Line]) -> str:
    """`L4 as L1: =5 D5 C5:28`: five notes or rests as at this place in L1, and then others."""
    if not found:
        return ""
    usual = Counter(x.ticks for line in found for x in line.marks).most_common(1)[0][0]
    out, known, before = [f":{usual}"], [], None
    for line in found:
        if line.voice != before:
            out.append(f"voice {line.voice + 1}")
            before = line.voice
        words, now = [], ""
        for x in line.marks:
            word = _word(x, usual)
            if x.touch and x.touch != now and not x.how:
                now, word = x.touch, f"{x.touch} {word}"
            words.append(word)
        body = " ".join(words)
        name, exact = None, None
        for other, old in known:
            shift = _shift(old, line)
            if shift is not None and (exact is None or shift == 0):
                exact = other + (f"{shift:+d}" if shift else "")
                if not shift:
                    break
        if exact:
            out.append(f"{line.start}: {exact}")
            continue
        best = max(known, key=lambda x: sum(_same(x[1], line)), default=None)
        if best:
            same = _same(best[1], line)
            if sum(same) >= max(2, ALIKE * max(len(same), len(best[1].marks))):
                parts: list[str] = []
                for word, is_same in zip(words, same, strict=True):
                    if is_same and parts and parts[-1][0] == "=":
                        parts[-1] = f"={int(parts[-1][1:]) + 1}"
                    else:
                        parts.append("=1" if is_same else word)
                body, name = " ".join(parts), f"as {best[0]}"
        if not name and len(line.marks) > 2:
            old_name = next((other for other, old in known if _rhythm(old, line)), None)
            name = f"rhythm of {old_name}" if old_name else None
        pitches = [x.pitch for x in line.marks]
        for other, old in known:
            if name and _rhythm(old, line) and [x.pitch for x in old.marks] == pitches:
                name = f"notes of {other}"  # with another touch
                break
        known.append((f"L{len(known) + 1}", line))
        out.append(f"{line.start}: {known[-1][0]}{f' {name}' if name else ''}: {body}")
    return "\n".join(out)
