"""The sounds of speech: what the SID does for each of them, and how they join into syllables.

Two alphabets. The sounds of a word are those of the CMU dictionary, in capitals: `SH`, `IY1`
(the number is the stress). Each becomes a recipe of the parts below, in small letters, with
their lengths in ticks: `sh:7`, `ee:9`."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

Recipe = list[tuple[str, int]]  # (part, ticks)


class Noise(NamedTuple):
    """Noise of voice 3, through the filter of the mouth, which is silent meanwhile."""

    pitch: int  # frequency register
    level: int  # 1-15
    filter: str
    cutoff: float  # Hz


# 1. Parts -------------------------------------------------------------------------------------

# First formant (filter of voice 1) and second formant (voice 2, synced to voice 1), in Hz.
# Names with `_`, and `ko`: the way into or out of T D, P B, K G (`ko` at a back vowel), TH.
# Names with 2: the same sound after the vowel.
MOUTH = {
    "ah": (720, 1150),
    "uh": (620, 1220),
    "ax": (620, 1220),
    "ae": (680, 1700),
    "eh": (540, 1840),
    "ih": (400, 2000),
    "ee": (280, 2300),
    "ao": (640, 950),
    "oh": (480, 830),
    "oo": (310, 870),
    "uu": (450, 1050),
    "er": (480, 1350),
    "a2": (700, 1060),
    "l": (340, 1050),
    "r": (360, 1150),
    "w": (290, 640),
    "y": (270, 2300),
    "v": (200, 900),
    "m": (230, 1000),
    "n": (230, 1500),
    "ng": (230, 2000),
    "l2": (340, 1050),
    "r2": (360, 1150),
    "v2": (200, 900),
    "n2": (230, 1500),
    "m2": (230, 1000),
    "b": (200, 800),
    "d": (200, 1700),
    "g": (200, 2000),
    "t_": (330, 1750),
    "p_": (330, 800),
    "k_": (330, 1900),
    "ko": (330, 1500),
    "dh_": (300, 1400),
}
CLOSED = {"m", "n", "ng", "b", "d", "g", "v", "v2", "n2", "m2"}  # without second formant

# In capitals: the short burst of a stop. The part `-` is silence.
NOISE = {
    "s": Noise(0xFFFF, 12, "high", 4800),
    "z": Noise(0xFFFF, 7, "high", 4500),
    "f": Noise(0xFFFF, 6, "band", 1400),
    "vv": Noise(0xFFFF, 4, "band", 1400),
    "th": Noise(0xFFFF, 3, "high", 1500),
    "hf": Noise(0xFFFF, 11, "band", 1900),
    "hb": Noise(0xFFFF, 11, "band", 900),
    "h": Noise(0xFFFF, 5, "band", 1300),
    "hh": Noise(0xFFFF, 7, "band", 1100),
    "sh": Noise(0xFFFF, 12, "high", 3000),
    "ch": Noise(0xFFFF, 10, "high", 2400),
    "T": Noise(0xFFFF, 15, "high", 3600),
    "K": Noise(0xFFFF, 15, "band", 2100),
    "KO": Noise(0xFFFF, 13, "band", 1250),
    "P": Noise(0x8000, 12, "band", 800),
    "D": Noise(0xFFFF, 13, "high", 3000),
    "B": Noise(0x8000, 6, "band", 700),
    "G": Noise(0xFFFF, 8, "band", 1700),
    "DH": Noise(0xFFFF, 6, "high", 2000),
}

# Third formant, in Hz: voice 3 plays it while it has neither noise nor the band.
THIRD_LEVEL = 6
THIRD = 2500
THIRD_OF = {
    "ee": 3000,
    "y": 3000,
    "ih": 2650,
    "eh": 2600,
    "r": 1600,
    "r2": 1600,
    "er": 1650,
    "l": 2700,
    "l2": 2700,
    "w": 2200,
    "oo": 2250,
    "n": 2600,
    "n2": 2600,
    "ng": 2600,
    "g": 2300,
}

# 2. Recipes -----------------------------------------------------------------------------------

VOWELS = {
    "AA": "ah",
    "AE": "ae",
    "AH": "uh",
    "AO": "ao",
    "EH": "eh",
    "ER": "er",
    "IH": "ih",
    "IY": "ee",
    "UH": "uu",
    "UW": "oo",
    "AW": "a2 oo",
    "AY": "ah ih",
    "EY": "eh ih",
    "OW": "oh oo",
    "OY": "ao ih",
}
LONG = {"AA", "AE", "AO", "ER", "IY", "UW"}
FRONT = {"IH", "IY", "AE", "EH", "EY", "Y"}
CONSONANTS = {
    "B",
    "CH",
    "D",
    "DH",
    "F",
    "G",
    "HH",
    "JH",
    "K",
    "L",
    "M",
    "N",
    "NG",
    "P",
    "R",
    "S",
    "SH",
    "T",
    "TH",
    "V",
    "W",
    "Y",
    "Z",
    "ZH",
}
NEVER_LAST = {"HH", "W", "Y"}  # in a syllable
CLUSTERS = """
    B L, B R, B Y, D R, F L, F R, F Y, G L, G R, HH W, HH Y, K L, K R, K W, K Y, M Y, P
    L, P R, P Y, S K, S K R, S K W, S L, S M, S N, S P, S P L, S P R, S T, S T R, S W,
    SH R, T R, T W, TH R, V Y
"""
# What a syllable can start with
ONSETS = CONSONANTS - {"NG", "ZH"} | {x.strip() for x in CLUSTERS.split(",")}


def before(consonant: str, vowel: str, first: bool, last: str | None, soft: bool = False) -> str:
    """The recipe of a consonant before its vowel. `first`: it starts the word. `last`: the sound
    before it in the syllable. `soft`: inside a word, before a vowel without stress."""
    front = vowel in FRONT
    if soft and consonant in "PTK":  # short, without air: open, doctor
        k = "-:3 K:2 k_:2" if front else "-:3 KO:2 ko:2"
        return {"P": "-:3 P:2 p_:2", "T": "-:2 T:1 t_:2", "K": k}[consonant]
    if last == "S" and consonant in "PTK":
        k = "-:2 K:2" if front else "-:2 KO:2"
        return {"P": "-:2 P:2 p_:1", "T": "-:2 T:2", "K": k}[consonant]
    gap = 4 if first else 3
    return {
        "P": f"-:{gap} P:3 hh:2 p_:1",
        "T": f"-:{gap} T:2 hh:2",
        "K": f"-:{gap} K:2 h:2 k_:2" if front else f"-:{gap} KO:2 hh:2 ko:3",
        "B": f"-:{gap - 1} B:1 p_:2",
        "D": f"-:{gap} D:1 t_:2",
        "G": f"-:{gap - 1} G:1 k_:2" if front else f"-:{gap - 1} G:1 ko:3",
        "CH": "-:3 T:1 ch:4",
        "JH": "-:3 T:1 ch:2 t_:2",
        "S": "s:7",
        "Z": "z:5",
        "SH": "sh:7",
        "ZH": "sh:4",
        "F": "f:6",
        "V": "v:4" if first else "v:2 vv:3",
        "TH": "th:6",
        "DH": "-:2 DH:1 dh_:2" if first else "dh_:4",
        "HH": "hf:5" if front else "hb:5",
        "M": "m:5",
        "N": "n:5 t_:1",
        "L": "uh:2 l:7" if first else "l:6",
        "R": "r:6",
        "W": "w:5",
        "Y": "y:4",
    }[consonant]


def after(consonant: str, vowel: str, then: str = "") -> str:
    """The recipe of a consonant after its vowel. `then`: the sound after it in the syllable."""
    front = vowel in FRONT
    if consonant in "PTK" and then and then in "PTKS":  # not let go: fact, drinks
        k = "k_:1 -:3" if front else "ko:2 -:3"
        return {"P": "p_:1 -:3", "T": "t_:1 -:3", "K": k}[consonant]
    return {
        "P": "p_:1 -:4 P:3",
        "T": "t_:1 -:4 T:2",
        "K": "k_:1 -:4 K:3 h:1" if front else "ko:2 -:4 KO:3",
        "B": "b:3 B:1",
        "D": "d:2 D:1",
        "G": "g:3 G:1",
        "CH": "-:3 T:1 ch:4",
        "JH": "t_:1 -:2 T:1 ch:3",
        "S": "s:7",
        "Z": "z:6",
        "SH": "sh:7",
        "ZH": "sh:4",
        "F": "f:6",
        "V": "v2:3 vv:3",
        "TH": "th:5",
        "DH": "dh_:4",
        "M": "m2:6",
        "N": "n2:6",
        "NG": "ng:6",
        "L": "l2:8",
        "R": "r2:5",
    }[consonant]


def vowel_recipe(vowel: str, stress: int, stopped: bool, slow: float) -> str:
    """`stopped`: P, T or K follows, which makes the vowel short."""
    parts = VOWELS[vowel].split()
    if vowel == "AH" and not stress:
        parts = ["ax"]
    ticks: float = 11 if len(parts) > 1 else 9 if vowel in LONG else 7
    ticks = ticks * slow * (0.85 if stopped else 1) * (1.25 if stress else 0.75)
    if len(parts) == 1:
        return f"{parts[0]}:{round(ticks)}"
    start = round(ticks * 0.55)
    return f"{parts[0]}:{start} {parts[1]}:{round(ticks) - start}"


# 3. Syllables ---------------------------------------------------------------------------------


class Syllable(NamedTuple):
    before: list[str]
    vowel: str
    stress: int  # 0 none, 1 main, 2 second
    after: list[str]

    def __str__(self) -> str:
        return "-".join([*self.before, self.vowel, *self.after])


def syllables(word: str) -> list[Syllable]:
    """`R OW1 B AA2 T`: R-OW, B-AA-T. A syllable starts with as many consonants as it can."""
    word_sounds = word.split()
    names = [sound.rstrip("012") for sound in word_sounds]
    if bad := [
        s
        for s, n in zip(word_sounds, names, strict=True)
        if n not in VOWELS and n not in CONSONANTS
    ]:
        raise ValueError(f"{word}: no such sound: {' '.join(bad)}; sounds: {_ALL}")
    vowels = [i for i, name in enumerate(names) if name in VOWELS]
    if not vowels:
        raise ValueError(f"{word}: no vowel")
    out, start = [], 0
    for at, following in zip(vowels, [*vowels[1:], None], strict=True):
        if following is None:
            end = len(names)
        else:
            cuts = range(at + 1, following)
            end = next((i for i in cuts if " ".join(names[i:following]) in ONSETS), following)
        number = word_sounds[at][-1]
        stress = int(number) if number.isdigit() else 1
        syllable = Syllable(names[start:at], names[at], stress, names[at + 1 : end])
        if "NG" in syllable.before or NEVER_LAST & set(syllable.after):
            raise ValueError(
                f"{word}: cannot say {syllable}: NG before a vowel, or HH W Y after it"
            )
        out.append(syllable)
        start = end
    return out


_ALL = " ".join([*VOWELS, *sorted(CONSONANTS)])


# 4. Rules -------------------------------------------------------------------------------------


class Rules:
    """The tables and recipes above, corrected with the numbers that the search in
    contrib/voicelab found. `get(key)` returns a correction, 0 if there is none:

    F1:eh F2:eh F3:eh hz:s  Hz of a part: times e^x
    lvl:s                   steps of loudness
    n:RECIPE:0              ticks of the first part of a recipe: times e^x"""

    def __init__(self, get: Callable[[str], float]) -> None:
        self.get = get
        self.mouth = {
            part: (
                self._times(f1, f"F1:{part}"),
                min(3800, self._times(f2, f"F2:{part}")),
                min(3800, self._times(THIRD_OF.get(part, THIRD), f"F3:{part}")),
            )
            for part, (f1, f2) in MOUTH.items()
        }
        self.noise = {
            part: noise._replace(
                level=int(min(15, max(1, round(noise.level + get(f"lvl:{part}"))))),
                cutoff=min(9000, self._times(noise.cutoff, f"hz:{part}")),
            )
            for part, noise in NOISE.items()
        }

    def _times(self, value: float, key: str) -> float:
        return value * math.exp(self.get(key))

    def fit(self, recipe: str) -> Recipe:
        parts = [part.split(":") for part in recipe.split()]
        return [
            (part, max(1, round(self._times(int(ticks), f"n:{recipe}:{i}"))))
            for i, (part, ticks) in enumerate(parts)
        ]

    def recipes(
        self, syllable: Syllable, first: bool, slow: float = 1.0
    ) -> tuple[Recipe, Recipe, Recipe]:
        """The consonants before, the vowel, and the consonants after. `first`: of the word."""
        start, vowel, stress, end = syllable
        soft = not first and not stress and len(start) == 1
        ahead: Recipe = []
        for i, c in enumerate(start):
            beside = vowel if start[i + 1 :] in ([], ["Y"]) else "AA"
            last = start[i - 1] if i else None
            ahead += self.fit(before(c, beside, first and i == 0, last, soft))
        middle = self.fit(vowel_recipe(vowel, stress, bool(end) and end[0] in "PTK", slow))
        behind: Recipe = []
        for i, c in enumerate(end):
            behind += self.fit(after(c, vowel, end[i + 1] if i + 1 < len(end) else ""))
        return ahead, middle, behind


def _learned(how: str) -> Rules:
    numbers = json.loads(Path(__file__).with_name("learned.json").read_text())[how]
    return Rules(lambda key: numbers.get(key, 0))


SPOKEN, SUNG = _learned("spoken"), _learned("sung")
