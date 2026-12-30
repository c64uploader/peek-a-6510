"""Needs numpy: uv run --all-extras pytest"""

import re
import shutil
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

from peek6510 import song, sound, tune  # noqa: E402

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


def log_of(text: str = SONG) -> sound.Log:
    return tune.parse(text).log()


def test_fold() -> None:
    assert song.fold(["a"] * 3 + ["b"]) == "a*3 b"
    assert song.fold(["a", "b", "b"] * 3 + ["c"]) == "(a b*2)x3 c"
    assert song.fold([str(i) for i in range(99)], 3) == "0 1 2 ... 95 96 97 98"


def test_a_song_as_text() -> None:
    a = song.load(log_of(), tick=tune.FRAME)
    assert a.grid == (5, 0, 1)
    assert "2 bars of 16 rows, 5 ticks per row" in a.overview()
    assert re.search(r"voice 1: 8 notes; .*filtered \d+%", a.overview())
    names = {
        x[1]: x[0] for x in re.findall(r"(S\d) voice 1: 4 notes.*?\n  wave   (\S+)", a.sounds())
    }
    kick, bass = names["81"], names["21*18"]
    music = a.music(1).splitlines()
    assert music[1] == f"1: 0:C2/{kick} 4:C2/{bass} 8:G2/{kick} 12:G2/{bass}"
    assert music[2] == "2: = bar 1 +2"
    assert "voice 2" in a.music() and "voice 2" not in a.music(1)
    assert "pitch  (+0 +4 +7)x" in a.sounds(2)
    # a fixed frequency is told from a note by comparing notes of different pitch
    assert "pitch  =2000 =0800 +0*18" in a.sounds(1)
    assert "cutoff 600 " in a.sounds(1) and "filter low res a" in a.sounds(1)
    second = a.notes(2, 2).splitlines()
    assert len(second) == 5 and second[0].startswith(f"2.0 v1 D2/{kick} rows 4 gate 18 | 81 41 | ")


def test_late_slides_are_not_cut_off() -> None:
    text = SONG + "| @chord C4:12 //C5:4 | . | .\n| @bass C3:12 //C2:4 | . | .\n"
    line = song.load(log_of(text), tick=tune.FRAME).notes(4, 4, 1)
    assert re.search(r"\| \+0\*\d+ .* -1[12]\S*( |$)", line)


def test_the_same_text_from_a_recording(tmp_path: Path) -> None:
    t = tune.parse(SONG)
    t.save(tmp_path / "x.sidlog")
    known = song.load(tmp_path / "x.sidlog")
    assert (known.title, known.tick, known.clock) == ("x", tune.FRAME, sound.PAL)
    # as VICE writes it: no header, a boot before the music, and the time of the call varies
    log = [(5_000_123 + cycle + cycle // tune.FRAME % 3 * 40, reg, v) for cycle, reg, v in t.log()]
    before = [0, *(cycle for cycle, _, _ in log)]
    lines = [f"{c - b} {reg} {v}\n" for b, (c, reg, v) in zip(before, log, strict=False)]
    (tmp_path / "vice.sidlog").write_text("0 24 0\n" + "".join(lines))
    found = song.load(tmp_path / "vice.sidlog")
    for name in ("sounds", "music", "notes"):
        assert getattr(found, name)() == getattr(known, name)()


@pytest.mark.parametrize("kind", ["prg", "sid"])
def test_a_recording_from_vice(kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not all(map(shutil.which, ("x64sc", "vsid", "cl65"))):
        pytest.skip("needs VICE and cl65")
    path = tmp_path / f"x.{kind}"
    t = tune.parse(SONG).save(path)

    def refuse(*_: object) -> None:
        raise sound.UnsupportedSid

    monkeypatch.setattr(sound, "run_sid", refuse)
    found = song.load(path, 5)
    assert found.tick == tune.FRAME
    # the first note can count as another sound, as the player starts in the middle of a tick
    notes, expected = (re.sub(r"/S\d", "", x.music(1)) for x in (found, song.load(t)))
    assert notes.splitlines()[1] == expected.splitlines()[1]


@pytest.mark.parametrize("tick", [19656, 9828, 4914, 17095])
def test_the_speed_of_the_player_is_found(tick: int) -> None:
    log = tune.to_log(tune.parse(SONG).registers(), tick)
    assert song._speed(log)[0] == tick
    assert song.load(log).grid[0] == 5


@pytest.mark.parametrize("calls", [2, 3])
def test_a_player_called_several_times_in_an_ntsc_frame(calls: int) -> None:
    log = [
        (frame * sound.NTSC_FRAME + call * sound.NTSC_FRAME // calls + 50, 4, 33)
        for frame in range(10_800)  # 3 minutes: the calls do not take whole cycles
        for call in range(calls)
    ]
    assert song._speed(log)[0] == pytest.approx(sound.NTSC_FRAME / calls)


def test_a_log_without_notes() -> None:
    with pytest.raises(ValueError, match="no note"):
        song.load([(i * 100, 24, i % 16) for i in range(1000)])


def test_a_note_that_differs_from_the_fixed_pitch_is_shown() -> None:
    text = "ins a pulse 800 adsr 09 a8 wave 81 41 pitch =3000 =2000 +0\n"
    text += "ins b = a pitch =3000 =0800 +0\n"
    text += "| @a C2:4 G2:4 D2:4 A2:4 | . | .\n| @b E2:9 @a C2:7 | . | .\n"
    shown = song.load(tune.parse("tempo 5\nbar 16\n" + text).log(), tick=tune.FRAME).sounds()
    assert "pitch  =3000 =2000" in shown or "others: =3000 =2000" in shown
    assert "=0800" not in shown and re.search(r"=3000 [+-]\d+(\.\d)? \+0", shown)


def test_a_log_with_other_comments_and_a_given_tick(tmp_path: Path) -> None:
    path = tmp_path / "x.sidlog"
    tune.parse(SONG).save(path)
    writes = [line for line in path.read_text().splitlines() if line[0] != "#"]
    path.write_text("# my recording\n" + "\n".join(writes))
    assert song.load(path).tick == tune.FRAME
    assert song.load(path, tick=9828).tick == 9828


def test_a_log_without_a_steady_player_needs_a_tick() -> None:
    log = [(i * 1777, i % 21, i % 256) for i in range(3000)]
    with pytest.raises(ValueError, match="give `tick`"):
        song.load(log)


def test_header(tmp_path: Path) -> None:
    path = tmp_path / "x.sidlog"
    sound.save_log(path, [(0, 24, 15), (9, 4, 33)], 9828, sound.NTSC, "Mé\n1 2 3")
    assert sound.log_header(path) == {"title": "Mé1 2 3", "tick": "9828", "clock": str(sound.NTSC)}
    assert sound.read_log(path, 0) == [(0, 24, 15), (9, 4, 33)]


def test_one_format_to_another(tmp_path: Path) -> None:
    t = tune.parse(SONG).save(tmp_path / "x.tune", tmp_path / "x.sidlog")
    known = song.load(t)
    assert str(known).count(
        "\n\nSOUNDS\n\nS1 voice 1: "
    ) == 1 and "\n\nMUSIC\n\nvoice 1\n1: " in str(known)
    for name in ("x.tune", "x.sidlog"):
        found = song.load(tmp_path / name).save(tmp_path / "y.sidlog", tmp_path / "y.txt")
        assert found.log == known.log and found.music() == known.music()
        assert (tmp_path / "y.txt").read_text() == f"{found}\n"
        assert song.load(tmp_path / "y.sidlog").log == known.log
    with pytest.raises(ValueError, match="use .txt"):
        known.save(tmp_path / "x.sid")
    with pytest.raises(ValueError, match="use .sid"):
        song.load(tmp_path / "x.wav")


def test_only_some_seconds() -> None:
    assert len(song.load(tune.parse(SONG), 1).states) == pytest.approx(50, abs=2)


def test_a_long_tune_is_short_to_read() -> None:
    a = song.load(tune.load(EXAMPLES / "northern-water.tune").log(), tick=tune.FRAME, bar=48)
    assert len(repr(a)) < 1500
    assert len(a.music()) < 8000


def test_titles_and_volume(tmp_path: Path) -> None:
    text = "# My song\n" + SONG
    assert song.load(tune.parse(text)).title == "My song"
    tune.parse(text).save(tmp_path / "x.sidlog")
    assert song.load(tmp_path / "x.sidlog").title == "My song"
    if shutil.which("cl65"):
        tune.parse(text).save(tmp_path / "x.sid")
        assert song.load(tmp_path / "x.sid", 5).title == "My song"
    assert re.search(r"highest volume in each bar: 1\d", song.load(log_of()).overview())
