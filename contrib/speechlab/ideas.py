"""Find the weakest phonemes, and compare ideas for them."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import clarity
from .clarity import Job


@dataclass
class Change:
    """An idea. `values`: for names in `peek6510.speech.phonemes`, such as `{"THIRD_LEVEL": 8}`; a
    dict is merged into the one there. `say`: options of `Song.say`. `replace`: text in the
    finished score."""

    values: Mapping[str, Any] = field(default_factory=dict)
    say: Mapping[str, Any] = field(default_factory=dict)
    replace: Mapping[str, str] = field(default_factory=dict)

    def apply(self, phonemes: Any) -> None:
        for name, value in self.values.items():
            now = getattr(phonemes, name)
            setattr(phonemes, name, now | value if isinstance(now, dict) else value)
        phonemes.SPOKEN = phonemes.Rules(phonemes.SPOKEN.get)
        phonemes.SUNG = phonemes.Rules(phonemes.SUNG.get)

    def edit(self, text: str) -> str:
        for old, new in self.replace.items():
            text = text.replace(old, new)
        return text


@dataclass
class Recipes(Change):
    """Other recipes: `Recipes(before={"SH": "c1:7"}, values={"NOISE": {"c1": Noise(...)}})`.
    Two recipes, `("...", "...")`: at a back and at a front vowel."""

    before: Mapping[str, str | tuple[str, str]] = field(default_factory=dict)
    after: Mapping[str, str | tuple[str, str]] = field(default_factory=dict)

    def apply(self, phonemes: Any) -> None:
        def changed(function: Callable, recipes: Mapping) -> Callable:
            def recipe(consonant: str, vowel: str, *rest: Any) -> str:
                new = recipes.get(consonant) or function(consonant, vowel, *rest)
                return new[vowel in phonemes.FRONT] if isinstance(new, tuple) else new

            return recipe

        phonemes.before = changed(phonemes.before, self.before)
        phonemes.after = changed(phonemes.after, self.after)
        super().apply(phonemes)


def _heard(grades: Sequence[clarity.Grade], count: int = 4) -> str:
    return " ".join(f"{h}{n}" for h, n in Counter(g.heard for g in grades).most_common(count))


def rank(texts: Sequence[str], change: Change | None = None, worst: int = 16) -> None:
    """The weakest phonemes, and what they are heard as."""
    by = defaultdict(list)
    for line in clarity.phonemes(clarity.render([Job(text, change) for text in texts])):
        for grade in line:
            by[grade.phoneme, grade.place].append(grade)
    means = {key: np.mean([g.clear for g in grades]) for key, grades in by.items()}
    for key in sorted(by, key=lambda key: means[key])[:worst]:
        phoneme, place = key
        print(f"{phoneme:3}{place:7}{means[key]:.2f} n={len(by[key]):3} as {_heard(by[key])}")


def focus(
    phoneme: str,
    ideas: Mapping[str, Change | None],
    words: Sequence[str],
    sentence: str = "it was {} again",
) -> None:
    """Ideas for one phoneme, on words with it. Put `{"now": None}` first to compare."""
    texts = [sentence.format(word) for word in words]
    audio = clarity.render([Job(text, idea) for idea in ideas.values() for text in texts])
    grades = clarity.phonemes(audio)
    chances = clarity.words(audio, texts * len(ideas))
    at = sentence.split().index("{}")
    for i, name in enumerate(ideas):
        part = slice(i * len(texts), (i + 1) * len(texts))
        every = [grade for line in grades[part] for grade in line]
        its = [grade for grade in every if grade.phoneme == phoneme]
        word = np.mean([np.exp(line[at]) for line in chances[part]])
        print(
            f"{name:16} {phoneme} {np.mean([g.clear for g in its]):.2f}  "
            f"all {np.mean([g.clear for g in every]):.3f}  word {word:.3f}  as {_heard(its)}"
        )


def ab(ideas: Mapping[str, Change], texts: Sequence[str]) -> None:
    """Ideas against the rules of now, on the same texts. ± is the error margin."""
    jobs = [Job(text, idea) for idea in (None, *ideas.values()) for text in texts]
    audio = clarity.render(jobs)
    clear = [np.mean([g.clear for g in line]) for line in clarity.phonemes(audio)]
    known = [np.mean(np.exp(line)) for line in clarity.words(audio, [job.text for job in jobs])]
    table = np.array([clear, known]).reshape(2, -1, len(texts))
    print(f"{'now':16} phonemes {table[0, 0].mean():.3f}         words {table[1, 0].mean():.3f}")
    for i, name in enumerate(ideas, 1):
        change = table[:, i] - table[:, 0]
        mean, error = change.mean(1), change.std(1) / len(texts) ** 0.5
        print(
            f"{name:16} phonemes {mean[0]:+.3f} ±{error[0]:.3f}  "
            f"words {mean[1]:+.3f} ±{error[1]:.3f}"
        )
