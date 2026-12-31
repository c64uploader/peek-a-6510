"""The notes and the sounds of a song, from its registers tick by tick.

A sound is a start, a part that is held, and an end. With the length of a note this gives its
waveform and envelope registers in every tick, exactly: notes that differ have other sounds.
A fast loop of tones is a chord. Its tones are the pitch of the note, not a part of the sound."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from ..sound import np
from . import chords
from .chords import Chord, Ticking
from .patterns import HIT, REST, Item, note
from .registers import pitch

HELD = 6  # ticks after which a pitch is a note of its own, and not a part of the sound
JUMP = 0.7  # semitones in a tick: more is a new pitch, less is a vibrato or a slide
FAST = 1.3  # the same, for a pitch that is there for a few ticks only
SWING = 1.6  # semitones from top to bottom of a vibrato that needs no other sign of being one
WIDE = 6  # and of one that turns several times around the same pitch
END = 16  # ticks at the end of a note that can differ from the part that is held
LOOP = 24  # ticks in a loop
TRIED = 6  # notes from which the shape of a sound is guessed
VARIES = frozenset(["."])  # a pitch that is another one in each note


@dataclass(frozen=True)
class Shape:
    """Waveform and envelope of a sound, one character for the registers in one tick."""

    start: str
    held: str  # again and again
    end: str

    def of(self, ticks: int) -> str:
        """The registers of a note. A short one has less of the start, but at least its
        first tick, and then the last ticks of the end."""
        rest = max(1, ticks - len(self.end))
        times = max(0, rest - len(self.start)) // len(self.held) + 1
        return (self.start + self.held * times)[:rest] + self.end[
            max(0, len(self.end) + 1 - ticks) :
        ]


class Part(NamedTuple):
    """A pitch in a note, or a chord."""

    tick: int
    pitch: int
    how: str = ""  # `~`: at once, `/`: a slide that ends there
    tones: tuple[int, ...] = ()


@dataclass
class Hit:
    """One attack of a voice, in ticks."""

    voice: int
    start: int
    stop: int  # the next attack
    code: str = ""
    parts: list[Part] = field(default_factory=list)
    chords: list[Chord] = field(default_factory=list)
    noise: Ticking | None = None
    moves: list[frozenset[str]] = field(default_factory=list)  # ways to write the pitch, by tick
    line: list[float] = field(default_factory=list)  # the pitch in every tick
    bend: np.ndarray | None = None  # semitones from the pitch that is held
    sound: str = ""
    rest: int = 0  # ticks of silence at the end
    late: bool = False  # the end part is a tick longer than in the sound

    @property
    def arp(self) -> tuple[int, ...]:
        return self.chords[0].rate if self.chords else ()

    @property
    def kind(self) -> tuple[object, ...]:
        """What notes of one sound have in common, besides the registers and the pitch."""
        noise = self.noise
        return (
            self.arp,
            (noise.every, noise.wave, noise.frequency, noise.first) if noise else (),
        )


@dataclass
class Sound:
    name: str
    shape: Shape
    hits: list[Hit]
    moves: list[frozenset[str]]
    loop: tuple[str, ...] = ()  # the pitch goes round in this, and a note starts at any place
    fixed: bool = False  # all notes have one pitch, in the sound
    arp: tuple[int, ...] = ()  # its notes are chords: the ticks of a tone
    noise: Ticking | None = None


# 1. Pitch --------------------------------------------------------------------------------------


def _runs(keep: np.ndarray, line: np.ndarray) -> list[tuple[int, int]]:
    """Parts in which the pitch does not jump."""
    cuts = np.flatnonzero((np.abs(np.diff(line)) >= JUMP) | (np.diff(keep.astype(int)) != 0)) + 1
    edges = [0, *cuts.tolist(), len(line)]
    out: list[tuple[int, int]] = []
    for a, b in zip(edges, edges[1:], strict=False):
        if not keep[a]:
            continue
        near = out and out[-1][1] == a and abs(line[a] - line[a - 1]) < FAST
        if near and (b - a < HELD or out[-1][1] - out[-1][0] < HELD):
            out[-1] = (out[-1][0], b)  # a fast vibrato
        else:
            out.append((a, b))
    return out


def _swings(line: np.ndarray) -> bool:
    """A vibrato, and not a slide to another pitch."""
    if np.ptp(line) <= SWING:
        return True
    half = len(line) // 2
    moved = np.sign(np.diff(line))
    turns = np.count_nonzero(np.diff(moved[moved != 0]))
    same = abs(np.median(line[:half]) - np.median(line[half:])) < 0.6
    return bool(np.ptp(line) <= WIDE and same and turns >= 3)


def _slide(line: np.ndarray, first: int) -> list[Part]:
    """The pitches that a slide holds or turns at."""
    level: list[tuple[int, int]] = []
    i = 0
    while i < len(line) - HELD + 1:
        end = i + HELD
        while end <= len(line) and np.ptp(line[i:end]) <= 1:
            end += 1
        end -= 1
        third = max(1, (end - i) // 3)
        still = abs(line[i : i + third].mean() - line[end - third : end].mean()) < 0.25
        if end - i >= HELD and still:
            level.append((i, end))
            i = end
        else:
            i += 1
    out: list[tuple[int, int, str]] = [(0, round(float(line[0])), "")]
    if level and level[0][0] < 2:
        a, b = level.pop(0)
        out, at = [(0, round(float(np.median(line[a:b]))), "")], b
    else:
        at = 1
    for a, b in [*level, (len(line), len(line))]:
        # turns between two held pitches
        low = high = at - 1
        for i in range(at, a):
            if line[i] < line[low]:
                low = i
            if line[i] > line[high]:
                high = i
            top = high if line[high] - line[i] > SWING and high > low else None
            turn = top if top is not None else low if line[i] - line[low] > SWING else None
            if turn is not None and turn >= at and (top is not None or low > high):
                out.append((at, round(float(line[turn])), "/"))
                at = turn + 1
                low = high = i
        if a < b:
            out.append((at, round(float(np.median(line[a:b]))), "/"))
            at = b
        elif a - at > 1 and abs(line[-1] - out[-1][1]) > 1:
            out.append((at, round(float(line[-1])), "/"))
    joined = out[:1]
    for x in out[1:]:
        if x[1] != joined[-1][1]:
            joined.append(x)
    return [Part(first + tick, number, how) for tick, number, how in joined]


def _hear(hit: Hit, states: np.ndarray, clock: int, whole: bool = True) -> None:
    """Find the pitches of a note, and what its sound does around them."""
    a, o = hit.start, 7 * hit.voice
    part = states[a : hit.stop]
    control, line = part[:, o + 4], pitch(part, hit.voice, clock)
    register = part[:, o] | part[:, o + 1] << 8
    silent = (control & 8 > 0) | (control & 0xF0 == 0) | (register == 0)
    noise = control & 0x80 > 0
    ticking = np.zeros(len(part), bool)
    if hit.noise:
        ticking[list(hit.noise.ticks(len(part)))] = True
    end = len(part) - hit.rest
    if not whole:
        silent[end:] = True
    tone = ~silent & ~noise
    if a and len(part) > 1 and register[0] != register[1]:
        before = pitch(states[a - 1 : a], hit.voice, clock)[0]
        if abs(line[0] - before) < min(JUMP, abs(line[0] - line[1])):
            silent[0], tone[0] = True, False  # still the pitch of the note before
    heard = tone.copy() if tone.any() else ~silent if not silent.all() else np.ones(len(part), bool)
    runs = [
        (x, y)
        for x, y in _runs(heard, line)
        if y - x >= HELD and not any(x < c.stop and c.first < y for c in hit.chords)
    ]
    parts: list[Part] = []
    slides = []
    for x, y in runs:
        wide = not _swings(line[x:y])
        held = line[x:y][control[x:y] & 1 > 0]  # a vibrato can go on while the note fades
        held = held if len(held) >= HELD else line[x:y]
        new = _slide(line[x:y], x) if wide else [Part(x, round(float(np.median(held))))]
        if wide:
            slides.append((x, y))
        if parts and parts[-1].pitch == new[0].pitch and not any(x > c.first for c in hit.chords):
            new = new[1:]
        parts += new
    for n, c in enumerate(hit.chords):
        old = hit.chords[n - 1] if n else None
        same = old and (c.pitch, c.tones) == (old.pitch, old.tones)
        if old and same and (np.abs(line - old.due(line))[c.first : c.stop] < 0.6).all():
            continue  # the same loop goes on, and only its pitch moved a little
        parts.append(Part(c.first, c.pitch, "", c.tones))
    parts = [x if x.how else x._replace(how="~") for x in sorted(parts)]
    if not parts:
        near = np.round(line)
        if heard[1:].any() and near[0] not in near[1:][heard[1:]]:
            heard[0] = False  # often a pitch that belongs to nothing
        loud = heard & (control & 1 > 0)  # and not the tail of a drum, while it fades
        counts = Counter(np.round(line[loud if loud.any() else heard]).astype(int).tolist())
        most = max(counts.values())
        parts = [Part(0, min(x for x, n in counts.items() if 2 * n >= most))]
    parts[0] = parts[0]._replace(tick=0, how="")
    audible = np.round(line[:end][tone[:end]])
    if whole and hit.rest and len(audible) and not hit.chords and parts[0].pitch not in audible:
        # a pitch that comes after the note: it is not its name
        return _hear(hit, states, clock, whole=False)
    hit.parts, hit.line = parts, line.tolist()
    base = np.zeros(len(part))
    for x in parts:
        base[x.tick :] = x.pitch
    free = np.zeros(len(part), bool)  # what the notes say already
    looped = np.zeros(len(part), bool)  # and of that, the loop of a chord
    for x, y in runs:
        free[x:y] = True
    for c in hit.chords:
        end = next((x.first for x in hit.chords if x.first > c.first), len(part))
        first = c.first if c is not hit.chords[0] else 0
        due = c.due(line)
        told = (np.abs(line - due) < 0.5)[first:end]  # also in noise
        free[first:end] |= told
        looped[first:end] |= told
    moves = np.round(line - base).astype(int)
    hit.moves = [
        frozenset()
        if quiet
        else frozenset(["+0"])
        if told
        # some players write only the high byte for a noise: the low one is from the note
        else frozenset(
            # in a chord, +0 is its tone, and other values count from the lowest one: many players
            # start the loop after the attack, so no tone is due there
            [f"{move:+d}"] * (move != 0 or not hit.chords)
            + [f"={value:04x}"]
            + [f"={value >> 8:02x}--"] * noisy
        )
        for quiet, told, move, value, noisy in zip(
            *(x.tolist() for x in (silent, free | ticking, moves, register, noise)), strict=True
        )
    ]
    ends = [*(x.tick for x in parts[1:]), len(part)]
    for c in hit.chords:
        looped[c.first : c.stop] = True
    free &= ~looped
    for x, y in slides:  # what moves between two pitches is said by `/`, the rest is a bend
        for p, end in zip(parts, ends, strict=True):
            if p.how == "/":
                free[max(x, p.tick) : min(y, end)] = False
    hit.bend = np.where(free, line - base, np.nan)


# 2. Sounds -------------------------------------------------------------------------------------


def _shapes(code: str) -> set[Shape]:
    """Each way to see a note as a start, a held part and an end."""
    n = len(code)
    edges = [i for i in range(max(1, n - END), n) if code[i] != code[i - 1]]
    out = set()
    for stop in [n, *edges]:
        for loop in range(1, LOOP + 1):
            if loop > 1 and stop < 2 * loop:
                break
            first = stop - loop
            while first > 0 and code[first - 1] == code[first - 1 + loop]:
                first -= 1
            held = code[first : first + loop]
            if loop == 1 or stop - first >= 2 * loop and len(set(held)) > 1:
                out.add(Shape(code[:first], held, code[stop:]))
    return out


def _rest(shape: Shape, code: str, closed: dict[str, str]) -> int | None:
    """Ticks of silence after a note of this shape; None: it is another shape."""
    n = len(code)
    if shape.of(n) == code:
        return 0
    if not shape.end:
        return None
    last = shape.end[-1]  # which stays there in the silence
    more = n - len(code.rstrip(last)) - len(shape.end) + len(shape.end.rstrip(last))
    if closed[last] == last and more >= HELD and shape.of(n - more) + last * more == code:
        return more
    if len(shape.held) > 1 or closed[shape.held] == shape.held:
        return None
    # the gate closes before the end: silence, before or after the end part
    off = next((i for i, x in enumerate(code) if closed[x] == x), n)
    ticks = off + len(shape.end)
    if off < 1 or n - ticks < HELD:
        return None
    short, more = shape.of(ticks), n - ticks
    late = short[:off] + closed[short[off - 1]] * more + shape.end
    return more if code in (short + short[-1] * more, late) else None


def _by_shape(hits: list[Hit], closed: dict[str, str]) -> list[tuple[Shape, list[Hit]]]:
    """The shape that fits most notes, then the one that fits most of the others, and so on."""
    left = defaultdict(list)
    for hit in hits:
        left[hit.code].append(hit)
    out = []
    while left:
        seed = max(left, key=lambda x: (len(left[x]), x))
        near = [x for x in left if x[0] == seed[0]]
        long = max(near, key=lambda x: (x[:2] == seed[:2], len(x), x))
        some = sorted(near, key=lambda x: (-len(left[x]), len(x), x))[:TRIED]
        best: tuple[tuple[int, int, int], Shape, dict[str, int]] | None = None
        shapes = set().union(*map(_shapes, {long, *some}))
        for shape in sorted(shapes, key=lambda x: (x.start, x.held, x.end)):
            fits = {x: rest for x in near if (rest := _rest(shape, x, closed)) is not None}
            count = sum(len(left[x]) for x in fits)
            rests = sum(len(left[x]) for x, rest in fits.items() if rest)
            score = (count, -rests, -len(shape.start + shape.end) - len(shape.held))
            if fits and (best is None or score > best[0]):
                best = score, shape, fits
        assert best
        _, shape, fits = best
        found = []
        for code, rest in fits.items():
            for hit in left.pop(code):
                hit.rest = rest
                found.append(hit)
        out.append((shape, found))
    # the same sound, but the next note comes a tick late: the player waits now and then
    shapes = dict(out)
    for shape in sorted(shapes, key=lambda x: len(x.end)):
        longer = Shape(shape.start, shape.held, shape.end[:1] + shape.end)
        if shape.end and shape in shapes and longer in shapes:
            for hit in shapes.pop(longer):
                hit.late = True
                shapes[shape].append(hit)
    return list(shapes.items())


def _rename(hit: Hit, moves: list[frozenset[str]]) -> None:
    """A short note often ends before its own pitch is held, as a kick that falls to it. Then the
    longer notes of the sound say in which tick the pitch is."""
    n = len(hit.moves)
    at = next((i for i, x in enumerate(moves[:n]) if "+0" in x), None)
    if not at or n >= at + HELD or len(hit.parts) > 1 or hit.chords or hit.rest:
        return
    pitch = round(hit.line[at])
    new = [
        frozenset(x if x[0] == "=" else f"{round(y - pitch):+d}" for x in ways)
        for ways, y in zip(hit.moves, hit.line, strict=True)
    ]
    if all(x & y for x, y in zip(moves, new, strict=False) if x):
        hit.parts, hit.moves = [Part(0, pitch)], new
        hit.bend = np.full(n, np.nan)


def _by_pitch(hits: list[Hit]) -> list[tuple[list[Hit], list[frozenset[str]]]]:
    """Notes in which the pitch does the same, relative to the note or as a fixed frequency."""
    out: list[tuple[list[Hit], list[frozenset[str]]]] = []
    for hit in sorted(hits, key=lambda x: (-len(x.moves), x.start, x.voice)):
        for some, moves in out:
            _rename(hit, moves)
            both = [x & y if x and y else x or y for x, y in zip(moves, hit.moves, strict=False)]
            clash = [not z and bool(x) for x, z in zip(moves, both, strict=False)]
            if not any(clash[1:]):
                if clash[0]:  # can have anything, such as a slide of the note before that goes on
                    both[0] = VARIES
                some.append(hit)
                moves[: len(both)] = both
                break
        else:
            out.append(([hit], list(hit.moves)))
    return out


def _turned(moves: list[frozenset[str]], loop: tuple[str, ...]) -> bool:
    """If the pitch goes round in this loop, from any place. The first tick can have the note."""
    size = len(loop)
    first = not moves[0] or bool(moves[0] & {"+0", *VARIES, *loop})
    return first and any(
        all(not x or loop[(i + k) % size] in x for i, x in enumerate(moves[1:]))
        for k in range(size)
    )


def _by_loop(hits: list[Hit]) -> list[tuple[list[Hit], list[frozenset[str]], tuple[str, ...]]]:
    """The same, but notes that start at another place of one loop are together."""
    left = _by_pitch(hits)
    out = []
    while left:
        some, moves = max(left, key=lambda x: (len(x[1]) > 6, len(x[0])))
        left = [x for x in left if x[0] is not some]
        near = [sorted(x)[0] if x else "" for x in moves[1:]]
        loop: tuple[str, ...] = ()
        for size in range(2, min(LOOP, len(near) // 2) + 1):
            if all(near) and near[size:] == near[:-size] and len(set(near[:size])) > 1:
                loop = tuple(near[:size])
                break
        others = [x for x in left if loop and _turned(x[1], loop)]
        if others and all(x[0] in "+-" for x in loop):
            left = [x for x in left if not any(x is y for y in others)]
            zero = loop.index("+0") if "+0" in loop else 0
            loop = loop[zero:] + loop[:zero]
            out.append((some + [hit for x in others for hit in x[0]], moves, loop))
        else:
            out.append((some, moves, ()))
    return out


def read(states: np.ndarray, attacks: list[list[int]], clock: int) -> list[Sound]:
    """All sounds, the most frequent first, with their notes."""
    codes: dict[tuple[int, int, int], str] = {}
    hits = []
    for voice, starts in enumerate(attacks):
        for a, b in zip(starts, [*starts[1:], len(states)], strict=False):
            hit = Hit(voice, a, b)
            hits.append(hit)
    _find_noise(hits, states)
    for hit in hits:
        hit.code = "".join(
            codes.setdefault((c, ad, sr), chr(0x10000 + len(codes)))
            for c, ad, sr in rows(hit, states)
        )
    for control, ad, sr in list(codes):
        codes.setdefault((control & 0xFE, ad, sr), chr(0x10000 + len(codes)))
    closed = {x: codes[control & 0xFE, ad, sr] for (control, ad, sr), x in codes.items()}
    shapes = _by_shape(hits, closed)  # says where the silence after a note starts
    _find_chords([x for _, x in shapes], states, clock)
    for hit in hits:
        _hear(hit, states, clock)
    found = [
        Sound("", shape, some, moves, loop, arp=some[0].arp, noise=some[0].noise)
        for shape, all_ in shapes
        for same in _by_kind(all_)
        for some, moves, loop in _by_loop(same)
    ]
    found.sort(key=lambda x: (-len(x.hits), min(hit.start for hit in x.hits)))
    noise = {x for (control, _, _), x in codes.items() if control & 0x80}
    for n, s in enumerate(found, 1):
        s.name = f"S{n}"
        pitches = {tuple(x.pitch for x in hit.parts) for hit in s.hits}
        s.fixed = len(pitches) == 1 and len(next(iter(pitches))) == 1 and not s.arp and not s.loop
        s.fixed &= bool(noise & set(s.shape.start + s.shape.held + s.shape.end))
        for hit in s.hits:
            hit.sound = s.name
    return found


def rows(hit: Hit, states: np.ndarray) -> list[tuple[int, int, int]]:
    """Control, attack/decay and sustain/release in each tick, without the noise that goes through:
    there, the waveform is the one of the next tick."""
    o = 7 * hit.voice + 4
    out = [(c, ad, sr) for c, ad, sr in states[hit.start : hit.stop, o : o + 3].tolist()]
    for t in hit.noise.ticks(len(out)) if hit.noise else ():
        wave = out[t + 1 if t + 1 < len(out) else t - 1][0]
        out[t] = (wave & 0xFE | out[t][0] & 1, *out[t][1:])
    return out


def _find_noise(hits: list[Hit], states: np.ndarray) -> None:
    known: set[tuple[int, int, int]] = set()
    for _ in range(2):
        for hit in hits:
            o, part = 7 * hit.voice, states[hit.start : hit.stop]
            if not hit.noise and (part[:, o + 4] & 0x80).any():
                frequency = part[:, o] | part[:, o + 1] << 8
                hit.noise = chords.ticking(part[:, o + 4].tolist(), frequency.tolist(), known)
        known = {(x.every, x.wave, x.frequency) for hit in hits if (x := hit.noise)}


def _find_chords(groups: list[list[Hit]], states: np.ndarray, clock: int) -> None:
    """First the chords that go round twice, then notes that have one of these only once."""
    heard = []
    hits = [hit for some in groups for hit in some]
    for hit in hits:
        o, part = 7 * hit.voice, states[hit.start : hit.stop]
        control = part[:, o + 4]
        tone = (control & 0x88 == 0) & (control & 0x70 > 0) & (part[:, o] | part[:, o + 1] > 0)
        line = pitch(part, hit.voice, clock)
        heard.append((hit, line, tone))
        hit.chords = chords.find(line, tone)
    for group in groups:
        pairs = Counter(x.pitch for hit in group for x in hit.chords if len(x.tones) == 2)
        # two tones that are the same two in nearly all notes are a drum, or an effect
        drum = max(pairs.values(), default=0) > 0.9 * sum(pairs.values())
        for hit in group:
            some = [x for x in hit.chords if len(x.tones) > 2 or not drum]
            rates = Counter(x.rate for x in some for _ in range(x.stop - x.first))
            # one rate in a note, as it is in the sound
            hit.chords = [x for x in some if x.rate == rates.most_common(1)[0][0]]
    # one hollow shape on all notes of an instrument is how it sounds, and no harmony
    hollow = [[x.tones for hit in some for x in hit.chords if x.hollow] for some in groups]
    whole = _one_shape([x for some in hollow for x in some])
    for group, some_ in zip(groups, hollow, strict=True):
        if _one_shape(some_) if len(group) >= 4 else whole:
            for hit in group:
                hit.chords = [x for x in hit.chords if not x.hollow]
    shapes = Counter((x.tones, x.ticks) for hit in hits for x in hit.chords)
    usual = [x for x, _ in shapes.most_common()]
    seen: dict[bytes, Chord | None] = {}
    for hit, line, tone in heard:
        if usual and not hit.chords and tone.any():
            key = np.where(tone, line, -1).tobytes()
            if key not in seen:
                seen[key] = chords.fit(line, tone, usual)
            hit.chords = [x] if (x := seen[key]) else []


def _one_shape(shapes: list[tuple[int, ...]]) -> bool:
    return bool(shapes) and Counter(shapes).most_common(1)[0][1] >= 0.9 * len(shapes)


def _by_kind(hits: list[Hit]) -> list[list[Hit]]:
    out: dict[tuple[object, ...], list[Hit]] = defaultdict(list)
    for hit in hits:
        out[hit.kind].append(hit)
    return list(out.values())


def registers(sounds: Sequence[Sound], states: np.ndarray) -> dict[str, tuple[int, int, int]]:
    """What each character in the shapes stands for: control, attack/decay, sustain/release."""
    out = {}
    for s in sounds:
        for hit in s.hits:
            out |= zip(hit.code, rows(hit, states), strict=True)
    return out


def items(sounds: list[Sound]) -> list[list[Item]]:
    """The notes of each voice, for `patterns.find`."""
    voices: list[list[Item]] = [[], [], []]
    all_ = ((hit, s.fixed) for s in sounds for hit in s.hits)
    for hit, fixed in sorted(all_, key=lambda x: x[0].start):
        out = voices[hit.voice]
        end = hit.stop - hit.start - hit.rest
        parts = [x for x in hit.parts if x.tick < end]
        for (tick, number, how, tones), stop in zip(
            parts, [*(x.tick for x in parts[1:]), end], strict=True
        ):
            if how == "/" and hit.rest and stop == end:
                number = round(hit.line[end - 1])  # as far as it comes before the silence
            new = None if fixed else number
            how = HIT if fixed else how
            out.append(note(hit.sound, new, hit.start + tick, stop - tick, how, tones))
        if hit.rest:
            out.append(note(REST, None, hit.start + end, hit.rest))
    return voices
