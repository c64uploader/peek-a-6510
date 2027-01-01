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

EXAMPLES = Path(__file__).parent.parent / "skills/peek-a-6510/examples/songs"
HEAD = """
tempo 5
bar 8
sound a wave 41* adsr 09/a8 width 5ff..800 +40 from 600
sound b wave 11* adsr 0a/89
sound c wave 81 21* adsr 0a/68 hr 2
chord Dm D3 F3 A3
fig up = @b 1:2 2:2 3:2 .:2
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


def test_figures_count_the_notes_that_they_get() -> None:
    assert pitches(make("| . | up(Dm) | ."), 1) == [(0, 2, "D3"), (2, 2, "F3"), (4, 2, "A3")]


def test_a_figure_does_not_change_the_sound_after_it() -> None:
    t = make("| . | @a C4:8 | .\n| . | up(Dm) | .\n| . | C4:8 | .")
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


def test_a_section_comes_again_higher() -> None:
    body = "A:\n| @a C4:4 /D4:1 ~D4:3 | up(Dm) | @b C2:4 .:4\nB = A +3\nB.1 | = | = | C2:8\n"
    body += "C = A v-2 -12"
    t = make(body)
    assert [(n.pitch, n.ties) for n in t.notes if n.voice == 0] == [
        (60, [(4, 62), (5, 62)]),
        (63, [(4, 65), (5, 65)]),
        (48, [(4, 50), (5, 50)]),
    ]
    assert [p for *_, p in pitches(t, 1)] == ["D3", "F3", "A3", "F3", "G#3", "C4", "D2", "F2", "A2"]
    assert [p for *_, p in pitches(t, 2)] == ["C2", "C2", "C1"]
    chords = "sound q wave 41* adsr 09/a8 arp 2\nA:\n| @q [Dm]:8 | . | .\nB = A +2"
    first, second = make(chords).notes
    assert (first.pitch, second.pitch) == (50, 52) and first.tables == second.tables


def test_all_mistakes_are_reported_with_their_lines() -> None:
    text = problems("| @a C4:7 | . | .\n| @x C4:8 | . | .\n| H4:8 | . | .\n| C4:8 | .")
    assert [line.split(":")[0] for line in text.splitlines()] == [f"line {n}" for n in range(9, 13)]
    assert "7 long, but a bar is 8" in text
    assert "unknown sound `@x`" in text


def test_a_mistake_is_reported_once() -> None:
    bad = "sound z wave 41* width 800..500 +4 adsr 09/a8\n"
    assert len(problems(bad + "A:\n| @z C4:8 | . | .\n| D4:8 | . | .\nB = A 2").splitlines()) == 1
    assert len(problems("| C4:8 | . | .\n| D4:8 | . | .\nA.2 | = | = | =").splitlines()) == 1


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("| @a .:4 ~C4:4 | . | .", "no note to go on from"),
        ("| C4:8 | . | .", "no sound chosen"),
        ("sound z wave 41*", "`adsr` is missing"),
        ("sound z adsr 09/a8", "`wave` is missing, such as `wave 41*`"),
        ("sound z wave 41* adsr 09", "cannot read `09` in `adsr`"),
        ("sound z wave 41* adsr 09 a8", "write `adsr 09/a8`"),
        ("sound z wave 41* adsr", "`adsr` needs a value"),
        ("sound z pulse 800 adsr 09/a8", "`pulse` is written as a number: `wave 41*`"),
        ("sound z vibe 3", "unknown part `vibe`"),
        ("sound z wave 11* wave 41* adsr 09/a8", "`wave` is there twice"),
        ("sound z wave 11*\n  adsr 09/a8\n  adsr 09/a8", "line 11: `adsr` is there twice"),
        ("sound z wave 11*\n  adsr 09/zz", "line 10: cannot read `09/zz`"),
        ("sound z wave 11*\n  hr 2", "line 9: `adsr` is missing"),
        ("sound z wave 11* adsr 09/a8\nhr 2", "indent the line below its `sound NAME`"),
        ("filter z soft cutoff 200", "starts with low, band or high"),
        ("filter z low res 8", "the cutoff is missing"),
        ("filter z low 200", "the list of values is `cutoff 600 ...`"),
        ("filter z low cutoff 800", "from 0 to 7ff"),
        ("filter z low res 10 cutoff 200", "cannot read `10` in `res`"),
        ("filter z low voices 4 cutoff 200", "some of 1 2 3"),
        ("filter z low cutoff 200 cutoff 300", "`cutoff` is there twice"),
        ("filter vib low cutoff 200", "is a keyword"),
        ("sound z wave 11* adsr 09/a8 filter wah", "needs the name of a filter"),
        ("| @a C4:8 | . | . | wah:8", "filter: cannot read `wah:8`"),
        ("filter z low cutoff 200\n| @a C4:8 | . | . | z:7", "7 long, but a bar is 8"),
        ("| @a C4:8 | . | . | . | .", "found 5"),
        ("sound z wave 41* width 800 reset adsr 09/a8", "cannot read `reset`"),
        ("sound z wave 41* width 5ff..800 +4 reset 3 adsr 09/a8", "cannot read `3` in `width`"),
        ("sound z wave 41* width 5ff..800 adsr 09/a8", "needs its step"),
        ("sound z wave 41* width 5ff..800 -4 adsr 09/a8", "only a sweep with `reset` starts down"),
        ("sound z wave 41* width 380-c80 step 12 adsr 09/a8", "is written `width 380..c80 +12`"),
        ("sound z wave 41* width 20 /90 adsr 09/a8", "a ramp needs its ticks"),
        ("sound z wave 11 /41:4 adsr 09/a8", "`wave` has no ramps"),
        ("sound z wave 11* adsr 09/a8 pitch +0 ()*", "an empty group"),
        ("sound z wave 11* adsr 09/a8 pitch (+0 +1", "`(` without `)`"),
        ("sound z wave 11* adsr 09/a8 pitch +0 +1)*", "`)` without `(`"),
        ("sound z wave 11* adsr 09/a8 pitch (+0 +1)", "a group ends with `)*` or `)x3`"),
        ("sound z wave 11* adsr 09/a8 pitch (+0)* (+1)*", "two stars"),
        ("sound z wave 11* adsr 09/a8 pitch (+0* +1)x2", "a star inside of a group"),
        ("sound z wave 11* adsr 09/a8 pitch +1* +0", "only `wave` and `adsr` have an end"),
        (
            "sound z wave 41* 40 41 adsr 09/a8",
            "`wave` ends with `41`: this last value must be even",
        ),
        ("sound z wave 41* adsr 09/a8 width 800 +20*200", "go past 0 or fff"),
        ("filter f low cutoff 040 -20*8", "go past 0 or 7ff"),
        ("sound z wave 41* 40*200 20*100 adsr 09/a8", "up to 255 ticks"),
        ("sound z wave 41* 40*2 adsr 09/a8 hr 3", "write the end in `wave`, or `hr`, not both"),
        ("sound z wave 11* adsr 09/a8 pitch +12 /=1000:4", "`=` at both ends, or at none"),
        ("sound z wave 41* width 800*0 adsr 09/a8", "1 to 65535 ticks"),
        ("sound z wave 41* width +20 800* adsr 09/a8", "starts with a value"),
        ("sound z wave 41* width /800:4 adsr 09/a8", "starts with a value"),
        ("sound z wave 11* adsr 09/1a8", "use `2a/c9`"),
        ("sound z wave 11* adsr 09/A8", "cannot read `09/A8`"),
        ("sound z wave $41* adsr 09/a8", "hex is written `41`"),
        ("sound z wave 141* adsr 09/a8", "from 0 to ff"),
        ("sound z wave 41* width 380..c80 +12 from 0x40 adsr 09/a8", "hex is written `40`"),
        ("sound z wave 81:3 11* adsr 09/a8", "use `81*3`"),
        ("sound z wave 41* width 5..8 +1 adsr 09/a8", "limits of three digits"),
        ("sound z = y adsr 09/a8", "unknown sound `@y`"),
        ("sound z = z", "needs another sound"),
        ("sound z wave 11* adsr 09/a8 hr 2 0f 00", "`hr` takes one value"),
        ("sound z wave 11* adsr 09/a8 vib 7 =c", "even number of ticks"),
        ("sound z wave 11* adsr 09/a8 vib 8 =c rise 4", "`rise` needs a depth"),
        ("sound z wave 11* adsr 09/a8 vib 8", "needs its ticks and its depth"),
        ("sound z wave 11* adsr 09/a8 skip 2", "write `skip row`"),
        ("default hr 2", "before the first `sound`"),
        ("default pitch +1", "`pitch` belongs in a sound"),
        ("tuning 35", "such as `tuning +35`"),
        ("| @a C4:4 .4 | . | .", "write `.:4` instead of `.4`"),
        ("| @a C4:4 //D4:4 | . | .", "write `/D4:4`: it reaches the note after 4 rows"),
        ("| @a [C4 E4]:8 | . | .", "needs a sound with `arp 2`"),
        ("| @a []:8 | . | .", "no notes in the brackets"),
        ("| . | up(Em) | .", "chords: Dm"),
        ("| . | up(D3 F3) | .", "`up` uses note 3, but gets 2"),
        ("| . | down(Dm) | .", "no figure `down`; figures: up"),
        ("| . | up:8 | .", "`up` needs its notes"),
        ("fig two = up(Dm)", "a figure cannot use another one"),
        ("fig two = @x 1:4", "unknown sound `@x`"),
        ("fig two = 1:4 2", "`2` has no length"),
        ("fig two = 1:8\n| two(C4) | . | .", "no sound chosen yet for `two`"),
        ("B = Q", "no section Q"),
        ("", "no music"),
    ],
)
def test_mistakes(line: str, message: str) -> None:
    assert message in problems(line)


def test_a_rest_goes_on() -> None:
    assert pitches(make("| > | . | .\n| @a C4:4 .:2 >:2 | . | .")) == [(8, 4, "C4")]


def test_parts_for_all_sounds_and_from_another_one() -> None:
    t = music.parse("""tempo 5
bar 8
default hr 2 skip row glide 2 now vib 8 .1 rise 5
filter f low cutoff 400
sound a wave 41* adsr 2a/c9 width 380..c80 +40 from 800 filter f
sound b = a adsr 0a/89 wave 41*12 40*
sound c = b hr 3 glide 0 vib 0 wave 41* skip none filter none width 800
sound d = a wave 41* 40*4
sound e = d hr 1
sound f = a adsr 0a/89* 0f/00*2
sound g = b vib 8 =c
| @a C4:8 | . | .""").instruments
    a, b, c, d, e, f, g = t.values()
    assert (a.end, a.skip_row, a.glide, a.glide_now) == (2, True, 2, True)
    assert (a.control_end, a.envelope_end) == ((0x40, 0x40), (0, 0))
    assert a.vibrato == (8, 0.1, 10, 5) and a.width == b.width == d.width == g.width
    assert (b.envelope.values, b.control.values[11:], b.filter) == (
        [0x0A89],
        [0x41, 0x40],
        a.filter,
    )
    assert (c.end, c.skip_row, c.glide, c.vibrato, c.filter) == (3, False, 0, None, None)
    assert (c.control.values, c.width) == ([0x41], instrument.Table((instrument.Row(0x800),)))
    # a written end takes the place of `hr`, and the other way round
    assert (d.control_end, d.envelope_end) == ((0x40,) * 4, ())
    assert (e.control_end, e.envelope_end) == ((0x40,), (0,))
    assert (f.control_end, f.envelope_end) == ((), (0x0F00, 0x0F00))
    assert (g.vibrato, g.vibrato_step) == ((8, 0.0, 10, 0), 12)


def test_the_parts_of_a_sound_on_lines_below_it() -> None:
    line = make("sound z = b wave 81 41* width 800 hr 2\n| @z C4:8 | . | .")
    below = """sound z = b
  wave 81 41*  # a click

# not a part
  width 800
\thr 2
  | @z C4:8 | . | ."""
    assert make(below).instruments == line.instruments


@pytest.mark.parametrize(
    ("words", "values"),
    [
        ("5 /9:4", [5, 6, 7, 8, 9, 9]),
        ("5*3 /9:4 9*2 1*", [5, 5, 5, 6, 7, 8, 9, 9, 9, 1, 1]),
        ("5 (/9:4 /5:4)*", [5, 6, 7, 8, 9, 8, 7, 6, 5, 6, 7]),
        ("5 (+1*4 -1*4)*", [5, 6, 7, 8, 9, 8, 7, 6, 5, 6, 7]),
        ("5 /7:2 (/9:2 7*2)*", [5, 6, 7, 8, 9, 7, 7, 8, 9, 7, 7, 8]),
        ("5 (/9:4 1)*", [5, 6, 7, 8, 9, 1, 3, 5, 7, 9, 1, 3]),
        ("5 (+2 +1 1)*", [5, 7, 8, 1, 3, 4, 1, 3]),
        ("3 (5 /9:4)*", [3, 5, 6, 7, 8, 9, 5, 6]),
        ("3 +2*", [3, 5, 7, 9, 11, 13]),
        ("3 (+2 +0)*", [3, 5, 5, 7, 7, 9, 9, 11]),
        ("(1 2*2)x2 3", [1, 2, 2, 1, 2, 2, 3, 3]),
        ("(1 (2 3)x2)*", [1, 2, 3, 2, 3, 1, 2, 3]),
        ("1 +1x", None),
    ],
)
def test_lists(words: str, values: list[int] | None) -> None:
    if values is None:
        with pytest.raises(ValueError, match="cannot read"):
            score._list("width", words)
        return
    table = score._list("width", words).table
    assert [table[j] for j in range(len(values))] == values
    assert table[300] == [*table.values, *(table[j] for j in range(len(table.values), 301))][300]


def test_the_end_of_a_note_and_a_short_note() -> None:
    """A note that is too short has all of the end, and the first ticks of the start."""
    lines = "sound z\n  wave 09 81 41* 40 20*2\n  adsr 1a/89 2b/c9* 0f/00*2\n"
    table = make(lines + "| @z C4:2 C4:1 C4:5 | . | .").registers(ring=0)[:, 4:7].tolist()
    start, end = [[9, 0x1A, 0x89], [0x81, 0x2B, 0xC9]], [[0x40, 0x2B, 0xC9], *[[0x20, 15, 0]] * 2]
    assert table[:10] == start + [[0x41, 0x2B, 0xC9]] * 5 + end
    assert table[10:15] == start + end


def test_a_ramp_has_whole_steps_and_arrives() -> None:
    for a, b, ticks in ((0x600, 0x180, 20), (0x35, 0x36, 72), (900, 5, 444), (7, 7, 9)):
        rows = instrument.ramp(a, b, ticks)
        line = np.array(instrument.Table((instrument.Row(a), *rows)).values)
        assert (len(line), line[-1]) == (ticks + 1, b)
        assert np.abs(line - np.linspace(a, b, ticks + 1)).max() <= instrument.RAMP / 4 + 1


# Chords and figures -----------------------------------------------------------------------------


def tones(body: str, count: int, voice: int = 0) -> list[int]:
    """Semitones from C4 in the first ticks."""
    line = semitones(make("sound z wave 41* adsr 0a/89 arp 2\n" + body), voice)[:count]
    return [round(float(x) - 60) for x in line]


def test_a_chord_is_a_note() -> None:
    assert tones("| @z [C4 Eb4 G4]:8 | . | .", 8) == [0, 0, 3, 3, 7, 7, 0, 0]
    assert tones("| @z [Dm]:8 | . | .", 6) == [-10, -10, -7, -7, -3, -3]
    assert tones("| @z C4:8 | . | .", 6) == [0] * 6  # also a plain note
    assert tones("sound y = z arp 1 2 3\n| @y [C4 E4 G4]:8 | . | .", 8) == [0, 4, 4, 7, 7, 7, 0, 4]
    # `+0` in `pitch` is the tone that is due
    line = tones("sound y = z pitch +12*3 +0*\n| @y [C4 E4]:8 | . | .", 8)
    assert line == [12, 12, 12, 4, 0, 0, 4, 4]


def test_a_tied_chord_has_no_attack_and_goes_on() -> None:
    body = "| @z [C4 E4]:1 ~[C4 F4]:1 ~D4:6 | . | ."
    assert tones(body, 14) == [0, 0, 4, 4, 0, 0, 5, 5, 0, 0, 2, 2, 2, 2]
    # the same place in the round, also after two chords and from another bar
    body = "| @z [C4 E4 G4]:3 ~[C4 F4 A4]:2 ~[D4 F4 A4]:3 | . | .\n| ~[C4 E4 G4]:8 | . | ."
    line, places = tones(body, 50), [j // 2 % 3 for j in range(50)]
    chords = [(0, 4, 7)] * 15 + [(0, 5, 9)] * 10 + [(2, 5, 9)] * 15 + [(0, 4, 7)] * 10
    assert line == [chord[n] for chord, n in zip(chords, places, strict=True)]
    # after a single note it starts
    assert tones("| @z C4:3 ~[C4 E4]:5 | . | .", 19) == [0] * 15 + [0, 0, 4, 4]
    t = make("sound z wave 41* adsr 0a/89 arp 2\n" + body)
    assert (t.registers(ring=0)[:37, 4] == 0x41).all()
    assert "cannot slide" in problems("sound z = a arp 2\n| @z [C4 E4]:4 /C4:4 | . | .")
    assert "cannot slide" in problems("sound z = a arp 2\n| @z C4:4 /[C4 E4]:4 | . | .")
    assert "has no `arp`" in problems("sound z = a arp 2\n| @a C4:4 @z ~[C4 E4]:4 | . | .")
    wrong = "sound z = a arp 1 2\n| @z [C4 E4 G4]:8 | . | ."
    assert "has 3 tones, but the `arp` of `z` has 2" in problems(wrong)


def test_a_figure_changes_its_sound_and_takes_notes() -> None:
    beat = "fig beat = :2 @a 1 @b 1 @c 2:1 C6:1 @b ~2\n"
    t = make(beat + "| @b C4:8 | beat(F2 C3) | beat(Dm)\n| D4:8 | . | .")
    mine = [(n.instrument.name, registers.note_name(n.pitch)) for n in t.notes if n.voice == 1]
    assert mine == [("a", "F2"), ("b", "F2"), ("c", "C3"), ("c", "C6")]
    assert pitches(t, 2)[0] == (0, 2, "D3")
    assert "a figure has its own" in problems(beat + "| @b beat(F2 C3):8 | . | .")
    # a chord of its notes on one voice
    chord = "sound arp wave 41* adsr 09/86 arp 2\nchord F A3 C4 F4\n"
    stab = make(chord + "fig stab = @arp [1 2 3]:4 .:2 [3 1]:2\n| stab(F) | . | .")
    written = make(chord + "| @arp [F]:4 .:2 [F4 A3]:2 | . | .")
    assert (stab.registers() == written.registers()).all()
    # without a sound of its own, that of the voice
    plain = make("fig two = :4 1 2\n| @c two(C4 G4) | . | .")
    assert {n.instrument.name for n in plain.notes} == {"c"}


def filled(text: str) -> str:
    """A text of the guide with a value for each placeholder."""
    values = {
        "TITLE": "A name", "BAR": "16", "ROWS": "8", "TEMPO": "6", "TICKS": "4", "VOLUME": "15",
        "TYPE": "low", "RES": "8", "CUTOFF": "600", "STEP": "20", "LOW": "300", "HIGH": "c00",
        "START": "400", "DEPTH": "0.1", "WAVE": "41", "GATE_OFF": "40", "AD": "09", "SR": "a8",
        "FREQUENCY": "2000", "NOTE": "C4", "CHORD": "Xm", "FIG": "shape", "SOUND": "tone",
        "OTHER": "other", "FILTER": "sweep", "LONG": "8", "SHORT": "6",
    }  # fmt: skip

    def value(m: re.Match[str]) -> str:
        return values.get(m[1]) or m[1].title().replace("_", "")  # <SOUND_1>: a name

    return re.sub(r"<([A-Z]+(?:_[A-Z]+)*(?:_\d)?)>", value, text)


def test_the_examples_in_the_guide_are_valid() -> None:
    guide = (EXAMPLES.parent.parent / "references/music-score.md").read_text()
    form = guide.split("```tune\n")[1].split("```")[0]
    t = music.parse(filled(form))
    assert list(t.sections) == ["Part1", "Part2"] and len({n.voice for n in t.notes}) == 3
    with pytest.raises(ValueError, match="line 1: `<TITLE>` is a placeholder"):
        music.parse(form)
    rest = guide.split("## Bars")[1]
    rows = re.findall(r"^\| (.+?) \| .*\|$", rest.split("## Sections")[0], re.M)
    bars = [x.strip("`") for x in rows if x.startswith("`")]
    head = "tempo 6\nbar 16\nsound bass wave 21* adsr 09/96 arp 2\nsound kick = bass\n"
    head += "| @bass C4:16 | . | .\n"
    for bar in bars:
        music.parse(f"{head}| {bar} | . | .\n")
    recipes = filled(rest.split("## Sounds")[1].split("\n`wave`, `adsr`")[0]).splitlines()
    parts = [x.split("`")[1] for x in recipes if x.startswith("| `")]
    head = "tempo 6\nbar 16\nfilter sweep low res 8 cutoff 600\nsound other wave 41* adsr 09/a8\n"
    for part in parts:
        line = part if part.startswith("sound") else f"sound tone = other {part}"
        music.parse(f"{head}{line}\n| @tone C4:16 | . | .\n")
    assert len(bars) == 12 and len(parts) == 12


def test_the_parts_of_a_sound_come_in_any_order() -> None:
    usual = make("sound z width 800 wave 81 41* adsr 09/a8 vib 8 0.1\n| @z C4:8 | . | .")
    other = make("sound z wave 81 41 vib 8 .1 adsr 09/a8 width 800\n| @z C4:8 | . | .")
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
    t = make("sound z wave 11* adsr 0a/89 pitch +12 (+0 +4 +7)*\n| @z C4:8 | . | .")
    table = t.registers(ring=0)
    played = (table[:37, 0] | table[:37, 1] << 8).tolist()
    chord = [registers.frequency(60 + n) for n in (0, 4, 7)]
    assert played == [registers.frequency(72)] + chord * 12


def test_ramps_have_no_step_at_the_turns_of_a_loop() -> None:
    line = "sound z wave 41* width 200 (/a00:100 /200:100)* adsr 0a/89\n"
    t = make(line + "| @z C4:8 | . | .\n" + "| > | . | .\n" * 14)
    width = widths(t.registers(ring=0))[:590]
    assert (min(width), width[0], width[200]) == (512, 512, 512) and max(width) in (2559, 2560)
    assert max(abs(b - a) for a, b in zip(width, width[1:], strict=False)) <= 22
    assert width[200:400] == width[:200]


def test_a_sweep_between_exact_widths() -> None:
    t = make("sound z wave 41* width 380..c80 +12 from 800 adsr 09/a8\n| @z C4:64 | . | .", bar=64)
    width = widths(t.registers(ring=0))[:300]
    assert (min(width), max(width)) == (0x380, 0xC80)
    assert width[64] == 0xC80 and width[192] == 0x380 and width[256] == 0x800
    for wrong in (
        "width 010..c80 +40",
        "width 380..ff0 +20",
        "width 380..c80 +40 from 03e",
    ):
        assert "step" in problems(f"sound z wave 41* {wrong} adsr 09/a8\n| @z C4:8 | . | .")


def test_the_end_of_a_ramp_stays() -> None:
    table = make("sound z wave 41* width 20 /90:12 adsr 0a/89\n| @z C4:8 | . | .").registers(ring=0)
    width = widths(table)
    assert width[0] == 0x20 and width[11] < 0x90 and set(width[12:37]) == {0x90}
    assert width == sorted(width)


def test_reset_starts_a_sweep_again_but_not_on_a_tied_note() -> None:
    line = "sound z wave 41* width 5ff..800 +4 from 600 reset adsr 0a/89\n"
    width = widths(make(line + "| @z C4:2 ~D4:2 E4:4 | . | .").registers(ring=0))
    assert width[:20] == list(range(0x600, 0x650, 4))
    assert width[20:25] == [0x600, 0x604, 0x608, 0x60C, 0x610]
    chord = make(line + "| @z C4:8 | .:2 @z E4:6 | .").registers(ring=0)  # a sweep for each voice
    assert widths(chord)[10] == 0x628 and widths(chord, 1)[10] == 0x600
    down = make("sound z wave 41* width 5f0..800 -8 reset adsr 0a/89\n| @z C4:8 | . | .")
    assert widths(down.registers(ring=0))[:3] == [0x800, 0x7F8, 0x7F0]


FILTERS = """
filter wah low res 8 cutoff 480 380 280 200*
filter pad band+high res f voices 1 2 cutoff 100 /140:4
sound f wave 21* adsr 0a/a8 filter wah
sound g wave 11* adsr 0a/a8 filter pad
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
    line = semitones(make("| @b C4:8 | . | .\n| /G4:8 | . | ."))
    assert np.abs(line[:40] - 60).max() < 0.05
    steps = np.diff(line[39:80])
    assert np.abs(steps - 7 / 40).max() < 0.03
    assert abs(line[79] - 67) < 0.02 and line[78] < 66.9
    down = semitones(make("| @b C4:2 /G3:2 >:2 /C4:2 | . | ."))
    assert abs(down[19] - 55) < 0.02 and np.ptp(down[19:30]) < 0.001
    assert abs(down[39] - 60) < 0.02


def test_a_slide_starts_from_the_note_before() -> None:
    t = make("| @b C4:2 ~E4:2 /G4:4 | . | .")
    assert (t.registers(ring=0)[:37, 4] == 0x11).all()  # no attack
    line = semitones(t)
    assert abs(line[19] - 64) < 0.02 and abs(line[20] - 64 - 3 / 20) < 0.03
    assert "no note to go on from" in problems("| @b .:8 | . | .\n| /G4:8 | . | .")
    assert "no note to go on from" in problems("| @b C4:4 .:2 /G4:2 | . | .")
    for word in ("~/G4", "/~G4"):
        assert "cannot read the note" in problems(f"| @b C4:4 {word}:4 | . | .")


def test_the_tempo_changes_at_a_bar() -> None:
    t = make("| @b C4:8 | . | .\ntempo 4\n| D4:4 E4:4 | . | .\ntempo 2.5\n| C4:8 | . | .")
    assert [t.at(row) for row in (0, 8, 12, 16, 24)] == [0, 40, 56, 72, 92]
    assert t.seconds == pytest.approx(92 * t.tick / sound.PAL)
    assert [bar.tempo for bar in t.bars] == [(5,), (4,), (2.5,)]
    assert "tempo 5, 4, 2.5;" in repr(t)
    gates = t.registers(ring=0)[:, 4] & 1
    assert [i for i in range(1, 92) if gates[i] > gates[i - 1]] == [40, 56, 72]
    volumes = make("v9 | @b C4:8 | . | .\ntempo 4\nv5 | D4:8 | . | .").registers(ring=0)[:, 24]
    assert set(volumes[:40]) == {9} and set(volumes[40:72]) == {5}


def test_rows_that_take_turns() -> None:
    t = make(
        "tempo 8 6\n| @b C4:1 D4:1 E4:6 | . | .\n"
        "tempo 4 3 3 2\n| D4:8 | . | .\ntempo 5\n| > | . | ."
    )
    assert [t.at(row) for row in range(9)] == [0, 8, 14, 22, 28, 36, 42, 50, 56]
    assert [t.at(row) for row in range(8, 18)] == [56, 60, 63, 66, 68, 72, 75, 78, 80, 85]
    assert "tempo 8 6, 4 3 3 2, 5;" in repr(t)
    gates = t.registers(ring=0)[:, 4] & 1
    assert [i for i in range(1, 120) if gates[i] > gates[i - 1]] == [8, 14, 56]


def test_uneven_rows_do_not_drift() -> None:
    t = make("tempo 4.3 3.3 2.1 1.2\n" + "| @b C4:8 | . | .\n" * 200)
    assert t.at(1600) == round(400 * 10.9)
    t = make("tempo 1.3 1 1 1\n| @b C4:8 | . | .")
    assert len(t.row_ticks) == 8  # no two rows start in one tick


def test_mistakes_in_rows_that_take_turns() -> None:
    bar = "| @b C4:{0} | . | .\n"
    assert "one number, or 2 or 4" in problems("tempo 8 6 7\n" + bar.format(8))
    assert "not `x`" in problems("tempo 8 x\n" + bar.format(8))
    assert "too small" in problems("tempo 8 0.5\n" + bar.format(8))
    for text in ("tempo 8 6\n| . | . | .", "| . | . | .\ntempo 8 6\n| . | . | ."):
        with pytest.raises(music.TuneError, match="multiple of 2, not 7"):
            music.parse("bar 7\n" + text)


def test_a_copy_keeps_its_tempo_changes() -> None:
    bars = "| @b C4:8 | . | .\ntempo 4\n| D4:8 | . | ."
    t = make(f"A:\n{bars}\nB = A\ntempo 6\nC = A")
    assert [bar.tempo for bar in t.bars] == [(n,) for n in (5, 4, 4, 4, 6, 4)]


def test_mistakes_in_tempo_changes() -> None:
    bar = "A:\n| @b C4:8 | . | .\n| @b C4:8 | . | .\n"
    assert "has no bar after it" in problems(bar + "tempo 4")
    assert "cannot change A.2" in problems(bar + "tempo 4\nA.2 | D4:8 | . | .")
    assert "too small" in problems(bar + "tempo 0.5\n| D4:8 | . | .")
    assert "must come before the music" in problems(bar + "bar 4\n| D4:4 | . | .")


def test_a_slide_and_a_held_note_over_a_tempo_change() -> None:
    t = make("| @b C4:4 /G4:4 | @b C3:8 | .\ntempo 3\n| /C4:8 | >:8 | .")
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
    t = make("sound z wave 11* adsr 0a/89 vib 8 =c after 3\n| @z C4:4 C4:4 | . | .")
    line = (t.registers(ring=0)[:, :2] @ [1, 256] - registers.frequency(60)).tolist()
    swing = [0, 0, 0, 0, 12, 24, 12, 0, -12, -24, -12, 0, 12, 24]
    assert line[:14] == line[20:34] == swing


def test_skip_row_and_restart_and_tuning() -> None:
    head = "tuning +35\ndefault skip row\n"
    ins = "sound z wave 41* 40*2 width 5ff..800 +1 from 600 adsr 0a/89* 0f/01*2 vib 4 =1 after 0\n"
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
        (EXAMPLES / "clockwork.tune", "313886acfc86"),
        (EXAMPLES / "ember-relay.tune", "aad56b424321"),
        (EXAMPLES / "second-helping.tune", "795b1ac99a49"),
        (EXAMPLES / "lux-in-alto.tune", "b3bb6767074a"),
        (EXAMPLES / "turn-me-on.tune", "bcd5d65c2c22"),
        (Path(__file__).parent / "clockwork-4x.tune", "9338bbd3113a"),
    ],
)
def test_examples_keep_their_registers(path: Path, digest: str) -> None:
    """The first two were checked against older recordings: pitch within 2.6 cents, the rest the
    same. Clockwork SID was compared by ear with its first engine, at one and at four ticks per
    frame, and the version with four also with a recording of that engine's registers.

    Since then these changed on purpose: the vibrato is a triangle that starts with each note, and
    in Clockwork SID a slide of the cutoff goes in whole steps (at most 17 of 2047 off) and a width
    sweep that starts again with each note always starts upwards."""
    table = music.load(path).registers()
    assert hashlib.sha1(table.astype("u1").tobytes()).hexdigest()[:12] == digest


def test_a_filter_changes_its_type() -> None:
    def types(cutoffs: str) -> list[int]:
        kind, rest = cutoffs.split(" ", 1)
        lines = f"filter k {kind} res f mute3 cutoff {rest}\nsound z wave 21* adsr 09/a8 filter k\n"
        t = make(lines + "| @z C4:8 | . | .")
        return (t.registers()[:12, 24] >> 4).tolist()

    assert types("low 100") == [9] * 12
    assert types("high 300*2 low+band 080 /040:3 band 200*")[:8] == [12, 12, 11, 11, 11, 11, 10, 10]
    # a type holds until the next one in the text, also in a loop
    assert types("low 100 (200 high 300*2)*") == [9, 9, 12, 12] + [9, 12, 12] * 2 + [9, 12]
    with pytest.raises(music.TuneError, match="needs a cutoff after it"):
        types("low 100 band")


# Check ------------------------------------------------------------------------------------------


FAULTY = """
sound hit wave 81 11* adsr 09/a8
sound slow wave 11* adsr c9/a8
| @hit A3:8 | @b C4:8 | @slow C3:8
| A3:8 | C4:8 | C3:8
| A3:8 | C4:8 | C3:1 C3:7
"""


def test_check_finds_lost_notes() -> None:
    pytest.importorskip("pyresidfp")
    result = check.check(make(FAULTY))
    assert [(n.voice, n.row) for n in result.quiet] == [(2, 16)]
    assert list(result.loudness) == [(1, 3)]
    assert "attack hit (voice 1): " in repr(result)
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
    after = check.check(t.edit("wave 81 11* adsr 09/a8", "wave 11* adsr 39/a8"), 2, 3)
    assert len(jobs) == 2  # the mix and voice 1; the other voices are in memory
    changes = after.diff(before)
    assert re.search(r"attack hit \(voice 1\): .+ -> .+", changes)


def test_check_finds_notes_too_short_for_their_sound() -> None:
    pytest.importorskip("pyresidfp")
    t = make("""tempo 6
sound pluck wave 41*4 40* adsr 00/f8
sound snare wave 81 41*2 81*5 80* adsr 09/a9
| . | @pluck C4:8 | @snare C4:1 C4:1 C4:6
| . | C4:8 | C4:8""")
    result = check.check(t)
    assert result.cut == {("snare", 2): (2, 4, 0x81, 3)}
    assert "cut snare (voice 3): 2 of 4 notes end before the `81` in tick 4" in repr(result)


def test_a_figure_of_fixed_notes_needs_no_brackets() -> None:
    t = make("fig beat = @b C3:4 C4:4\n| beat | . | .\n| beat() | . | .")
    assert pitches(t) == [(0, 4, "C3"), (4, 4, "C4"), (8, 4, "C3"), (12, 4, "C4")]


# In a session -----------------------------------------------------------------------------------


def test_everything_prints_short() -> None:
    t = music.load(EXAMPLES / "northern-water.tune")
    assert len(repr(t)) < 400
    assert repr(t.notes[0]) == "<voice 3 row 0 @pedal D2:48>"


def test_show_and_edit() -> None:
    t = make("A:\nv9 | @a C4:8 | up(Dm) | .\nB = A\nB.1 | D4:8 | = | =\nC:\n| E4:8 | . | .")
    assert (
        t.show("a", "C")
        == "sound a wave 41* adsr 09/a8 width 5ff..800 +40 from 600\nC:\n| E4:8 | . | ."
    )
    assert t.show("B") == "B.1 | D4:8 | = | ="
    assert t.show("Dm", "up").startswith("chord Dm")
    again = t.edit("| E4:8", "| G4:8")
    both = t.edit("from 600", "from 0ff", "+40", "+20")  # each alone is a mistake
    assert both.instruments["a"].width == instrument.Sweep(0x5FF, 0x800, 0x20, 1, 0xFF)
    assert (t.notes[-1].pitch, again.notes[-1].pitch) == (64, 67)
    with pytest.raises(ValueError, match="not once"):
        t.edit(":8", "")
    with pytest.raises(ValueError, match="nothing is called"):
        t.show("Z")


def test_show_has_the_whole_sound_and_the_steps_of_a_ramp() -> None:
    text = """sound y
  wave 41*
  # a comment
  width 600 /180:20  # falls
filter f low cutoff 600 /180:20 low+high 190 /190:4
sound z = y adsr 09/a8
| . | . | ."""
    with pytest.raises(music.TuneError):
        make(text)  # `adsr` is missing
    t = make(text.replace("41*", "41* adsr 0a/a8"))
    assert t.show("z").splitlines() == [
        "sound y",
        "  wave 41* adsr 0a/a8",
        "  # a comment",
        "  width 600 -3a*12 -39*8  # falls",
        "sound z = y adsr 09/a8",
    ]
    assert t.show("f") == "filter f low cutoff 600 -3a*12 -39*8 low+high 190 +0*4"
    steps = t.show("f").replace("filter f", "filter g")
    again = make(f"{t.show('f')}\n{steps}\n| . | . | . | f:4 g:4").registers(ring=0)
    assert (again[:20, 21:23] == again[20:40, 21:23]).all()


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
    lines = (
        "filter thin high cutoff 7ff\nsound lead wave 21* adsr 00/f0\nsound low wave 11* adsr 00/f0"
    )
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
LATE = "sound lead wave 21*4 20* adsr 00/f7 hr 0\n" + "| @lead C7:8 C7:8 | . | .\n" * 3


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


def test_a_raised_sustain_does_not_lift_the_envelope() -> None:
    """It falls to 0 and stays there, also in the emulator."""
    pytest.importorskip("pyresidfp")
    tick = 19656
    writes = [(0, 18, 0), (100, 19, 0x04), (110, 20, 0x20), (120, 14, 0), (130, 15, 32)]
    writes += [(200, 18, 0x41), (4 * tick, 20, 0xA0)]  # by then it is at 2 of 15
    level = []
    for end in (3 * tick, 4 * tick, 30 * tick):
        chip = sound.ReSidFp(8580)
        chip.run([w for w in writes if w[0] <= end], end)
        level.append(chip.read(0x1C))
    assert level[0] == level[1] == 0x22 and level[2] == 0
    again = [(30 * tick, 18, 0x40), (31 * tick, 18, 0x41), (40 * tick, 18, 0x40)]
    assert [before for *_, before in check.waits([*writes, *again], 2)] == [0, 0]


def test_low_notes_are_not_late() -> None:
    """The first edge of a narrow pulse can come 20 ms after the start of a low note."""
    head = "tempo 6\nsound bass wave 41* width 180..580 +14 adsr 09/98\n"
    bars = "| . | . | @bass :1 E1 E2 F1 G1 A1 B1 E1 E2 F#1 G1 A1 B1 E1 E2 F1 G1\n"
    for hr in (2, 3, 4):
        t = make(head.replace("98", f"98 hr {hr}") + bars * 4, bar=16)
        assert check._late(t, t.dump(), [n for n in t.notes if n.voice == 2], 0) == []


CLASHES = {  # the bars, and what clashes
    "tied notes": ("| @c C4:4 ~E4:4 | @c G3:4 F3:4 | .", {(1, 53, 64): 4}),
    "chord": ("| @c F4:8 | @crd [C4 E4 G4]:8 | .", {(1, 64, 65): 7}),
    "table arpeggio": ("| @c F4:8 | @arp C4:8 | .", {(1, 64, 65): 7}),
    "faded": ("| @plk C4:8 | .:4 @c B3:4 | .", {}),
    "slide": ("| @c C3:2 /C4:4 >:2 | @c G4:8 | .", {}),
    "drum with a fixed pitch": ("| @kick C3:8 | @c B3:8 | .", {}),
}


@pytest.mark.parametrize("name", CLASHES)
def test_semitone_clashes(name: str) -> None:
    bars, clashes = CLASHES[name]
    lines = "sound plk wave 21* adsr 02/00\nsound arp wave 21* adsr 00/f0 pitch (+0*2 +4*2 +7*2)*\n"
    lines += "sound kick wave 41* adsr 00/f0 pitch =2000 =0800*\n"
    lines += "sound crd = c hr 3 arp 2\n"
    t = make(lines + bars)
    assert check._clashes(t, 0, 8) == clashes
    held = make(lines + bars + "\n| > | > | .")
    assert all(bar == 2 for bar, *_ in check._clashes(held, 8, 16))


def test_a_check_starts_without_the_settling_of_the_filter() -> None:
    pytest.importorskip("pyresidfp")
    t = make(
        "filter f low res 0 cutoff 400\nsound q wave 11* adsr 00/60 filter f\n"
        + "| @q C3:8 | . | .\n" * 3
    )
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
filter grain low fm 70 cutoff 190
filter plain low cutoff 400
sound a wave {wave}* adsr 00/f0
| . | . | @a {note}:16 | grain:16
| . | . | > | plain:16""")
    end = t.at(16) * t.tick
    dump = t.dump()
    after = [(cycle, value) for cycle, reg, value in dump if reg == 22 and cycle >= end]
    assert [value for _, value in after] == [0x80]
    assert not [w for w in t.dump(2, 2) if w[1] == 22 and w[2] != 0x80]
    return [(cycle, value) for cycle, reg, value in t.dump(1, 1) if reg == 22]


@pytest.mark.parametrize("wave", ["11", "21", "41"])
def test_fm_follows_the_wave_of_voice_3(wave: str) -> None:
    samples = fast_cutoff(wave)
    assert {b - a for (a, _), (b, _) in zip(samples, samples[1:], strict=False)} == {160}
    values = [value for _, value in samples[20:]]  # voice 3 has its pitch from here
    assert min(values) in (0x32, 0x33) and max(values) in (0x32 + 0x6E, 0x32 + 0x6F)
    steps = [b - a for a, b in zip(values, values[1:], strict=False)]
    period = sound.PAL / 160 / 130.8  # samples in a wave of C3
    if wave == "11":  # up and down at the same speed
        assert max(map(abs, steps)) <= 6
    elif wave == "21":  # up, and one fall in each wave
        falls = sum(step < 0 for step in steps)
        assert falls == pytest.approx(len(steps) / period, abs=1.5)
    else:
        assert len(set(values)) == 2


def test_a_new_note_glides_after_its_first_tick_or_now() -> None:
    def way_left(option: str) -> list[float]:
        t = music.parse(
            f"tempo 4\nbar 8\nsound a wave 21* adsr 09/a8 {option}\n| @a C4:4 C5:4 | . | ."
        )
        r = t.registers()[:, 0] + 256 * t.registers()[:, 1]
        low, high = int(r[15]), int(r[31])
        return [round((high - int(x)) / (high - low), 2) for x in r[16:20]]

    assert way_left("glide 1") == [1, 0.5, 0.25, 0.13]
    assert way_left("glide 1 now") == [0.5, 0.25, 0.13, 0.06]


@pytest.mark.parametrize(
    "line, message",
    [
        ("sound a wave 21* adsr 09/a8 glide 8", "`glide` goes from 1"),
        ("sound a wave 21* adsr 09/a8 glide 1 2", "only `now`"),
        ("sound a wave 21* adsr 09/a8 glide now", "`glide` goes from 1"),
        ("sound a wave 21* adsr 09/a8 pitch now", "cannot read `now`"),
        ("filter a low fm 0 cutoff 400", "`fm` needs its depth"),
        ("filter a low fm 100 cutoff 400", "`fm` needs its depth"),
        ("filter a low fm cutoff 400", "`fm` needs its depth"),
    ],
)
def test_wrong_glide_and_fm(line: str, message: str) -> None:
    with pytest.raises(music.TuneError, match=message):
        music.parse(f"tempo 4\nbar 4\n{line}\nsound b wave 11* adsr 00/f0\n| @b C4:4 | . | .")


def test_the_last_notes_fade() -> None:
    text = "tempo 5\nbar 16\nend fade\nsound a wave 11* adsr 09/a9\n"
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
    t = music.parse("tempo 5\nbar 16\nsound a wave 11* adsr 09/a0\n| @a C4:4 .:12 | . | .")
    assert len(t.render()) == pytest.approx(t.seconds * sound.RATE, abs=100)


def test_a_tune_checks_itself() -> None:
    t = music.parse("tempo 5\nbar 16\nsound a wave 11* adsr 09/a9\n" + "| @a C4:16 | . | .\n" * 3)
    assert repr(t.check(2, 3, every=1)) == repr(check.check(t, 2, 3, every=1))


def test_a_title() -> None:
    line = "sound a wave 11* adsr 09/a9\n| @a C4:32 | . | .\n"
    assert music.parse("title My song #1\n" + line).title == "My song #1"
    assert music.parse("# My song\n" + line).title == ""


def test_clashes_use_the_note_names_of_the_tune() -> None:
    line = "sound a wave 11* adsr 09/a9\n| @a D#4:32 | @a E4:32 | .\n"
    assert "D#4-E4" in repr(check.check(music.parse(line)))
    assert "Eb4-E4" in repr(check.check(music.parse(line.replace("D#", "Eb"))))
