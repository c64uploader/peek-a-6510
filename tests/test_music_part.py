"""Needs numpy and pyresidfp: uv run --all-extras pytest"""

import re
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyresidfp")

from peek6510 import music  # noqa: E402
from peek6510.music import part  # noqa: E402

SONG = """title Known Values
tempo 6
bar 16
default hr 3
sound lead wave 41* adsr 09/a8 width 800 vib 8 0.25 after 12
sound plain wave 21* adsr 00/f0
sound swept wave 41* adsr 00/f0 width 400 +10*40
sound drop wave 11* adsr 00/f0 pitch +12 +10 +8 +6 +4 +2 +0*
filter close low res a cutoff 600 -20*20
sound bass wave 21* adsr 00/f0 filter close
A:
v15 | @lead C5:8 E5:8 | @plain C3:4 D3:4 E3:4 F3:4 | @bass C2:16
| @lead G5:16 | @swept C3:16 | @drop C3:16
"""


@pytest.fixture(scope="module")
def song() -> music.Transcript:
    return music.transcribe(music.parse(SONG))


def spot(p: part.Part) -> tuple[int, int, tuple[int, ...], str]:
    return p.first, p.last, p.voices, p.sound


@pytest.mark.parametrize(
    ("args", "named", "expected"),
    [
        ((), {}, (0, 192, (0, 1, 2), "")),
        ((24,), {}, (24, 25, (0, 1, 2), "")),
        ((24, 48), {"voice": 2}, (24, 48, (1,), "")),
        (("0:00.5",), {}, (25, 26, (0, 1, 2), "")),
        (("0:00.5", "0:01.0"), {"voice": 1}, (25, 50, (0,), "")),
        (("0:00.50", "0:00.51"), {}, (25, 26, (0, 1, 2), "")),
        ((), {"bars": 2}, (96, 192, (0, 1, 2), "")),
        ((), {"bars": (1, 2), "sound": "lead"}, (0, 192, (0, 1, 2), "lead")),
        (("0:00.00", "0:03.83"), {}, (0, 192, (0, 1, 2), "")),
        ((150, 999), {}, (150, 192, (0, 1, 2), "")),
    ],
)
def test_a_part_is_from_times_ticks_or_bars(
    song: music.Transcript, args: tuple, named: dict[str, Any], expected: tuple
) -> None:
    assert spot(song.part(*args, **named)) == expected


@pytest.mark.parametrize("first", range(0, 180, 7))
def test_the_times_that_it_prints_are_the_same_part(song: music.Transcript, first: int) -> None:
    p = song.part(first, first + 11)
    seconds, ticks, _ = str(p).split(" = ")
    assert ticks == f"ticks {p.first}-{p.last}"
    assert spot(song.part(*seconds.split("-"))) == spot(p)


@pytest.mark.parametrize(
    ("args", "named", "problem"),
    [
        ((), {"voice": 4}, "use 1, 2 or 3"),
        (("verse",), {}, 'use a time, "0:07.6", or a tick'),
        ((7.6,), {}, 'use a time, "0:07.6", or a tick'),
        ((48, 24), {}, "the song is 0:00.00-0:03"),
        (("0:02.0", "0:01.0"), {}, "the song is"),
        (("9:00.0",), {}, "the song is"),
        ((), {"bars": 3}, "the song has bars 1 to 2"),
        ((), {"bars": 0}, "the song has bars 1 to 2"),
        ((24,), {"bars": 1}, "not both"),
        ((), {"sound": "nope"}, "in the score, bass drop lead"),
    ],
)
def test_a_wrong_part_says_what_is_possible(
    song: music.Transcript, args: tuple, named: dict[str, Any], problem: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(problem)):
        song.part(*args, **named)


def test_only_a_score_has_bars(tmp_path: Path) -> None:
    music.parse(SONG).export(tmp_path / "x.dump")
    a = music.transcribe(tmp_path / "x.dump")
    assert "bar" not in str(a.part(24, 48))
    with pytest.raises(ValueError, match="only a tune of your own has bars"):
        a.part(bars=1)


def test_look_measures_what_the_score_says(song: music.Transcript) -> None:
    lead = str(song.part(bars=2, voice=1).look())
    period, depth, after = re.findall(r"vib (\d+) ([\d.]+) after (\d+)", lead)[0]
    assert (period, abs(float(depth) - 0.25) < 0.04) == ("8", True)
    assert abs(int(after) - 12) <= 2
    assert "@lead G5:96 | bar 2 row 0" in lead

    assert "width 4" in (swept := str(song.part(bars=2, voice=2).look()))
    assert "vib" not in swept and "glides" not in swept
    drop = str(song.part(bars=2, voice=3).look())
    assert "glides C4 > C3 in 6 ticks from 0, 87 before gate off, even" in drop
    assert "vib" not in drop
    bass = str(song.part(bars=1, voice=3).look())
    assert "filter low res a cutoff 600 > 380 in 20 ticks" in bass and "vib" not in bass
    assert "filter" not in str(song.part(bars=1, voice=2).look()).split("\n", 2)[2]


def test_a_tune_has_parts_itself(song: music.Transcript) -> None:
    t = music.parse(SONG)
    assert t.part(bars=2, sound="lead").look() == song.part(bars=2, sound="lead").look()
    changed = music.parse(SONG.replace("@lead G5:16", "@lead A5:16"))
    assert "A5:96" in changed.part(bars=2, sound="lead").notes()


def test_ticks_are_the_registers(song: music.Transcript) -> None:
    lines = str(song.part(96, 102, voice=3).ticks()).splitlines()
    assert len(lines) == 2 + 6
    assert lines[2].startswith("96 11 00/f0 C4 ")
    assert "only 80 of 192" in str(song.part(voice=1).ticks())


def test_two_sounds_side_by_side(song: music.Transcript) -> None:
    text = str(song.part(sound="lead").compare(song.part(sound="plain")))
    assert re.search(r"notes +3, of these 3 .* 4, of these 4 ", text)
    assert re.search(r"vibrato +in 3 of 3 long notes +in 0 of 4 long notes", text)
    assert re.search(r"speed +6\.3 Hz, 8 ticks +-", text)
    assert "speed" in str(song.part(sound="lead").summary())


def test_the_spectrum_has_the_overtones(song: music.Transcript) -> None:
    text = str(song.part(bars=2).spectrum())
    # a pulse of half the period has only odd ones, and a triangle has them much weaker
    lead = re.search(r"voice 1, overtones.*middle ([^;]*)", text)
    drop = re.search(r"voice 3, overtones.*middle ([^;]*)", text)
    assert lead and drop
    pulse, triangle = ([int(x) for x in m[1].split()] for m in (lead, drop))
    assert pulse[0] == triangle[0] == 0
    assert -13 < pulse[2] < -7 and pulse[1] < -20
    assert -23 < triangle[2] < -15


@pytest.mark.parametrize(("period", "depth"), [(5, 0.1), (8, 0.3), (12, 0.2), (20, 0.5)])
def test_wobble_finds_period_and_depth(period: int, depth: float) -> None:
    count = np.arange(60)
    line = np.where(count < 10, 0, depth * np.sin(2 * np.pi * (count - 10) / period))
    found = part.wobble(line, 0.03)
    assert found and abs(found.period - period) < 0.06 * period
    assert abs(found.depth - depth) < 0.15 * depth and abs(found.after - 10) <= 1
    assert part.wobble(np.zeros(60), 0.03) is None
    assert part.wobble(np.linspace(0, 3, 60), 0.03) is None


def swing(ticks: np.ndarray, period: int, depth: float) -> np.ndarray:
    return depth * np.sin(2 * np.pi * ticks / period)


N = np.arange(40.0)


@pytest.mark.parametrize(
    "line",
    [
        np.where(N < 6, 60 + 0.5 * N, 63),  # a glide
        np.where(N < 15, 60.0, 62.0),  # a step
        12 * np.exp(-N / 10),  # a fade
        np.where((N > 10) & (N < 20), 1.0, 0.0),  # up and back once
    ],
)
def test_what_does_not_swing_is_no_vibrato(line: np.ndarray) -> None:
    assert part.wobble(line, 0.03) is None


def test_a_vibrato_among_other_things() -> None:
    after_glide = part.wobble(np.where(N < 6, 60 + 0.5 * N, 63 + swing(N - 6, 8, 0.25)), 0.03)
    assert after_glide and (after_glide.period, after_glide.depth) == (8, pytest.approx(0.25))
    assert after_glide.after == 6 and after_glide.sure
    begins = part.wobble(swing(N[:9], 8, 0.25), 0.03)
    assert begins and not begins.sure
    stops = part.wobble(np.where(N < 20, swing(N, 8, 0.25), 0), 0.03)
    assert stops and (stops.period, stops.depth) == (8, pytest.approx(0.25))
    rises = part.wobble(swing(N[:30], 10, 0.3) * np.minimum(1, N[:30] / 16), 0.03)
    assert rises and rises.grows and rises.period == 10


@pytest.mark.parametrize(
    ("vib", "after"), [("12 0.25 after 16 rise 16", 16), ("8 0.2 after 0 rise 1", 0)]
)
def test_the_vibrato_of_a_score_is_found(vib: str, after: int) -> None:
    text = SONG.replace("vib 8 0.25 after 12", f"vib {vib}")
    look = str(music.parse(text).part(bars=2, voice=1).look())
    found = re.findall(r"vib (\d+) ([\d.]+) after (\d+)", look)[0]
    assert found[0] == vib.split()[0]
    assert float(found[1]) == pytest.approx(float(vib.split()[1]), abs=0.02)
    assert abs(int(found[2]) - after) <= 1


GLIDES = """tempo 6
bar 16
sound lead wave 21* adsr 00/f0 vib 10 0.25 after 12 rise 6
sound scoop = lead pitch -2*3 -1.5 -1 -0.5 +0*
A:
v15 | @lead C5:8 /E5:1 ~E5:7 | . | .
| G4:4 A4:4 B4:8 | . | .
| @scoop C5:4 D5:4 E5:4 F5:4 | . | .
"""


def test_only_the_notes_that_glide_and_what_is_beside_them() -> None:
    t = music.parse(GLIDES)
    p = t.part(bars=(1, 2), has="glide")
    look = str(p.look())
    assert str(p).endswith("notes with glide")
    assert len(look.splitlines()) == 2
    # the vibrato makes the slide no longer, and is found on both sides of it
    ticks, start, left = map(int, re.findall(r"in (\d+) ticks from (\d+), (\d+) before", look)[0])
    assert abs(ticks - 6) <= 1 and abs(start - 48) <= 1 and abs(left - 39) <= 1
    assert "vib 10 " in look and look.endswith("after nothing, before G4:24")
    assert "notes         1 of 4" in str(p.summary())
    with pytest.raises(ValueError, match="use 'glide' or 'vibrato'"):
        t.part(has="fade")


def test_what_each_note_of_a_sound_does_is_apart() -> None:
    t = music.parse(GLIDES)
    for p in (t.part(), t.part(has="glide")):
        text = str(p.summary())
        assert re.search(r"glides +in 1 notes, 1 up, 0 down\n", text)
        size, ticks = re.findall(r"glide size +([\d.]+) semitones in (\d+) ticks\n", text)[0]
        # a swing of the vibrato, 0.25, can add to it
        assert float(size) == pytest.approx(4, abs=0.25) and ticks in "67"
        assert re.search(r"glide starts +tick 4[78]\n", text)
        assert re.search(r"always 1 +scoop glides 2\.0 up in 4 ticks from 2\n", text)
    assert "always" not in str(t.part(sound="lead").summary())


def test_a_note_that_is_no_longer_heard_is_not_in_a_part() -> None:
    row = "| @plain C3:16 | @pluck C5:2 .:14 | .\n"
    text = "tempo 6\nbar 16\nsound plain wave 21* adsr 0a/40\nsound pluck wave 41* adsr 09/00\n"
    t = music.parse(f"{text}A:\nv15 {row}{row}")
    assert "@plain" in t.part(48, 90).look() and "@pluck" not in t.part(48, 90).look()
    assert "loudness swings" not in t.part().look()  # it only fades
    lines = str(t.part().look()).splitlines()[1:]
    assert [x.split()[1] for x in lines] == ["0", "0", "96", "96"]  # in the order of the song
    alone = str(t.part(sound="pluck").spectrum())
    assert "voice 2" in alone and "nan" not in alone


def test_glides_are_no_jumps() -> None:
    assert part.glides(np.array([0.0] * 5 + [7] * 5)) == []
    assert part.glides(np.repeat([60.0, 62, 64], 3)) == []
    assert part.glides(np.repeat([60.0, 62, 64], 2)) == []
    even = part.glides(np.array([0.0, 0, 1, 2, 3, 4, 4, 4]))
    assert [(g.tick, g.start, g.stop, g.ticks, g.curve) for g in even] == [(1, 0, 4, 4, "even")]
    fast = part.glides(12 * 0.6 ** np.arange(12.0))
    assert [g.curve for g in fast] == ["fast at first"]
