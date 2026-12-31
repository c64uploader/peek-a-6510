"""Needs numpy: uv run --all-extras pytest"""

import re
import shutil
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")

import transcript_check  # noqa: E402
from peek6510 import music, sound  # noqa: E402
from peek6510.music import patterns, registers, transcript  # noqa: E402

EXAMPLES = Path(__file__).parent.parent / "skills/peek-a-6510/examples/tunes"
SONG = """tempo 5
bar 16
hr 2
filter pluck low 600 /200:10 res a
ins bass saw adsr 09 a8 filter pluck
ins kick pulse 800 adsr 09 a8 wave 81 41 pitch =2000 =0800 +0
ins chord pulse 800 adsr 0a a8 pitch loop +0 +4 +7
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
    a = music.transcribe(music.parse(head + score).dump(), tick=registers.FRAME)
    assert transcript_check.check(a)["wrong"] == []  # the text is the registers
    return a


INS = "ins a saw adsr 09 a8\nins s pulse 800 adsr 0a a8\n"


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
    kick, bass = re.findall(r"S\d voice 1: 4 notes, C2 to A2\n(?:  .*\n?)+", a.sounds(1))
    assert "  wave   81 41* 40*2\n" in kick and "  wave   21* 20*2\n" in bass
    # a fixed frequency is told from a note by comparing notes of different pitch
    assert "pitch  =2000 =0800 +0*" in kick and "pitch" not in bass
    assert "cutoff 600 (-67 -66)x2 " in bass and "filter low res a" in a.overview()
    assert "pitch  (+0 +4 +7)*" in a.sounds(2)
    second = a.notes(80, 159).splitlines()
    assert len(second) == 5 and re.match(r"80 v1 @S\d D2:20 gate 18 \| 81 41$", second[0])


def test_rests() -> None:
    a = text_of(INS + "| @a C4:2 E4:2 .:4 | . | .\n| G4:4 .:4 | . | .\n| A4:4 G4:4 | . | .\n")
    assert song(a).startswith(":24 0: C4:12 E4:12 . G4 . A4 G4:")


def test_new_pitches_without_an_attack() -> None:
    a = text_of(INS + "| @a C3:4 ~E3:4 | . | .\n| C3:4 //G3:4 | . | .\n| @s C3:4 F3:4 | . | .\n")
    assert song(a).startswith(":24 0: C3 >E3 C3:27 /G3:21 C3 F3:")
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
        "ins arp pulse 800 adsr 09 a8 hr 0 pitch loop +0:2 +4:1 +7:1\nins pad tri adsr 09 a8 hr 0\n"
        + "| @arp C4:16 | @pad C3:16 | @pad C2:16\n| E4:8 G4:8 | C3:16 | G2:16\n" * 4,
        "tempo 4\nbar 16\n",
    )
    assert not a.pauses and a.attacks[0][:3] == [0, 64, 96]
    assert "pitch  (+0*2 +4 +7)*" in a.sounds()


def test_the_checker_sees_a_wrong_semitone() -> None:
    a = text_of(SONG, "")

    class Shifted:
        dump, tick, clock, pauses = a.dump, a.tick, a.clock, a.pauses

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
    line = [60 + (0, 4, 7)[f % 3] for f in range(now)]  # not from the start of each note
    line += [60 + 0.4 * np.sin(2 * np.pi * f / 8) for f in range(40)]
    q = np.array([registers.frequency(x) for x in line])
    states[:, 0], states[:, 1] = q & 255, q >> 8
    a = music.transcribe(registers.to_dump(states), tick=registers.FRAME)
    assert transcript_check.check(a)["wrong"] == []
    assert "6 notes, C4" in a.sounds() and "pitch  (+0 +4 +7)* from any place" in a.sounds()
    assert "bend   up to 0.4 semitones, from tick 1, usually 8 ticks up and down" in a.sounds()


def test_noise_that_follows_the_note_is_one_sound() -> None:
    text = "ins n pulse 800 adsr 09 a8 wave 41 81 41 pitch +0 +12 +0\n"
    text += "ins d pulse 800 adsr 0a a8 wave 81 41 pitch =2000 +0\n"
    text += "| @n C4:2 E4:2 G4:2 A4:2 | @d C3:2 E3:2 G3:2 A3:2 | .\n"
    a = music.transcribe(music.parse("tempo 6\nbar 8\n" + text).dump(), tick=registers.FRAME)
    assert "pitch  +0 +12 +0*" in a.sounds(1) and "others" not in a.sounds(1)
    assert "pitch  =2000 +0*" in a.sounds(2) and "others" not in a.sounds(2)
    assert "4 notes, C4 to A4\n" in a.sounds(1)


def test_late_slides_are_not_cut_off() -> None:
    text = SONG + "| @chord C4:12 //C5:4 | . | .\n| @bass C3:12 //C2:4 | . | .\n"
    a = music.transcribe(dump_of(text), tick=registers.FRAME)
    assert transcript_check.check(a)["wrong"] == []
    assert re.search(r"@S\d+ C3:\d+ /C2:\d+ gate", a.notes(240, voice=1))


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
    for name in ("sounds", "music", "notes"):
        assert getattr(found, name)() == getattr(known, name)()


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
    music.parse("# My Song\n" + SONG).export(path)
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
    text = "ins a pulse 800 adsr 09 a8 wave 81 41 pitch =3000 =2000 +0\n"
    text += "ins b = a pitch =3000 =0800 +0\n"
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
    text = "# My song\n" + SONG
    assert music.transcribe(music.parse(text)).title == "My song"
    music.parse(text).export(tmp_path / "x.dump")
    assert music.transcribe(tmp_path / "x.dump").title == "My song"
    if shutil.which("cl65"):
        music.parse(text).export(tmp_path / "x.sid")
        assert music.transcribe(tmp_path / "x.sid", 5).title == "My song"
    assert "\nvolume f\n" in music.transcribe(dump_of()).overview()
    assert re.search(r"\nvolume f, \d+: a$", text_of(INS + "v15 | @a C4:1 D4:3 E4:4 | . | .\n"
                     "v10 | F4:8 | . | .\n").overview())  # fmt: skip
