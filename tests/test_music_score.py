"""Needs numpy, py65 only through run_sid: uv run --all-extras pytest"""

import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from peek6510 import music, sound  # noqa: E402
from peek6510.music import check, instrument, registers, score  # noqa: E402

EXAMPLES = Path(__file__).parent.parent / "skills/peek-a-6510/examples/tunes"
HEAD = """
tempo 5
bar 8
ins a pulse 5ff-800 step 40 start 600 adsr 09 a8
ins b tri adsr 0a 89
ins c saw adsr 0a 68 wave 81 21 hr 2
chord Dm D3 F3 A3
arp up @b 1:2 2:2 3:2 .:2
"""


def make(body: str, bar: int = 8) -> music.Tune:
    return music.parse(HEAD.replace("bar 8", f"bar {bar}") + body)


def pitches(t: music.Tune, voice: int = 0) -> list[tuple[int, int, str]]:
    return [(n.row, n.rows, registers.note_name(n.pitch)) for n in t.notes if n.voice == voice]


def problems(body: str) -> str:
    with pytest.raises(music.TuneError) as e:
        make(body)
    return str(e.value)


# The text ---------------------------------------------------------------------------------------


def test_notes_rests_holds_and_lengths() -> None:
    t = make("| @a C4:2 .:2 :2 E4 G4 | . | .\n| >:4 A4:4 | . | .")
    assert pitches(t) == [(0, 2, "C4"), (4, 2, "E4"), (6, 6, "G4"), (12, 4, "A4")]


def test_arps_count_the_notes_of_a_chord() -> None:
    assert pitches(make("| . | up Dm | ."), 1) == [(0, 2, "D3"), (2, 2, "F3"), (4, 2, "A3")]


def test_an_arp_does_not_change_the_instrument_after_it() -> None:
    t = make("| . | @a C4:8 | .\n| . | up Dm | .\n| . | C4:8 | .")
    assert t.notes[-1].instrument.name == "a"


def test_sections_are_copied_and_changed() -> None:
    t = make("A:\nv9 | @a C4:8 | . | @b C2:8\n| D4:8 | . | D2:8\nB = A v+2\nB.2 v5 | E4:8 | = | =")
    assert [(b.label, b.volume) for b in t.bars] == [
        ("A.1", 9),
        ("A.2", 9),
        ("B.1", 11),
        ("B.2", 5),
    ]
    assert [p for *_, p in pitches(t)] == ["C4", "D4", "C4", "E4"]
    assert [p for *_, p in pitches(t, 2)] == ["C2", "D2", "C2", "D2"]
    assert t.sections == {"A": 1, "B": 3}


def test_all_mistakes_are_reported_with_their_lines() -> None:
    text = problems("| @a C4:7 | . | .\n| @x C4:8 | . | .\n| H4:8 | . | .\n| C4:8 | .")
    assert [line.split(":")[0] for line in text.splitlines()] == [f"line {n}" for n in range(9, 13)]
    assert "7 long, but a bar is 8" in text
    assert "unknown instrument `@x`" in text


def test_a_mistake_is_reported_once() -> None:
    bad = "ins z pulse 800-500 start 200 adsr 09 a8\n"
    assert len(problems(bad + "A:\n| @z C4:8 | . | .\n| D4:8 | . | .\nB = A 2").splitlines()) == 1
    assert len(problems("| C4:8 | . | .\n| D4:8 | . | .\nA.2 | = | = | =").splitlines()) == 1


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("| @a .:4 ~C4:4 | . | .", "no note to go on from"),
        ("| C4:8 | . | .", "no instrument chosen"),
        ("ins z pulse", "`adsr` is missing"),
        ("ins z pulse adsr 09", "`adsr` needs 2"),
        ("ins z tri adsr 09 a8 vibe 3", "unknown option `vibe`"),
        ("ins z tri step 4 adsr 09 a8", "`step` needs a sweep"),
        ("filter z soft 200", "starts with low, band or high"),
        ("filter z low res 8", "the cutoff is missing"),
        ("filter z low 800", "from 0 to 7ff"),
        ("filter z low 200 res 10", "one digit"),
        ("filter z low 200 voices 4", "some of 1 2 3"),
        ("ins z tri adsr 09 a8 filter wah", "needs the name of a filter"),
        ("| @a C4:8 | . | . | wah:8", "filter: cannot read `wah:8`"),
        ("filter z low 200\n| @a C4:8 | . | . | z:7", "7 long, but a bar is 8"),
        ("| @a C4:8 | . | . | . | .", "found 5"),
        ("ins z pulse 800 reset adsr 09 a8", "`reset` needs a sweep"),
        ("ins z pulse 5ff-800 reset 3 adsr 09 a8", "`reset` takes no value"),
        ("ins z pulse 20 /90 adsr 09 a8", "a ramp needs its ticks"),
        ("ins z tri adsr 09 a8 wave 11 /41:4", "`wave` has no ramps"),
        ("ins z tri adsr 09 a8 pitch +0 loop", "needs values after it"),
        ("ins z tri adsr 09 a8 pitch loop +0 loop +1", "two loops"),
        ("ins z tri adsr 09 a8 pitch +12 /=1000:4", "both ends of a ramp need `=`"),
        ("ins z pulse 800:0 adsr 09 a8", "1 to 65535 ticks"),
        ("ins z tri adsr 09 1a8", "from 0 to ff"),
        ("ins z tri adsr 09 A8", "hex is written `a8`"),
        ("ins z pulse 380-c80 step 0x40 adsr 09 a8", "hex is written `40`"),
        ("ins z tri adsr 09 a8 wave 81*3 11", "use `81:3`"),
        ("ins z tri adsr 09 a8 pitch +12>+0*4", "use `+12 /+0:4`"),
        ("ins z pulse 5-8 adsr 09 a8", "limits of three digits"),
        ("ins z pulse /800:4 adsr 09 a8", "a value to start from"),
        ("ins z tri 800 adsr 09 a8", "only `pulse` has a width"),
        ("ins z adsr 09 a8", "starts with tri, saw, pulse, noise, `wave` or `= NAME`"),
        ("ins z = y adsr 09 a8", "unknown instrument `@y`"),
        ("ins z = z", "needs another instrument"),
        ("ins z tri adsr 09 a8 pulse 800", "`tri` and `pulse`: an instrument has one waveform"),
        ("ins z tri adsr 09 a8 hr 2 0f00", "`hr 2 0f 00`"),
        ("ins z tri adsr 09 a8 vib 7 =c", "even number of ticks"),
        ("ins z tri adsr 09 a8 vib 8 =c rise 4", "`rise` needs a depth"),
        ("ins z tri adsr 09 a8 skip 2", "write `skip row`"),
        ("hr 2", "before the first `ins`"),
        ("pitch +1", "`pitch` belongs in an instrument"),
        ("tuning 35", "such as `tuning +35`"),
        ("| @a C4:4 .4 | . | .", "write `.:4` instead of `.4`"),
        ("B = Q", "no section Q"),
        ("", "no music"),
    ],
)
def test_mistakes(line: str, message: str) -> None:
    assert message in problems(line)


def test_a_rest_goes_on() -> None:
    assert pitches(make("| > | . | .\n| @a C4:4 .:2 >:2 | . | .")) == [(8, 4, "C4")]


def test_options_for_all_instruments_and_from_another_one() -> None:
    t = music.parse("""tempo 5
bar 8
hr 2 0f 00
skip row
glide 2 now
vib 8 .1 rise 5
filter f low 400
ins a pulse 380-c80 step 40 start 800 adsr 2a c9 filter f
ins b = a adsr 0a 89 gateoff 12
ins c = b hr 3 glide 0 vib 0 gateoff 0 skip none filter none
ins d = c tri
ins e wave 81 11 adsr 09 09
ins f = e saw
ins g = b vib 8 =c
| @a C4:8 | . | .""").instruments
    a, b, c, d, e, f, g = t.values()
    assert (a.hard_restart, a.restart_ad, a.skip_row, a.glide, a.glide_now) == (
        2,
        15,
        True,
        2,
        True,
    )
    assert a.vibrato == (8, 0.1, 20, 5) and a.width == b.width == c.width == g.width
    assert (b.ad, b.control.values[11:], b.filter) == (0x0A, [0x41, 0x40], a.filter)
    assert (c.hard_restart, c.restart_ad, c.skip_row, c.glide) == (3, 0, False, 0)
    assert (c.vibrato, c.filter, c.control.values) == (None, None, [0x41])
    assert isinstance(d.width, instrument.Table)
    assert (d.control.values, d.width.values) == ([0x11], [0x800])
    assert (e.control.values, f.control.values) == ([0x81, 0x11], [0x21])
    assert (g.vibrato, g.vibrato_step) == ((8, 0.0, 20, 0), 12)


def test_gateoff_works_with_a_wave_table() -> None:
    t = make("ins z wave 81:2 13 adsr 0a 89 gateoff 6\n| @z C4:8 | . | .")
    assert t.instruments["z"].control.values == [0x81] * 2 + [0x13] * 4 + [0x12]


@pytest.mark.parametrize(
    ("words", "values"),
    [
        ("5 /9:4", [5, 6, 7, 8, 9, 9]),
        ("5:3 /9:4 9:2 1", [5, 5, 5, 6, 7, 8, 9, 9, 9, 1, 1]),
        ("5 loop /9:4 /5:4", [5, 6, 7, 8, 9, 8, 7, 6, 5, 6, 7]),
        ("5 /7:2 loop /9:2 7:2", [5, 6, 7, 8, 9, 7, 7, 8, 9, 7, 7, 8]),
        ("5 loop /9:4 1", [5, 6, 7, 8, 9, 1, 3, 5, 7, 9, 1, 3]),
        ("3 loop 5 /9:4", [3, 5, 6, 7, 8, 9, 5, 6]),
    ],
)
def test_tables(words: str, values: list[int]) -> None:
    made = score._table("pulse", words.split(), 0xFFF)
    assert [made[j] for j in range(len(values))] == pytest.approx(values, abs=1)
    steady = [j for j, v in enumerate(values) if words.startswith("5:3") and v in (5, 9, 1)]
    assert all(made[j] == values[j] for j in steady)


def test_the_example_in_the_guide_is_valid() -> None:
    guide = (EXAMPLES.parent.parent / "references/music-score.md").read_text()
    tune, rest = guide.split("```tune\n")[1].split("```")
    assert list(music.parse(tune).sections) == ["Intro", "A", "B", "End"]
    rows = re.findall(r"^\| (.+?) \| .*\|$", rest.split("## Bars")[1].split("## Sections")[0], re.M)
    bars = [x.strip("`") for x in rows if x.startswith("`")]
    head = "tempo 6\nbar 16\nins bass saw adsr 09 96\nins kick = bass\n| @bass C4:16 | . | .\n"
    for bar in bars:
        music.parse(f"{head}| {bar} | . | .\n")
    recipes = rest.split("## Instruments")[1].split("\n## ")[0].splitlines()
    found = [(re.findall(r"`(\w+ \w+ .+?)`", x), re.search(r"`ins (\w+)", x)) for x in recipes]
    made = [
        music.parse("\n".join(["tempo 6", "bar 16", *lines, f"| @{name[1]} C4:16 | . | .", ""]))
        for lines, name in found
        if name
    ]
    assert len(bars) == 11 and len(made) == 11


def test_the_options_of_an_instrument_come_in_any_order() -> None:
    usual = make("ins z pulse 800 wave 81 41 adsr 09 a8 vib 8 .1\n| @z C4:8 | . | .")
    other = make("ins z wave 81 41 vib 8 .1 adsr 09 a8 pulse 800\n| @z C4:8 | . | .")
    assert (usual.registers() == other.registers()).all()


# Registers --------------------------------------------------------------------------------------


def test_a_note_in_registers() -> None:
    table = make("v7 | @c A4:4 .:4 | . | .").registers(ring=0)
    assert table[0].tolist()[:7] == [0x45, 0x1D, 0, 8, 0x81, 0x0A, 0x68]
    assert table[:21, 4].tolist() == [0x81] + [0x21] * 17 + [0x20] * 3
    assert table[17:20, 5].tolist() == [0x0A, 0, 0]  # hard restart: hr 2
    assert set(table[:, 24]) == {7}


def widths(table: Any, voice: int = 0) -> list[int]:
    return (table[:, 7 * voice + 2] | table[:, 7 * voice + 3] << 8).tolist()


def test_a_loop_repeats_until_the_note_ends() -> None:
    t = make("ins z tri adsr 0a 89 pitch +12 loop +0 +4 +7\n| @z C4:8 | . | .")
    table = t.registers(ring=0)
    played = (table[:37, 0] | table[:37, 1] << 8).tolist()
    chord = [registers.frequency(60 + n) for n in (0, 4, 7)]
    assert played == [registers.frequency(72)] + chord * 12


def test_ramps_have_no_step_at_the_turns_of_a_loop() -> None:
    line = "ins z pulse 200 loop /a00:100 /200:100 adsr 0a 89\n"
    t = make(line + "| @z C4:8 | . | .\n" + "| > | . | .\n" * 14)
    width = widths(t.registers(ring=0))[:590]
    assert (min(width), width[0], width[200]) == (512, 512, 512) and max(width) in (2559, 2560)
    assert max(abs(b - a) for a, b in zip(width, width[1:], strict=False)) <= 22
    assert width[200:400] == width[:200]


def test_ramps_that_follow_each_other_take_one_row_each() -> None:
    head = "ins z tri adsr 09 a8\nfilter f low 000 /7ff:900 /400:7 /420:50\n"
    t = make(head + "| @z C4:8 | . | . | f:8")
    cutoff = t.plays[0].filter.cutoff
    assert [row[0] for row in cutoff.rows] == [0, None, None, 0x420]
    line = np.array(cutoff.values)
    assert line.min() >= 0 and line.max() <= 0x7FF
    for at, value in ((900, 0x7FF), (907, 0x400), (957, 0x420)):
        assert abs(line[at] - value) <= 900 * 2 / 256


def test_a_sweep_between_exact_widths() -> None:
    t = make("ins z pulse 380-c80 step 12 start 800 adsr 09 a8\n| @z C4:64 | . | .", bar=64)
    width = widths(t.registers(ring=0))[:300]
    assert (min(width), max(width)) == (0x380, 0xC80)
    assert width[64] == 0xC80 and width[192] == 0x380 and width[256] == 0x800
    for wrong in (
        "pulse 010-c80 step 40",
        "pulse 380-ff0 step 20",
        "pulse 380-c80 step 40 start 03e",
    ):
        assert "step" in problems(f"ins z {wrong} adsr 09 a8\n| @z C4:8 | . | .")


def test_the_end_of_a_ramp_stays() -> None:
    table = make("ins z pulse 20 /90:12 adsr 0a 89\n| @z C4:8 | . | .").registers(ring=0)
    width = widths(table)
    assert width[0] == 0x20 and width[11] < 0x90 and set(width[12:37]) == {0x90}
    assert width == sorted(width)


def test_reset_starts_a_sweep_again_but_not_on_a_tied_note() -> None:
    line = "ins z pulse 5ff-800 step 4 start 600 reset adsr 0a 89\n"
    width = widths(make(line + "| @z C4:2 ~D4:2 E4:4 | . | .").registers(ring=0))
    assert width[:20] == list(range(0x600, 0x650, 4))
    assert width[20:25] == [0x600, 0x604, 0x608, 0x60C, 0x610]
    chord = make(line + "| @z C4:8 | .:2 @z E4:6 | .").registers(ring=0)  # a sweep for each voice
    assert widths(chord)[10] == 0x628 and widths(chord, 1)[10] == 0x600


FILTERS = """
filter wah low 480 380 280 200 res 8
filter pad band+high 100 /140:4 res f voices 1 2
ins f saw adsr 0a a8 filter wah
ins g tri adsr 0a a8 filter pad
"""


def filters(body: str) -> list[tuple[int, int, int]]:
    """Cutoff, $D417 and the upper half of $D418 in every tick."""
    table = make(FILTERS + body).registers(ring=0)
    return [(r[21] | r[22] << 3, r[23], r[24] & 0xF0) for r in table.tolist()]


def test_notes_start_the_filter_of_their_instrument() -> None:
    got = filters("| @f C2:4 ~D2:2 E2:2 | . | .")
    assert got[:5] == [(c, 0x81, 0x10) for c in (0x480, 0x380, 0x280, 0x200, 0x200)]
    assert got[20] == (0x200, 0x81, 0x10)  # a tied note goes on
    assert got[30][0] == 0x480


def test_the_newest_note_moves_the_cutoff() -> None:
    got = filters("| @f C2:8 | .:2 @g C3:6 | @b C4:8")
    assert got[9] == (0x200, 0x83, 0x10)  # voice 2 is ready too
    assert got[10] == (0x100, 0xF3, 0x60) and got[14] == (0x140, 0xF3, 0x60)
    together = filters("| @f C2:8 | @g C3:8 | .")
    assert together[0] == (0x480, 0x83, 0x10)  # voice 1


def test_a_filter_in_the_fourth_column_decides_alone() -> None:
    got = filters("| @b C4:8 | @b C3:8 | @f C2:2 C2:6 | .:1 pad:4 .:3\n| @b C4:8 | . | . | wah:8")
    assert got[5] == (0x100, 0xF3, 0x60) and got[10] == (0x140, 0xF3, 0x60)
    assert got[25][1] == 0xF4  # after it, the voices of the instruments
    assert got[40] == (0x480, 0x87, 0x10)


def test_a_filter_is_ready_before_its_first_note() -> None:
    got = filters("| . | @b C4:8 | .\n| @f C2:8 | . | .")
    assert set(got[:40]) == {(0x480, 0x81, 0x10)}


def test_a_changed_bar_keeps_its_filter() -> None:
    t = make(
        FILTERS
        + "A:\n| @b C4:8 | . | . | pad:8\nB = A\nB.1 | D4:8 | = | =\nC = A\nC.1 | = | = | = | ."
    )
    assert [(p.row, p.filter.name) for p in t.plays] == [(0, "pad"), (8, "pad")]


@pytest.mark.parametrize("chip", [6581, 8580])
def test_the_first_filtered_note_does_not_click(chip: int) -> None:
    pytest.importorskip("pyresidfp")
    t = make(FILTERS + "| . | . | .\n" + "| @f C2:8 | . | .\n" * 3)
    x, bar = t.render(chip=chip), 40 * t.tick / sound.PAL * 48000
    first, later = (float(abs(x[int(n * bar) :][:4800]).max()) for n in (1, 3))
    assert first < 1.1 * later


def test_a_tied_note_changes_pitch_without_an_attack() -> None:
    table = make("| @b A4:4 ~A5:4 | . | .").registers(ring=0)
    assert (table[:37, 4] == 0x11).all()
    assert table[19, 1] == 0x1D and table[20, 1] == 0x3A


def semitones(t: music.Tune, voice: int = 0) -> Any:
    """Pitch of a voice in each tick, from its frequency registers."""
    table = t.registers(ring=0)[:, 7 * voice : 7 * voice + 2] @ [1, 256]
    return 69 + 12 * np.log2(table[:-1] * sound.PAL / 2**24 / 440)


def test_a_slide_is_even_and_arrives_in_its_last_tick() -> None:
    line = semitones(make("| @b C4:8 | . | .\n| //G4:8 | . | ."))
    assert np.abs(line[:40] - 60).max() < 0.05
    steps = np.diff(line[39:80])
    assert np.abs(steps - 7 / 40).max() < 0.03
    assert abs(line[79] - 67) < 0.02 and line[78] < 66.9
    down = semitones(make("| @b C4:2 //G3:2 >:2 //C4:2 | . | ."))
    assert abs(down[19] - 55) < 0.02 and np.ptp(down[19:30]) < 0.001
    assert abs(down[39] - 60) < 0.02


def test_a_slide_starts_from_the_note_before() -> None:
    t = make("| @b C4:2 ~E4:2 //G4:4 | . | .")
    assert (t.registers(ring=0)[:37, 4] == 0x11).all()  # no attack
    line = semitones(t)
    assert abs(line[19] - 64) < 0.02 and abs(line[20] - 64 - 3 / 20) < 0.03
    assert "no note to go on from" in problems("| @b .:8 | . | .\n| //G4:8 | . | .")
    assert "no note to go on from" in problems("| @b C4:4 .:2 //G4:2 | . | .")
    for word in ("~/G4", "/~G4", "///G4"):
        assert "cannot read the note" in problems(f"| @b C4:4 {word}:4 | . | .")


def test_a_quick_bend_takes_the_same_time_in_every_note() -> None:
    line = semitones(make("| @b C4:2 /G4:6 | . | .\n| /C4:1 >:7 | . | ."))
    assert np.abs(line[10:15] - [61.75, 63.5, 65.25, 67, 67]).max() < 0.03
    assert np.abs(line[40:45] - [65.25, 63.5, 61.75, 60, 60]).max() < 0.03
    assert np.ptp(line[13:40]) < 0.001 and np.ptp(line[43:]) < 0.001
    double = semitones(make("tick 9828\n| @b C4:2 /G4:6 | . | ."))  # the same time, more ticks
    assert double[16] < 66.5 and abs(double[17] - 67) < 0.02
    short = semitones(make("tempo 2\n| @b C4:2 /G4:1 /C4:5 | . | ."))  # a note of two ticks
    assert np.abs(short[4:10] - [63.5, 67, 65.25, 63.5, 61.75, 60]).max() < 0.03


def test_the_tempo_changes_at_a_bar() -> None:
    t = make("| @b C4:8 | . | .\ntempo 4\n| D4:4 E4:4 | . | .\ntempo 2.5\n| C4:8 | . | .")
    assert [t.at(row) for row in (0, 8, 12, 16, 24)] == [0, 40, 56, 72, 92]
    assert t.seconds == pytest.approx(92 * t.tick / sound.PAL)
    assert [bar.tempo for bar in t.bars] == [5, 4, 2.5]
    assert "tempo 5 4 2.5" in repr(t)
    gates = t.registers(ring=0)[:, 4] & 1
    assert [i for i in range(1, 92) if gates[i] > gates[i - 1]] == [40, 56, 72]
    volumes = make("v9 | @b C4:8 | . | .\ntempo 4\nv5 | D4:8 | . | .").registers(ring=0)[:, 24]
    assert set(volumes[:40]) == {9} and set(volumes[40:72]) == {5}


def test_a_copy_keeps_its_tempo_changes() -> None:
    bars = "| @b C4:8 | . | .\ntempo 4\n| D4:8 | . | ."
    t = make(f"A:\n{bars}\nB = A\ntempo 6\nC = A")
    assert [bar.tempo for bar in t.bars] == [5, 4, 4, 4, 6, 4]


def test_mistakes_in_tempo_changes() -> None:
    bar = "A:\n| @b C4:8 | . | .\n| @b C4:8 | . | .\n"
    assert "has no bar after it" in problems(bar + "tempo 4")
    assert "cannot change A.2" in problems(bar + "tempo 4\nA.2 | D4:8 | . | .")
    assert "too small" in problems(bar + "tempo 0.5\n| D4:8 | . | .")
    assert "must come before the music" in problems(bar + "bar 4\n| D4:4 | . | .")


def test_a_slide_and_a_held_note_over_a_tempo_change() -> None:
    t = make("| @b C4:4 //G4:4 | @b C3:8 | .\ntempo 3\n| //C4:8 | >:8 | .")
    line = semitones(t)
    assert abs(line[39] - 67) < 0.02 and abs(line[63] - 60) < 0.02
    assert (t.registers(ring=0)[:60, 11] == 0x11).all()


def test_some_bars_after_a_tempo_change() -> None:
    pytest.importorskip("pyresidfp")
    t = make("| @c C4:8 | . | .\ntempo 2\n| .:8 | . | .\n| .:8 | . | .\n| C4:8 | . | .")
    assert t.dump(4, 4)[-1][0] // t.tick < 16 + 40  # the bar and the rest of its release
    # From tick 40; the first bar has the click of the volume register
    got = check.check(t, 2, 4, every=1).loudness
    assert got[3, 3][1] < got[4, 4][1] - 30


def test_pulse_sweep_turns_and_goes_on_in_the_next_note() -> None:
    table = make("| @a C4:4 C4:4 | . | .").registers(ring=0)
    width = (table[:40, 2] | table[:40, 3] << 8).tolist()
    assert width[:3] == [0x600, 0x640, 0x680]
    assert max(width) == 0x800
    assert width[20] == width[19]  # not back to the start


def test_a_vibrato_of_constant_steps_starts_with_each_note() -> None:
    t = make("ins z tri adsr 0a 89 vib 8 =c after 3\n| @z C4:4 C4:4 | . | .")
    line = (t.registers(ring=0)[:, :2] @ [1, 256] - registers.frequency(60)).tolist()
    swing = [0, 0, 0, 0, 12, 24, 12, 0, -12, -24, -12, 0, 12, 24]
    assert line[:14] == line[20:34] == swing


def test_skip_row_and_restart_and_tuning() -> None:
    head = "tuning +35\nhr 2 0f 01\nskip row\n"
    ins = "ins z pulse 5ff-800 step 1 start 600 adsr 0a 89 vib 4 =1 after 0\n"
    t = music.parse(f"tempo 5\nbar 8\n{head}{ins}| @z C4:4 C4:4 | . | .")
    table = t.registers(ring=0)
    assert widths(table)[:12] == [0x600 + n for n in (0, 1, 2, 3, 4, 4, 5, 6, 7, 8, 8, 9)]
    line = (table[:12, :2] @ [1, 256] - registers.frequency(60.35)).tolist()
    assert line == [0, 1, 0, -1, 0, 0, 1, 0, -1, 0, 0, 1]
    assert table[17:20, 5:7].tolist() == [[0x0A, 0x89], [0x0F, 0x01], [0x0F, 0x01]]


def test_part_of_a_tune_starts_with_all_registers() -> None:
    t = make("v9 | @a C4:8 | . | .\nv5 | D4:8 | . | .")
    dump = t.dump(2, 2)
    assert {reg for _, reg, _ in dump[:25]} == set(range(25))
    assert (24, 5) in {(reg, value) for _, reg, value in dump[:25]}
    with pytest.raises(ValueError, match="bars 1 to 2"):
        t.dump(2, 3)


@pytest.mark.parametrize(
    ("path", "digest"),
    [
        (EXAMPLES / "northern-water.tune", "9e73f1aba38e"),
        (EXAMPLES / "slow-waltz.tune", "598dc8145e61"),
        (EXAMPLES / "clockwork.tune", "76cb01d98890"),
        (Path(__file__).parent / "clockwork-4x.tune", "bc4980728b98"),
    ],
)
def test_examples_keep_their_registers(path: Path, digest: str) -> None:
    """The first two were checked against older recordings: pitch within 2.6 cents, the rest the
    same. Clockwork SID was compared by ear with its first engine, at one and at four ticks per
    frame, and the version with four also with a recording of that engine's registers.

    Since then only the vibrato changed on purpose: a triangle that starts with each note."""
    table = music.load(path).registers()
    assert hashlib.sha1(table.astype("u1").tobytes()).hexdigest()[:12] == digest


def test_a_filter_changes_its_type() -> None:
    def types(cutoffs: str) -> list[int]:
        lines = f"filter k {cutoffs} res f mute3\nins z saw adsr 09 a8 filter k\n"
        t = make(lines + "| @z C4:8 | . | .")
        return (t.registers()[:12, 24] >> 4).tolist()

    assert types("low 100") == [9] * 12
    assert types("high 300:2 low+band 080 /040:3 band 200")[:8] == [12, 12, 11, 11, 11, 11, 10, 10]
    # a type holds until the next one in the text, also after `loop`
    assert types("low 100 loop 200 high 300:2") == [9, 9, 12, 12] + [9, 12, 12] * 2 + [9, 12]
    with pytest.raises(music.TuneError, match="needs a cutoff after it"):
        types("low 100 band")


# Check ------------------------------------------------------------------------------------------


FAULTY = """
ins click tri adsr 09 a8 wave 81 11
ins slow tri adsr c9 a8
| @click A3:8 | @b C4:8 | @slow C3:8
| A3:8 | C4:8 | C3:8
| A3:8 | C4:8 | C3:1 C3:7
"""


def test_check_finds_clicks_and_lost_notes() -> None:
    pytest.importorskip("pyresidfp")
    result = check.check(make(FAULTY))
    assert set(result.clicks) == {("click", 0)}
    assert [(n.voice, n.row) for n in result.quiet] == [(2, 16)]
    assert list(result.loudness) == [(1, 3)]
    assert "click click (voice 1): " in repr(result)
    assert abs(sound.level(result.mix) - result.loudness[1, 3][0]) < 3


def test_check_of_some_bars_and_what_a_change_did(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pyresidfp")
    t = make(FAULTY)
    before = check.check(t, 2, 3)
    assert list(before.loudness) == [(2, 3)]
    assert [(n.voice, n.row) for n in before.quiet] == [(2, 16)]
    assert check.check(t, 2, 3).diff(before) == "nothing changed"
    jobs = []
    popen = check.subprocess.Popen
    monkeypatch.setattr(check.subprocess, "Popen", lambda *a, **k: jobs.append(a) or popen(*a, **k))
    after = check.check(t.edit("adsr 09 a8 wave 81 11", "adsr 39 a8"), 2, 3)
    assert len(jobs) == 2  # the mix and voice 1; the other voices are in memory
    changes = after.diff(before)
    assert re.search(r"click click \(voice 1\): \d+ dB on 2 notes -> \d+ dB", changes)


# In a session -----------------------------------------------------------------------------------


def test_everything_prints_short() -> None:
    t = music.load(EXAMPLES / "northern-water.tune")
    assert len(repr(t)) < 400
    assert repr(t.notes[0]) == "<voice 3 row 0 @pedal D2:48>"


def test_show_and_edit() -> None:
    t = make("A:\nv9 | @a C4:8 | up Dm | .\nB = A\nB.1 | D4:8 | = | =\nC:\n| E4:8 | . | .")
    assert (
        t.show("a", "C") == "ins a pulse 5ff-800 step 40 start 600 adsr 09 a8\nC:\n| E4:8 | . | ."
    )
    assert t.show("B") == "B.1 | D4:8 | = | ="
    assert t.show("Dm", "up").startswith("chord Dm")
    again = t.edit("| E4:8", "| G4:8")
    both = t.edit("start 600", "start 0ff", "step 40", "step 20")  # each alone is a mistake
    assert both.instruments["a"].width == instrument.Sweep(0x5FF, 0x800, 0x20, 1, 0xFF)
    assert (t.notes[-1].pitch, again.notes[-1].pitch) == (64, 67)
    with pytest.raises(ValueError, match="not once"):
        t.edit(":8", "")
    with pytest.raises(ValueError, match="nothing is called"):
        t.show("Z")


def test_save_by_the_end_of_the_name(tmp_path: Path) -> None:
    pytest.importorskip("pyresidfp")
    t = make("| @a C4:8 | . | .\n| D4:8 | . | .")
    for name in ("x.tune", "x.wav", "x.dump"):
        t.export(tmp_path / name)
    assert music.load(tmp_path / "x.tune") == t
    assert len(sound.read_wav(tmp_path / "x.wav")) > 0.8 * 48000
    assert sound.read_dump(tmp_path / "x.dump", 0) == t.dump()
    with pytest.raises(ValueError, match="use .tune"):
        t.export(tmp_path / "x.ogg")
    if shutil.which("ffmpeg"):
        t.export(tmp_path / "x.mp3", first=2, last=2)
        assert (tmp_path / "x.mp3").stat().st_size > 10_000


def test_text_prints_without_quotes_in_a_session() -> None:
    t = music.load(EXAMPLES / "slow-waltz.tune")
    name = next(iter(t.instruments))
    for text in (t.text, t.show(name), t.edit("tempo", "tempo").text):
        assert repr(text) == str(text)


def test_a_check_names_a_voice_that_is_hard_to_hear() -> None:
    pytest.importorskip("pyresidfp")
    lines = "filter thin high 7ff\nins lead saw adsr 00 f0\nins low tri adsr 00 f0"
    bars = "| @lead C4:8 | . | @low C2:8\n| D4:8 | . | D2:8\n| E4:8 | . | E2:8\n"
    clear = check.check(make(f"{lines}\n{bars}"))
    buried = check.check(make(f"{lines} filter thin\n{bars}"))
    assert clear.buried == [] and "hard to hear" not in repr(clear)
    assert [(voice, a, b) for voice, a, b, _ in buried.buried] == [(2, 1, 3)]
    assert "hard to hear: voice 3 bars 1-3: " in repr(buried)
    assert "hard to hear: voice 3 bars 1-3: none -> " in repr(buried.diff(clear))
    # only in the bars where a note starts, and without the bars after them
    rest = "| D4:8 | . | .\n"
    held = f"{lines} filter thin\n{rest * 2}| D4:8 | . | @low C2:8\n" + "| D4:8 | . | >:8\n" * 3
    held = held.replace("D4", "@lead D4")
    found = check.check(make(held), every=2).buried
    assert [x[:3] for x in found] == [(2, 3, 4)]
    assert check.check(make(held), 4, 6, every=3).buried == []


# the envelope is silent, but its counter is above the period of the next attack
LATE = "ins lead saw adsr 00 f7 gateoff 4 hr 0\n" + "| @lead C7:8 C7:8 | . | .\n" * 3


def test_check_finds_late_notes() -> None:
    pytest.importorskip("pyresidfp")
    t = make("tempo 6\n" + LATE, bar=16)
    late = check._late(t, t.dump(), t.notes, 0)
    assert late and all(12 < ms < 34 for _, ms in late)
    assert "late lead (voice 1)" in repr(check.check(t))
    # the sound emulator agrees, for each note
    x = np.abs(np.diff(t.render(), prepend=0))
    waits = dict((note.row, ms) for note, ms in late)
    for note in t.notes:
        start = check._sample(t, note.row, 0)
        part = x[start : start + 2400]
        heard = int(np.argmax(part > part.max() / 4)) / check.RATE * 1000
        assert heard == pytest.approx(waits.get(note.row, 0), abs=3), note
    clean = make("tempo 6\n" + LATE.replace("hr 0", "hr 2"), bar=16)
    assert check._late(clean, clean.dump(), clean.notes, 0) == []


def test_low_notes_are_not_late() -> None:
    """The first edge of a narrow pulse can come 20 ms after the start of a low note."""
    head = "tempo 6\nins bass pulse 180-580 step 14 adsr 09 98\n"
    bars = "| . | . | @bass :1 E1 E2 F1 G1 A1 B1 E1 E2 F#1 G1 A1 B1 E1 E2 F1 G1\n"
    for hr in (2, 3, 4):
        t = make(head.replace("98", f"98 hr {hr}") + bars * 4, bar=16)
        assert check._late(t, t.dump(), [n for n in t.notes if n.voice == 2], 0) == []


CLASHES = {  # the bars, and what clashes
    "tied notes": ("| @c C4:4 ~E4:4 | @c G3:4 F3:4 | .", {(1, 53, 64): 4}),
    "table arpeggio": ("| @c F4:8 | @arp C4:8 | .", {(1, 64, 65): 7}),
    "faded": ("| @plk C4:8 | .:4 @c B3:4 | .", {}),
    "slide": ("| @c C3:2 //C4:4 >:2 | @c G4:8 | .", {}),
    "drum with a fixed pitch": ("| @kick C3:8 | @c B3:8 | .", {}),
}


@pytest.mark.parametrize("name", CLASHES)
def test_semitone_clashes(name: str) -> None:
    bars, clashes = CLASHES[name]
    lines = "ins plk saw adsr 02 00\nins arp saw adsr 00 f0 pitch loop +0:2 +4:2 +7:2\n"
    lines += "ins kick pulse 800 adsr 00 f0 pitch =2000 =0800\n"
    t = make(lines + bars)
    assert check._clashes(t, 0, 8) == clashes
    held = make(lines + bars + "\n| > | > | .")
    assert all(bar == 2 for bar, *_ in check._clashes(held, 8, 16))


def test_a_check_starts_without_the_settling_of_the_filter() -> None:
    pytest.importorskip("pyresidfp")
    t = make("filter f low 400 res 0\nins q tri adsr 00 60 filter f\n" + "| @q C3:8 | . | .\n" * 3)
    levels = [x[0] for x in check.check(t, every=1).loudness.values()]
    assert abs(levels[0] - levels[1]) < 1.5


def test_a_cancelled_check_stops_its_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    started = []
    popen = subprocess.Popen

    def sleeper(command: list[str], **options: object) -> object:
        started.append(popen([sys.executable, "-c", "import time; time.sleep(60)"], **options))  # type: ignore
        return started[-1]

    monkeypatch.setattr(check, "_cache", {})
    monkeypatch.setattr(check.subprocess, "Popen", sleeper)
    t = music.load(EXAMPLES / "slow-waltz.tune")
    threading.Timer(1, os.kill, (os.getpid(), signal.SIGINT)).start()
    begin = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        check.check(t, 1, 2)
    assert time.monotonic() - begin < 10
    assert len(started) == 4 and all(p.wait(5) is not None for p in started)


def fast_cutoff(wave: str, note: str = "C3") -> list[tuple[int, int]]:
    """Samples of `fm` in bar 1; bar 2 has a plain filter."""
    t = music.parse(f"""tempo 4
bar 16
filter grain low 190 fm 70
filter plain low 400
ins a {wave} adsr 00 f0
| . | . | @a {note}:16 | grain:16
| . | . | > | plain:16""")
    end = t.at(16) * t.tick
    dump = t.dump()
    after = [(cycle, value) for cycle, reg, value in dump if reg == 22 and cycle >= end]
    assert [value for _, value in after] == [0x80]
    assert not [w for w in t.dump(2, 2) if w[1] == 22 and w[2] != 0x80]
    return [(cycle, value) for cycle, reg, value in t.dump(1, 1) if reg == 22]


@pytest.mark.parametrize("wave", ["tri", "saw", "pulse 800"])
def test_fm_follows_the_wave_of_voice_3(wave: str) -> None:
    samples = fast_cutoff(wave)
    assert {b - a for (a, _), (b, _) in zip(samples, samples[1:], strict=False)} == {160}
    values = [value for _, value in samples[20:]]  # voice 3 has its pitch from here
    assert min(values) in (0x32, 0x33) and max(values) in (0x32 + 0x6E, 0x32 + 0x6F)
    steps = [b - a for a, b in zip(values, values[1:], strict=False)]
    period = sound.PAL / 160 / 130.8  # samples in a wave of C3
    if wave == "tri":  # up and down at the same speed
        assert max(map(abs, steps)) <= 6
    elif wave == "saw":  # up, and one fall in each wave
        falls = sum(step < 0 for step in steps)
        assert falls == pytest.approx(len(steps) / period, abs=1.5)
    else:
        assert len(set(values)) == 2


def test_a_new_note_glides_after_its_first_tick_or_now() -> None:
    def way_left(option: str) -> list[float]:
        t = music.parse(f"tempo 4\nbar 8\nins a saw adsr 09 a8 {option}\n| @a C4:4 C5:4 | . | .")
        r = t.registers()[:, 0] + 256 * t.registers()[:, 1]
        low, high = int(r[15]), int(r[31])
        return [round((high - int(x)) / (high - low), 2) for x in r[16:20]]

    assert way_left("glide 1") == [1, 0.5, 0.25, 0.13]
    assert way_left("glide 1 now") == [0.5, 0.25, 0.13, 0.06]


@pytest.mark.parametrize(
    "line, message",
    [
        ("ins a saw adsr 09 a8 glide 8", "`glide` goes from 1"),
        ("ins a saw adsr 09 a8 glide 1 2", "only `now`"),
        ("ins a saw adsr 09 a8 glide now", "`glide` goes from 1"),
        ("ins a saw adsr 09 a8 glide 1 now now", "`glide` needs"),
        ("ins a saw adsr 09 a8 pitch now", "unknown option `now`"),
        ("filter a low 400 fm 0", "`fm` needs its depth"),
        ("filter a low 400 fm 100", "`fm` needs its depth"),
        ("filter a low 400 fm", "`fm` needs its depth"),
    ],
)
def test_wrong_glide_and_fm(line: str, message: str) -> None:
    with pytest.raises(music.TuneError, match=message):
        music.parse(f"tempo 4\nbar 4\n{line}\nins b tri adsr 00 f0\n| @b C4:4 | . | .")


def test_the_last_notes_fade() -> None:
    text = "tempo 5\nbar 16\nend fade\nins a tri adsr 09 a9\n"
    t = music.parse(text + "| @a C4:8 E4:8 | @a C3:8 .:8 | .")
    table = t.registers()
    end = t.at(16)
    assert table[39, 4] == table[end - 1, 4] == 0x10  # gate off in the last tick
    assert table[38, 6] == 0  # hard restart before another note
    assert table[38, 13] == 0  # and before a rest
    assert (table[end - 3 :, 6] == 0xA9).all()
    dump = t.dump()
    closed = max(cycle for cycle, reg, _ in dump if reg == 4)
    assert sound.fade_end(dump) == closed + 38 * registers.FRAME
    x = t.render()
    assert len(x) == pytest.approx(sound.fade_end(dump) / sound.PAL * sound.RATE, abs=100)
    after = round(end * registers.FRAME / sound.PAL * sound.RATE)
    assert sound.level(x[after : after + 4800]) > sound.level(x[-4800:]) + 12
    stops = music.parse(t.text.replace("end fade", "end cut"))
    assert stops.registers()[end - 3, 6] == 0
    assert len(stops.render()) == pytest.approx(stops.seconds * sound.RATE, abs=1500)
    # a part of the tune ends with its last bar
    assert (
        t.at(16) == 80 and len(music.parse(text + "| @a C4:16 | . | .\n" * 2).render(1, 1)) < 81_000
    )


def test_a_log_with_an_open_gate_ends_with_its_last_write() -> None:
    assert sound.fade_end([(0, 6, 0xA9), (5, 4, 17), (900, 0, 1)]) == 900
    assert sound.fade_end([(0, 6, 0xA9), (5, 4, 17), (900, 4, 16)]) == 900 + 38 * registers.FRAME


@pytest.mark.parametrize(
    ("dump", "end"),
    [
        ([(0, 24, 0)], 0),  # volume 0
        ([(3, 4, 0)], 0),  # no waveform
        ([(3, 4, 24)], 0),  # test bit
        ([(40, 6, 0xA0)], 1),  # a hard restart after the gate
        ([(2 * 1200, 6, 0xAF)], 2 * 1200),  # a long release in the silence after a note
    ],
)
def test_a_silent_voice_does_not_ring(dump: sound.Dump, end: int) -> None:
    release = 0xA0 if dump[0][0] == 2400 else 0xAF
    start = [(0, 24, 15), (0, 5, 0x09), (0, 6, release), (0, 4, 17), (1, 4, 16)]
    writes = [(cycle * registers.FRAME, reg, value) for cycle, reg, value in [*start, *dump]]
    assert sound.fade_end(writes) <= max(end + 1, dump[-1][0]) * registers.FRAME


def test_a_note_that_decayed_to_nothing_does_not_ring() -> None:
    def ring(ticks: int) -> int:
        dump = [(0, 5, 0x02), (0, 6, 0x0F), (0, 4, 17), (ticks * registers.FRAME, 4, 16)]
        return sound.fade_end(dump) // registers.FRAME - ticks

    assert (ring(1), ring(20)) == (1200, 0)


def test_rests_at_the_end_are_part_of_the_sound() -> None:
    t = music.parse("tempo 5\nbar 16\nins a tri adsr 09 a0\n| @a C4:4 .:12 | . | .")
    assert len(t.render()) == pytest.approx(t.seconds * sound.RATE, abs=100)


def test_a_tune_checks_itself() -> None:
    t = music.parse("tempo 5\nbar 16\nins a tri adsr 09 a9\n" + "| @a C4:16 | . | .\n" * 3)
    assert repr(t.check(2, 3, every=1)) == repr(check.check(t, 2, 3, every=1))


def test_a_title() -> None:
    line = "ins a tri adsr 09 a9\n| @a C4:32 | . | .\n"
    assert music.parse("# My song\n" + line).title == "My song"
    assert music.parse(line).title == ""


def test_clashes_use_the_note_names_of_the_tune() -> None:
    line = "ins a tri adsr 09 a9\n| @a D#4:32 | @a E4:32 | .\n"
    assert "D#4-E4" in repr(check.check(music.parse(line)))
    assert "Eb4-E4" in repr(check.check(music.parse(line.replace("D#", "Eb"))))
