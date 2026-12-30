"""Needs numpy, py65 only through run_sid: uv run --all-extras pytest"""

import hashlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from peek6510 import review, sound, transcribe, tune  # noqa: E402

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


def make(body: str, bar: int = 8) -> tune.Tune:
    return tune.parse(HEAD.replace("bar 8", f"bar {bar}") + body)


def pitches(t: tune.Tune, voice: int = 0) -> list[tuple[int, int, str]]:
    return [(n.row, n.rows, tune.note_name(n.pitch)) for n in t.notes if n.voice == voice]


def problems(body: str) -> str:
    with pytest.raises(tune.TuneError) as e:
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
        ("ins z = a reset pulse 800", "write `pulse` first"),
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
    t = tune.parse("""tempo 5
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
    assert isinstance(d.width, tune.Table)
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
    made = tune._table("pulse", words.split(), 0xFFF)
    assert [made[j] for j in range(len(values))] == pytest.approx(values, abs=1)
    steady = [j for j, v in enumerate(values) if words.startswith("5:3") and v in (5, 9, 1)]
    assert all(made[j] == values[j] for j in steady)


def test_the_example_in_the_guide_is_valid() -> None:
    guide = (EXAMPLES.parent.parent / "references/tune.md").read_text()
    text = guide.split("## 3. The text")[1].split("```")[1]
    assert list(tune.parse(text).sections) == ["A", "B", "End"]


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
    chord = [tune.frequency(60 + n) for n in (0, 4, 7)]
    assert played == [tune.frequency(72)] + chord * 12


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


def semitones(t: tune.Tune, voice: int = 0) -> Any:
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
    assert t.log(4, 4)[-1][0] // t.tick < 16 + 40  # the bar and the rest of its release
    # From tick 40; the first bar has the click of the volume register
    got = review.review(t, 2, 4, every=1).loudness
    assert got[3, 3][1] < got[4, 4][1] - 30


def test_pulse_sweep_turns_and_goes_on_in_the_next_note() -> None:
    table = make("| @a C4:4 C4:4 | . | .").registers(ring=0)
    width = (table[:40, 2] | table[:40, 3] << 8).tolist()
    assert width[:3] == [0x600, 0x640, 0x680]
    assert max(width) == 0x800
    assert width[20] == width[19]  # not back to the start


def test_a_vibrato_of_constant_steps_starts_with_each_note() -> None:
    t = make("ins z tri adsr 0a 89 vib 8 =c after 3\n| @z C4:4 C4:4 | . | .")
    line = (t.registers(ring=0)[:, :2] @ [1, 256] - tune.frequency(60)).tolist()
    swing = [0, 0, 0, 0, 12, 24, 12, 0, -12, -24, -12, 0, 12, 24]
    assert line[:14] == line[20:34] == swing


def test_skip_row_and_restart_and_tuning() -> None:
    head = "tuning +35\nhr 2 0f 01\nskip row\n"
    ins = "ins z pulse 5ff-800 step 1 start 600 adsr 0a 89 vib 4 =1 after 0\n"
    t = tune.parse(f"tempo 5\nbar 8\n{head}{ins}| @z C4:4 C4:4 | . | .")
    table = t.registers(ring=0)
    assert widths(table)[:12] == [0x600 + n for n in (0, 1, 2, 3, 4, 4, 5, 6, 7, 8, 8, 9)]
    line = (table[:12, :2] @ [1, 256] - tune.frequency(60.35)).tolist()
    assert line == [0, 1, 0, -1, 0, 0, 1, 0, -1, 0, 0, 1]
    assert table[17:20, 5:7].tolist() == [[0x0A, 0x89], [0x0F, 0x01], [0x0F, 0x01]]


def test_part_of_a_tune_starts_with_all_registers() -> None:
    t = make("v9 | @a C4:8 | . | .\nv5 | D4:8 | . | .")
    log = t.log(2, 2)
    assert {reg for _, reg, _ in log[:25]} == set(range(25))
    assert (24, 5) in {(reg, value) for _, reg, value in log[:25]}
    with pytest.raises(ValueError, match="bars 1 to 2"):
        t.log(2, 3)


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
    table = tune.load(path).registers()
    assert hashlib.sha1(table.astype("u1").tobytes()).hexdigest()[:12] == digest


# Reading ----------------------------------------------------------------------------------------


def test_reading_gives_the_written_notes_back() -> None:
    t = tune.load(EXAMPLES / "northern-water.tune")
    reading = transcribe.read(t.log(), bar=48)
    again = tune.parse(reading.text)
    key = lambda x: {(n.voice, n.row, n.pitch) for n in x.notes}  # noqa: E731
    assert key(again) == key(t)
    assert again.tempo == pytest.approx(3.25, abs=1e-3)
    assert min(reading.match.values()) > 97
    assert reading.warnings == []


def test_reading_finds_tied_notes_and_copies() -> None:
    # the notes of one row show how long a row is; the reader makes sections of four bars
    bars = "| @a A4:4 ~B4:4 | @b C4:1 D4:7 | @c D2:4 D2:4\n| C5:8 | up Dm | A2:4 A2:4\n"
    t = make("A:\n" + bars * 2 + "B = A\nC = A v-3")
    reading = transcribe.read(t.log(), bar=8)
    assert "~B4:4" in reading.text
    assert "\nB = A\nC = A v-3\n" in reading.text


def test_reading_finds_slides() -> None:
    body = "| @a C4:4 //G4:2 >:2 | @b C3:8 | .\n| @a E4:1 E4:3 D4:4 | @b G3:8 | .\n"
    reading = transcribe.read(make(body * 4).log(), bar=8)
    assert " C4:4 //G4:2 >:2 |" in reading.text
    assert reading.match["pitch"] == 100


@pytest.mark.parametrize("tempo", [3, 5])
def test_reading_tells_a_quick_bend_from_a_slide(tempo: int) -> None:
    body = "| @a C4:8 /G4:8 | @b :1 C3 D3 . E3 C3 D3 . E3 C3 D3 . E3 C3 D3 . E3 | .\n"
    body += "| @a E4:1 E4:7 //A4:4 >:4 | @b G3:3 A3:13 | .\n"
    reading = transcribe.read(make(f"tempo {tempo}\n" + body * 4, bar=16).log(), bar=16)
    assert " C4:8 /G4:8 " in reading.text
    assert "//A4:4 >:4" in reading.text
    assert reading.match["pitch"] == 100


def test_reading_finds_loops_and_ramps() -> None:
    lines = (
        "ins z pulse 5ff-800 step 4 start 600 reset adsr 0a 89 pitch loop +0 +4 +7\n"
        "ins y saw adsr 0a 68 wave 81 loop 21:4 11:4\nins x tri adsr 0a 79 pitch +12 /+0:12\n"
    )
    t = make(lines + "| @z C4:16 | @y A2:16 | @x C3:4 C3:4 C3:4 C3:4\n" * 6, bar=16)
    reading = transcribe.read(t.log(), bar=16)
    assert min(reading.match.values()) > 97
    assert "loop +0 +4 +7" in reading.text or "loop +4 +7 +0" in reading.text
    assert "wave 81 loop 21:4 11:4" in reading.text
    assert "pitch +12 /+0:12" in reading.text and " pulse 600 /" in reading.text


def test_reading_finds_the_filter() -> None:
    body = "| @f C2:4 E2:4 | @b C4:8 | @c C3:2 .:6\n| @f G2:8 | @b E4:4 D4:4 | @c C3:2 .:6\n" * 4
    reading = transcribe.read(make(FILTERS + body).log(), bar=8)
    found = {ins.filter for ins in reading.tune.instruments.values() if ins.filter}
    assert [(x.mode[0], x.res, x.cutoff.values[:4]) for x in found] == [
        (0x10, 8, [0x480, 0x380, 0x280, 0x200])
    ]
    assert reading.match["filter"] == 100 and reading.warnings == []


def test_reading_writes_the_short_form() -> None:
    long = [
        "filter low1 low 400 res 0",
        "ins a pulse 380-c80 step 40 start 800 adsr 2a c9 vib 8 .1 after 4 hr 2 filter low1",
        "ins b pulse 380-c80 step 40 start 800 adsr 0a 89 vib 8 .1 after 4 hr 2",
        "ins c saw adsr 0a 89",
    ]
    short = transcribe._compact(long)
    assert short == [
        "hr 2",
        long[0],
        long[1].replace(" hr 2", ""),
        "ins b = a adsr 0a 89 filter none",
        "ins c saw adsr 0a 89 hr 3",
    ]
    made = [tune.parse("\n".join([*x, "| @a C4:32 | . | ."])) for x in (long, short)]
    assert made[0].instruments == made[1].instruments


@pytest.mark.parametrize(
    ("values", "words"),
    [
        ([5, 5, 9, 9], "005:2 009"),
        ([5, 6, 7, 8, 9], "005 /009:4"),
        ([5, 6, 7, 8, 1], "005 /008:3 001"),
        ([5, 6, 7, 8, 9, 8, 7, 6] * 3, "005 loop /009:4 /005:4"),
        ([3, *[5, 6, 7, 8] * 3], "003 loop 005 /008:3"),
    ],
)
def test_reading_writes_ramps(values: list[int], words: str) -> None:
    assert transcribe._numbers(values, 0) == words
    played = tune._table("cutoff", words.split(), 0x7FF)
    assert all(abs(played[j] - value) <= 1 for j, value in enumerate(values))


MOVES = {  # what an instrument does, and a word that the reading must have
    "vibrato that grows": ("saw adsr 09 f9 vib 9 .2 after 12 rise 16", "vib 9 0."),
    "vibrato with even steps": ("saw adsr 09 f9 vib 8 =c after 10", "vib 8 =c after 10"),
    "glide": ("saw adsr 09 f9 glide 2", "glide 2"),
    "glide at once": ("saw adsr 09 f9 glide 3 now", "glide 3 now"),
    "arpeggio": ("saw adsr 09 f9 pitch loop +0:2 +4:2 +7:2", "pitch loop +0:2 +4:2 +7:2"),
    "drum": ("wave 81 41 11 adsr 09 f9 pitch =4400 /=0800:12", "pitch =4400 /=08"),
    "detune": ("saw adsr 09 f9 pitch +0 +0.12", "pitch +0 +0.1"),
    "gate": ("saw adsr 09 fa gateoff 9 hr 2 0f 00", "gateoff 9"),
    "restart": ("saw adsr 09 fa hr 2 0f 00", "hr 2 0f 00"),
    "sweep": ("pulse 380-c80 step 24 start 800 adsr 09 f9", "step 24 start 800"),
    "slow sweep": ("pulse 600-a00 step 11 every 2 start 700 adsr 09 f9", "every 2 start 700"),
    "width": ("pulse 400 /900:20 loop /600:10 /900:10 adsr 09 f9", "loop /600:10 /900:10"),
    "pause": ("pulse 380-c80 step 24 start 800 skip row adsr 09 f9", "start 800 skip row"),
    "filter": ("saw adsr 09 f9 filter wah", "low 480 /180:20 300 res f"),
    "filter types": ("saw adsr 09 f9 filter kick", "low+high 1f8:2 low 040 /010:6 band 300 res f"),
}


def test_a_filter_changes_its_type() -> None:
    def types(cutoffs: str) -> list[int]:
        lines = f"filter k {cutoffs} res f mute3\nins z saw adsr 09 a8 filter k\n"
        t = make(lines + "| @z C4:8 | . | .")
        return (t.registers()[:12, 24] >> 4).tolist()

    assert types("low 100") == [9] * 12
    assert types("high 300:2 low+band 080 /040:3 band 200")[:8] == [12, 12, 11, 11, 11, 11, 10, 10]
    # a type holds until the next one in the text, also after `loop`
    assert types("low 100 loop 200 high 300:2") == [9, 9, 12, 12] + [9, 12, 12] * 2 + [9, 12]
    with pytest.raises(tune.TuneError, match="needs a cutoff after it"):
        types("low 100 band")


@pytest.mark.parametrize("name", MOVES)
def test_reading_is_exact(name: str) -> None:
    instrument, word = MOVES[name]
    t = tune.parse(
        "tempo 6\nbar 32\nfilter wah low 480 /180:20 300 res f\n"
        "filter kick low+high 1f8:2 low 040 /010:6 band 300 res f\n"
        f"ins a {instrument}\nins b tri adsr 09 a6\n"
        "v15 | @a C4:8 G4:8 E4:12 .:4 | @b C3:3 D3:5 E3:8 G3:15 A3:1 | .\n"
        "| @a D4:4 F4:4 A4:16 C4:8 | @b C3:32 | .\n"
        "| @a C4:4 E4:4 G4:8 C5:16 | @b C3:4 D3:4 E3:8 G3:16 | .\n"
    )
    reading = transcribe.read(t.log())
    assert word in reading.text
    a, b = t.registers(), reading.tune.registers()
    size = min(len(a), len(b)) - 30  # without the end
    for voice in (0, 1):
        x, y = (table[:size, 7 * voice : 7 * voice + 7] for table in (a, b))
        on = x[:, 4] & 1 > 0
        assert (x[on, 4:] == y[on, 4:]).all()
        cents = 1200 * np.abs(np.log2((x[:, 0] | x[:, 1] << 8) / (y[:, 0] | y[:, 1] << 8)))
        assert np.mean(cents[on] <= 5) >= 0.98
        if voice == 0 and "pulse" in instrument:
            assert (np.abs((x - y)[on, 2] + ((x - y)[on, 3] << 8)) <= 16).all()
    if "filter" in name:
        assert (a[:size, 21:] == b[:size, 21:]).all()


def test_reading_finds_changes_of_the_tempo() -> None:
    part = """v15 | @bass C2:4 G2:4 A#2:2 C3:2 G2:4 | @lead :2 C4 D#4 G4 C5 A#4 G4 F4 D4 | .
v15 | F2:6 G#2:2 C3:4 G#2:4 | @lead :1 C5 D5 D#5 F5 G5:4 F5:3 D#5:1 C5:4 | .
v12 | C2:8 C3:8 | @lead G4:8 ~G#4:4 ~G4:4 | .
v12 | C2:8 G2:8 | @lead F4:7 D4:9 | .
"""
    text = f"""tempo 5
bar 16
ins bass saw adsr 09 a8
ins lead tri adsr 09 a8
A:
{part}tempo 3.5
B:
{part}tempo 7
C = B
"""
    made = tune.parse(text)
    read = transcribe.read(made.log())
    assert [bar.tempo for bar in read.tune.bars] == [5, 5, 3.5, 3.5, 7, 7]
    assert "tempo 3.5\nB = A\ntempo 7\nC = A" in read.text
    assert not read.warnings
    assert min(read.match.values()) == 100


def test_reading_of_a_gate_that_opens_after_the_row() -> None:
    t = make("| @a C4:2 E4:2 G4:4 | . | @b C2:4 G2:4\n" * 4)
    states = t.registers()
    late = states.copy()
    for start in transcribe._ticks(tune.to_log(states), tune.FRAME, 0)[1][0][1::3]:
        late[start, 4] &= 0xFE  # voice 1 opens its gate one tick later
    reading = transcribe.read(tune.to_log(late))
    assert reading.match["note starts"] == 100 and reading.warnings == []


def test_reading_a_player_that_is_called_very_often() -> None:
    t = make("tick 2100\ntempo 40\n" + "| @a C4:2 D4:2 E4:4 | . | @b C2:4 G2:4\n" * 4)
    fast = transcribe.read(t.log(), tick=1050)
    assert fast.tune.tick == 2100 and fast.match["pitch"] > 99


def test_reading_keeps_the_speed_of_other_players() -> None:
    t = make("tick 9828\n" + "| @a C4:2 D4:2 E4:4 | . | @b C2:4 G2:4\n" * 4)
    again = tune.parse(transcribe.read(t.log(), bar=8, tick=9828).text)
    assert again.tick == 9828
    assert again.seconds == pytest.approx(t.seconds, abs=0.1)


# Review -----------------------------------------------------------------------------------------


FAULTY = """
ins click tri adsr 09 a8 wave 81 11
ins slow tri adsr c9 a8
| @click A3:8 | @b C4:8 | @slow C3:8
| A3:8 | C4:8 | C3:8
| A3:8 | C4:8 | C3:1 C3:7
"""


def test_reading_a_recording_that_starts_in_a_note() -> None:
    """The fit can place row 0 before the first tick."""
    t = make("A:\n| @a C4:4 E4:4 | . | .\n| D4:4 F4:4 | . | .")
    states = t.registers()
    hits = [
        transcribe._Hit(n.voice, max(0, t.at(n.row) - 1), 0, 0)
        for n in t.notes  # one tick early
    ]
    match = transcribe._match(t, states[1:], -1, hits, len(hits))
    assert match["note starts"] == 100 and match["pitch"] == 100


def test_review_finds_clicks_and_lost_notes() -> None:
    pytest.importorskip("pyresidfp")
    result = review.review(make(FAULTY))
    assert set(result.clicks) == {("click", 0)}
    assert [(n.voice, n.row) for n in result.quiet] == [(2, 16)]
    assert list(result.loudness) == [(1, 3)]
    assert "click click (voice 1): " in repr(result)
    assert abs(sound.level(result.mix) - result.loudness[1, 3][0]) < 3


def test_review_of_some_bars_and_what_a_change_did(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pyresidfp")
    t = make(FAULTY)
    before = review.review(t, 2, 3)
    assert list(before.loudness) == [(2, 3)]
    assert [(n.voice, n.row) for n in before.quiet] == [(2, 16)]
    assert review.review(t, 2, 3).diff(before) == "nothing changed"
    jobs = []
    popen = review.subprocess.Popen
    monkeypatch.setattr(
        review.subprocess, "Popen", lambda *a, **k: jobs.append(a) or popen(*a, **k)
    )
    after = review.review(t.edit("adsr 09 a8 wave 81 11", "adsr 39 a8"), 2, 3)
    assert len(jobs) == 2  # the mix and voice 1; the other voices are in memory
    changes = after.diff(before)
    assert re.search(r"click click \(voice 1\): \d+ dB on 2 notes -> \d+ dB", changes)


# In a session -----------------------------------------------------------------------------------


def test_everything_prints_short() -> None:
    t = tune.load(EXAMPLES / "northern-water.tune")
    assert len(repr(t)) < 400
    assert repr(t.notes[0]) == "<voice 3 row 0 @pedal D2:48>"
    assert len(repr(transcribe.read(t.log(), bar=48))) < 800


def test_show_and_edit() -> None:
    t = make("A:\nv9 | @a C4:8 | up Dm | .\nB = A\nB.1 | D4:8 | = | =\nC:\n| E4:8 | . | .")
    assert (
        t.show("a", "C") == "ins a pulse 5ff-800 step 40 start 600 adsr 09 a8\nC:\n| E4:8 | . | ."
    )
    assert t.show("B") == "B.1 | D4:8 | = | ="
    assert t.show("Dm", "up").startswith("chord Dm")
    again = t.edit("| E4:8", "| G4:8")
    both = t.edit("start 600", "start 0ff", "step 40", "step 20")  # each alone is a mistake
    assert both.instruments["a"].width == tune.Sweep(0x5FF, 0x800, 0x20, 1, 0xFF)
    assert (t.notes[-1].pitch, again.notes[-1].pitch) == (64, 67)
    with pytest.raises(ValueError, match="not once"):
        t.edit(":8", "")
    with pytest.raises(ValueError, match="nothing is called"):
        t.show("Z")


def test_save_by_the_end_of_the_name(tmp_path: Path) -> None:
    pytest.importorskip("pyresidfp")
    t = make("| @a C4:8 | . | .\n| D4:8 | . | .")
    for name in ("x.tune", "x.wav", "x.sidlog"):
        t.save(tmp_path / name)
    assert tune.load(tmp_path / "x.tune") == t
    assert len(sound.read_wav(tmp_path / "x.wav")) > 0.8 * 48000
    assert sound.read_log(tmp_path / "x.sidlog", 0) == t.log()
    with pytest.raises(ValueError, match="use .tune"):
        t.save(tmp_path / "x.mp3")


def test_text_prints_without_quotes_in_a_session() -> None:
    t = tune.load(EXAMPLES / "slow-waltz.tune")
    name = next(iter(t.instruments))
    reading = transcribe.read(t.log(1, 8), tick=t.tick)
    for text in (t.text, t.show(name), t.edit("tempo", "tempo").text, reading.text):
        assert repr(text) == str(text)


def test_a_review_names_a_voice_that_is_hard_to_hear() -> None:
    pytest.importorskip("pyresidfp")
    lines = "filter thin high 7ff\nins lead saw adsr 00 f0\nins low tri adsr 00 f0"
    bars = "| @lead C4:8 | . | @low C2:8\n| D4:8 | . | D2:8\n| E4:8 | . | E2:8\n"
    clear = review.review(make(f"{lines}\n{bars}"))
    buried = review.review(make(f"{lines} filter thin\n{bars}"))
    assert clear.buried == [] and "hard to hear" not in repr(clear)
    assert [(voice, a, b) for voice, a, b, _ in buried.buried] == [(2, 1, 3)]
    assert "hard to hear: voice 3 bars 1-3: " in repr(buried)
    assert "hard to hear: voice 3 bars 1-3: none -> " in repr(buried.diff(clear))
    # only in the bars where a note starts, and without the bars after them
    rest = "| D4:8 | . | .\n"
    held = f"{lines} filter thin\n{rest * 2}| D4:8 | . | @low C2:8\n" + "| D4:8 | . | >:8\n" * 3
    held = held.replace("D4", "@lead D4")
    found = review.review(make(held), every=2).buried
    assert [x[:3] for x in found] == [(2, 3, 4)]
    assert review.review(make(held), 4, 6, every=3).buried == []


def test_a_cancelled_review_stops_its_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    started = []
    popen = subprocess.Popen

    def sleeper(command: list[str], **options: object) -> object:
        started.append(popen([sys.executable, "-c", "import time; time.sleep(60)"], **options))  # type: ignore
        return started[-1]

    monkeypatch.setattr(review, "_cache", {})
    monkeypatch.setattr(review.subprocess, "Popen", sleeper)
    t = tune.load(EXAMPLES / "slow-waltz.tune")
    threading.Timer(1, os.kill, (os.getpid(), signal.SIGINT)).start()
    begin = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        review.review(t, 1, 2)
    assert time.monotonic() - begin < 10
    assert len(started) == 4 and all(p.wait(5) is not None for p in started)


def fast_cutoff(wave: str, note: str = "C3") -> list[tuple[int, int]]:
    """Samples of `fm` in bar 1; bar 2 has a plain filter."""
    t = tune.parse(f"""tempo 4
bar 16
filter grain low 190 fm 70
filter plain low 400
ins a {wave} adsr 00 f0
| . | . | @a {note}:16 | grain:16
| . | . | > | plain:16""")
    end = t.at(16) * t.tick
    log = t.log()
    after = [(cycle, value) for cycle, reg, value in log if reg == 22 and cycle >= end]
    assert [value for _, value in after] == [0x80]
    assert not [w for w in t.log(2, 2) if w[1] == 22 and w[2] != 0x80]
    return [(cycle, value) for cycle, reg, value in t.log(1, 1) if reg == 22]


@pytest.mark.parametrize("wave", ["tri", "saw", "pulse 800"])
def test_fm_follows_the_wave_of_voice_3(wave: str) -> None:
    samples = fast_cutoff(wave)
    assert {b - a for (a, _), (b, _) in zip(samples, samples[1:], strict=False)} == {160}
    values = [value for _, value in samples[20:]]  # voice 3 has its pitch from here
    assert min(values) in (0x32, 0x33) and max(values) in (0x32 + 0x6E, 0x32 + 0x6F)
    steps = [b - a for a, b in zip(values, values[1:], strict=False)]
    period = tune.sound.PAL / 160 / 130.8  # samples in a wave of C3
    if wave == "tri":  # up and down at the same speed
        assert max(map(abs, steps)) <= 6
    elif wave == "saw":  # up, and one fall in each wave
        falls = sum(step < 0 for step in steps)
        assert falls == pytest.approx(len(steps) / period, abs=1.5)
    else:
        assert len(set(values)) == 2


def test_a_new_note_glides_after_its_first_tick_or_now() -> None:
    def way_left(option: str) -> list[float]:
        t = tune.parse(f"tempo 4\nbar 8\nins a saw adsr 09 a8 {option}\n| @a C4:4 C5:4 | . | .")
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
    with pytest.raises(tune.TuneError, match=message):
        tune.parse(f"tempo 4\nbar 4\n{line}\nins b tri adsr 00 f0\n| @b C4:4 | . | .")


def test_reading_keeps_one_note_between_long_rows() -> None:
    lines = "| @a C4:4 E4:4 G4:8 | . | @b C2:8 G2:8\n" * 6 + "| @a C4:1 D4:3 G4:12 | . | @b C2:16"
    reading = transcribe.read(make(lines, bar=16).log())
    assert reading.match["note starts"] == 100 and reading.warnings == []


def short_filter(control: int) -> list[tuple[int, int, int]]:
    """Four notes with the filter on in 3 of their 24 ticks."""
    states = make("| @a C4:4 D4:4 E4:4 G4:4 | . | .\n", bar=16).registers()
    for start in transcribe._ticks(tune.to_log(states), tune.FRAME, 0)[1][0]:
        states[start : start + 3, 22:25] = 0x80, 0x81, control
    return tune.to_log(states)


def test_reading_a_filter_that_is_hardly_on() -> None:
    reading = transcribe.read(short_filter(0x1F))
    assert reading.match["filter"] == 0 and "\nfilter" not in reading.text


def test_reading_types_of_a_filter() -> None:
    def words(*ticks: tuple[int, int]) -> str:
        cutoff, mode = np.array(ticks).T
        return transcribe._with_types(transcribe._typed(cutoff, mode).tolist())

    assert words((0x400, 0x10), (0x200, 0), (0x300, 0x20)) == "low 400 200 band 300"
    assert words((0x200, 0), (0x300, 0x20)) == "band 200 300"
    # no ramp goes from one type to another
    steps = [(0x7F0, 0x10), (0x7F8, 0x10), (0, 0x20), (8, 0x20), (0x10, 0x20)]
    assert words(*steps) == "low 7f0 7f8 band 000 008 010"
    assert "/" not in words((0x100, 0x10), (0x100, 0x20), (0x100, 0x30), (0x100, 0x40))


def test_reading_a_note_before_the_first_whole_row() -> None:
    hit = transcribe._Hit(0, 0, 20, 18)
    transcribe._place([hit], transcribe._Time(8, -1, [6.0], 40))
    assert (hit.start, hit.row) == (0, 0)


def test_reading_very_high_notes_of_an_ntsc_machine() -> None:
    states = make("| @a C4:2 E4:2 G4:4 | . | @b C2:4 G2:4\n" * 4).registers()
    states[:, 0], states[:, 1] = 0, 0xFE
    log = tune.to_log(states, 17095)
    run = sound.SidRun("", "", "", 1, 1, None, sound.NTSC, 17095, log, [], b"")
    reading = transcribe.read(run)
    assert "voice 1 is too high for a PAL machine in places" in reading.warnings
    assert min(note.pitch for note in reading.tune.notes if note.voice == 0) >= 107


def test_reading_does_not_change_notes_to_save_text() -> None:
    # one short melody bends into its notes, the other does not
    t = make(
        "ins d pulse 800 adsr 09 a8 pitch +0:5 +3:3 +8\n"
        "ins e = d pitch -1:4 +0\nins f = d pitch +0\n"
        + "| @f C4:1 D4:1 E4:2 G4:4 | @b C3:8 | .\n" * 8
        + "| @d C4:4 A#3:4 | @b C3:8 | .\n| @e C4:2 D4:2 G4:4 | @b C3:8 | .\n",
        bar=8,
    )
    reading = transcribe.read(t.log())
    a, b = t.registers(), reading.tune.registers()
    size = min(len(a), len(b)) - 30
    on = a[:size, 4] & 1 > 0
    x, y = (transcribe._pitch(table[:size], 0)[on] for table in (a, b))
    assert np.abs(x - y).max() < 0.5
