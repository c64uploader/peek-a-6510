"""Grade how clear speech is, with two recognisers on the GPU of a Mac.

`phonemes`: one that hears single phonemes and knows no words, so it cannot guess. `words`: Whisper,
with the right text given: how probable is each word? Both give a number that moves with every
small change, where a text that is right or wrong would not."""

from __future__ import annotations

import importlib
import json
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np

if TYPE_CHECKING:
    from .ideas import Change

# What the recogniser writes for each phoneme
IPA = {
    "AA": "ɑː ɑ ɒ a ɔ",
    "AE": "æ a",
    "AH": "ʌ ə ɐ ᵻ",
    "AO": "ɔː ɔ ɒ ɑː oː",
    "EH": "ɛ e",
    "ER": "ɚ ɜː ə ɹ",
    "IH": "ɪ ᵻ i",
    "IY": "iː i",
    "UH": "ʊ uː",
    "UW": "uː u ʉ",
    "AW": "aʊ",
    "AY": "aɪ",
    "EY": "eɪ eː",
    "OW": "oʊ əʊ oː",
    "OY": "ɔɪ",
    "B": "b",
    "CH": "tʃ",
    "D": "d ɾ",
    "DH": "ð",
    "F": "f",
    "G": "ɡ",
    "HH": "h",
    "JH": "dʒ",
    "K": "k",
    "L": "l əl",
    "M": "m",
    "N": "n",
    "NG": "ŋ",
    "P": "p",
    "R": "ɹ r ɚ",
    "S": "s",
    "SH": "ʃ",
    "T": "t ɾ ʔ",
    "TH": "θ",
    "V": "v",
    "W": "w",
    "Y": "j",
    "Z": "z s",
    "ZH": "ʒ",
}
BAND = (
    "sound bass wave 41 adsr 08/56 width 500",
    "sound kick wave 41 adsr 09/76 pitch =2000 =1300 =0b00 +0* width 800",
    "sound snare wave 81 41 81*3 41* adsr 09/66 width 700 pitch =5000 =1400 =6000 =7000 =6000 +0*",
)
TICK = 19656 / 985248  # seconds
RATE = 16000


class Job(NamedTuple):
    """A text with its own rules, spoken, or sung if it has notes (none of them with `~`)."""

    text: str
    change: Change | None = None
    notes: str = ""
    band: Sequence[str] = ()


class Mark(NamedTuple):
    """Where a phoneme is in the audio."""

    phoneme: str  # SH
    place: str  # first, start, strong, weak or end: of the word, the syllable
    start: float  # seconds
    end: float
    recipe: str
    word: int


class Grade(NamedTuple):
    phoneme: str
    place: str
    clear: float  # 0-1
    heard: str


Audio = tuple[np.ndarray, list[Mark]]


def make(job: Job) -> Audio:
    from peek6510 import music, sound
    from peek6510.speech import phonemes, song
    from peek6510.speech.words import spell

    importlib.reload(phonemes)  # without the change of the job before
    change = job.change
    if change:
        change.apply(phonemes)
    recipes: list[tuple[str, int]] = []  # each phoneme takes one, in the order of the text
    fit = phonemes.Rules.fit

    def logged(self: Any, recipe: str) -> Any:
        parts = fit(self, recipe)
        recipes.append((recipe, len(parts)))
        return parts

    phonemes.Rules.fit = logged
    s = song.Song("x", bar=16)
    areas: list[Any] = []
    speak = s._speak

    def caught(name: str, tempo: int, made: list[Any], *rest: Any) -> None:
        areas.extend(made)
        speak(name, tempo, made, *rest)

    s._speak = caught  # ty: ignore[invalid-assignment]
    if job.notes:
        s.sounds(*BAND)
        s.sing(job.text, job.notes, third=job.band, tempo=7)
    else:
        s.say(job.text, **(change.say if change else {}))

    names = []
    for word, its_phonemes in enumerate(s for _, s in spell(job.text, {}) if s):
        for i, syllable in enumerate(phonemes.syllables(its_phonemes)):
            places = ["first" if not i and not j else "start" for j in range(len(syllable.before))]
            names += [(s, p, word) for s, p in zip(syllable.before, places, strict=True)]
            names.append((syllable.vowel, "strong" if syllable.stress == 1 else "weak", word))
            names += [(s, "end", word) for s in syllable.after]
    spans, tick = [], 0
    for area in areas:
        for i, (_, ticks) in enumerate(area.parts):
            # Speech has a pause as the last part of a word, song as the first part of a rest
            pause = i == 0 and not area.word if job.notes else i == len(area.parts) - 1
            if not pause:
                spans.append((tick * TICK, (tick + ticks) * TICK))
            tick += ticks
    marks, at = [], 0
    for (name, place, word), (recipe, count) in zip(names, recipes, strict=True):
        part = spans[at : at + count]
        marks.append(Mark(name, place, part[0][0], part[-1][1], recipe, word))
        at += count

    tune = music.parse(change.edit(s.text) if change else s.text)
    x = sound.render(tune.dump(), end=int(tune.seconds * sound.PAL), chip=song.CHIP)
    spectrum = np.fft.rfft(x - np.median(x))
    hz = np.fft.rfftfreq(len(x), 1 / sound.RATE)
    spectrum[(hz < 40) | (hz > 7800)] = 0
    x = np.fft.irfft(spectrum, len(x))[:: sound.RATE // RATE]
    return (x / abs(x).max() * 0.9).astype("f4"), marks


@cache
def _pool() -> ProcessPoolExecutor:
    return ProcessPoolExecutor(7)


def render(jobs: Sequence[Job]) -> list[Audio]:
    return list(_pool().map(make, jobs, chunksize=max(1, len(jobs) // 28)))


@cache
def _phoneme_model() -> tuple[Any, dict[str, int]]:
    from huggingface_hub import hf_hub_download  # ty: ignore[import-not-found]
    from transformers import Wav2Vec2ForCTC  # ty: ignore[import-not-found]

    name = "facebook/wav2vec2-lv-60-espeak-cv-ft"
    with open(hf_hub_download(name, "vocab.json"), encoding="utf-8") as file:
        vocabulary = json.load(file)
    return Wav2Vec2ForCTC.from_pretrained(name).to("mps").half().eval(), vocabulary


def phonemes(audio: Sequence[Audio], size: int = 16) -> list[list[Grade]]:
    import torch  # ty: ignore[import-not-found]

    model, vocabulary = _phoneme_model()
    names = {number: name for name, number in vocabulary.items()}
    ids = {s: [vocabulary[x] for x in ipa.split() if x in vocabulary] for s, ipa in IPA.items()}
    special = [number for name, number in vocabulary.items() if name.startswith("<")]
    out: list[list[Grade]] = [[] for _ in audio]
    order = sorted(range(len(audio)), key=lambda i: len(audio[i][0]))
    for start in range(0, len(order), size):
        batch = order[start : start + size]
        x = np.zeros((len(batch), max(len(audio[i][0]) for i in batch)), "f4")
        for row, i in enumerate(batch):
            samples = audio[i][0]
            x[row, : len(samples)] = (samples - samples.mean()) / (samples.std() + 1e-5)
        with torch.no_grad():
            logits = model(torch.tensor(x).to("mps").half()).logits.float()
        chances = torch.softmax(logits, -1).cpu().numpy()
        for row, i in enumerate(batch):
            marks = audio[i][1]
            for at, mark in enumerate(marks):
                first = max(0, int((mark.start - 0.03) * 50))
                part = chances[row, first : int((mark.end + 0.05) * 50) + 1]
                right = ids[mark.phoneme]
                others = part.copy()
                others[:, special] = 0
                for beside in marks[max(0, at - 1) : at] + marks[at + 1 : at + 2]:
                    others[:, [n for n in ids[beside.phoneme] if n not in right]] = 0
                heard = names[int(others.max(0).argmax())] if others.max() > 0.2 else "-"
                clear = float(part[:, right].sum(1).max())
                out[i].append(Grade(mark.phoneme, mark.place, clear, heard))
    return out


@cache
def _word_model() -> tuple[Any, Any]:
    from transformers import WhisperForConditionalGeneration, WhisperProcessor  # ty: ignore[import-not-found]

    name = "openai/whisper-small.en"  # the medium one only takes part in `speech.listen`
    model = WhisperForConditionalGeneration.from_pretrained(name).to("mps").half().eval()
    return model, WhisperProcessor.from_pretrained(name)


def words(audio: Sequence[Audio], texts: Sequence[str], size: int = 24) -> list[list[float]]:
    """For each text the log probability of each word, when the words before are known."""
    import torch  # ty: ignore[import-not-found]

    model, processor = _word_model()
    tokens = processor.tokenizer
    begin = [
        model.config.decoder_start_token_id,
        tokens.convert_tokens_to_ids("<|notimestamps|>"),
    ]
    out = []
    for start in range(0, len(texts), size):
        batch = [
            begin + tokens(f" {text[0].upper()}{text[1:]}.", add_special_tokens=False).input_ids
            for text in texts[start : start + size]
        ]
        silence = np.zeros(4800, "f4")
        features = processor.feature_extractor(
            [np.r_[silence, x] for x, _ in audio[start : start + size]],
            sampling_rate=RATE,
            return_tensors="pt",
        ).input_features
        longest = max(map(len, batch))
        ids = [ids + [tokens.eos_token_id] * (longest - len(ids)) for ids in batch]
        with torch.no_grad():
            logits = model(
                input_features=features.to("mps").half(),
                decoder_input_ids=torch.tensor(ids).to("mps"),
            ).logits
        chances = torch.log_softmax(logits.float(), -1).cpu().numpy()
        for row, sequence in enumerate(batch):
            found: list[list[float]] = []
            for at in range(len(begin), len(sequence)):
                token = tokens.decode([sequence[at]])
                chance = float(chances[row, at - 1, sequence[at]])
                if token.startswith(" ") or not found:
                    found.append([chance])
                elif token.strip(".,?!"):
                    found[-1].append(chance)
            out.append([float(np.mean(word)) for word in found])
    return out


def totals(grades: list[list[Grade]], chances: list[list[float]]) -> tuple[float, float]:
    """(clear phonemes, words), 0 to 1."""
    all_phonemes = [grade.clear for line in grades for grade in line]
    all_words = [np.exp(chance) for line in chances for chance in line]
    return round(float(np.mean(all_phonemes)), 3), round(float(np.mean(all_words)), 3)
