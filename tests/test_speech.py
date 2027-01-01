"""Speech and song. Without network, recognisers or the real dictionary."""

from __future__ import annotations

import hashlib
import io
import shutil
from collections import defaultdict
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from peek6510 import music, sound, speech  # noqa: E402
from peek6510.music import check  # noqa: E402
from peek6510.sound import Dump  # noqa: E402
from peek6510.speech import c64, hearing, phonemes, words  # noqa: E402

WORDS = {
    "hello": "HH AH0 L OW1",
    "my": "M AY1",
    "robot": "R OW1 B AA2 T",
    "is": "IH1 Z",
    "hungry": "HH AH1 NG G R IY0",
    "ships": "SH IH1 P S",
}
BASS = "sound bass wave 41* adsr 09/00"


@pytest.fixture(autouse=True)
def few_words(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(words, "dictionary", lambda: WORDS)


def song() -> speech.Song:
    s = speech.Song("Robot", bar=12)
    s.say("hello. my robot is hungry?")
    s.sounds(BASS)
    s.sing("my ships", "A3:4 C4:5 ~D4:3", third=["@bass A1:1 .:5 E2:6"])
    s.play(v3=["@bass A1:6 E2:6"], loud=9)
    return s


def test_syllables() -> None:
    assert [str(s) for s in phonemes.syllables("HH AH1 NG G R IY0")] == ["HH-AH-NG", "G-R-IY"]
    assert [s.stress for s in phonemes.syllables("R OW1 B AA2 T")] == [1, 2]


@pytest.mark.parametrize(
    "bad, message",
    [
        ("QQ AH1", "no such phoneme: QQ"),
        ("S T", "no vowel"),
        ("NG OW1", "cannot say NG-OW"),
        ("OW1 HH", "cannot say OW-HH"),
    ],
)
def test_phonemes_that_make_no_word(bad: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        phonemes.syllables(bad)


def test_every_phoneme_has_recipes() -> None:
    parts = {*phonemes.MOUTH, *phonemes.NOISE, "-"}
    for consonant in phonemes.CONSONANTS:
        for vowel in phonemes.VOWELS:
            recipes = []
            if consonant not in phonemes.NEVER_LAST:
                recipes += [phonemes.after(consonant, vowel, then) for then in ("", "T", "S")]
            if consonant != "NG":  # never starts a syllable
                recipes += [
                    phonemes.before(consonant, vowel, first, last, soft)
                    for first in (True, False)
                    for last in (None, "S")
                    for soft in (True, False)
                ]
            used = {part.split(":")[0] for recipe in recipes for part in recipe.split()}
            assert used <= parts


def test_a_song_is_a_score() -> None:
    tune = music.parse(song().text)
    assert [b.label for b in tune.bars if b.label.endswith(".1")] == [
        "SAY1.1",
        "SING1.1",
        "PLAY1.1",
    ]
    assert [b.volume for b in tune.bars[-2:]] == [15, 9]
    assert "# words: my ships" in tune.text


def test_notes_and_syllables_must_match() -> None:
    with pytest.raises(ValueError, match=r"1 notes for 2 syllables: my\(M-AY\) ships\(SH-IH-P-S\)"):
        song().sing("my ships", "A3:4")


@pytest.mark.parametrize("notes", ["A3 C4:2", "A3:x C4:2", "A3:0 C4:2"])
def test_notes_that_cannot_be_read(notes: str) -> None:
    with pytest.raises(ValueError, match="notes look like"):
        song().sing("my ships", notes)


def test_a_note_that_is_too_short() -> None:
    with pytest.raises(ValueError, match=r"ships needs \d rows .* it has 1"):
        song().sing("my ships", "A3:4 C4:1", tempo=4)


def test_words_that_are_not_known() -> None:
    with pytest.raises(ValueError, match="not in the dictionary: zorg"):
        song().say("hello zorg")
    with pytest.raises(ValueError, match="write numbers"):
        song().say("hello 64")
    s = speech.Song("x", words={"Zorg": "Z AO1 R G"})
    s.say("hello “zorg”".replace("“", '"').replace("”", '"'))
    assert "# words" in s.text


def test_dictionary_is_downloaded_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = b"cat K AE1 T\ncat(2) K AA1 T\nevery EH1 V ER0 IY0\nulm AH1 L M # place\n"
    calls = []

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        calls.append(url)
        return io.BytesIO(data)

    monkeypatch.undo()  # the real function
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setattr(words.urllib.request, "urlopen", urlopen)
    words.dictionary.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="not the file"):
            words.dictionary()
        assert not words.path().exists()
        monkeypatch.setattr(words, "SHA256", hashlib.sha256(data).hexdigest())
        for _ in range(2):
            words.dictionary.cache_clear()
            found = words.dictionary()
        assert (found["cat"], found["ulm"]) == ("K AE1 T", "AH1 L M")
        assert found["every"] == words.BETTER["every"]
        assert len(calls) == 2
    finally:
        words.dictionary.cache_clear()


def registers(dump: Dump) -> list[tuple[int, ...]]:
    """All registers after each frame."""
    at = defaultdict(list)
    for cycle, register, value in dump:
        at[cycle // c64.FRAME].append((register, value))
    now, out = [0] * 25, []
    for frame in range(max(at) + 1):
        for register, value in at[frame]:
            now[register] = value
        out.append(tuple(now))
    return out


def test_the_c64_player_writes_the_registers_of_the_tune(tmp_path: Path) -> None:
    if not shutil.which("cl65"):
        pytest.skip("cl65 not found on PATH")
    pytest.importorskip("py65")
    s = song()
    s.play(v3=["@bass A1:6 E2:6"] * 8)  # a passage that comes again
    s.save(tmp_path / "x.sid", tmp_path / "x.prg")
    want = registers(music.parse(s.text).dump())
    run = sound.run_sid(tmp_path / "x.sid", seconds=len(want) / 50)
    got = registers(run.dump)
    late = next(n for n in range(6) if got[n : n + 50] == want[:50])
    length = min(len(got) - late, len(want))
    assert length > len(want) - 10
    assert got[late : late + length] == want[:length]
    assert (run.title, run.chip) == ("Robot", 8580)
    assert (tmp_path / "x.prg").read_bytes()[:2] == b"\x01\x08"


def test_listen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def recognise(lines: dict) -> dict[str, list[str]]:
        assert all(len(x) > hearing.RATE for x in lines.values())
        answers = {"SAY1": ["Hello, my robot is angry.", "Hello. My robot is hungry?"]}
        return {name: answers.get(name, ["My ships!"] * 2) for name in lines}

    monkeypatch.setattr(hearing, "_recognise", recognise)
    monkeypatch.setattr(hearing.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(hearing.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(hearing.shutil, "which", lambda name: name)
    pytest.importorskip("pyresidfp")
    path = tmp_path / "x.tune"
    song().save(path)
    report = speech.listen(path)
    assert "SAY1 90 %" in report
    assert "missed: hungry 1/2" in report
    assert "all words understood: SING1" in report
    assert "SAY1" not in speech.listen(path, "SING1")
    with pytest.raises(ValueError, match="no line SING7; lines: SAY1 SING1"):
        speech.listen(path, "SING7")


def test_the_vowel_is_on_the_beat_and_the_band_keeps_its_rhythm() -> None:
    s = song()
    s.sounds("sound long wave 41* adsr 09/a0")
    s.sing(
        "my robot ships", "A3:4 C4:4 D4:4 E4:8", third=["@bass A1:3 .:1 @long E2:8", "@bass A1:8"]
    )
    tune = music.parse(s.text)
    start = next(n for n, b in enumerate(tune.bars) if b.label == "SING2.1") * 12
    table = registers(tune.dump())
    for row in (4, 8, 12):  # both voices of the mouth sound, and no noise
        now = table[tune.at(start + row) + 3]
        assert now[4] == 0x21 and now[11] in (0x13, 0x17), row
    notes = [n for n in tune.notes if n.voice == 2 and n.row >= start]
    struck = [
        (n.row - start, n.instrument.name) for n in notes if n.instrument.name in ("bass", "long")
    ]
    assert struck == [(0, "bass"), (4, "long"), (12, "bass")]  # SH cuts @long off: once is enough


def test_numbers_as_digits_are_the_same_words() -> None:
    assert hearing._plain("In 82, or 30!") == hearing._plain("in eighty two or thirty")


def test_timing_shows_the_syllables_and_the_band() -> None:
    s = song()
    s.sing(
        "hello my robot", "A3:2 C4:4 ~D4:2 D4:4 E4:4 D4:4", third=["@bass A1:12", "@bass A1:3 .:9"]
    )
    s.sing("my ships", "A3:4 C4:8", third=["@bass A1:3 @bass E2:1 @bass A1:8"])
    assert s.timing("SING2").splitlines() == [
        "SING2.1: 0 hello, 2 -HELLO, 8 my; lost: @bass A1 at 0",  # by the H
        "SING2.2: 0 ROBOT, 4 -robot",
    ]
    assert s.timing("SING3") == "SING3.1: 0 my, 4 SHIPS; lost: @bass E2 at 3"
    assert "SING1.1: 0 my, 4 SHIPS" in s.timing()


def test_the_band_is_not_late_after_a_consonant() -> None:
    s = song()
    s.sounds("sound kick wave 81 41* adsr 06/a6")
    for shift in range(4):  # the delay depends on the cycle
        s.sing("my ships", f"A3:{2 + shift} C4:{10 - shift}", third=["@kick A1:2 " * 6])
    tune = music.parse(s.text)
    drums = [n for n in tune.notes if n.instrument.name == "kick"]
    assert len(drums) > 12
    assert check._late(tune, tune.dump(), drums, 0) == []
