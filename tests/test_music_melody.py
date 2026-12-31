"""The lines of a melody in a transcript. Needs numpy."""

import re

import pytest

np = pytest.importorskip("numpy")

from peek6510 import music  # noqa: E402

HEAD = """tempo 6
bar 16
sound a wave 21* adsr 09/a8
sound c wave 41* adsr 09/a8 arp 2
sound k wave 81 41* adsr 09/a8 pitch =2000 =0800 +0*
"""
ONE = "@a C5:4 D5:4 E5:4 G5:4"
TWO = "@a F5:4 E5:4 D5:8"
BASS = "@k C2:4 @a C2:4 @k G2:4 @a G2:4"


def melody(*bars: str, second: str = "@c [C4 E4 G4]:16") -> list[str]:
    score = "".join(f"| {second} | {bar} | {BASS}\n" for bar in bars)
    a = music.transcribe(music.parse(HEAD + score))
    text = a.melody(ticks=192).split("\nvoice 2\n")[1]
    return [x.split(": ", 1)[1] for x in text.splitlines()]


def test_what_comes_again_and_what_is_changed() -> None:
    out = melody(ONE, TWO, ONE, TWO, ONE, "@a F5:4 E5:4 C5:8")
    assert out == ["L1: a C5 D5 E5 G5 F5 E5 D5:48", "L1", "L2 as L1: =6 C5:48"]


def test_the_same_line_higher() -> None:
    assert melody(ONE, TWO, "@a D5:4 E5:4 F#5:4 A5:4", "@a G5:4 F#5:4 E5:8")[1] == "L1+2"


def test_the_same_rhythm_with_other_notes() -> None:
    out = melody(ONE, TWO, "@a G5:4 E5:4 F5:4 C5:4", "@a D5:4 A5:4 E5:8")
    assert out[1] == "L2 rhythm of L1: a G5 E5 F5 C5 D5 A5 E5:48"


def test_a_note_that_goes_on_and_a_rest() -> None:
    out = melody(ONE, "@a F5:16", "@a >:8 .:4 C5:4", TWO)
    assert out[1] == "L2: >:48 . a C5 F5 E5 D5:48"


def test_the_voice_that_leads() -> None:
    """Not the chords, the bass or a quiet voice that repeats two notes."""
    score = "".join(
        f"| @b C5:2 E5:2 C5:2 E5:2 C5:2 E5:2 C5:2 E5:2 | {x} | {BASS}\n" for x in (ONE, TWO) * 2
    )
    head = HEAD + "sound b wave 21* adsr 09/38\n"
    a = music.transcribe(music.parse(head + score))
    assert a.melody(ticks=192).split("\n\n")[1].splitlines()[1] == "voice 2"
    assert a.melody(ticks=192, voice=1).split("\n\n")[1].splitlines()[1] == "voice 1"


def test_the_length_of_the_lines_is_found() -> None:
    score = "".join(f"| . | {x} | {BASS}\n" for x in (ONE, TWO) * 4)
    text = music.transcribe(music.parse(HEAD + score)).melody()
    assert "\n\nlines of 192 ticks" in text


def test_how_a_note_is_played() -> None:
    """A held note, a short gate that rings and a soft one have other letters. Two sounds that are
    heard the same have one."""
    pytest.importorskip("pyresidfp")
    sounds = """sound h wave 41* adsr 00/f0 width 800
sound i wave 41* adsr 00/f0 width 7f0
sound p wave 41*5 40* adsr 00/fa width 800
sound s wave 41* adsr 00/40 width 800
"""
    bars = ["@h C5:4 @i D5:4 @p E5:2 G5:2 @s G5:4", "@i C5:4 @h D5:4 @p E5:2 G5:2 @s G5:4"]
    bars.append("@p C5:4 D5:4 E5:2 G5:2 G5:4")
    score = "".join(f"| {x} | . | .\n" for x in bars)
    a = music.transcribe(music.parse(HEAD + sounds + score))
    legend, body = a.melody(ticks=96).split("\n\n")
    kinds = dict(x.split("  ", 1) for x in legend.splitlines())
    names = [x.split(": ", 1)[1] for x in body.splitlines()[2:]]
    found = re.fullmatch(r"L1: (\w) .* (\w) .* (\w) .*", names[0])
    assert found
    held, ring, soft = found.groups()
    assert len({ring, held, soft}) == 3 == len(kinds)
    assert "gate 5 ticks" in kinds[ring] and "held to" in kinds[held]
    assert "held to" in kinds[soft] and "same pitch" in kinds[soft]
    assert names[1] == "L1" and names[2].startswith(f"L2 notes of L1: {ring} C5")
