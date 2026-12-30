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
    assert a.grid == (5, 0, 1)
    assert "2 bars of 16 rows, 5 ticks per row" in a.overview()
    assert re.search(r"voice 1: 8 notes; .*filtered \d+%", a.overview())
    names = {
        x[1]: x[0] for x in re.findall(r"(S\d) voice 1: 4 notes.*?\n  wave   (\S+)", a.sounds())
    }
    kick, bass = names["81"], names["21*18"]
    bars = a.music(1).splitlines()
    assert bars[1] == f"1: 0:C2/{kick} 4:C2/{bass} 8:G2/{kick} 12:G2/{bass}"
    assert bars[2] == "2: = bar 1 +2"
    assert "voice 2" in a.music() and "voice 2" not in a.music(1)
    assert "pitch  (+0 +4 +7)x" in a.sounds(2)
    # a fixed frequency is told from a note by comparing notes of different pitch
    assert "pitch  =2000 =0800 +0*18" in a.sounds(1)
    assert "cutoff 600 " in a.sounds(1) and "filter low res a" in a.sounds(1)
    second = a.notes(2, 2).splitlines()
    assert len(second) == 5 and second[0].startswith(f"2.0 v1 D2/{kick} rows 4 gate 18 | 81 41 | ")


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
def test_a_recording_from_vice(kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not all(map(shutil.which, ("x64sc", "vsid", "cl65"))):
        pytest.skip("needs VICE and cl65")
    path = tmp_path / f"x.{kind}"
    t = music.parse(SONG).export(path)

    def refuse(*_: object) -> None:
        raise sound.UnsupportedSid

    monkeypatch.setattr(sound, "run_sid", refuse)
    found = music.transcribe(path, 5)
    assert found.tick == registers.FRAME
    # the first note can count as another sound, as the player starts in the middle of a tick
    notes, expected = (re.sub(r"/S\d", "", x.music(1)) for x in (found, music.transcribe(t)))
    assert notes.splitlines()[1] == expected.splitlines()[1]


def test_the_caller_can_choose_the_emulator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not all(map(shutil.which, ("vsid", "cl65"))):
        pytest.skip("needs VICE and cl65")
    path = tmp_path / "x.sid"
    music.parse("# My Song\n" + SONG).export(path)
    a, b = (music.transcribe(path, 5, emulator=x) for x in ("py65", "vice"))
    assert len(b.dump) != len(a.dump)  # it is another recording
    assert (a.title, a.chip, a.tick) == (b.title, b.chip, b.tick) == ("My Song", 6581, a.tick)
    assert [len(x) for x in a.hits] == [len(x) for x in b.hits]

    def refuse(*_: object) -> None:
        raise sound.UnsupportedSid("needs a whole C64")

    monkeypatch.setattr(sound, "run_sid", refuse)
    with pytest.raises(sound.UnsupportedSid):  # no other emulator than the one asked for
        music.transcribe(path, 5, emulator="py65")


@pytest.mark.parametrize(
    ("source", "emulator", "message"),
    [
        ("x.prg", "py65", "py65 plays only .sid"),
        ("x.dump", "vice", "need an emulator"),
        ([(0, 4, 17)], "vice", "need an emulator"),
        ("x.sid", "vsid", 'use "py65" or "vice"'),
    ],
)
def test_an_emulator_that_does_not_fit(source: Any, emulator: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        music.transcribe(source, emulator=emulator)


@pytest.mark.parametrize("tick", [19656, 9828, 4914, 17095])
def test_the_speed_of_the_player_is_found(tick: int) -> None:
    dump = registers.to_dump(music.parse(SONG).registers(), tick)
    assert transcript._speed(dump)[0] == tick
    assert music.transcribe(dump).grid[0] == 5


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
    ) == 1 and "\n\nMUSIC\n\nvoice 1\n1: " in str(known)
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
