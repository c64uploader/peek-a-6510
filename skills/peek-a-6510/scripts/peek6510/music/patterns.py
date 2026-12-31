"""Notes as patterns: parts that come again, found on the notes alone, without a tempo or bars."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace

from .registers import note_name

LEAST = 4  # elements in a pattern
LEVELS = 3  # patterns of notes, patterns of those, and patterns of these
REST, HIT = ".", "hit"


@dataclass(frozen=True)
class Item:
    """A note, a rest or a pattern in the list of a voice, or in another pattern."""

    name: str | int  # the sound of a note, REST, or the number of a pattern
    pitch: int | None  # of a pattern: of its first note with a pitch; None: rests and hits only
    start: int  # tick
    ticks: tuple[int, ...]  # the length of each note in it
    low: tuple[int, ...]  # the same for all places that this one stands for
    high: tuple[int, ...]
    how: str = ""  # `~` or `/`: a new pitch without an attack; HIT: a sound with a fixed pitch
    tones: tuple[int, ...] = ()  # of a chord: semitones from `pitch`, its lowest tone

    @property
    def total(self) -> int:
        return sum(self.ticks)


def _first(items: list[Item]) -> int | None:
    return next((x.pitch for x in items if x.pitch is not None), None)


def note(
    name: str,
    pitch: int | None,
    start: int,
    ticks: int,
    how: str = "",
    tones: tuple[int, ...] = (),
) -> Item:
    return Item(name, pitch, start, (ticks,), (ticks,), (ticks,), how, tones)


def pitch_name(pitch: int, tones: tuple[int, ...]) -> str:
    """`C4`, or `[C4 E4 G4]` for a chord."""
    return f"[{' '.join(note_name(pitch + x) for x in tones)}]" if tones else note_name(pitch)


def _shift(item: Item, body: list[Item]) -> int:
    first = _first(body)
    return 0 if item.pitch is None or first is None else item.pitch - first


@dataclass(frozen=True)
class Patterns:
    voices: list[list[Item]]
    bodies: dict[int, list[Item]]

    def shift(self, item: Item) -> int:
        assert isinstance(item.name, int)
        return _shift(item, self.bodies[item.name])

    def exact(self, item: Item) -> bool:
        """False: a length in it is a tick longer or shorter than in the pattern."""
        return not isinstance(item.name, int) or item.ticks == tuple(
            n for x in self.bodies[item.name] for n in x.ticks
        )

    def line(self, items: list[Item], stamps: bool = False) -> str:
        """`:8 @S1 C2 C3 512:P1 P2+5`. `stamps`: with the tick of patterns, and of what follows a
        length that is not exact."""
        lengths = Counter(x.total for x in items if isinstance(x.name, str))
        usual, times = max(lengths.items(), key=lambda x: (x[1], -x[0]), default=(0, 0))
        if times < 2:
            usual = 0
        words: list[tuple[str, str, int]] = []  # stamp and sound, the element, how often
        sound, stamp = "", stamps
        for x in items:
            before = ""
            if isinstance(x.name, int):
                shift, exact = self.shift(x), self.exact(x)
                text = f"P{x.name}" + ("" if exact else "~") + (f"{shift:+d}" if shift else "")
            else:
                exact = True
                if x.name != REST and x.name != sound:
                    before, sound = f"@{x.name} ", x.name
                if x.pitch is None:
                    text = REST if x.name == REST else HIT
                else:
                    text = x.how + pitch_name(x.pitch, x.tones)
                text += "" if x.total == usual else f":{x.total}"
            if (
                words
                and words[-1][1] == text
                and not before
                and not stamp
                and (exact or not stamps)
            ):
                words[-1] = (*words[-1][:2], words[-1][2] + 1)
            else:
                if stamps and isinstance(x.name, int):
                    before = f"{x.start}:"
                elif stamp:
                    before = f"{x.start}: {before}"
                words.append((before, text, 1))
            stamp = stamps and not exact
        out = [a + b + (f"x{n}" if n > 1 else "") for a, b, n in words]
        return " ".join([f":{usual}", *out] if usual else out)

    def text(self) -> str:
        lines = ["PATTERNS", ""]
        for name, body in self.bodies.items():
            lines.append(f"P{name} [{sum(x.total for x in body)}] = {self.line(body)}")
        lines += ["", "SONG", ""]
        for v, items in enumerate(self.voices, 1):
            if items:
                lines.append(f"voice {v}: {self.line(items, stamps=True)}")
        return "\n".join(lines)

    def form(self) -> str:
        """The ticks at which several voices start a pattern."""
        found: dict[int, dict[int, str]] = defaultdict(dict)
        for v, items in enumerate(self.voices):
            for x in items:
                if isinstance(x.name, int):
                    found[x.start][v] = self.line([x])
        return "\n".join(
            f"{tick}: " + " | ".join(names.get(v, "-") for v in range(3))
            for tick, names in sorted(found.items())
            if len(names) > 1
        )


def find(voices: list[list[Item]]) -> Patterns:
    """The longest part that comes twice becomes a pattern, again and again."""
    voices = [list(x) for x in voices]
    bodies: dict[int, list[Item]] = {}
    while True:
        lists = [*voices, *bodies.values()]
        size, places = _longest(lists)
        if not places:
            break
        name = len(bodies) + 1
        first, at = places[0]
        body = []
        for k, x in enumerate(lists[first][at : at + size]):
            same = [lists[v][i + k] for v, i in places]
            low = tuple(map(min, zip(*(y.low for y in same), strict=True)))
            body.append(
                replace(x, low=low, high=tuple(map(max, zip(*(y.high for y in same), strict=True))))
            )
        for v, i in sorted(places, reverse=True):
            part = lists[v][i : i + size]
            lists[v][i : i + size] = [
                Item(
                    name,
                    _first(part),
                    part[0].start,
                    ticks=tuple(n for x in part for n in x.ticks),
                    low=tuple(n for x in part for n in x.low),
                    high=tuple(n for x in part for n in x.high),
                )
            ]
        bodies[name] = body
    return _ordered(_flat(Patterns(voices, bodies)))


def _longest(lists: list[list[Item]]) -> tuple[int, list[tuple[int, int]]]:
    """How many elements, and each place: the list and the index in it."""
    codes: dict[object, str] = {}

    def code(key: object) -> str:
        return codes.setdefault(key, chr(0x10000 + len(codes)))

    # a character for each element, so that parts are compared as strings
    kinds = ["".join(code((x.name, x.how, x.tones)) for x in items) for items in lists]
    steps, pitched = [], []  # from the note before; the first element with a pitch from each on
    for items in lists:
        line, before = [], None
        for x in items:
            if x.pitch is None:
                line.append(code((x.name, x.how)))
            else:
                line.append(code((x.name, x.how, x.tones, x.pitch - (before or 0))))
                before = x.pitch
        steps.append("".join(line))
        following = [len(items)]
        for i in range(len(items) - 1, -1, -1):
            following.append(following[-1] if items[i].pitch is None else i)
        pitched.append(following[::-1])

    def places(size: int) -> list[tuple[int, int]]:
        found = defaultdict(list)
        for v, (kind, step, first) in enumerate(zip(kinds, steps, pitched, strict=True)):
            for i in range(len(kind) - size + 1):
                k = min(first[i] + 1, i + size)
                found[kind[i:k] + step[k : i + size]].append((v, i))
        best: list[tuple[int, int]] = []
        for key, where in found.items():
            if len(where) <= max(1, len(best)) or len(set(key[1:])) < 2:
                continue
            while len(where) > max(1, len(best)):
                good, where = _alike(lists, where, size)
                if len(good) > max(1, len(best)):
                    best = good
        return best

    low, high, best = LEAST, max(map(len, lists), default=0) // 2, (0, [])
    while low <= high:
        size = (low + high) // 2
        if found := places(size):
            best, low = (size, found), size + 1
        else:
            high = size - 1
    return best


def _alike(
    lists: list[list[Item]], places: list[tuple[int, int]], size: int
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """The places with the lengths of the first one, at most a tick apart from each other, and the
    places with other lengths."""
    good, other, end = [], [], {}
    low: list[int] = []
    high: list[int] = []
    for v, i in places:
        part = lists[v][i : i + size]
        a = [n for x in part for n in x.low]
        b = [n for x in part for n in x.high]
        if good:
            a, b = list(map(min, a, low)), list(map(max, b, high))
        if any(y - x > 1 for x, y in zip(a, b, strict=True)):
            other.append((v, i))
        elif i >= end.get(v, 0):
            good.append((v, i))
            end[v] = i + size
            low, high = a, b
    return good or places[:1], other


def _open(item: Item, body: list[Item]) -> Iterator[Item]:
    """What a pattern has, at the pitch and with the lengths of this place."""
    shift, start, k = _shift(item, body), item.start, 0
    for x in body:
        cut = slice(k, k + len(x.ticks))
        k += len(x.ticks)
        ticks = item.ticks[cut]
        yield replace(
            x,
            pitch=None if x.pitch is None else x.pitch + shift,
            start=start,
            ticks=ticks,
            low=item.low[cut],
            high=item.high[cut],
        )
        start += sum(ticks)


def _flat(p: Patterns) -> Patterns:
    """Without patterns that are used once, save nothing, or would be a level too many."""
    voices, bodies = p.voices, dict(p.bodies)

    def without(gone: set[int]) -> None:
        old = dict(bodies)

        def opened(items: list[Item]) -> Iterator[Item]:
            for x in items:
                if isinstance(x.name, int) and x.name in gone:
                    yield from opened(list(_open(x, old[x.name])))
                else:
                    yield x

        voices[:] = [list(opened(x)) for x in voices]
        for name in list(bodies):
            if name in gone:
                del bodies[name]
            else:
                bodies[name] = list(opened(bodies[name]))

    def level(name: int) -> int:
        return 1 + max((level(x.name) for x in bodies[name] if isinstance(x.name, int)), default=0)

    while True:
        uses = Counter(x.name for items in [*voices, *bodies.values()] for x in items)
        now = Patterns(voices, bodies)
        gone = {
            name
            for name, body in bodies.items()
            if (uses[name] - 1) * (len(now.line(body)) - 4) < 12
        }
        if not gone:  # of a chain that is too long, the middle that costs least to write out
            deep = [name for name in bodies if level(name) > LEVELS]
            middle = {
                x.name: uses[x.name] * len(now.line(bodies[x.name]))
                for name in deep
                for x in bodies[name]
                if isinstance(x.name, int) and level(x.name) == LEVELS
            }
            if not middle:
                return now
            cost = {**middle, **{x: uses[x] * len(now.line(bodies[x])) for x in deep}}
            gone = {min(cost, key=lambda x: cost[x])}
        without(gone)


def _ordered(p: Patterns) -> Patterns:
    """Numbered as they come in the song."""
    names: dict[int, int] = {}

    def visit(items: list[Item]) -> None:
        for x in items:
            if isinstance(x.name, int) and x.name not in names:
                names[x.name] = len(names) + 1
                visit(p.bodies[x.name])

    for x in sorted((x for items in p.voices for x in items), key=lambda x: x.start):
        visit([x])

    def renamed(items: list[Item]) -> list[Item]:
        return [replace(x, name=names[x.name]) if isinstance(x.name, int) else x for x in items]

    return Patterns(
        [renamed(x) for x in p.voices], {new: renamed(p.bodies[old]) for old, new in names.items()}
    )
