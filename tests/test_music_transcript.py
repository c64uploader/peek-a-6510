"""Needs numpy: uv run --all-extras pytest"""

import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")

import transcript_check  # noqa: E402
from peek6510 import music, sound  # noqa: E402
from peek6510.music import check, patterns, registers, transcript  # noqa: E402

EXAMPLES = Path(__file__).parent.parent / "skills/peek-a-6510/examples/tunes"
SONG = """tempo 5
bar 16
default hr 2
filter pluck low res a cutoff 600 /200:10
sound bass wave 21* adsr 09/a8 filter pluck
sound kick wave 81 41* adsr 09/a8 pitch =2000 =0800 +0*
sound chord wave 41* adsr 0a/a8 pitch (+0 +4 +7)*
A:
v15 | @kick C2:4 @bass C2:4 @kick G2:4 @bass G2:4 | @chord C4:1 C4:15 | .
| @kick D2:4 @bass D2:4 @kick A2:4 @bass A2:4 | E4:8 .:8 | .
"""


def dump_of(text: str = SONG) -> sound.Dump:
    return music.parse(text).dump()


def test_fold() -> None:
    assert transcript.fold(["a"] * 3 + ["b"]) == "a*3 b"
    assert transcript.fold(["a", "b", "b"] * 3 + ["c"]) == "(a b*2)x3 c"
    assert transcript.fold([str(i) for i in range(99)], 3) == "0 1 2 ... 95 96 97 98"


def text_of(score: str, head: str = "tempo 6\nbar 8\n") -> music.Transcript:
    a = music.transcribe(music.parse(head + score))
    assert transcript_check.check(a)["wrong"] == []  # the text is the registers
    return a


INS = "sound a wave 21* adsr 09/a8\nsound s wave 41* adsr 0a/a8\n"


def song(a: music.Transcript, voice: int = 1) -> str:
    """The line of a voice, without the names of its sounds."""
    line = re.search(rf"^voice {voice}: (.*)", a.music().split("SONG")[1], re.M)
    assert line
    return re.sub(r"@S\d+ ", "", line[1])


def test_a_song_as_text() -> None:
    a = text_of(SONG, "")
    assert a.overview().startswith("no title: 3 s, 160 ticks, 50.12 ticks per second\n")
    assert "voice 3: no notes" in a.overview()
    assert re.search(r"voice 1: 8 notes; .*filtered \d+%", a.overview())
    # length in ticks: 4 rows of 5 ticks
    assert re.search(r"^P1 \[80\] = :20 @S\d C2 @S\d C2 @S\d G2 @S\d G2$", a.music(), re.M)
    assert song(a) == "0:P1 80:P1+2"
    assert "voice 1:" in a.music() and "voice 3:" not in a.music()
    kick, bass = re.findall(r"S\d voice 1: 4 notes, C2 to A2\n(?:  .*\n?)+", a.sounds(voice=1))
    assert "  wave   81 41* 40*2\n" in kick and "  wave   21* 20*2\n" in bass
    # a fixed frequency is told from a note by comparing notes of different pitch
    assert "pitch  =2000 =0800 +0*" in kick and "pitch" not in bass
    assert "cutoff 600 -67*4 -66*6 +0*" in bass and "filter low res a" in a.overview()
    assert "voice 2: 3 chords" in a.sounds() and "  arp    1\n" in a.sounds(voice=2)
    assert "[C4 E4 G4]" in a.music()
    second = a.part(80, 160).notes().splitlines()
    assert len(second) == 5 and re.match(r"80 v1 @S\d D2:20 gate 18 \| 81 41$", second[0])


def test_rests() -> None:
    a = text_of(INS + "| @a C4:2 E4:2 .:4 | . | .\n| G4:4 .:4 | . | .\n| A4:4 G4:4 | . | .\n")
    assert song(a).startswith(":24 0: C4:12 E4:12 . G4 . A4 G4")


def test_new_pitches_without_an_attack() -> None:
    a = text_of(INS + "| @a C3:4 ~E3:4 | . | .\n| C3:4 /G3:4 | . | .\n| @s C3:4 F3:4 | . | .\n")
    assert song(a).startswith(":24 0: C3 ~E3 C3:27 /G3:21 C3 F3")
    assert [len(x) for x in a.attacks] == [4, 0, 0]


def test_patterns() -> None:
    one = "| @a C4:2 E4:1 D4:1 @s G4:4 | . | .\n"
    up = "| @a D4:2 F#4:1 E4:1 @s A4:4 | . | .\n"
    a = text_of(INS + one * 3 + up + "| @a C5:8 | . | .\n")
    assert re.search(r"^P1 \[48\] = :6 @S\d C4:12 E4 D4 @S\d G4:24$", a.music(), re.M)
    assert song(a).startswith("0:P1x3 144:P1+2 C5:")


def test_all_levels_of_patterns_expand() -> None:
    a, b, c, d = (
        f"| @a {x} | @s {x} | .\n"
        for x in (":2 C4 E4 G4 C5", ":2 C4 D4 F4 A4", ":1 C4 D4 E4 F4 G4 A4 B4 C5", "C4:3 D4:5")
    )
    part = (a + b) * 2 + c + d
    shown = text_of(INS + (part * 2 + (d + c) * 2) * 3)
    bodies = shown._patterns.bodies

    def level(name: int) -> int:
        return 1 + max((level(x.name) for x in bodies[name] if isinstance(x.name, int)), default=0)

    assert 1 < max(map(level, bodies)) <= patterns.LEVELS
    # what several voices start together
    assert re.search(r"\n\nFORM\n\n0: P\d+ \| P\d+ \| -", str(shown))


def note(pitch: int, start: int, ticks: int) -> patterns.Item:
    return patterns.note("S1", pitch, start, ticks)


def test_lengths_that_differ_by_a_tick_are_marked() -> None:
    def voice(*phrases: list[int]) -> list[patterns.Item]:
        out, now = [], 0
        for lengths in phrases:
            for pitch, ticks in zip((60, 64, 62, 67), lengths, strict=True):
                out.append(note(pitch, now, ticks))
                now += ticks
        return out

    found = patterns.find([voice([9, 9, 9, 9], [9, 10, 9, 9], [9, 9, 9, 9], [9, 9, 9, 9])])
    assert found.text().endswith("voice 1: 0:P1 36:P1~ 73:P1x2")
    # two ticks are another phrase, also if a third one is between them
    found = patterns.find([voice([9, 9, 9, 9], [9, 10, 9, 9], [9, 11, 9, 9])])
    assert found.text().count("P1") == 3 and "C4 E4:11 D4 G4" in found.text()


def test_rests_and_hits_do_not_stop_a_transposition() -> None:
    def phrase(base: int, start: int) -> list[patterns.Item]:
        return [
            patterns.note("S2", None, start, 6, patterns.HIT),
            note(base, start + 6, 6),
            patterns.note(patterns.REST, None, start + 12, 6),
            note(base + 7, start + 18, 6),
            note(base + 3, start + 24, 6),
        ]

    found = patterns.find([[*phrase(48, 0), *phrase(53, 30), *phrase(48, 60)]])
    assert "P1 [30] = :6 @S2 hit @S1 C3 . G3 Eb3" in found.text()
    assert found.text().endswith("voice 1: 0:P1 30:P1+5 60:P1")


def test_pauses_of_the_player_are_not_counted() -> None:
    def slow(cycle: int) -> int:
        return cycle + cycle // registers.FRAME // 7 * registers.FRAME

    dump = [(slow(cycle), reg, value) for cycle, reg, value in music.parse(SONG).dump()]
    calls = [100 if t % 8 == 7 else 1500 for t in range(dump[-1][0] // registers.FRAME + 1)]

    def run(calls: list[int]) -> music.Transcript:
        about = ("x", "", "", 1, 1, 8580, sound.PAL, registers.FRAME)
        a = music.transcribe(sound.SidRun(*about, dump, calls, b""))
        assert transcript_check.check(a)["wrong"] == []
        return a

    a = run(calls)
    assert "the player does nothing in every 8th tick: these are not counted" in a.overview()
    assert "43.86 ticks per second" in a.overview()
    assert song(a) == "0:P1 80:P1+2"
    assert not run([1500] * len(calls)).pauses  # it works in these ticks, but has nothing to write


def test_ticks_without_a_change_are_not_pauses() -> None:
    a = text_of(
        "sound arp wave 41* adsr 09/a8 pitch (+0*2 +4 +7)* hr 0\n"
        "sound pad wave 11* adsr 09/a8 hr 0\n"
        + "| @arp C4:16 | @pad C3:16 | @pad C2:16\n| E4:8 G4:8 | C3:16 | G2:16\n"
        * 4,
        "tempo 4\nbar 16\n",
    )
    assert not a.pauses and a.attacks[0][:3] == [0, 64, 96]
    assert "arp    2 1 1" in a.sounds()


def test_the_checker_sees_a_wrong_semitone() -> None:
    a = text_of(SONG, "")

    class Shifted:
        dump, tick, clock, pauses, length = a.dump, a.tick, a.clock, a.pauses, a.length
        _sounds, sounds = a._sounds, a.sounds

        def __str__(self) -> str:
            head, body = str(a).split("\nPATTERNS\n")
            return f"{head}\nPATTERNS\n{body.replace(' C2', ' C#2')}"

    assert transcript_check.check(Shifted())["wrong"]


def test_an_open_voice_that_starts_again() -> None:
    # the gate stays on, and the test bit starts the next note
    wave = ([9, 0x81] + [0x41] * 10) * 6
    dump = [(0, 5, 9), (0, 6, 0xA8), (0, 1, 0x11)]
    dump += [(f * registers.FRAME + 100, 4, x) for f, x in enumerate(wave)]
    a = music.transcribe(dump, tick=registers.FRAME)
    assert a.attacks[0] == [0, 12, 24, 36, 48, 60]
    assert "S1 voice 1: 6 notes" in a.sounds() and "wave   09 81 41*" in a.sounds()


def test_a_voice_that_the_test_bit_mutes_does_not_start_again() -> None:
    for wave in ([0x11] * 6 + [0x19] * 6, [0x81, 0x31, 0x89, 0x88, 0x88, 0x88]):
        dump = [(0, 5, 9), (0, 6, 0xA8), (0, 1, 0x11)]
        values = ([8] + wave) * 6
        dump += [(f * registers.FRAME + 100, 4, x) for f, x in enumerate(values)]
        a = music.transcribe(dump, tick=registers.FRAME)
        assert len(a.attacks[0]) == 6


def test_a_wide_swing_without_a_slide_is_a_bend() -> None:
    line = [60, 59.5, 59, 59.5, 60, 60.5, 61, 60.5, 60, 60, 60, 60] * 6
    q = [registers.frequency(x) for x in line]
    dump = [(0, 5, 9), (0, 6, 0xA8)]
    for f, x in enumerate(q):
        at = f * registers.FRAME + 100
        dump += [(at, 0, x & 255), (at + 1, 1, x >> 8), (at + 2, 4, 0x20 + (f % 12 < 10))]
    a = music.transcribe(dump, tick=registers.FRAME)
    assert transcript_check.check(a)["wrong"] == []
    assert "bend   up to 1." in a.sounds()


def test_an_end_that_is_a_tick_or_two_longer() -> None:
    wave: list[int] = []
    for held, end in zip((12, 20, 9, 16, 12, 20, 9, 16), (2, 3, 4, 2, 3, 4, 2, 2), strict=True):
        wave += [0x41] * held + [0x40] * end
    dump = [(0, 5, 9), (0, 6, 0xA8), (0, 1, 0x11)]
    dump += [(f * registers.FRAME + 100, 4, x) for f, x in enumerate(wave)]
    a = music.transcribe(dump, tick=registers.FRAME)
    assert transcript_check.check(a)["notes"] == 8  # none is lost
    assert "the end is a tick longer in" in a.sounds()


def states_of(*rows: tuple[int, int, int, int]) -> music.Transcript:
    """Voice 1 from (ticks, control, attack/decay and sustain/release, frequency)."""
    dump, tick = [(0, 24, 15)], 0
    for ticks, control, adsr, frequency in rows:
        values = (frequency & 255, frequency >> 8, 0, 8, adsr >> 8, adsr & 255, control)
        for reg, value in zip((0, 1, 2, 3, 5, 6, 4), values, strict=True):
            dump.append((tick * registers.FRAME + 100 + reg, reg, value))
        tick += ticks
    return music.transcribe(dump, tick=registers.FRAME)


def test_a_pitch_that_comes_in_the_silence_is_not_the_name() -> None:
    c4, g5 = 0x1168, 0x3426
    short = [(3, 0x41, 0x09A8, c4), (2, 0x40, 0x0000, c4)]
    long = [(8, 0x41, 0x09A8, c4), (2, 0x40, 0x0000, c4)]
    a = states_of(*long * 2, *short * 6, (30, 0x40, 0x0000, g5), *short * 2)
    assert transcript_check.check(a)["wrong"] == []
    assert ".:30" in song(a) and "C4" in song(a) and "G5" not in song(a)


def test_a_late_end_with_the_waveform_of_the_held_part() -> None:
    def note(on: int, held: int, off: int) -> list[tuple[int, int, int, int]]:
        parts = [(on, 0x81, 0x1400), (held, 0x80, 0x1400), (off, 0x80, 0x0000)]
        return [(*x, 0x2000) for x in parts if x[0]]

    usual, late = [*note(3, 0, 2) * 4, *note(3, 4, 2) * 2], [*note(2, 0, 3), *note(3, 4, 3)]
    a = states_of(*usual, *late, *usual)
    assert "late" in a.sounds()
    assert transcript_check.check(a)["wrong"] == []


def test_loops_from_any_place_and_vibrato() -> None:
    sizes = [7, 8, 9, 10, 11, 12]
    states = np.zeros((sum(sizes) + 40, 25), np.int64)
    states[:, 5], states[:, 6], states[:, 24] = 9, 0xA8, 15
    now = 0
    for size in sizes:
        states[now : now + size - 2, 4] = 0x21
        states[now + size - 2 : now + size, 4] = 0x20
        now += size
    states[now : now + 38, 4], states[now + 38 :, 4] = 0x21, 0x20
    line = [60 + (0, 12, 24)[f % 3] for f in range(now)]  # not from the start of each note
    line += [60 + 0.4 * np.sin(2 * np.pi * f / 8) for f in range(40)]
    q = np.array([registers.frequency(x) for x in line])
    states[:, 0], states[:, 1] = q & 255, q >> 8
    a = music.transcribe(registers.to_dump(states), tick=registers.FRAME)
    assert transcript_check.check(a)["wrong"] == []
    assert "6 notes, C4" in a.sounds() and "pitch  (+0 +12 +24)* from any place" in a.sounds()
    assert "bend   up to 0.4 semitones, from tick 1, usually 8 ticks up and down" in a.sounds()


def voice_1(*notes: Sequence[tuple[int, float]]) -> music.Transcript:
    """Each tick of the notes: control and pitch. The last two ticks of a note close the gate."""
    rows = [(c & 0xFE if i > len(x) - 3 else c, p) for x in notes for i, (c, p) in enumerate(x)]
    states = np.zeros((len(rows), 25), np.int64)
    states[:, 5], states[:, 6], states[:, 24], states[:, 3] = 9, 0xA8, 15, 8
    q = np.array([registers.frequency(pitch) for _, pitch in rows])
    states[:, 0], states[:, 1], states[:, 4] = q & 255, q >> 8, [c for c, _ in rows]
    return music.transcribe(registers.to_dump(states), tick=registers.FRAME)


def loop(tones: list[int], ticks: int, rate: int = 2, turn: int = 0) -> list[tuple[int, float]]:
    return [(0x41, tones[(i + turn) // rate % len(tones)]) for i in range(ticks)]


ABMAJ7, GM7 = [56, 60, 63, 67], [55, 58, 62, 65]


def test_chords_are_notes() -> None:
    """From any place in the loop, with a new chord in a note, and without a sound for each."""
    a = voice_1(
        loop(ABMAJ7, 40) + loop(GM7, 40),
        loop([53, 56, 60, 63], 40, turn=3),
        loop(GM7, 40, turn=5),
        loop([57, 60, 64], 40),
    )
    assert transcript_check.check(a)["wrong"] == []
    words = "0: [G#3 C4 Eb4 G4] ~[G3 Bb3 D4 F4] [F3 G#3 C4 Eb4] [G3 Bb3 D4 F4] [A3 C4 E4]"
    assert song(a) == f":40 {words}"
    assert a.sounds().startswith("S1 voice 1: 4 chords\n  wave   41* 40*2\n")
    assert "arp    2" in a.sounds() and "pitch" not in a.sounds()
    assert "v1 @S1 [G#3 C4 Eb4 G4]:40 ~[G3 Bb3 D4 F4]:40 gate 78" in a.part(0, 10).notes()


def test_a_chord_that_goes_round_once() -> None:
    # known from the long note, so that both have the same sound
    a = voice_1(loop(ABMAJ7, 40), loop(GM7, 40), *[loop([57, 61, 64, 68], 10)] * 3)
    assert transcript_check.check(a)["wrong"] == []
    assert "[A3 C#4 E4 G#4]" in a.music() and "5 chords" in a.sounds()


def test_a_hihat_in_a_chord() -> None:
    notes = [loop(x, 56) for x in (ABMAJ7, GM7, [53, 56, 60, 63], [57, 60, 64])]
    for x in notes:
        x[1::14] = [(0x81, 90)] * 4
    a = voice_1(*notes)
    assert transcript_check.check(a)["drums"] == 16 and transcript_check.check(a)["wrong"] == []
    noise = registers.frequency(90)
    assert f"  noise  81 ={noise:04x}, one tick in 14, from tick 1\n" in a.sounds()
    assert "4 chords" in a.sounds() and "wave   41* 40*2" in a.sounds()
    assert "voice 1 also has a drum: ticks of noise go through S1" in a.overview()


def test_fast_loops_that_are_no_chords() -> None:
    trill = [loop([60, 62], 24), loop([62, 64], 24)]
    octaves = [loop([60, 72, 84], 24), loop([62, 74, 86], 24)]
    drum = [loop([82, 91], 8, rate=1)] * 6
    wobble = [loop([34, 35, 36, 37, 36, 35], 24, rate=1)] * 2
    slide = [[(0x41, 74 if i % 2 else 74 + i * 0.25) for i in range(40)]] * 2
    for notes in (trill, octaves, drum, wobble, slide):
        a = voice_1(*notes, *notes)
        assert transcript_check.check(a)["wrong"] == []
        assert "chord" not in a.sounds() and "[" not in a.music().split("SONG")[1]


def test_one_hollow_shape_on_all_notes_is_a_sound() -> None:
    fourths = [loop([p, p + 5], 24, 1) for p in (60, 58, 60, 56, 53)]
    a = voice_1(*fourths)
    assert "[" not in a.music() and "arp" not in a.sounds()
    # with other shapes it is harmony
    a = voice_1(*fourths[:3], loop([60, 64], 24, 1), loop([57, 60], 24, 1))
    assert "[C4 F4]" in a.music() and transcript_check.check(a)["wrong"] == []


def test_a_loop_between_the_notes_is_no_chord() -> None:
    a = voice_1(
        *[[(0x41, p + (0, 3.5, 7)[i // 2 % 3]) for i in range(24)] for p in (60, 62, 65, 60)]
    )
    assert "arp" not in a.sounds()


def test_the_checker_sees_a_wrong_chord() -> None:
    a = voice_1(
        loop(ABMAJ7, 40) + loop(GM7, 40),
        loop([53, 56, 60, 63], 40),
        loop(GM7, 40),
        loop(ABMAJ7, 40),
    )

    class Wrong:
        dump, tick, clock, pauses, length = a.dump, a.tick, a.clock, a.pauses, a.length
        _sounds, sounds = a._sounds, a.sounds

        def __str__(self) -> str:
            return str(a).replace("[G3 Bb3 D4 F4]", "[G3 Bb3 D4 F#4]")

    assert len(transcript_check.check(Wrong())["wrong"]) == 2


SOUNDS = [  # as a transcript writes them
    "wave   81 41* 40*3\nadsr   09/a8* 00/00*3\npitch  =1f04 =0a00 =0500 +0*",
    "wave   09 81 41*4 40*\nadsr   08/f6* 0f/00*2\npitch  . =4100 +0*",
    "wave   41* 40*2\nadsr   0a/89* 0f/00*2\narp    2",
    "wave   41* 40*3\nadsr   0a/89* 00/00*3\npitch  +0 +12*2 +0*\narp    1 2 2",
    "wave   11* 10*2\nadsr   3a/d7* 00/00*2\nvib    10 0.2 after 12 rise 8",
    "wave   21* 20*3\nadsr   2a/c9* 00/00*3\nvib    8 =c after 9",
    "wave   (41 21)* 20*2\nadsr   1a/99*4 1a/59* 0f/01*2",
    "wave   41* 40\nadsr   0a/a9*\nwidth  800 +20*30 -10*",
    "wave   41* 40*2\nadsr   0a/a9* 00/00*2\nwidth  (400 600)*",
    "wave   41* 40*2\nadsr   0a/a9* 00/00*2\nwidth  7c0..900 +20 from 800 reset",
    "wave   41* 40*2\nadsr   0a/a9* 00/00*2\nwidth  b80 (-10 +0)x15 -10 (+0 +10)*",
    "wave   41* 40*2\nadsr   0a/a9* 00/00*2\nwidth  600..700 +10 from 600",
]


@pytest.mark.parametrize("lines", SOUNDS)
def test_a_sound_is_transcribed_as_it_was_written(lines: str) -> None:
    """The score and the transcript have one notation: a sound can be copied from one to the
    other."""
    head = "tempo 1\nbar 300\nsound x\n  " + lines.replace("\n", "\n  ").replace(" . ", " +0 ")
    notes = [
        f"{x}:{n}" for x, n in zip("CDEFGABCD", (60, 24, 40, 36, 48, 30, 40, 12, 10), strict=True)
    ]
    if "arp" in lines:
        notes = [f"[{x[0]}3 {'EFGABCD'['CDEFGAB'.index(x[0])]}4 {x[0]}5]{x[1:]}" for x in notes]
    else:
        notes = [f"{x[0]}4{x[1:]}" for x in notes]
    a = text_of(f"{head}\n| @x {' '.join(notes)} | . | .\n", "")
    got = str(a.sounds(1)).split("\n\n")[0].split("\n  ")[1:]
    plain = [" ".join(x.split()) for x in lines.split("\n")]
    default = [] if "width" in lines else ["width 800"] * ("41" in lines)
    assert [" ".join(x.split()) for x in got] == plain + default


MIXED = "C4:8 D4:4 E4:2 F4:1 G4:1 A4:3 C4:6 D4:12 E4:1 F4:2 G3:8 .:8 C4:4 D4:4 E4:8 F4:2 G4:2 C4:9"


@pytest.mark.parametrize(
    ("lines", "read"),
    [
        (
            "wave 41* adsr 2a/c9 pitch +12 +0* width 800",
            "wave 41* 40*3 adsr 2a/c9* 00/00*3 pitch +12 +0* width 800",
        ),
        ("wave 81 41 80* adsr 09/a8", "wave 81 41 80* 80*3 adsr 09/a8* 00/00*3"),
        ("wave 11*4 10* adsr 80/0b", "wave 11*4 10* 10*3 adsr 80/0b* 00/00*3"),
        (
            "wave (41*2 21*2)* adsr 09/a8 width 800",
            "wave (41*2 21*2)* 20*3 adsr 09/a8* 00/00*3 width 800",
        ),
        ("wave 81 20* 20*2 adsr 5c/ec*", "wave 81 20* adsr 5c/ec* hr 0"),
        (
            "wave 41* 40*4 adsr 2a/c9* 00/00*2 width 800",
            "wave 41* 40*4 adsr 2a/c9* 00/00*2 width 800",
        ),
        (
            "wave 41*2 21* adsr 09/a8 width 800 +20*20 -20*10 +0*",
            "wave 41*2 21* 20*3 adsr 09/a8* 00/00*3 width 800 +20*20 -20*10 +0*",
        ),
    ],
)
def test_short_notes_and_rests_are_the_same_sound(lines: str, read: str) -> None:
    a = music.transcribe(music.parse(f"tempo 3\nbar 85\nsound a {lines}\n| @a {MIXED} | . | .\n"))
    assert transcript_check.check(a)["wrong"] == []
    assert len(a._sounds) == 1
    assert "G3:24 .:24" in a.music() or "hr 0" in read  # the gate is off already
    assert " ".join(a.sounds(1).split("\n", 1)[1].split()) == read


def test_a_short_kick_has_its_own_name() -> None:
    kick = "sound k wave 81 41* adsr 09/a8 width 800 pitch =1f04 =0a00 =0500 +0*\n"
    a = text_of(kick + "| @k C2:1 C2:4 F2:1 E2:2 | . | .\n| G2:4 C2:1 F2:3 | . | .\n")
    assert len(a._sounds) == 1 and a.music().endswith("@S1 C2 C2:24 F2 E2:12 G2:24 C2 F2:18")


def as_score(a: music.Transcript) -> str:
    """A whole transcript as a score: its sounds copied, one row for each tick."""
    known = transcript_check.sounds(str(a.sounds(*(int(s.name[1:]) for s in a._sounds))))
    out = ["tempo 1", f"bar {len(a.states)}"]
    for name, about in known.items():
        out.append(f"sound {name}")
        out += [
            f"  {k} {x}"
            for k, x in about.items()
            if k not in ("late", "bend", "cutoff") and not re.fullmatch(r"\w+\.\.\w+", x)
        ]
    cells = []
    for voice, starts in zip(transcript_check.expand(str(a)), a.attacks, strict=True):
        words = [f".:{starts[0]}"] if starts and starts[0] else []
        for x in voice:
            if x.sound == ".":
                words.append(f".:{x.ticks}")
                continue
            tones = [registers.note_name(p) for p in x.chord or [x.pitch or 60]]
            note = f"[{' '.join(tones)}]" if x.chord else tones[0]
            words.append(f"{'' if x.how else f'@{x.sound} '}{x.how}{note}:{x.ticks}")
        left = len(a.states) - sum(int(x.rsplit(":", 1)[1]) for x in words)
        cells.append(" ".join([*words, f".:{left}"] if left else words))
    return "\n".join([*out, "| " + " | ".join(cells)])


@pytest.mark.parametrize("name", ["northern-water", "slow-waltz"])
def test_a_transcript_of_our_own_tune_plays_as_that_tune(name: str) -> None:
    """All but bends, which cannot be copied, and lengths that the text says to a tick or two."""
    a = music.transcribe(music.load(EXAMPLES / f"{name}.tune"))
    again = music.parse(as_score(a)).registers()[: len(a.states)]
    for o in (0, 7, 14):
        one, two = (x[:, o : o + 7].astype(int) for x in (again, a.states))
        assert ((one == two)[:, 4:].mean(axis=0) > 0.92).all()  # waveform and envelope
        pitch = [12 * np.log2((x[:, 0] + 256 * x[:, 1]).clip(1)) for x in (one, two)]
        heard = two[:, 4] & 1 > 0
        assert (np.abs(pitch[0] - pitch[1]) < 0.1)[heard].mean() > 0.87


def test_rare_sounds_have_one_line() -> None:
    usual = [[(0x41, 60 + i % 5)] * 12 for i in range(30)]
    rare = [(0x81, 80)] * 2 + [(0x41, 60)] * 10
    a = voice_1(*usual, rare)
    assert transcript_check.check(a)["wrong"] == []
    assert a.sounds().splitlines()[-1] == "S2 voice 1: 1 note, C4; as S1, other wave pitch"
    assert a.sounds(2).startswith("S2 voice 1: 1 note, C4\n  wave   81*2 41* 40*2\n  adsr   09/a8*")


def test_the_filter_of_a_sound_can_be_copied() -> None:
    """Also if its type changes, and if another sound of the voice has another filter."""
    lines = ["low res 8 cutoff 1c0 low+band 012 -4 +0*", "high res 8 cutoff 780 -90 +0*"]
    text = f"filter f {lines[0]}\nfilter g {lines[1]}\nsound a wave 41* adsr 09/a8 filter f\n"
    text += "sound b wave 21* adsr 09/a8 filter g\nsound c wave 11* adsr 09/a8\n"
    text += "| @a C2:4 @b C3:4 @a E2:4 @b E3:4 | . | @c C5:16\n" * 4
    a = music.transcribe(music.parse("tempo 6\nbar 16\n" + text))
    found = {x.strip() for x in a.sounds().splitlines() if x.startswith("  filter")}
    assert found == {f"filter {x}" for x in lines}


def test_a_filter_that_starts_in_the_second_tick_keeps_its_place() -> None:
    """The first tick has the filter of the note before, which is not always the same."""
    text = "filter f low res 8 cutoff 600 -90*4\nfilter g low res 8 cutoff 100\n"
    text += "sound a wave 41* adsr 09/a8 filter f\nsound b wave 21* adsr 09/a8 filter g\n"
    a = music.transcribe(music.parse("tempo 6\nbar 8\n" + text + "| @a C2:4 @b C3:4 | . | .\n" * 8))
    states = a.states
    starts = [x for x in a.attacks[0] if (states[x + 1, 4] & 0x40)]
    for i, x in enumerate(starts):  # as a player that writes the filter one tick later
        states[x + 1 : x + 12, 21:23] = states[x : x + 11, 21:23].copy()
        states[x, 22] = 0x10 + i
    assert "filter low res 8 cutoff 600 +0 -90*4 +0*" in a.sounds(voice=1)


def test_width_and_cutoff_only_where_they_can_be_copied() -> None:
    text = "sound p wave 41* adsr 09/a8 width 380..c80 +20\nsound q wave 41* adsr 0a/a8 filter f\n"
    text = "filter f low res a cutoff 600 /200:10\n" + text
    a = text_of(text + "| @p C3:4 E3:4 | @q C4:8 | .\n" * 16)
    assert re.search(r"width  38\w\.\.c\w\w \+20 from \w+\n", a.sounds(voice=1) + "\n")
    assert "cutoff 600 -67*4 -66*6 +0*" in a.sounds(voice=2) and "step" not in a.sounds()
    assert "cutoff jumps at the start of S2" in a.overview()


WAIT = "sound a wave 01 81 41* adsr 03/b4 width 800 pitch +0 =4e20 +0* wait sid"
WAITS = "| @a C3:8 E3:4 F3:4 | . | .\n" * 3


def test_a_player_that_writes_the_envelope_before_the_gate() -> None:
    """The ADSR delay of the SID then keeps each note silent at its start."""
    t = music.parse(f"tempo 3\nbar 16\n{WAIT}\n{WAITS}")
    assert t.check().late == []
    at = {note.row: ms for note, (_, ms, _) in zip(t.notes, check.waits(t.dump(), 0), strict=True)}
    assert all(30 < ms < 34 for row, ms in at.items() if row)
    assert "\n  wait   sid\n" in music.transcribe(t).sounds()
    # the same registers, but the gate comes first
    plain = music.parse(f"tempo 3\nbar 16\n{WAIT}\n{WAITS}".replace("wait sid", "wait 0"))
    assert (plain.registers() == t.registers()).all()
    assert "wait" not in music.transcribe(plain).sounds()
    with pytest.raises(ValueError, match="use `wait sid`"):
        music.parse(f"tempo 3\nbar 16\n{WAIT[:-3]}2\n{WAITS}")


def test_a_width_that_jumps_in_each_note() -> None:
    """In the first tick it can still be the one of the note before."""
    lines = "wave 41* adsr 09/a8 width 800*4 220 +10*30 +0*"
    t = music.parse(f"tempo 5\nbar 16\nsound a {lines}\n" + "| @a C3:8 E3:4 F3:4 | . | .\n" * 4)
    states = t.registers()
    for note in t.notes[1:]:
        at = t.at(note.row)
        states[at, 2:4] = states[at - 1, 2:4]
        states[at - 3 : at, 2:4] = states[at - 4, 2:4]
    a = music.transcribe(registers.to_dump(states), tick=registers.FRAME)
    assert "width  800 +0*3 220 +10*" in a.sounds()


def test_the_resonance_of_a_filter_moves() -> None:
    t = music.parse(
        "tempo 5\nbar 16\nfilter f low res 0*4 f* cutoff 780*2 6f0 440 low+band 01c*\n"
        "sound a wave 41* adsr 09/a8 filter f\n" + "| @a C3:8 E3:4 F3:4 | . | .\n" * 4
    )
    assert t.registers()[:6, 23].tolist() == [0x01] * 4 + [0xF1] * 2
    assert "filter low res 0*4 f* cutoff 780 " in music.transcribe(t).sounds()


def test_noise_that_follows_the_note_is_one_sound() -> None:
    text = "sound n wave 41 81 41* adsr 09/a8 pitch +0 +12 +0*\n"
    text += "sound d wave 81 41* adsr 0a/a8 pitch =2000 +0*\n"
    text += "| @n C4:2 E4:2 G4:2 A4:2 | @d C3:2 E3:2 G3:2 A3:2 | .\n"
    a = music.transcribe(music.parse("tempo 6\nbar 8\n" + text).dump(), tick=registers.FRAME)
    assert "pitch  +0 +12 +0*" in a.sounds(voice=1) and "others" not in a.sounds(voice=1)
    assert "pitch  =2000 +0*" in a.sounds(voice=2) and "others" not in a.sounds(voice=2)
    assert "4 notes, C4 to A4\n" in a.sounds(voice=1)


def test_late_slides_are_not_cut_off() -> None:
    text = SONG + "| @chord C4:12 /C5:4 | . | .\n| @bass C3:12 /C2:4 | . | .\n"
    a = music.transcribe(dump_of(text), tick=registers.FRAME)
    assert transcript_check.check(a)["wrong"] == []
    assert re.search(r"@S\d+ C3:\d+ /C2:\d+ gate", a.part(voice=1).notes())


def test_the_same_text_from_a_recording(tmp_path: Path) -> None:
    t = music.parse(SONG)
    t.export(tmp_path / "x.dump")
    known = music.transcribe(tmp_path / "x.dump")
    assert (known.title, known.tick, known.clock) == ("x", registers.FRAME, sound.PAL)
    # as VICE writes it: no header, a boot before the music, and the time of the call varies
    dump = [
        (5_000_123 + cycle + cycle // registers.FRAME % 3 * 40, reg, v)
        for cycle, reg, v in t.dump()
    ]
    before = [0, *(cycle for cycle, _, _ in dump)]
    lines = [f"{c - b} {reg} {v}\n" for b, (c, reg, v) in zip(before, dump, strict=False)]
    (tmp_path / "vice.dump").write_text("0 24 0\n" + "".join(lines))
    found = music.transcribe(tmp_path / "vice.dump")
    for name in ("sounds", "music"):
        assert getattr(found, name)() == getattr(known, name)()
    assert found.part().notes() == known.part().notes()


@pytest.mark.parametrize("kind", ["prg", "sid"])
def test_a_recording_from_vice(kind: str, tmp_path: Path) -> None:
    if not all(map(shutil.which, ("x64sc", "vsid", "cl65"))):
        pytest.skip("needs VICE and cl65")
    path = tmp_path / f"x.{kind}"
    t = music.parse(SONG).export(path)
    found = music.transcribe(path, 5, emulator="vsid" if kind == "sid" else "x64sc")
    assert found.tick == registers.FRAME
    # the first note can count as another sound, as the player starts in the middle of a tick
    ticks, expected = (np.diff(x.attacks[0][1:]).tolist() for x in (found, music.transcribe(t)))
    assert ticks[:6] == expected[:6] == [20] * 6
    assert transcript_check.check(found)["wrong"] == []


def test_the_caller_can_choose_the_emulator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not all(map(shutil.which, ("vsid", "cl65"))):
        pytest.skip("needs VICE and cl65")
    path = tmp_path / "x.sid"
    music.parse("title My Song\n" + SONG).export(path)
    a, b = (music.transcribe(path, 5, emulator=x) for x in ("py65", "vsid"))
    assert len(b.dump) != len(a.dump)  # it is another recording
    assert (a.title, a.chip, a.tick) == (b.title, b.chip, b.tick) == ("My Song", 6581, a.tick)
    assert [len(x) for x in a.attacks] == [len(x) for x in b.attacks]

    def refuse(*_: object) -> None:
        raise sound.UnsupportedSid("needs a whole C64")

    monkeypatch.setattr(sound, "run_sid", refuse)
    with pytest.raises(sound.UnsupportedSid, match="needs a whole C64"):
        music.transcribe(path, 5)  # never another emulator without asking


@pytest.mark.parametrize(
    ("source", "emulator", "message"),
    [
        ("x.prg", "py65", ".prg uses x64sc"),
        ("x.dump", "vsid", ".dump uses no emulator"),
        ([(0, 4, 17)], "vsid", "this source uses no emulator"),
        ("x.sid", "x64sc", ".sid uses py65 or vsid"),
    ],
)
def test_an_emulator_that_does_not_fit(source: Any, emulator: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        music.transcribe(source, emulator=emulator)


@pytest.mark.parametrize("tick", [19656, 9828, 4914, 17095])
def test_the_speed_of_the_player_is_found(tick: int) -> None:
    dump = registers.to_dump(music.parse(SONG).registers(), tick)
    assert transcript._speed(dump)[0] == tick
    assert np.diff(music.transcribe(dump).attacks[0]).tolist() == [20] * 7


@pytest.mark.parametrize("calls", [2, 3])
def test_a_player_called_several_times_in_an_ntsc_frame(calls: int) -> None:
    dump = [
        (frame * sound.NTSC_FRAME + call * sound.NTSC_FRAME // calls + 50, 4, 33)
        for frame in range(10_800)  # 3 minutes: the calls do not take whole cycles
        for call in range(calls)
    ]
    assert transcript._speed(dump)[0] == pytest.approx(sound.NTSC_FRAME / calls)


def test_a_log_without_notes() -> None:
    with pytest.raises(ValueError, match="no note"):
        music.transcribe([(i * 100, 24, i % 16) for i in range(1000)])


def test_a_note_that_differs_from_the_fixed_pitch_is_shown() -> None:
    text = "sound a wave 81 41* adsr 09/a8 pitch =3000 =2000 +0*\n"
    text += "sound b = a pitch =3000 =0800 +0*\n"
    text += "| @a C2:4 G2:4 D2:4 A2:4 | . | .\n| @b E2:9 @a C2:7 | . | .\n"
    a = text_of(text, "tempo 5\nbar 16\n")
    # the register if notes of different pitch share it, and it is another sound for the odd one
    assert "pitch  =3000 =2000 +0*" in a.sounds() and "pitch  =3000 =0800 +0*" in a.sounds()


def test_a_log_with_other_comments_and_a_given_tick(tmp_path: Path) -> None:
    path = tmp_path / "x.dump"
    music.parse(SONG).export(path)
    writes = [line for line in path.read_text().splitlines() if line[0] != "#"]
    path.write_text("# my recording\n" + "\n".join(writes))
    assert music.transcribe(path).tick == registers.FRAME
    assert music.transcribe(path, tick=9828).tick == 9828


def test_a_log_without_a_steady_player_needs_a_tick() -> None:
    dump = [(i * 1777, i % 21, i % 256) for i in range(3000)]
    with pytest.raises(ValueError, match="give `tick`"):
        music.transcribe(dump)


def test_header(tmp_path: Path) -> None:
    path = tmp_path / "x.dump"
    sound.save_dump(path, [(0, 24, 15), (9, 4, 33)], 9828, sound.NTSC, "Mé\n1 2 3")
    assert sound.dump_header(path) == {"title": "Mé1 2 3", "tick": "9828", "clock": str(sound.NTSC)}
    assert sound.read_dump(path, 0) == [(0, 24, 15), (9, 4, 33)]


def test_one_format_to_another(tmp_path: Path) -> None:
    t = music.parse(SONG).export(tmp_path / "x.tune", tmp_path / "x.dump")
    known = music.transcribe(t)
    assert str(known).count(
        "\n\nSOUNDS\n\nS1 voice 1: "
    ) == 1 and "\n\nPATTERNS\n\nP1 [80] = " in str(known)
    for name in ("x.tune", "x.dump"):
        found = music.transcribe(tmp_path / name).export(tmp_path / "y.dump", tmp_path / "y.txt")
        assert found.dump == known.dump and found.music() == known.music()
        assert (tmp_path / "y.txt").read_text() == f"{found}\n"
        assert music.transcribe(tmp_path / "y.dump").dump == known.dump
    with pytest.raises(ValueError, match="use .txt"):
        known.export(tmp_path / "x.sid")
    with pytest.raises(ValueError, match="use .sid"):
        music.transcribe(tmp_path / "x.wav")


def test_only_some_seconds() -> None:
    assert len(music.transcribe(music.parse(SONG), 1).states) == pytest.approx(50, abs=2)


def test_a_long_tune_is_short_to_read() -> None:
    a = music.transcribe(music.load(EXAMPLES / "northern-water.tune").dump(), tick=registers.FRAME)
    assert len(repr(a)) < 1500
    assert len(a.music()) < 8000


def test_titles_and_volume(tmp_path: Path) -> None:
    text = "title My song\n" + SONG
    assert music.transcribe(music.parse(text)).title == "My song"
    music.parse(text).export(tmp_path / "x.dump")
    assert music.transcribe(tmp_path / "x.dump").title == "My song"
    if shutil.which("cl65"):
        music.parse(text).export(tmp_path / "x.sid")
        assert music.transcribe(tmp_path / "x.sid", 5).title == "My song"
    assert "\nvolume f\n" in music.transcribe(dump_of()).overview()
    assert re.search(r"\nvolume f, \d+: a$", text_of(INS + "v15 | @a C4:1 D4:3 E4:4 | . | .\n"
                     "v10 | F4:8 | . | .\n").overview())  # fmt: skip
