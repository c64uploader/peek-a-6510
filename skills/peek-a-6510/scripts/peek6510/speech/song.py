"""Write speech and song as a score of `peek6510.music`.

Voice 1 is a saw through the filter: the first formant, and the pitch that is heard. Voice 2 is a
triangle, synced to voice 1: the second formant. Voice 3 makes the noise of consonants, plays the
band, and in between the third formant."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path

from .. import music, sound
from .._text import Text
from ..music.registers import note_name
from ..music.score import midi
from . import c64, phonemes
from .phonemes import Noise, Recipe, Syllable, syllables
from .words import spell

CHIP = 8580  # the filter that the sounds are made for
# Short and flat if other words are near
WEAK = re.findall(
    r"\w+",
    "a an the of to at in on and or is are am was were be can will my your his her our their it "
    "he she we you i for from as but that this with has have had do does so if",
)
ACCENT = 2  # semitones up on a stressed vowel
ON_BEAT = 3  # ticks of M, N, L, R, W that stay after the beat: without them `me` is heard as `the`
SILENCE = "-"


@dataclass
class _Area:
    """Some rows of the score: a word that is spoken, a note that is sung, or a rest."""

    word: str
    note: str | None
    rows: int
    parts: Recipe
    bend: list[float]  # semitones from the note, for each tick


@dataclass
class _Beat:
    """A note that is sung, before the lengths of its parts are fitted into it."""

    word: str
    note: str | None
    rows: int
    before: Recipe
    vowel: Recipe
    after: Recipe  # with the noise before the next beat
    tempo: int
    starts: bool = False  # a syllable, not a rest or a `~`

    def squeeze(self, ticks: int) -> int:
        """Shorten gaps first, then the longest consonant, until `ticks` are left for the vowel.
        A consonant keeps 3 ticks if that is enough. Returns how many are left."""
        shortest = 3
        while (left := self._left()) < ticks + 3 * bool(self.note):
            choices = [
                (recipe, i)
                for recipe in (self.before, self.vowel, self.after)
                for i in range(recipe is self.vowel, len(recipe))
                if recipe[i][1] > (1 if recipe[i][0] == SILENCE else shortest)
            ]
            if not choices:
                if shortest == 1:
                    return left
                shortest -= 1
                continue
            recipe, i = max(choices, key=lambda c: (c[0][c[1]][0] == SILENCE, c[0][c[1]][1]))
            recipe[i] = recipe[i][0], recipe[i][1] - 1
        return left

    def _left(self) -> int:
        return self.rows * self.tempo - _ticks(self.before + self.vowel[1:] + self.after)


@dataclass
class Song:
    """Speech and song, line after line: `say`, `sing`, `play`, then `save`.

    `words`: phonemes of words that are not in the dictionary, or should sound different here:
    `{"zorg": "Z AO1 R G"}`."""

    title: str
    bar: int = 16  # rows
    words: Mapping[str, str] = field(default_factory=dict)
    _head: list[str] = field(default_factory=list, repr=False)
    _score: list[str] = field(default_factory=list, repr=False)
    _made: dict[tuple[str, ...], str] = field(default_factory=dict, repr=False)
    _count: dict[str, int] = field(default_factory=dict, repr=False)
    _times: list[str] = field(default_factory=list, repr=False)
    _lost: dict[int, list[str]] = field(default_factory=dict, repr=False)  # by bar of this line

    def __post_init__(self) -> None:
        self.words = {word.lower(): its for word, its in self.words.items()}
        self._head += [f"title {self.title}", f"bar {self.bar}", "end fade", ""]

    @property
    def text(self) -> Text:
        """The score."""
        return Text("\n".join(self._head + self._score) + "\n")

    def timing(self, *names: str) -> Text:
        """Where the syllables of the lines start: their rows in each bar, stressed ones in
        capitals. Also the notes of the band that a consonant leaves out. `names`: only these
        lines, such as `SING2`."""
        return Text("\n".join(x for x in self._times if not names or x.split(".")[0] in names))

    def sounds(self, *lines: str) -> None:
        """Lines of the score language: sounds and filters of the band."""
        self._head += lines

    def play(
        self,
        v1: Sequence[str] = (),
        v2: Sequence[str] = (),
        v3: Sequence[str] = (),
        tempo: int = 8,
        name: str = "PLAY",
        loud: int | Sequence[int] = 15,
    ) -> None:
        """Bars without words: `["@bass A1:8 E2:8", ...]` for each voice. `loud`: 0-15, or one
        for each bar."""
        self._write(name, tempo, [v1, v2, v3], loud=loud)

    def say(
        self, text: str, note: str = "A2", slow: float = 1.0, pause: int = 12, tempo: int = 2
    ) -> None:
        """One or more sentences. `.` `,` `!` `?` make a pause of `pause` rows; before `?` the
        pitch rises. `slow=1.2`: longer vowels."""
        words = spell(text, self.words)
        if words and words[-1][1] is not None:
            words.append((".", None))
        areas: list[_Area] = []
        phrase: list[tuple[str, str]] = []
        for word, its_phonemes in words:
            if its_phonemes is not None:
                phrase.append((word, its_phonemes))
            elif phrase:
                for i in range(len(phrase)):
                    areas.append(_spoken(phrase, i, word == "?", note, slow, tempo))
                ticks = pause * tempo
                areas.append(_Area("", None, pause, [(SILENCE, ticks)], [0] * ticks))
                phrase = []
        self._speak("SAY", tempo, areas, text)

    def sing(
        self,
        text: str,
        notes: str,
        third: Sequence[str] = (),
        tempo: int = 8,
        up: int = 0,
        vibrato: float = 0.2,
    ) -> None:
        """One line of a song. `notes`: `C4:4 D4:2 .:2`, one for each syllable, `.` is a rest, and
        `~D4:2` goes on with the vowel before it. `third`: bars of voice 3 for the band. `up`:
        semitones for all notes of the line."""
        spelled = [(word, s) for word, s in spell(text, self.words) if s]
        sung = [(w, y, i == 0) for w, s in spelled for i, y in enumerate(syllables(s))]
        beats = _beats(text, notes, sung, tempo)
        if third:  # noise of one row leaves the band its beats
            for beat in beats:
                for recipe in (beat.before, beat.after):
                    recipe[:] = [
                        (p, min(t, tempo) if p in phonemes.NOISE else t) for p, t in recipe
                    ]
        areas = []
        old: int | None = None  # the pitch before
        for i, beat in enumerate(beats):
            ticks, need = beat.rows * tempo, 3 if beat.note else 0
            left = beat.squeeze(need)
            if left < need:
                rows = -(-(ticks + need - left) // tempo)
                raise ValueError(
                    f"{text}: {beat.word or 'the rest'} needs {rows} rows with the consonants "
                    f"before the next beat, it has {beat.rows}"
                )
            bend: list[float] = [0] * ticks
            if beat.note:
                pitch = midi(beat.note) + up
                for t in range(ticks):  # slides from the note before; vibrato on a long note
                    if old is None:
                        bend[t] = -0.5 * max(0, 1 - t / 5)
                    else:
                        bend[t] = (old - pitch) * max(0, 1 - (t + 1) / 4)
                    if ticks >= 40:
                        grown = min(1, max(0, t - 16) / 14)
                        bend[t] += vibrato * grown * math.sin((t - 16) * 2 * math.pi / 9)
                beat.note, old = note_name(pitch), pitch
            else:
                old = None
                if any(part in phonemes.MOUTH for part, _ in beat.after):  # of the next word
                    beat.note = note_name(midi(beats[i + 1].note or "") + up)
            vowel = [(beat.vowel[0][0], left), *beat.vowel[1:]]
            parts = beat.before + vowel + beat.after
            areas.append(_Area(beat.word, beat.note, beat.rows, parts, bend))
        self._speak("SING", tempo, areas, text, third)
        self._note_times(beats, sung)

    def save(self, *paths: str | Path) -> Text:
        """Write files, by the end of the name: .tune, .mp3, .wav, .dump, or .sid and .prg for a
        C64 (PAL, 8580). They need cl65 (cc65), .mp3 needs ffmpeg."""
        tune = music.parse(self.text)
        out = [f"{tune.seconds:.1f} s, {len(tune.bars)} bars; {len(tune.instruments)} sounds"]
        for path in map(Path, paths):
            if path.suffix in (".wav", ".mp3"):
                sound.save(path, tune.render(chip=CHIP))
            elif path.suffix in (".sid", ".prg"):
                out.append(c64.build(tune, path))
            elif path.suffix in (".tune", ".dump"):
                tune.export(path)
            else:
                raise ValueError(f"{path}: use .tune, .mp3, .wav, .dump, .sid or .prg")
        return Text("\n".join(out))

    # The score ---------------------------------------------------------------------------------

    def _write(
        self,
        name: str,
        tempo: int,
        voices: Sequence[Sequence[str]],
        words: str = "",
        loud: int | Sequence[int] = 15,
    ) -> None:
        """A section. Its words are in a comment, for `listen`."""
        self._count[name] = self._count.get(name, 0) + 1
        bars = max(len(voice) for voice in voices)
        if not bars:
            raise ValueError(f"{name}: no bars")
        louds = [loud] * bars if isinstance(loud, int) else loud
        if len(louds) != bars:
            raise ValueError(f"{name}: {len(louds)} numbers in `loud` for {bars} bars")
        filled = [[*voice, *[f".:{self.bar}"] * (bars - len(voice))] for voice in voices]
        self._score.append(f"\n{name}{self._count[name]}:")
        if words:
            self._score.append(f"# words: {' '.join(words.split())}")
        self._score.append(f"tempo {tempo}")
        for level, bar in zip(louds, zip(*filled, strict=True), strict=True):
            self._score.append(f"v{level} | " + " | ".join(bar))

    def _speak(
        self, name: str, tempo: int, areas: list[_Area], text: str, third: Sequence[str] = ()
    ) -> None:
        """Areas as sounds, one for each word and voice, and a section that plays them."""
        track = _Track(phonemes.SPOKEN if name == "SAY" else phonemes.SUNG, areas)
        # Voice 3, row by row: noise first, then the band, and the third formant in its rests. A
        # note that the noise cuts off is not struck again: that would be another rhythm.
        band = _band(third, sum(area.rows for area in areas))
        plays: list[tuple[int, str] | None] = []
        for r, play in enumerate(band):
            cut = play and r and band[r - 1] == play and plays[-1] != play
            plays.append(None if cut or any(track.noise[r * tempo : (r + 1) * tempo]) else play)
        self._lost = {}
        for r, play in enumerate(band):
            if play and play not in plays and band.index(play) == r:
                bar, at = divmod(r, self.bar)
                self._lost.setdefault(bar, []).append(f"{play[1]} at {at}")
        voices: list[list[tuple[str, int]]] = [[], [], []]
        row = 0
        for area in areas:
            start, stop = row * tempo, (row + area.rows) * tempo
            note = area.note or "A2"
            shared = ""
            if any(track.mouth[start:stop]):
                name1, name2 = self._mouth(area, track, start, stop)
                shared = name1[2:]  # its filter, also for the noise
                voices[0].append((f"@{name1} {note}", area.rows))
                voices[1].append((f"@{name2} {note}", area.rows))
            else:
                voices[0].append((".", area.rows))
                voices[1].append((".", area.rows))
            for what, group in groupby(range(row, row + area.rows), lambda r: plays[r]):
                first, *more = group
                rows = 1 + len(more)
                if what and first and plays[first - 1] == what:  # goes on from the word before
                    text3, before = voices[2].pop()
                    voices[2].append((text3, before + rows))
                elif what:
                    voices[2].append((what[1], rows))
                else:
                    same = shared if first == row else ""
                    made = self._third(
                        area.word, track, first * tempo, (first + rows) * tempo, same
                    )
                    voices[2].append((f"@{made} {note}" if made else ".", rows))
            row += area.rows
        self._write(name, tempo, [_bars(voice, self.bar) for voice in voices], text)

    def _sound(self, word: str, *lines: str) -> str:
        """Add a sound, with `#` in place of its name. The same lines again: the same sound."""
        if lines not in self._made:
            name = "s" + re.sub("[^a-z]", "", word) + str(len(self._made))
            self._made[lines] = name
            self._head += [line.replace("#", name) for line in lines]
        return self._made[lines]

    def _note_times(
        self, beats: Sequence[_Beat], sung: Sequence[tuple[str, Syllable, bool]]
    ) -> None:
        """Lines for `timing`, after the line is written."""
        name = f"SING{self._count['SING']}"
        row, syllable_of = 0, iter(sung)
        bars: dict[int, list[str]] = {}
        for beat in beats:
            if beat.starts:
                word, syllable, first = next(syllable_of)
                strong = syllable.stress == 1 and word not in WEAK
                text = word if first else f"-{word}"
                bar, at = divmod(row, self.bar)
                bars.setdefault(bar, []).append(f"{at} {text.upper() if strong else text}")
            row += beat.rows
        for bar, words in bars.items():
            lost = "".join(f"; lost: {x}" for x in self._lost.get(bar, []))
            self._times.append(f"{name}.{bar + 1}: {', '.join(words)}{lost}")

    def _mouth(self, area: _Area, track: _Track, start: int, stop: int) -> tuple[str, str]:
        """The sounds of voices 1 and 2."""
        on = track.mouth[start:stop]
        goes_on = stop < len(track.mouth) and track.mouth[stop] and track.mouth[stop - 1]
        bend = _run(f"{b:+.1f}" if abs(b) >= 0.05 else "+0" for b in area.bend)
        second = [_frequency(hz) for hz in track.second[start:stop]]
        saw = _run("21" if q else "20" for q in on)
        triangle = _run(
            "12" if not q else "03" if closed else "13"
            for q, closed in zip(on, track.closed[start:stop], strict=True)
        )
        name = self._sound(
            area.word,
            f"filter q_# {track.filter(start, stop)}",
            f"sound a_# wave {saw} {'21' if goes_on else '20'}* adsr 22/b2 pitch {bend} +0* "
            "filter q_# hr 0",
            f"sound e_# wave {triangle} {'13' if goes_on else '12'}* adsr 22/92 "
            f"pitch {_run(second)} {second[-1]}* hr 0",
        )
        return f"a_{name}", f"e_{name}"

    def _third(self, word: str, track: _Track, start: int, stop: int, shared: str) -> str:
        """The sound of voice 3, or nothing if it is silent. `shared`: a sound of the mouth that
        starts at the same time, for its filter."""
        # Attack and release 0, the fastest: after a slower one the SID can start the next note of
        # the band 33 ms late
        wave, level, pitch = [], [], []
        last = Noise(0x8000, 8, "", 0)  # of a silence too
        for t in range(start, stop):
            if noise := track.noise[t]:
                last = noise
            elif track.mouth[t] and not any(track.noise[t : t + 3]):  # time to fade before noise
                wave.append("11")
                level.append(f"00/{phonemes.THIRD_LEVEL:x}0")
                pitch.append(_frequency(track.third[t]))
                continue
            wave.append("81" if noise else "80")
            level.append(f"00/{last.level:x}0")
            pitch.append(f"={last.pitch:04x}")
        if set(wave) == {"80"}:
            return ""
        lines = [] if shared else [f"filter h_# {track.filter(start, stop)}"]
        name = self._sound(
            word,
            *lines,
            f"sound x_# wave {_run(wave)} 80* adsr {_run(level)} 00/00* "
            f"pitch {_run(pitch)} {pitch[-1]}* filter {f'q_{shared}' if shared else 'h_#'} hr 0",
        )
        return f"x_{name}"


class _Track:
    """What the mouth and the noise do in each tick of a line."""

    def __init__(self, rules: phonemes.Rules, areas: Iterable[_Area]) -> None:
        recipe = [part for area in areas for part in area.parts]
        self.mouth: list[bool] = []
        self.closed: list[bool] = []
        self.noise: list[Noise | None] = []
        formants: list[tuple[float, float, float]] = []
        now = (500.0, 1400.0, 2500.0)
        for i, (part, ticks) in enumerate(recipe):
            # In a consonant the mouth is ready for the next vowel
            now = next((rules.mouth[p] for p, _ in recipe[i:] if p in rules.mouth), now)
            formants += [now] * ticks
            self.mouth += [part in rules.mouth] * ticks
            self.closed += [part in phonemes.CLOSED] * ticks
            self.noise += [rules.noise.get(part)] * ticks
        first, self.second, self.third = (_smooth(hz) for hz in zip(*formants, strict=True))
        self.cutoff = [
            (noise.filter, noise.cutoff) if noise else ("low+band", hz)
            for noise, hz in zip(self.noise, first, strict=True)
        ]

    def filter(self, start: int, stop: int) -> str:
        """The values of a filter in the score language."""
        kinds = [
            (kind, _run(f"{round(hz / 5.9):03x}" for _, hz in group))
            for kind, group in groupby(self.cutoff[start:stop], lambda cutoff: cutoff[0])
        ]
        (kind, values), *more = kinds
        later = "".join(f" {kind} {values}" for kind, values in more)
        return f"{kind} res d voices 1 3 cutoff {values}{later} +0*"


def _spoken(
    phrase: Sequence[tuple[str, str]], i: int, asks: bool, note: str, slow: float, tempo: int
) -> _Area:
    """Word `i` of a phrase. The pitch sinks from word to word, and rises on stressed vowels."""
    word, its_phonemes = phrase[i]
    parts: Recipe = []
    accent: list[float] = []
    for j, syllable in enumerate(syllables(its_phonemes)):
        if word in WEAK and len(phrase) > 1:
            syllable = syllable._replace(stress=0)
        before, vowel, after = phonemes.SPOKEN.recipes(syllable, j == 0, slow)
        parts += before + vowel + after
        ticks, rise = _ticks(vowel), ACCENT * (syllable.stress == 1)
        accent += [0] * _ticks(before)
        accent += [rise * math.sin(math.pi * (t + 0.5) / ticks) for t in range(ticks)]
        accent += [0] * _ticks(after)
    spoken = len(accent)
    rows = -(-spoken // tempo)
    rest = rows * tempo - spoken
    parts.append((SILENCE, rest))
    accent += [0] * rest
    start, end = (3 - 5 * at / len(phrase) for at in (i, i + 1))
    if asks and i + 1 == len(phrase):
        end += 7
    bend = [start + (end - start) * t / spoken + accent[t] for t in range(rows * tempo)]
    return _Area(word, note, rows, parts, bend)


def _beats(
    text: str, notes: str, sung: Sequence[tuple[str, Syllable, bool]], tempo: int
) -> list[_Beat]:
    """Syllables on their notes. The consonants before a vowel are sung at the end of the note
    before, so that the vowel is on the beat, at most 3 ticks late."""
    score = []
    for item in notes.split():
        note, colon, rows = item.rpartition(":")
        if not colon or not rows.isdigit() or not int(rows):
            raise ValueError(f"{text}: cannot read `{item}`; notes look like C4:4, ~D4:2 or .:2")
        score.append((note, int(rows)))
    if (count := sum(note[0] not in ".~" for note, _ in score)) != len(sung):
        names = " ".join(f"{word}({syllable})" for word, syllable, _ in sung)
        raise ValueError(f"{text}: {count} notes for {len(sung)} syllables: {names}")
    beats: list[_Beat] = []
    syllable_of = iter(sung)
    for note, rows in score:
        if note == ".":
            beats.append(_Beat("", None, rows, [], [(SILENCE, 0)], [], tempo))
        elif note[0] == "~":
            if not beats or not beats[-1].note:
                raise ValueError(f"{text}: `{note}:{rows}` has no note before it")
            last = beats[-1]
            beats.append(
                _Beat(last.word, note[1:], rows, [], last.vowel[-1:], [*last.after], tempo)
            )
            last.after = []
        else:
            word, syllable, first = next(syllable_of)
            before, vowel, after = phonemes.SUNG.recipes(syllable, first)
            if beats:
                beats[-1].after += before
                before = []
                part, length = beats[-1].after[-1] if syllable.before else (SILENCE, 0)
                if part in phonemes.MOUTH and length > ON_BEAT:
                    beats[-1].after[-1] = part, length - ON_BEAT
                    before = [(part, ON_BEAT)]
            beats.append(_Beat(word, note, rows, before, vowel, after, tempo, True))
    return beats


def _band(bars: Sequence[str], rows: int) -> list[tuple[int, str] | None]:
    """`@bass A1:2 .:2`: for each row the number and the text of its note, or None."""
    sound_, out = "", []
    for number, item in enumerate(" ".join(bars).split()):
        if item[0] == "@":
            sound_ = item + " "
            continue
        note, colon, length = item.rpartition(":")
        if not colon or not length.isdigit():
            raise ValueError(f"`third`: cannot read `{item}`; write notes as A1:2, rests as .:2")
        play = None if note == "." else (number, sound_ + note)
        if note == ">" and out:
            play = out[-1]
        out += [play] * int(length)
    return [*out, *[None] * rows][:rows]


def _bars(events: Iterable[tuple[str, int]], size: int) -> list[str]:
    """Events of some rows as bars. A long note goes on in the next bar as `>`."""
    out: list[list[str]] = []
    row = 0
    for text, rows in events:
        while rows:
            if row % size == 0:
                out.append([])
            length = min(rows, size - row % size)
            out[-1].append(f"{text}:{length}")
            row, rows = row + length, rows - length
            text = "." if text == "." else ">"
    if row % size:
        out[-1].append(f".:{size - row % size}")
    return [" ".join(bar) for bar in out]


def _smooth(hz: Sequence[float]) -> list[float]:
    """The mean of four ticks: a mouth cannot jump."""
    last = len(hz) - 1
    return [sum(hz[max(0, min(last, i + d))] for d in range(-1, 3)) / 4 for i in range(len(hz))]


def _run(values: Iterable[str]) -> str:
    """a a b: `a*2 b`"""
    counted = [(value, len(list(group))) for value, group in groupby(values)]
    return " ".join(value + (f"*{n}" if n > 1 else "") for value, n in counted)


def _frequency(hz: float) -> str:
    return f"={round(hz * 17.03):04x}"


def _ticks(recipe: Recipe) -> int:
    return sum(ticks for _, ticks in recipe)
