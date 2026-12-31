"""Reads the text of a transcript and compares each note with the registers of the SID dump.

It shares no code with the transcript: the registers and the attacks are read again from the dump.
It takes over which ticks are pauses, but not if there is a write in one."""

import re
from collections import Counter
from dataclasses import dataclass
from functools import partial
from typing import Any

import numpy as np

NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B"]
WORD = re.compile(
    r"(?:(?P<at>\d+):)?(?:P(?P<name>\d+)(?P<near>~?)(?P<shift>[+-]\d+)?"
    r"|(?P<how>[~/]?)(?P<pitch>[A-G][b#]?-?\d+|\[[^]]+\]|hit|\.)(?::(?P<ticks>\d+))?)(?:x(?P<times>\d+))?"
)


@dataclass
class Read:
    sound: str  # or "."
    how: str
    pitch: int | None
    ticks: int
    near: bool = False  # the length can be a tick off
    at: int | None = None  # the tick, if the text says it
    chord: tuple[int, ...] = ()  # its tones; `pitch` is the first one


def number(name: str) -> int:
    found = re.fullmatch(r"(\D+?)(-?\d+)", name)
    assert found, name
    return NAMES.index(found[1]) + 12 * int(found[2]) + 12


def expand(text: str) -> list[list[Read]]:
    """The notes of each voice, from the parts PATTERNS and SONG."""
    lines = dict(re.findall(r"^(P\d+|voice \d)(?: \[\d+\] =|:) (.*)$", part(text), re.M))
    lengths = dict(re.findall(r"^(P\d+) \[(\d+)\]", text, re.M))

    def read(line: str) -> list[Read]:
        line = re.sub(r"\[[^]]*\]", lambda x: x[0].replace(" ", ","), line)
        words, usual, sound, stamp = line.split(), None, "", None
        if words[0][0] == ":":
            usual = int(words.pop(0)[1:])
        out: list[Read] = []
        for word in words:
            if word[0] == "@":
                sound = word[1:]
                continue
            if re.fullmatch(r"\d+:", word):
                stamp = int(word[:-1])
                continue
            x = WORD.fullmatch(word)
            assert x, word
            for i in range(int(x["times"] or 1)):
                if x["name"]:
                    shift = int(x["shift"] or 0)
                    new = [
                        Read(n.sound, n.how, None if n.pitch is None else n.pitch + shift, n.ticks,
                             n.near or bool(x["near"]), chord=tuple(y + shift for y in n.chord))
                        for n in read(lines["P" + x["name"]])
                    ]  # fmt: skip
                    off = sum(n.ticks for n in new) - int(lengths["P" + x["name"]])
                    assert abs(off) <= sum(n.near for n in new), word
                else:
                    ticks = int(x["ticks"] or usual or 0)
                    silent = x["pitch"] == "."
                    chord: tuple[int, ...] = ()
                    if x["pitch"][0] == "[":
                        chord = tuple(map(number, x["pitch"][1:-1].split(",")))
                        assert len(chord) > 1 and chord[0] == min(chord), word
                    pitch = (
                        None
                        if x["pitch"] in (".", "hit")
                        else number(x["pitch"])
                        if not chord
                        else chord[0]
                    )
                    new = [Read("." if silent else sound, x["how"], pitch, ticks, chord=chord)]
                if i == 0:
                    new[0].at = int(x["at"]) if x["at"] else stamp
                stamp = None
                out += new
        return out

    return [read(lines[f"voice {v}"]) if f"voice {v}" in lines else [] for v in (1, 2, 3)]


def part(text: str) -> str:
    return text[text.index("\nPATTERNS\n") :].split("\nFORM\n")[0]


def values(text: str, ticks: int) -> list[str]:
    """`81 41* 40*2` with the length of a note: a value for each tick."""
    parts: list[tuple[list[str], int | None]] = []
    stack: list[list[Any]] = [[]]
    for token in re.findall(r"\(|\)(?:x\d+|\*)|[^\s()]+", text):
        if token == "(":
            stack.append([])
        elif token[0] == ")":
            group = stack.pop()
            stack[-1].append((group, None if token == ")*" else int(token[2:])))
        else:
            value, star, n = token.partition("*")
            stack[-1].append(([value], int(n) if n else None if star else 1))

    def flat(items: list[Any]) -> list[str]:
        return [v for x in items for v in ([x] if isinstance(x, str) else flat(x[0]) * (x[1] or 0))]

    parts = stack[0]
    held = next((i for i, (_, n) in enumerate(parts) if n is None), None)
    if held is None:
        return flat(parts)
    start, loop, end = flat(parts[:held]), flat(parts[held][0]), flat(parts[held + 1 :])
    if not end:
        return (start + loop * ticks)[:ticks]
    rest = max(1, ticks - len(end))
    return (start + loop * ticks)[:rest] + end[max(0, len(end) - ticks + 1) :]


def sounds(text: str) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for block in re.split(r"\n\n(?=S\d+ voice)", "\n\n" + text)[1:]:
        head, *lines = block.strip().split("\n")
        like = re.search(r"; as (S\d+), but", head)
        about = dict(out[like[1]]) if like else {"pitch": "+0*"}
        about.update((line[2:9].strip(), line[9:]) for line in lines)
        out[head.split()[0]] = about
    return out


def shown(text: str, known: dict[str, dict[str, str]]) -> None:
    """The part SOUNDS says the same as all lines of each sound, or which lines are not alike."""
    body = text[text.index("\nSOUNDS\n") : text.index("\nPATTERNS\n")]
    short = re.findall(r"^(S\d+) voice .*; (?:as (S\d+)(?:, other (.*))?|wave (.*))$", body, re.M)
    full = sounds(re.sub(r"^S\d+ voice .*; (as S\d+(, other .*)?|wave .*)$", "", body, flags=re.M))
    assert full.keys() | {x[0] for x in short} == known.keys()
    for name, about in full.items():
        assert about == known[name], name
    for name, like, other, wave in short:
        one, two = known[name], known.get(like, {})
        if like:
            differ = {k for k in one.keys() | two.keys() if one.get(k) != two.get(k)}
            only = r"\w+\.\.\w+"  # the range of a width, which has no list and no sweep
            if all(re.fullmatch(only, x.get("width", "0..0")) for x in (one, two)):
                differ -= {"width"}
            assert like in full and differ == set(other.split()), name
        else:
            assert wave == one["wave"], name


def table(a: Any) -> tuple[np.ndarray, list[list[int]]]:
    """The registers after each tick, and the ticks in which a voice starts a note."""
    rows = [[0] * 25]
    attacks: list[list[int]] = [[], [], []]
    pauses, skipped, last = set(a.pauses), 0, 0
    ticks: dict[int, list[tuple[int, int]]] = {}
    for cycle, reg, value in a.dump:
        ticks.setdefault(int(cycle // a.tick), []).append((reg, value))
    assert not pauses & ticks.keys(), "a write in a pause"
    for t in range(a.length or max(ticks) + 2):
        if t in pauses:
            skipped += 1
            continue
        now, n = list(rows[-1]), t - skipped
        for reg, value in ticks.get(t, []):
            if reg in (4, 11, 18) and value & 1 and not now[reg] & 1:
                attacks[reg // 7].append(n)
            now[reg] = value
        rows.append(now)
        last = n
    states = np.array(rows[1:])
    for v in range(3):
        control = states[:, 7 * v + 4].tolist()
        for n in range(1, last + 1):
            if control[n] & 9 == 9 and control[n - 1] & 9 == 1:
                k = n
                while k < last and control[k] & 9 == 9:
                    k += 1
                if control[k] & 9 == 1 and control[k] & 0xF0:
                    attacks[v].append(n)
    return states, [sorted(set(x)) for x in attacks]


def again(low: int, high: int, step: int, every: int, note: list[int]) -> bool:
    """If a width goes by its step, and turns only at the limits."""
    now = note[0]
    for i, width in enumerate(note[1:]):
        if i % every == 0:
            now += step
            if now >= high and step > 0 or now <= low and step < 0:
                step = -step
        if width != now:
            return False
    return True


def sweep(text: str, real: list[list[int]]) -> bool:
    """If a line of `width` or `cutoff` is true for all notes of a sound."""
    if x := re.fullmatch(
        r"(\w+)\.\.(\w+) [+-](\w+)(?: from (\w+)( reset)?)?(?: every (\d+))?", text
    ):
        low, high, step = (int(x[i], 16) for i in (1, 2, 3))
        inside = all(low <= v <= high for note in real for v in note[1:])
        starts = {note[0] for note in real} == {int(x[4], 16)}
        if not x[5]:  # only the first note
            starts = any(int(x[4], 16) in note[:2] for note in real[:3])
        if x[5] and "-" in text:  # each note goes down first
            starts &= all(next((v for v in n if v != n[0]), -1) < n[0] for n in real)
        steps, gaps = [], []
        for note in real:
            at = [i for i in range(2, len(note)) if note[i] != note[i - 1]]
            steps += [abs(note[i] - note[i - 1]) for i in at]
            gaps += [b - a for a, b in zip(at, at[1:], strict=False)]
        usual = steps.count(step) >= 0.9 * len(steps)
        if x[5]:
            down = -1 if "-" in text else 1
            starts &= sum(map(partial(again, low, high, step * down, int(x[6] or 1)), real)) >= (
                0.9 * len(real)
            )
        return inside and starts and usual and gaps.count(int(x[6] or 1)) >= 0.9 * len(gaps)
    for note in real:
        now, out = 0, []
        for v in values(text, len(note)) if " " in text else [text] * len(note):
            now = now + int(v, 16) if v[0] in "+-" else int(v, 16)
            out.append(now)
        if out[: len(note)] != note:
            return False
    return True


def chord_off(chord: tuple[int, ...], rate: str, ticks: list[int], line: Any) -> int:
    """How many of these ticks do not have their tone, from the best place in the loop."""
    lengths = [int(x) for x in rate.split()]
    lengths = lengths * len(chord) if len(lengths) == 1 else lengths
    cycle = [tone for tone, n in zip(chord, lengths, strict=True) for _ in range(n)]
    return min(
        sum(abs(line[i] - cycle[(i + turn) % len(cycle)]) > 0.6 for i in ticks)
        for turn in range(len(cycle))
    )


def swings(text: str, ticks: list[int], line: Any, q: Any) -> bool:
    """If a note moves as its line `vib` says: a triangle that starts at the note, going up."""
    x = re.fullmatch(r"(\d+) (=\w+|[\d.]+) after (\d+)(?: rise (\d+))?", text)
    assert x, text
    period, after, rise = int(x[1]), int(x[3]), int(x[4] or 0)
    told = []
    for i in ticks:
        n = max(0, i - after)
        corners = [0, period / 4, 3 * period / 4, period]
        if x[2][0] == "=":
            corners = [0, period // 4, period // 4 + period // 2, period]
        turn = float(np.interp(n % period, corners, [0, 1, -1, 0]))
        if x[2][0] == "=":  # whole steps, which need not come back to the middle
            up, k = period // 4, n % period
            turn = k if k <= up else 2 * up - k if k <= up + period // 2 else k - period
            told.append(int(x[2][1:], 16) * turn)
        else:
            told.append(float(x[2]) * turn * (min(1, n / rise) if rise else 1))
    real = np.array([(q if x[2][0] == "=" else line)[i] for i in ticks], float)
    off = real - np.array(told)
    if x[2][0] == "=":
        return bool((off == off[0]).all())
    depth = float(x[2])
    limit = [
        max(0.04, 0.2 * depth)
        + (3 * depth / max(rise, 3) if rise and after < i < after + rise + 3 else 0)
        for i in ticks
    ]
    return bool((np.abs(off - np.median(off)) <= limit).all())


def check(a: Any) -> dict[str, Any]:
    """Raises AssertionError at the first note that is not as the text says. Returns counts."""
    text = str(a)
    states, starts = table(a)
    names = [int(x.name[1:]) for x in a._sounds]
    known = sounds(str(a.sounds(*names)))
    shown(text, known)
    swept: dict[tuple[str, str], list[tuple[int, list[int]]]] = {}
    count: Counter[str] = Counter()
    vibs: dict[str, list[bool]] = {}
    wrong = []
    for v, found in enumerate(expand(text)):
        gate = states[:, 7 * v + 4] & 1
        attacks = starts[v]
        notes: list[list[Read]] = []
        for x in found:
            if x.sound != "." and not x.how:
                notes.append([])
            notes[-1].append(x)
        assert len(notes) == len(attacks), f"voice {v + 1}: {len(notes)} of {len(attacks)} attacks"
        if not attacks:
            continue
        exact, now = True, attacks[0]
        for note, start, stop in zip(notes, attacks, [*attacks[1:], len(states)], strict=True):
            for x in note:
                exact = exact or x.at is not None
                now = x.at if x.at is not None else now
                if x is note[0] and exact:
                    assert now == start, f"voice {v + 1}: {now} is {start}"
                now += x.ticks
                exact = exact and not x.near
            slack = sum(x.near for x in note)
            assert abs(sum(x.ticks for x in note) - (stop - start)) <= slack, (v, start, note)
            count["near"] += bool(slack)
            count["notes"] += 1
            about, ticks = known[note[0].sound], stop - start
            row = states[start:stop, 7 * v + 4 : 7 * v + 7].tolist()
            real = [(f"{c:02x}", f"{ad:02x}/{sr:02x}") for c, ad, sr in row]
            # ticks of noise go through the note: there, only the gate is as `wave` says
            drum: range | list[int] = []
            if "noise" in about:
                x_ = re.fullmatch(
                    r"(\w\w) =(\w{4}), one tick in (\d+), from tick (\d+)", about["noise"]
                )
                assert x_, about["noise"]
                drum = range(int(x_[4]), ticks, int(x_[3]))
                for i in drum:
                    now_ = states[start + i, 7 * v] | states[start + i, 7 * v + 1] << 8
                    assert row[i][0] | 1 == int(x_[1], 16) and now_ == int(x_[2], 16), (v, start, i)
                count["drums"] += len(drum)

            def same(tone: list[Any], real: list[Any] = real, drum: Any = drum) -> bool:
                return len(tone) == len(real) and all(
                    a == b or i in drum and a[1] == b[1] and int(a[0], 16) & 1 == int(b[0], 16) & 1
                    for i, (a, b) in enumerate(zip(real, tone, strict=True))
                )

            def shape(n: int, late: bool, about: dict[str, str] = about) -> list[Any]:
                """wave and adsr, or with an end that is a tick longer"""
                lines = (about["wave"], about["adsr"])
                ends = [len(values(x.rpartition("* ")[2], -1)) if "* " in x else 0 for x in lines]
                both = [values(x, n) for x in lines]
                assert [len(x) for x in both] == [n, n], (about, n)
                if late and n > (cut := max(ends)):
                    both = [values(x, n - 1) for x in lines]
                    both = [[*x[:-cut], x[-cut], *x[-cut:]] for x in both]
                return list(zip(*both, strict=True))

            if "..." in about["wave"] + about["adsr"]:
                count["cut"] += 1
                continue
            lates = (False, True) if "late" in about else (False,)
            if note[-1].sound == ".":
                count["rests"] += 1
                good = False
                rest = note[-1].ticks
                for more in {rest, *((rest - 1, rest + 1) if slack else ())}:
                    for tone in (shape(ticks - more, late) for late in lates):
                        good |= same(tone + tone[-1:] * more)
                        end = next(i for i, (c, _) in enumerate(tone) if not int(c, 16) & 1)
                        off = (f"{int(tone[end - 1][0], 16) & 0xFE:02x}", tone[end - 1][1])
                        good |= same(tone[:end] + [off] * more + tone[end:])
                assert good, (v, start, note, about)
                assert not gate[start + ticks - rest + slack : stop].any()
            else:
                assert any(same(shape(ticks, late)) for late in lates), (v, start, note, about)
            part = states[start:stop]
            name = note[0].sound
            if note[-1].sound == ".":  # it can stand still in the silence
                part = part[: ticks - note[-1].ticks - slack]
            width = part[:, 7 * v + 2] | (part[:, 7 * v + 3] & 15) << 8
            swept.setdefault((name, "width"), []).append((start, width.tolist()))
            cut = part[:, 21] & 7 | part[:, 22] << 3
            swept.setdefault((name, "cutoff"), []).append((start, cut.tolist()))
            if "cutoff" in about:
                assert (part[:, 23] >> v & 1).any(), (v, start, note, about)
            # the pitch: in most ticks where the text says one
            q = np.maximum(states[start:stop, 7 * v] | states[start:stop, 7 * v + 1] << 8, 1)
            line = 69 + 12 * np.log2(q * a.clock / 2**24 / 440)
            old = states[start - 1, 7 * v] | states[start - 1, 7 * v + 1] << 8
            before = 69 + 12 * np.log2(max(old, 1) * a.clock / 2**24 / 440)
            if "..." in about["pitch"]:
                count["pitch cut"] += 1
                continue
            told_pitch, _, anywhere = about["pitch"].partition(" from ")
            depth = re.search(r"up to ([\d.]+)", about.get("bend", ""))
            limit = 0.6 + (float(depth[1]) if depth else 0)
            moves = (values(told_pitch, ticks) + ["."] * ticks)[:ticks]
            if "vib" in about:
                size = about["vib"].split()[1]
                move = [i for i in range(1, ticks) if row[i][0] & 0x70 and not row[i][0] & 0x88]
                if size[0] == "=":
                    limit += float(np.ptp(line[move])) if move else 0
                else:
                    limit += float(size)
                if len(note) == 1 and len(move) >= 4 and set(moves) == {"+0"}:
                    vibs.setdefault(name, []).append(swings(about["vib"], move, line, q))
            if anywhere:
                loop = values(told_pitch.replace(")*", ")x1"), -1)
                turns = [
                    [loop[(i + k) % len(loop)] for i in range(ticks)] for k in range(len(loop))
                ]
                assert note[0].pitch is not None
                away = line - note[0].pitch
                moves = min(turns, key=lambda m: sum(abs(away[i] - int(m[i])) > 1.6
                                                     for i in range(1, ticks)))  # fmt: skip
                moves[0] = "."
            at = 0
            for x in note:
                span = range(at, min(at + x.ticks, ticks))
                at += x.ticks
                if x.sound == ".":
                    continue
                if x.how == "/":
                    count["slides"] += 1
                    wider = range(max(0, span.start - slack), min(span.stop + slack, ticks))
                    far = min(abs(line[i] - x.pitch) for i in wider)
                    if far > 1:
                        wrong.append((v, start, x, round(far, 1)))
                    continue
                if x.how or x.pitch is None:
                    count[x.how or "hits"] += 1
                tone = [i for i in span if row[i][0] & 0x70 and not row[i][0] & 0x88]
                tone = [i for i in tone if (i or not start) and q[i] > 1]
                # exactly this semitone is there
                if x.chord:
                    count["chords"] += 1
                    old_ = start and abs(line[0] - before) < 1  # still the pitch of the note before
                    fits = [
                        i
                        for i in span
                        if moves[i] == "+0"
                        and i not in drum
                        and (i or not old_)
                        and row[i][0] & 0xF0
                        and not row[i][0] & 8
                    ]
                    bad = chord_off(x.chord, about["arp"], fits, line)
                    # each tone is there, at the latest while the note fades in a rest after it
                    after = range(at, ticks) if note[-1].sound == "." else ()
                    near = [line[i] for i in (*span, *after)]
                    absent = any(min(abs(y - tone) for y in near) > 0.6 for tone in x.chord)
                    if not fits or absent or bad > slack or bad and not x.near:
                        wrong.append((v, start, x, f"{bad} of {len(fits)} ticks of a chord"))
                elif x.pitch is not None and tone and x.pitch not in {round(line[i]) for i in tone}:
                    wrong.append((v, start, x, "never at this pitch"))
                    continue
                off = told = 0
                for i in span:
                    if (
                        moves[i] == "."
                        or i in drum
                        or x.chord
                        and moves[i] == "+0"
                        or row[i][0] & 8
                        or not row[i][0] & 0xF0
                        or q[i] == 1  # frequency 0: silent
                        or i == 0
                        and start
                        and abs(line[0] - before) < 1
                    ):
                        continue  # the first tick can have the pitch of the note before
                    told += 1
                    if moves[i][-2:] == "--":
                        off += q[i] >> 8 != int(moves[i][1:3], 16)
                    elif moves[i][0] == "=":
                        off += q[i] != max(1, int(moves[i][1:], 16))
                    elif x.pitch is not None:
                        off += abs(line[i] - x.pitch - int(moves[i])) > limit
                if off > 0.15 * told + slack:
                    wrong.append((v, start, x, f"{off} of {told} ticks"))
    for name, good_ in vibs.items():
        count["vibrato"] += 1
        assert sum(good_) >= 0.85 * len(good_), (name, known[name]["vib"], good_)
    for (name, line_), notes_ in swept.items():
        real_ = [x for _, x in sorted(notes_)]
        if line_ in known[name]:
            count[line_] += 1
            if limits := re.fullmatch(r"(\w+)(?:\.\.(\w+))?", known[name][line_]):
                values_ = [y for x in real_ for y in (x[1:] or x)]
                assert [f"{f(values_):03x}" for f in (min, max)] == [
                    limits[1],
                    limits[2] or limits[1],
                ]
                continue
            assert sweep(known[name][line_], real_), (name, line_, known[name])
    return {"near": 0, **count, "wrong": wrong}
