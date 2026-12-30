"""Needs numpy: uv run --all-extras pytest"""

import re
import shutil
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from peek6510 import music, sound  # noqa: E402
from peek6510.music import registers, transcript  # noqa: E402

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


def test_a_song_as_text() -> None:
    a = music.transcribe(dump_of(), tick=registers.FRAME)
    assert [(x.row, x.start, x.size) for x in a.tempos] == [(0, 0, 5)]
    assert "2 bars of 16 rows, 19656 cycles per tick" in a.overview()
    assert "tempo" not in a.overview()
    assert a.music(1).splitlines()[1] == "tempo 5  # a bar is 1.6 s"
    assert "voice 3: no notes" in a.overview()
    assert re.search(r"voice 1: 8 notes; .*filtered \d+%", a.overview())
    names = {
        x[1]: x[0] for x in re.findall(r"(S\d) voice 1: 4 notes.*?\n  wave   (\S+)", a.sounds())
    }
    kick, bass = names["81"], names["21*18"]
    bars = a.music(1).splitlines()[1:]
    assert bars[1] == f"1: :4 @{kick} C2 @{bass} C2 @{kick} G2 @{bass} G2"
    assert bars[2] == "2: = bar 1 +2"
    assert "voice 2" in a.music() and "voice 2" not in a.music(1)
    assert "pitch  (+0 +4 +7)x" in a.sounds(2)
    # a fixed frequency is told from a note by comparing notes of different pitch
    assert "pitch  =2000 =0800 +0*18" in a.sounds(1)
    assert "cutoff 600 " in a.sounds(1) and "filter low res a" in a.sounds(1)
    second = a.notes(2, 2).splitlines()
    assert len(second) == 5 and second[0].startswith(f"2.0 v1 D2/{kick} rows 4 gate 18 | 81 41 | ")


def beat(bar: int) -> str:
    """Voice 2 in short notes, from which the length of a row is found."""
    return ":1 @a C4 D4 E4 F4 G4 A4 B4 C5" if bar % 2 else ":1 @a C5 B4 A4 G4 F4 E4 D4 C4"


def bars_of(text: str) -> list[str]:
    """Voice 1 of a transcript, without the names of its sounds."""
    head = "tempo 6\nbar 8\nins a saw adsr 09 a8\nins s pulse 800 adsr 09 a8 gateoff 6\n"
    shown = music.transcribe(music.parse(head + text).dump(), bar=8, tick=registers.FRAME).music(1)
    return [re.sub(r"@S\d+ ", "", line) for line in shown.splitlines()[2:]]


def test_rests_and_notes_over_a_bar_line() -> None:
    bars = [".", ":3 .:2 C4 E4", ">", ">:2 F4:6", ".", ".:3 G4:1 A4:4"]
    score = "".join(
        f"| {x.replace('C4', '@a C4').replace('F4', '@s F4')} | {beat(i)} | .\n"
        for i, x in enumerate(bars)
    )
    # what is written is what comes back
    assert bars_of(score) == [f"{i}: {x}" for i, x in enumerate(bars, 1)]


def test_repeated_bars_are_one_line() -> None:
    a, b, c = (f"| @a {x} | {beat(0)} | .\n" for x in ("C4:4 E4:4", "G4:8", "D4:4 F#4:4"))
    assert bars_of((a + b) * 3) == ["1: :4 C4 E4", "2: G4:8", "3-6: = bars 1-2 x2"]
    assert bars_of(b * 4) == ["1: G4:8", "2-4: = bar 1 x3"]
    assert bars_of(a + b + c + b) == ["1: :4 C4 E4", "2: G4:8", "3: = bar 1 +2", "4: = bar 2"]
    up = b.replace("G4:8", "A4:8")
    assert bars_of(a + b + c + up)[2:] == ["3-4: = bars 1-2 +2"]
    # each step up is a copy of the first bar, not of the copy before
    steps = "".join(b.replace("G4:8", f"{x}:8") for x in ("C4", "D4", "F#4"))
    assert bars_of(steps) == ["1: C4:8", "2: = bar 1 +2", "3: = bar 1 +6"]


def test_noise_that_follows_the_note_is_one_sound() -> None:
    text = "ins n pulse 800 adsr 09 a8 wave 41 81 41 pitch +0 +12 +0\n"
    text += "ins d pulse 800 adsr 0a a8 wave 81 41 pitch =2000 +0\n"
    text += "| @n C4:2 E4:2 G4:2 A4:2 | @d C3:2 E3:2 G3:2 A3:2 | .\n"
    a = music.transcribe(music.parse("tempo 6\nbar 8\n" + text).dump(), tick=registers.FRAME)
    assert "pitch  +0 +12 +0*" in a.sounds(1) and "others" not in a.sounds(1)
    assert "pitch  =2000 +0*" in a.sounds(2) and "others" not in a.sounds(2)
    assert "4 notes, C4 to A4; shown: " in a.sounds(1)


GROOVE = "| @a C3:4 G3:2 C3:1 C3:1 E3:4 G3:3 E3:1 | @s C4:8 E4:8 | .\n"


@pytest.mark.parametrize("tempos", [(6, 4), (4, 5), (6, 7, 5), (8, 6)])
def test_a_change_of_tempo(tempos: tuple[int, ...]) -> None:
    head = "bar 16\nins a pulse 800 adsr 00 a8 gateoff 3\nins s saw adsr 09 a8\n"
    first, *more = tempos
    text = f"tempo {first}\n{head}{GROOVE * 8}"
    text += "".join(f"tempo {x}\n{GROOVE * 8}" for x in more)
    a = music.transcribe(music.parse(text).dump(), tick=registers.FRAME)
    assert [(x.row, x.size) for x in a.tempos] == [(128 * i, x) for i, x in enumerate(tempos)]
    # each tempo stands before its bar, and the bars are the same at any speed
    found = re.sub(r"@S\d+ ", "", a.music(2)).splitlines()[1:]
    assert found[:3] == [found[0], "1: :8 C4 E4", "2-8: = bar 1 x7"]
    assert found[0].startswith(f"tempo {first}  # a bar is ")
    assert found[3].startswith(
        f"tempo {more[0]}  # at {128 * first * registers.FRAME / sound.PAL:.1f} s"
    )
    assert found[4] == "9-16: = bars 1-8"
    assert len(found) == 3 + 2 * len(more)


def test_late_slides_are_not_cut_off() -> None:
    text = SONG + "| @chord C4:12 //C5:4 | . | .\n| @bass C3:12 //C2:4 | . | .\n"
    line = music.transcribe(dump_of(text), tick=registers.FRAME).notes(4, 4, 1)
    assert re.search(r"\| \+0\*\d+ .* -1[12]\S*( |$)", line)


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
    notes, expected = (re.sub(r"@S\d ", "", x.music(1)) for x in (found, music.transcribe(t)))
    assert notes.splitlines()[2] == expected.splitlines()[2]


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
    assert [len(x) for x in a.hits] == [len(x) for x in b.hits]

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
    assert music.transcribe(dump).tempos[0].size == 5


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
    shown = music.transcribe(
        music.parse("tempo 5\nbar 16\n" + text).dump(), tick=registers.FRAME
    ).sounds()
    assert "pitch  =3000 =2000" in shown or "others: =3000 =2000" in shown
    assert "=0800" not in shown and re.search(r"=3000 [+-]\d+(\.\d)? \+0", shown)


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
    ) == 1 and "\n\nMUSIC\n\nvoice 1\ntempo 5 " in str(known)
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
    a = music.transcribe(
        music.load(EXAMPLES / "northern-water.tune").dump(), tick=registers.FRAME, bar=48
    )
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
    assert re.search(r"highest volume in each bar: 1\d", music.transcribe(dump_of()).overview())
