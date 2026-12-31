"""Reads the text of a transcript and compares each note with the registers of the SID dump.

It shares no code with the transcript: the registers and the attacks are read again from the dump.
It takes over which ticks are pauses, but not if there is a write in one."""

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

import numpy as np

NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B"]
WORD = re.compile(
    r"(?:(?P<at>\d+):)?(?:P(?P<name>\d+)(?P<near>~?)(?P<shift>[+-]\d+)?"
    r"|(?P<how>[>/]?)(?P<pitch>[A-G][b#]?-?\d+|hit|\.)(?::(?P<ticks>\d+))?)(?:x(?P<times>\d+))?"
)


@dataclass
class Read:
    sound: str  # or "."
    how: str
    pitch: int | None
    ticks: int
    near: bool = False  # the length can be a tick off
    at: int | None = None  # the tick, if the text says it


def number(name: str) -> int:
    found = re.fullmatch(r"(\D+?)(-?\d+)", name)
    assert found, name
    return NAMES.index(found[1]) + 12 * int(found[2]) + 12


def expand(text: str) -> list[list[Read]]:
    """The notes of each voice, from the parts PATTERNS and SONG."""
    lines = dict(re.findall(r"^(P\d+|voice \d)(?: \[\d+\] =|:) (.*)$", part(text), re.M))
    lengths = dict(re.findall(r"^(P\d+) \[(\d+)\]", text, re.M))

    def read(line: str) -> list[Read]:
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
                             n.near or bool(x["near"]))
                        for n in read(lines["P" + x["name"]])
                    ]  # fmt: skip
                    off = sum(n.ticks for n in new) - int(lengths["P" + x["name"]])
                    assert abs(off) <= sum(n.near for n in new), word
                else:
                    ticks = int(x["ticks"] or usual or 0)
                    silent = x["pitch"] == "."
                    pitch = None if x["pitch"] in (".", "hit") else number(x["pitch"])
                    new = [Read("." if silent else sound, x["how"], pitch, ticks)]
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
    rest = ticks - len(end)
    if rest <= 0:
        return end[len(end) - ticks :]
    more = max(0, rest - len(start))
    return start[:rest] + (loop * (more // len(loop) + 1))[:more] + end


def sounds(text: str) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    body = text[text.index("\nSOUNDS\n") : text.index("\nPATTERNS\n")]
    for block in re.split(r"\n\n(?=S\d+ voice)", body)[1:]:
        head, *lines = block.strip().split("\n")
        like = re.search(r"; as (S\d+), but", head)
        about = dict(out[like[1]]) if like else {"pitch": "+0*"}
        about.update((line[2:9].strip(), line[9:]) for line in lines)
        out[head.split()[0]] = about
    return out


def table(a: Any) -> tuple[np.ndarray, list[list[int]]]:
    """The registers after each tick, and the ticks in which a voice starts a note."""
    rows = [[0] * 25]
    attacks: list[list[int]] = [[], [], []]
    pauses, skipped, last = set(a.pauses), 0, 0
    ticks: dict[int, list[tuple[int, int]]] = {}
    for cycle, reg, value in a.dump:
        ticks.setdefault(int(cycle // a.tick), []).append((reg, value))
    assert not pauses & ticks.keys(), "a write in a pause"
    for t in range(max(ticks) + 2):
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


def sweep(text: str, real: list[int]) -> bool:
    """If a line of `width` or `cutoff` is true for the values of a note."""
    text = text.split(";")[0]
    if span := re.match(r"([0-9a-f]{3}) to ([0-9a-f]{3})", text):
        first = re.search(r"starts at ([0-9a-f]{3})", text)
        low, high = int(span[1], 16), int(span[2], 16)
        return (
            low <= min(real) and max(real) <= high and (not first or real[0] == int(first[1], 16))
        )
    if " " not in text:
        return set(real) == {int(text, 16)}
    now, out = 0, []
    for x in values(text, len(real)):
        now = now + int(x, 16) if x[0] in "+-" else int(x, 16)
        out.append(now)
    return out[: len(real)] == real


def check(a: Any) -> dict[str, Any]:
    """Raises AssertionError at the first note that is not as the text says. Returns counts."""
    text = str(a)
    states, starts = table(a)
    known = sounds(text)
    count: Counter[str] = Counter()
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
                        good |= real == tone + tone[-1:] * more
                        end = next(i for i, (c, _) in enumerate(tone) if not int(c, 16) & 1)
                        off = (f"{int(tone[end - 1][0], 16) & 0xFE:02x}", tone[end - 1][1])
                        good |= real == tone[:end] + [off] * more + tone[end:]
                assert good, (v, start, note, about)
                assert not gate[start + ticks - rest + slack : stop].any()
            else:
                assert real in [shape(ticks, late) for late in lates], (v, start, note, about)
            part = states[start:stop]
            if (part[:, 7 * v + 4] & 0x40).any():
                width = part[:, 7 * v + 2] | (part[:, 7 * v + 3] & 15) << 8
                assert sweep(about["width"], width.tolist()), (v, start, note, about)
            if (part[:, 23] >> v & 1).any():
                cut = part[:, 21] & 7 | part[:, 22] << 3
                assert sweep(about["cutoff"], cut.tolist()), (v, start, note, about)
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
                if x.pitch is not None and tone and x.pitch not in {round(line[i]) for i in tone}:
                    wrong.append((v, start, x, "never at this pitch"))
                    continue
                off = told = 0
                for i in span:
                    if (
                        moves[i] == "."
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
    return {"near": 0, **count, "wrong": wrong}
