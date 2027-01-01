"""Find the weakest sounds, and compare ideas for them."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import score
from .score import Job


@dataclass
class Patch:
    """An idea. `values`: for names in `peek6510.voice.sounds`, such as `{"THIRD_LEVEL": 8}`; a
    dict is merged into the one there. `say`: options of `Voice.say`. `replace`: text in the
    finished score."""

    values: Mapping[str, Any] = field(default_factory=dict)
    say: Mapping[str, Any] = field(default_factory=dict)
    replace: Mapping[str, str] = field(default_factory=dict)

    def apply(self, sounds: Any) -> None:
        for name, value in self.values.items():
            now = getattr(sounds, name)
            setattr(sounds, name, now | value if isinstance(now, dict) else value)
        sounds.SPOKEN = sounds.Rules(sounds.SPOKEN.get)
        sounds.SUNG = sounds.Rules(sounds.SUNG.get)

    def edit(self, text: str) -> str:
        for old, new in self.replace.items():
            text = text.replace(old, new)
        return text


@dataclass
class Recipes(Patch):
    """Other recipes: `Recipes(before={"SH": "c1:7"}, values={"NOISE": {"c1": Noise(...)}})`.
    Two recipes, `("...", "...")`: at a back and at a front vowel."""

    before: Mapping[str, str | tuple[str, str]] = field(default_factory=dict)
    after: Mapping[str, str | tuple[str, str]] = field(default_factory=dict)

    def apply(self, sounds: Any) -> None:
        def changed(function: Callable, recipes: Mapping) -> Callable:
            def recipe(consonant: str, vowel: str, *rest: Any) -> str:
                new = recipes.get(consonant) or function(consonant, vowel, *rest)
                return new[vowel in sounds.FRONT] if isinstance(new, tuple) else new

            return recipe

        sounds.before = changed(sounds.before, self.before)
        sounds.after = changed(sounds.after, self.after)
        super().apply(sounds)


def _heard(grades: Sequence[score.Grade], count: int = 4) -> str:
    return " ".join(f"{h}{n}" for h, n in Counter(g.heard for g in grades).most_common(count))


def rank(texts: Sequence[str], patch: Patch | None = None, worst: int = 16) -> None:
    """The weakest sounds, and what they are heard as."""
    by = defaultdict(list)
    for line in score.sounds(score.render([Job(text, patch) for text in texts])):
        for grade in line:
            by[grade.sound, grade.place].append(grade)
    means = {key: np.mean([g.score for g in grades]) for key, grades in by.items()}
    for key in sorted(by, key=lambda key: means[key])[:worst]:
        sound, place = key
        print(f"{sound:3}{place:7}{means[key]:.2f} n={len(by[key]):3} as {_heard(by[key])}")


def focus(
    sound: str,
    ideas: Mapping[str, Patch | None],
    words: Sequence[str],
    sentence: str = "it was {} again",
) -> None:
    """Ideas for one sound, on words with it. Put `{"now": None}` first to compare."""
    texts = [sentence.format(word) for word in words]
    audio = score.render([Job(text, idea) for idea in ideas.values() for text in texts])
    grades = score.sounds(audio)
    chances = score.words(audio, texts * len(ideas))
    at = sentence.split().index("{}")
    for i, name in enumerate(ideas):
        part = slice(i * len(texts), (i + 1) * len(texts))
        every = [grade for line in grades[part] for grade in line]
        its = [grade for grade in every if grade.sound == sound]
        word = np.mean([np.exp(line[at]) for line in chances[part]])
        print(
            f"{name:16} {sound} {np.mean([g.score for g in its]):.2f}  "
            f"all {np.mean([g.score for g in every]):.3f}  word {word:.3f}  as {_heard(its)}"
        )


def ab(ideas: Mapping[str, Patch], texts: Sequence[str]) -> None:
    """Ideas against the rules of now, on the same texts. ± is the error margin."""
    jobs = [Job(text, idea) for idea in (None, *ideas.values()) for text in texts]
    audio = score.render(jobs)
    clear = [np.mean([g.score for g in line]) for line in score.sounds(audio)]
    known = [np.mean(np.exp(line)) for line in score.words(audio, [job.text for job in jobs])]
    table = np.array([clear, known]).reshape(2, -1, len(texts))
    print(f"{'now':16} sounds {table[0, 0].mean():.3f}         words {table[1, 0].mean():.3f}")
    for i, name in enumerate(ideas, 1):
        change = table[:, i] - table[:, 0]
        mean, error = change.mean(1), change.std(1) / len(texts) ** 0.5
        print(
            f"{name:16} sounds {mean[0]:+.3f} ±{error[0]:.3f}  words {mean[1]:+.3f} ±{error[1]:.3f}"
        )
