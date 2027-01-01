"""Search all numbers of the rules at once.

Each sentence gets its own random changes of all numbers. Then each phoneme says which of its own
changes helped: itself, its neighbours and its word. So a few hundred numbers need only a few
hundred sentences for a step."""

from __future__ import annotations

import importlib
import json
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from peek6510 import speech
from peek6510.speech import phonemes
from peek6510.speech.words import spell

from . import clarity
from .clarity import Job
from .ideas import Change

HERE = Path(__file__).resolve().parent

Numbers = dict[str, float]  # as in learned.json; the keys are explained at `phonemes.Rules`
FILE = HERE.parents[1] / "skills/peek-a-6510/scripts/peek6510/speech/learned.json"
SPREAD = {"F1": 0.14, "F2": 0.12, "F3": 0.10, "lvl": 2.5, "hz": 0.2, "n": 0.3}
STEP = 0.6


def texts(name: str) -> list[str]:
    """Lines of train.txt or grade.txt."""
    return (HERE / f"{name}.txt").read_text().splitlines()


def learned(how: str = "spoken") -> Numbers:
    return json.loads(FILE.read_text())[how]


def save(numbers: Numbers, how: str = "spoken") -> None:
    """Into the library."""
    every = json.loads(FILE.read_text())
    every[how] = {key: round(value, 3) for key, value in sorted(numbers.items())}
    FILE.write_text(json.dumps(every, indent=0) + "\n")


class Shake(Change):
    """Rules with these numbers, and random changes if there is a seed."""

    def __init__(self, numbers: Numbers, seed: int | None = None, scale: float = 0.9) -> None:
        super().__init__()
        self.numbers, self.seed, self.scale = numbers, seed, scale

    def shift(self, key: str) -> float:
        if self.seed is None:
            return 0.0
        random = np.random.default_rng([self.seed, *key.encode()])
        return float(random.normal()) * SPREAD[key.split(":")[0]] * self.scale

    def get(self, key: str) -> float:
        return self.numbers.get(key, 0) + self.shift(key)

    def apply(self, phonemes: Any) -> None:
        phonemes.SPOKEN = phonemes.SUNG = phonemes.Rules(self.get)


def grade(numbers: Numbers | None = None, lines: Sequence[str] = ()) -> tuple[float, float]:
    """(clear phonemes, words), 0 to 1, for sentences that the search does not use."""
    lines = lines or texts("grade")
    change = None if numbers is None else Shake(numbers)
    audio = clarity.render([Job(line, change) for line in lines])
    return clarity.totals(clarity.phonemes(audio), clarity.words(audio, lines))


def evolve(
    numbers: Numbers, rounds: int = 5, copies: int = 8, sung: bool = False, seed: int = 1
) -> list[Numbers]:
    """Better numbers after each round, about 3 minutes for one. The last is not always the best:
    compare what is printed. `sung`: practise with random melodies over a band."""
    lines = texts("train")
    out = [numbers]
    for number in range(1, rounds + 1):
        slopes = _slopes(out[-1], lines, copies, sung, seed * 100 + number)
        new = dict(out[-1])
        sure = {key: s for key, s in slopes.items() if abs(s[0]) > 2.3}
        for key, (t, spread) in sure.items():
            new[key] = new.get(key, 0) + math.copysign(STEP * spread * min(1.5, abs(t) / 4), t)
        out.append(new)
        print(f"round {number}: {len(sure)} numbers changed; grade {grade(new)}", flush=True)
    return out


def _slopes(
    numbers: Numbers, lines: Sequence[str], copies: int, sung: bool, seed: int
) -> Mapping[str, tuple[float, float]]:
    """{key: (how sure it is that more is better, in standard errors, and the spread tried)}"""
    shakes = [
        [Shake(numbers, seed * 1000003 + copy * 1009 + i) for i in range(len(lines))]
        for copy in range(copies)
    ]
    tunes = [_melody(line, i) if sung else ("", ()) for i, line in enumerate(lines)]
    jobs = [
        Job(line, shakes[copy][i], *tunes[i])
        for copy in range(copies)
        for i, line in enumerate(lines)
    ]
    audio = clarity.render(jobs)
    grades = clarity.phonemes(audio)
    chances = clarity.words(audio, [job.text for job in jobs])
    tried: dict[str, list[np.ndarray]] = defaultdict(list)
    reward: dict[str, list[np.ndarray]] = defaultdict(list)
    for i in range(len(lines)):
        mine = range(i, len(jobs), len(lines))  # the copies of this line
        clear = np.log(np.array([[g.clear for g in grades[j]] for j in mine]) + 0.03)
        known = np.clip(np.array([chances[j] for j in mine]), -5, 0)
        beside = np.pad(clear, ((0, 0), (1, 1)))
        for at, mark in enumerate(audio[i][1]):
            good = clear[:, at] + 0.4 * (beside[:, at] + beside[:, at + 2])
            if mark.word < known.shape[1]:
                good = good + 1.2 * known[:, mark.word]
            for key in _keys(mark.recipe):
                change = np.array([shakes[copy][i].shift(key) for copy in range(copies)])
                tried[key].append(change - change.mean())
                reward[key].append(good - good.mean())
    out = {}
    for key in tried:
        x, y = np.concatenate(tried[key]), np.concatenate(reward[key])
        slope = x @ y / (x @ x)
        rest = y - slope * x
        free = max(1, len(x) * (copies - 1) / copies - 1)
        out[key] = slope / math.sqrt(rest @ rest / free / (x @ x)), float(x.std())
    return out


def _keys(recipe: str) -> list[str]:
    """The numbers that a recipe uses."""
    parts = [part.split(":")[0] for part in recipe.split()]
    out = [f"n:{recipe}:{i}" for i in range(len(parts))]
    for part in parts:
        if part in phonemes.NOISE:
            out += [f"lvl:{part}", f"hz:{part}"]
        elif part in phonemes.MOUTH:
            out += [f"F1:{part}", f"F2:{part}", f"F3:{part}"]
    return out


def _melody(text: str, seed: int) -> tuple[str, list[str]]:
    """Notes for a text, a random walk, and a band."""
    random = np.random.default_rng(seed)
    scale = ("E3", "G3", "A3", "C4", "D4", "E4")
    at, notes, rows = int(random.integers(1, 5)), [".:2"], 2
    for _, its_phonemes in spell(text, {}):
        for syllable in phonemes.syllables(its_phonemes) if its_phonemes else ():
            at = int(np.clip(at + random.choice([-2, -1, -1, 0, 1, 1, 2]), 0, 5))
            consonants = len(syllable.before + syllable.after)
            length = int(random.choice([3, 4, 4, 6] if syllable.stress else [2, 3, 4]))
            length = max(length, 3 if consonants > 1 else 2) + (consonants > 3)
            notes.append(f"{scale[at]}:{length}")
            rows += length
    root = random.choice(["A1", "F1", "G1", "C2"])
    high = root[0] + str(int(root[1]) + 1)
    bar = f"@kick {root}:2 @bass {high}:2 @snare {root}:2 @bass {high}:2 " * 2
    return " ".join([*notes, ".:2"]), [bar] * -(-(rows + 2) // 16)


def exam(path: str) -> str:
    """The final exam, with lines that are in no other list. Never tune with them."""
    importlib.reload(phonemes)  # with what was saved in this session
    s = speech.Song("Exam", bar=12)
    s.sounds("sound bass wave 41* adsr 09/00")
    bass = [f"@bass {a}:1 .:5 {b}:1 .:5" for a, b in (("A1", "E2"), ("F1", "C2"), ("G1", "D2"))]
    for line in texts("exam"):
        words, _, notes = line.partition(" | ")
        if notes:
            s.sing(words, notes, third=bass)
        else:
            s.say(words)
    s.save(path)
    return speech.listen(path)
