"""The C64 player writes what tune.py calculates. Needs numpy, py65 and cl65."""

import re
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("py65")

from peek6510 import music, sound  # noqa: E402
from peek6510.music import check, instrument, player  # noqa: E402

ROOT = Path(__file__).parent.parent / "skills/peek-a-6510"
needs_cl65 = pytest.mark.skipif(shutil.which("cl65") is None, reason="cl65 not found on PATH")
# Tempo 2.5: every second row starts on a half tick
SMALL = """title Small test
tempo 2.5
bar 16
filter wah low res 8 cutoff 480 380 /200:9
filter wobble band+high res f voices 1 3 cutoff (180 /7ff:11 300*2)*
sound sweep wave 41* adsr 09/a8 width 5ff..800 +40 from 600 every 2 vib 7 0.3 after 4 rise 9
sound table wave 81 41*4 40* adsr 0a/89 width 700*3 a00 300* pitch +12 +7*2 -0.5* hr 1 filter wah
sound loops wave 81 (41 40)* adsr 0a/89 width 300 200 (/a00:30 /200:9)* pitch +2 (+0 +4 /-3:5)*
sound falls = sweep wave 41* width 9ff..c00 +18 from b00 every 2 reset
  pitch =4400 /=0800:9 +2 /+0:150 vib 9 1 after 4 rise 9
sound drum wave 81 11 80* adsr 08/00 pitch =4400 =2000*2 =0800*
sound high wave 21* adsr 0a/a8 vib 7 0.2 rise 5
sound wide = high wave 11*9 10* adsr 2d/58 vib 50 3 rise 40 hr 5
chord Dm D3 F3 A3
fig up = @table 1:1 2:1 3:2 .:4

A:
v12 | @sweep C4:3 ~G4:2 .:1 C5:10 | up(Dm) up(Dm) | @wide A2:16
v7 | > | @drum C3:1 C3:1 .:6 @table B6:8 | ~C3:8 .:8
B = A v-3
B.2 | @wide C0:16 | = | =
C:
| @high A7:3 ~B7:13 | @loops C4:9 ~E4:7 | @falls C3:3 C3:13 | .:2 wobble:14
| > | > | > | >
| @falls G3:16 | > | C5:16
"""


def compare(t: music.Tune, path: Path) -> list[list[int]]:
    """Ticks and registers in which the player and Python differ."""
    t.export(path)
    want = t.registers()
    with mock.patch.object(sound, "LIVE", sound.LIVE - {0xD41B}):  # OSC3 is 0 for `fm`
        run = sound.run_sid(path, seconds=len(want) * t.tick / sound.PAL)
    assert run.tick == t.tick
    assert len(run.play_cycles) >= len(want)
    got, now = np.zeros_like(want), np.zeros(25, int)
    dump = [*run.dump, (len(want) * t.tick, 0, 0)]
    at = 0
    for i in range(len(want)):
        while dump[at][0] < (i + 1) * t.tick:
            now[dump[at][1]] = dump[at][2]
            at += 1
        got[i] = now
    return np.argwhere(got != want).tolist()


@needs_cl65
@pytest.mark.parametrize("speed", ["", "tick 4914\n"])
def test_the_player_writes_the_registers_of_the_tune(speed: str, tmp_path: Path) -> None:
    assert compare(music.parse(speed + SMALL), tmp_path / "x.sid") == []


@needs_cl65
def test_a_late_envelope(tmp_path: Path) -> None:
    """The ADSR delay needs 10 to 31 cycles between the release and the gate, for any release."""
    lines = [f"sound s{n} wave 81 41* adsr 0{n:x}/6{n:x} wait sid" for n in range(1, 16)]
    text = "tempo 8\nbar 15\n" + "\n".join(lines) + "\nsound plain wave 41* adsr 09/a8\n"
    row = " ".join(f"@s{n} C3:1" for n in range(1, 16))
    t = music.parse(text + f"| {row} | {row} | {row}\n| @plain C3:15 | {row} | {row}\n")
    assert compare(t, tmp_path / "x.sid") == []
    run = sound.run_sid(tmp_path / "x.sid", seconds=4.8)
    for dump in (t.dump(), run.dump):
        for voice in range(3):
            late = [ms for _, ms, _ in check.waits(dump, voice)][1:15]
            assert len(late) == 14 and all(32 < ms < 34 for ms in late), voice


MOVING = """
D:
| @high C4:4 /G4:8 >:4 | @wide C2:2 /C5:14 | @sweep A4:16 | wobble:16
tempo 3.3
| /C3:16 | >:3 ~E4:1 /D4:12 | /B4:1 /A4:1 /A3:14 | >
tempo 7
v9 | > | /C2:16 | @loops C4:4 /G4:12 | >
E = D v-2
tempo 1
v12 | @wide C4:1 /D4:15 | @high C4:16 | . | .
"""


@needs_cl65
@pytest.mark.parametrize("speed", ["", "tick 4914\n"])
def test_slides_and_tempo_changes(speed: str, tmp_path: Path) -> None:
    assert compare(music.parse(speed + SMALL + MOVING), tmp_path / "x.sid") == []


@needs_cl65
@pytest.mark.parametrize("last", ["", "tempo 4\n| E4:8 | . | .\n"])
def test_tempos_that_are_the_same_for_the_player(last: str, tmp_path: Path) -> None:
    text = "tempo 5\nbar 8\nsound a wave 21* adsr 09/a8\n| @a C4:8 | . | .\n"
    text += "tempo 5.000001\n| D4:8 | . | .\n" + last
    assert compare(music.parse(text), tmp_path / "x.sid") == []


@needs_cl65
@pytest.mark.parametrize("speed", ["", "tick 4914\n"])
@pytest.mark.parametrize("bar, head", [(16, "8 6"), (16, "3 2 2 1"), (6, "2.7 1.4"), (300, "3 2")])
def test_swing(bar: int, head: str, speed: str, tmp_path: Path) -> None:
    """In bars of 6 the second bar starts with row 2 of the player's 4."""
    text = f"{speed}tempo {head}\nbar {bar}\nsound a wave 21* adsr 09/a8 skip row width 300 +10*\n"
    text += f"| @a C4:1 D4:1 /E4:1 >:{bar - 3} | @a C3:{bar} | .\n" * 3
    for more in ("", "tempo 3\n", "tempo 5 3\n"):
        rest = f"{more}v9 | > | @a E4:3 ~F4:{bar - 3} | @a G4:5 .:{bar - 5}\n"
        assert compare(music.parse(text + rest), tmp_path / "x.sid") == []


GLIDING = """tempo 4
bar 16
filter grain low+band res f voices 1 2 mute3 fm 70 cutoff 190 /020:90
filter other low res 4 fm ff cutoff 7ff /100:20
filter plain low res 4 cutoff 400
sound a wave 21* adsr 09/a8 glide 2
sound b wave 41* adsr 09/a8 width 5ff..800 +40 vib 7 0.3 after 4 rise 9 hr 0 glide 7
sound c wave 11* adsr 09/a8 pitch =4400*2 +12 +0* glide 1
sound d wave 11* adsr 09/a8 filter other
sound e wave 11* adsr 09/a8 pitch +11*3 /-12:9 glide 5
sound f wave 21* adsr 09/a8 glide 2 now
sound g wave 11* adsr 09/a8 pitch =4400*2 +12 +0* vib 7 0.3 after 4 glide 1 now
| @a C4:4 G4:4 ~C5:4 ~C5:1 /A3:3  | @b C1:2 B7:6 C0:8 | @c C4:4 .:4 E4:4 @d E2:4 | grain:8 plain:8
| @d C4:2 @a C3:6 .:2 C6:6 | > | @c C2:8 ~C7:8 | .
| @e C7:8 C1:8 | @e C1:4 C7:6 C1:6 | . | .
| @f C4:2 C4:2 C7:4 ~C1:4 /E1:4  | @g C1:4 B6:4 @f C1:4 @a C5:4 | @f .:4 E4:4 @g F4:2 G4:6 | ."""


@needs_cl65
@pytest.mark.parametrize("speed", ["", "tick 4914\n"])
def test_glides_and_filter_fm(speed: str, tmp_path: Path) -> None:
    text = speed + GLIDING
    assert compare(music.parse(text), tmp_path / "x.sid") == []


REAL = """tempo 3.3
bar 16
tuning +35

default skip row
sound lead wave 41* 40*2 adsr 2a/c9* 0f/00*2 width 380..c80 +40 from 800 vib 8 =c after 9
sound soft = lead adsr 0a/89* 0f/00*2 vib 10 0.3 after 3 rise 9 skip none
sound odd = lead wave 41* 40*3 adsr 2a/c9* ff/f3*3
  width 380..c80 +40 from 800 every 2
  pitch +0*9 =2000*3 (+0 +4 +7)* vib 6 =123 after 0
sound kick wave 81 11* 10*2 adsr 09/09* 0f/00*2 pitch =1b60 +12 +5 +0*
sound slow wave 41* 40*2 adsr 4a/ca* 0f/00*2 width 200 (/a00:30 /200:20)* vib 9 0.5 after 2 glide 2
sound again = lead wave 41* width 380..c80 +40 from 800 reset vib 2 =5 after 9 hr 4
filter f low res a mute3 cutoff 600 /180:20 low+high 180*30 (band /400:40 low 300*200)*

A:
| @lead A4:4 C5:4 ~E5:8 | @kick C2:2 @soft A3:14 | @slow A2:16 | COLUMN
| >:6 @odd C3:10 | @slow C4:3 E4:13 | @again C4:5 ~G4:5 /C5:6  | .
tempo 2
v9 | @lead C1:16 | @lead C6:15 .:1 | @odd A3:9 >:3 C1:4 | .
tempo 1
| @lead C4:16 | @again C3:3 C3:13 | @slow C5:16 | ."""


@needs_cl65
@pytest.mark.parametrize("speed", ["", "tick 4914\n"])
@pytest.mark.parametrize("column", [".", "f:8 .:8"])
def test_what_real_players_do(column: str, speed: str, tmp_path: Path) -> None:
    text = speed + REAL.replace("COLUMN", column)
    assert compare(music.parse(text), tmp_path / "x.sid") == []


@needs_cl65
@pytest.mark.parametrize("bar, turn, tail", [(8, 8, "tempo 2\n| >:8 | . | .\n"), (16, 49, "")])
def test_a_held_note_does_not_glide_again(bar: int, turn: int, tail: str, tmp_path: Path) -> None:
    """The player cuts it at a new tempo and after 255 rows, where its table can move."""
    text = f"tempo 1\nbar {bar}\nsound a wave 21* adsr 09/a8 pitch +0*{turn} +12* glide 3\n"
    text += f"| @a C4:{bar} | . | .\n" + (tail or "| > | . | .\n" * 18)
    assert compare(music.parse(text), tmp_path / "x.sid") == []


@needs_cl65
def test_the_interrupt_of_filter_fm(tmp_path: Path) -> None:
    """It adds the depth of voice 3 to the cutoff, and keeps the registers."""
    from py65.devices.mpu6502 import MPU

    text = "filter f low fm 70 cutoff 190\nsound a wave 11* adsr 00/f0\n| . | . | @a C3:16 | f:16"
    t = music.parse("tempo 4\nbar 16\n" + text)
    labels = player.build(t, tmp_path / "x.sid")
    with mock.patch.object(sound, "LIVE", set()):
        memory = list(sound.run_sid(tmp_path / "x.sid", seconds=0.1).memory)
    for level in (0, 100, 255):
        memory[0xD41B] = level
        memory[0x1FD:0x200] = [0x20, 0, 0]  # RTI goes to $0000
        cpu = MPU(memory=memory, pc=labels["tune_nmi"])
        cpu.a, cpu.x, cpu.y, cpu.sp = 1, 2, 3, 0xFC
        while cpu.pc != 0:
            cpu.step()
        assert memory[0xD416] == 0x32 + (level * 0x70 >> 8)
        assert (cpu.a, cpu.x, cpu.y, cpu.sp) == (1, 2, 3, 0xFF)
        assert cpu.processorCycles < 50  # of 160


SOUNDS = """tempo 2.5\nbar 16\nfilter saws band+low res 4 cutoff 400 (+20*10 -1f*10)*
sound chip wave 41* adsr 09/86 arp 2 width 400 (+20*30 -20*30)* pitch +12*3 +0*
sound rate = chip arp 1 3 2 wave 41* 40*3 vib 6 =c after 3 width 380..c80 -48 every 2 reset
sound climb = rate hr 0 width 800 +23* pitch +0 (+12 +0*4)*
sound decay
  wave 09 81 41*4 40* 40 20 08
  adsr 0a/89*3 1b/77 (2b/58 2c/68*2)* 0f/00 0e/01*4
  width 700*3 a00 f80 +8*
  filter saws
sound glide = chip glide 2 adsr 09/86
chord Dm D3 F3 A3
fig beat = :4 @decay 1 @rate [C4 E4 G4] ~2 @chip [Dm]
| @chip [A3 C4 E4]:12 ~[A3 C4 F4]:3 ~A3:1 | @rate [Dm]:16 | @decay C3:3 C3:1 C3:12
| ~[A3 C4 F4]:4 [F3 A3]:3 E3:9 | ~[F4 C4 A4]:4 ~D3:6 /E3:6 | beat(G2 C3)
tempo 3
| @climb [C4 E4 G4]:4 C3:2 [Dm]:10 | > | @glide [Dm]:4 ~[C4 E4 G4]:4 ~D4:4 [C2 E2]:4
| > | @rate [Dm]:2 @rate C3:8 @rate D3:6 | > """


@needs_cl65
@pytest.mark.parametrize("speed", ["", "tick 4914\n"])
@pytest.mark.parametrize("end", ["", "end fade\n"])
def test_chords_steps_and_written_ends(end: str, speed: str, tmp_path: Path) -> None:
    assert compare(music.parse(speed + end + SOUNDS), tmp_path / "x.sid") == []


@needs_cl65
def test_a_chord_in_the_second_bank(tmp_path: Path) -> None:
    text = long_tables(("pitch",)).replace(
        "sound sweep", "sound c wave 41* adsr 09/a8 arp 1\nsound sweep"
    )
    text += "F:\n| @c [C4 E4 G4]:8 ~[C4 F4 A4]:8 | @c [C4 E4 G4 B4]:16 | .\n"
    assert compare(music.parse(text), tmp_path / "x.sid") == []


@needs_cl65
@pytest.mark.parametrize("speed", ["", "tick 4914\n"])
def test_short_slides(speed: str, tmp_path: Path) -> None:
    text = f"{speed}tempo 5\nbar 8\nsound a wave 21* adsr 09/a8\n"
    text += "sound b wave 11* adsr 09/a8 vib 7 0.3 after 4\n"
    text += "| @a C4:2 /G4:1 >:5 | @b C0:4 /B7:2 /C0:2 | @a C5:7 /C2:1\ntempo 1\n"
    text += "| /C4:1 /C5:1 /E4:6 | /C4:8 | >:8\n| @b C4:7 /G2:1 | > | /C4:8\ntempo 2.5\n"
    text += "| > | /C4:1 >:7 | /C4:4 .:4\n"
    assert compare(music.parse(text), tmp_path / "x.sid") == []


@needs_cl65
def test_a_filter_does_not_touch_the_slides(tmp_path: Path) -> None:
    text = """tempo 5\nbar 16\nfilter pad band res f cutoff 180 /240:60\nsound a wave 21* adsr 09/a8
| @a C4:1 /C6:15 | @a C3:1 /C5:15 | @a C5:1 /C2:15 | .:1 pad:3 pad:12"""
    assert compare(music.parse(text), tmp_path / "x.sid") == []


@needs_cl65
def test_long_notes_and_many_instruments(tmp_path: Path) -> None:
    head = "tempo 1\nbar 64\nsound a wave 21* adsr 09/a8 hr 3\n"
    for tail in ("| >:1 .:63 | . | .", "| >:62 .:2 | . | .\n| D4:64 | . | ."):
        long = head + "| @a C4:64 | . | .\n" + "| > | . | .\n" * 3 + tail
        assert compare(music.parse(long), tmp_path / "x.sid") == []
    names = range(256)
    many = "tempo 2\nbar 4\n" + "".join(
        f"sound i{n} wave 41* width 5ff..800 +4 from 6{n:02x} adsr 09/a8\n" for n in names
    )
    many += "".join(f"| @i{n} C4:4 | . | .\n" for n in names)
    assert compare(music.parse(many), tmp_path / "x.sid") == []


def long_tables(kinds: tuple[str, ...]) -> str:
    """SMALL and more, with so many rows before it that its tables are in the second bank."""
    numbers = [(n * 37) % 0x700 + 0x80 for n in range(300)]
    parts = [numbers[n : n + 60] for n in range(0, 300, 60)]
    head, names = "", []
    for n, part in enumerate(parts):
        wide = " ".join(f"{x:x}" for x in part) if "width" in kinds else "800"
        bend = " ".join(f"{x / 100:+.2f}" for x in part) if "pitch" in kinds else "+0"
        cut = " ".join(f"{x:x}" for x in part) if "cutoff" in kinds else "400"
        head += f"filter x{n} low res 3 cutoff {cut}\n"
        head += f"sound x{n} wave 41* width {wide} adsr 09/a8 pitch {bend} filter x{n}\n"
        names.append(f"@x{n} C3:2")
    first = f"| {' '.join(names)} .:6 | . | .\n"
    small = SMALL.replace("filter wah low", head + "filter wah low").replace("A:\n", "A:\n" + first)
    return small + MOVING


@needs_cl65
@pytest.mark.parametrize(
    "kinds", [("pitch",), ("width",), ("cutoff",), ("pitch", "width", "cutoff")]
)
def test_more_than_256_rows(kinds: tuple[str, ...], tmp_path: Path) -> None:
    t = music.parse(long_tables(kinds))
    rows = dict(re.findall(r"(pitch|width|cutoff) (\d+)", t.size.split("rows:")[1]))
    assert {kind for kind, n in rows.items() if int(n) > 256} == set(kinds)
    assert compare(t, tmp_path / "x.sid") == []


def test_the_banks_of_a_table() -> None:
    """A table is within one bank, and equal ones are stored once."""
    for name, first in (("pitch", 0), ("width", 1)):
        table = player._Table(name)
        steps = [tuple(instrument.Row(100 * n + k) for k in range(100)) for n in range(6)]
        places = [table.add(instrument.Table(rows, None)) for rows in steps]
        assert places == [first, first + 100, 256 + first, 356 + first, 512 + first, 612 + first]
        assert places == [table.add(instrument.Table(rows, None)) for rows in steps]
        loop = table.add(instrument.Table(steps[0][:90], 5))
        assert table.rows[loop + 90] == (player.JUMP, (loop + 5) % 256)


@needs_cl65
@pytest.mark.parametrize("name", ["northern-water", "slow-waltz", "clockwork"])
def test_the_size_is_the_one_on_the_c64(name: str, tmp_path: Path) -> None:
    t = music.load(ROOT / f"examples/songs/{name}.tune")
    labels = player.build(t, tmp_path / "x.sid")
    found = re.match(r"([\d,]+) bytes of data: \D+([\d,]+), \D+([\d,]+), \D+([\d,]+);", t.size)
    assert found
    total, *parts = (int(x.replace(",", "")) for x in found.groups())
    assert total == sum(parts)
    assert 0 <= labels["tune_data_end"] - labels["tune_data"] - total <= 10
    assert f"C64: {total:,} bytes" in repr(t)


def test_a_tune_that_does_not_build_says_so() -> None:
    t = music.parse("tempo 5\nbar 16\nsound z wave 11* adsr 09/a8\n| @z C8:16 | . | .")
    assert t.size == "does not build: @z C8 with `pitch +0`: the player has only C0 to B7"
    assert "C64: does not build" in repr(t)
    assert "no notes" in music.parse("tempo 5\nbar 16\n| . | . | .").size


@needs_cl65
def test_the_most_volume_changes(tmp_path: Path) -> None:
    text = "tempo 1\nbar 4\nsound a wave 11* adsr 09/a8\n"
    text += "".join(f"v{8 + n % 2} | @a C4:4 | . | .\n" for n in range(256))
    with pytest.raises(ValueError, match="254 changes"):
        music.parse(text).export(tmp_path / "x.inc")
    text = text.rsplit("v", 1)[0]
    assert compare(music.parse(text), tmp_path / "x.sid") == []


@needs_cl65
def test_the_comparison_notices_a_wrong_player(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = player.SOURCE.read_text()
    half = "    and #1\n    beq @rounded\n"  # a half tick goes to the even one
    assert text.count(half) == 1
    wrong = tmp_path / "wrong.s"
    wrong.write_text(text.replace(half, "    and #1\n    beq @up\n"))
    monkeypatch.setattr(player, "SOURCE", wrong)
    assert compare(music.parse(SMALL), tmp_path / "x.sid")


@needs_cl65
@pytest.mark.parametrize(
    "path",
    [
        ROOT / "examples/songs/northern-water.tune",
        ROOT / "examples/songs/slow-waltz.tune",
        ROOT / "examples/songs/clockwork.tune",
        Path(__file__).parent / "clockwork-4x.tune",
    ],
    ids=lambda path: path.stem,
)
def test_examples_play_the_same_and_stay_small(path: Path, tmp_path: Path) -> None:
    t = music.load(path)
    assert compare(t, tmp_path / "x.sid") == []
    labels = player.build(t, tmp_path / "y.sid")
    assert labels["tune_data_end"] - labels["tune_data"] <= len(t.text.encode())


@needs_cl65
def test_a_tie_into_a_loop_is_in_range(tmp_path: Path) -> None:
    line = "tempo 5\nbar 16\nsound z wave 11* adsr 09/a8 pitch +36 (+0 +4)*\n"
    assert compare(music.parse(line + "| @z C4:4 ~A6:12 | . | ."), tmp_path / "x.sid") == []


@needs_cl65
@pytest.mark.parametrize(
    "end", ["@z C4:16", "@z C4:15 D4:1", "@z C4:4 ~D4:12", "@z C4:4 /D4:12", "@z C4:8 .:8"]
)
def test_the_last_notes_fade(end: str, tmp_path: Path) -> None:
    head = "tempo 2.5\nbar 16\nend fade\nsound z wave 11* adsr 09/a8\n"
    head += "sound y = z wave 11* 10*2 adsr 09/a8* 0f/01*2\n"
    t = music.parse(f"{head}| {end} | {end.replace('@z', '@y')} | .\n")
    assert compare(t, tmp_path / "x.sid") == []
    assert (t.registers()[-1, 6] == 0xA8) == (".:8" not in end)
    assert compare(music.parse("end fade\n" + SMALL), tmp_path / "x.sid") == []


@needs_cl65
def test_a_program_and_a_sid_file(tmp_path: Path) -> None:
    t = music.parse(SMALL)
    t.export(tmp_path / "x.prg")
    t.export(tmp_path / "x.sid")
    assert (tmp_path / "x.prg").read_bytes()[:2] == b"\x01\x08"  # loads at $0801
    head = (tmp_path / "x.sid").read_bytes()
    assert head[:4] == b"PSID" and head[0x16:0x36].rstrip(b"\0") == b"Small test"
    assert head[0x78:0x7A] == b"\xcc\x04"  # where a SID player may put its own code


@needs_cl65
def test_the_program_in_the_guide_assembles(tmp_path: Path) -> None:
    guide = (ROOT / "references/music-assembly.md").read_text()
    found = re.search(r"```asm\n(.*?)```", guide, re.S)
    assert found
    (tmp_path / "main.s").write_text(found[1])
    shutil.copy(player.SOURCE, tmp_path)
    music.parse(SMALL).export(tmp_path / "tune.inc")
    command = "cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -o main.prg main.s"
    assert command in guide
    done = subprocess.run(command.split(), cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("sound z wave 11* adsr 09/a8\n| @z C8:16 | . | .", "only C0 to B7"),
        ("sound z wave 11* adsr 09/a8 pitch +0*2 +12*\n| @z C4:8 ~B7:8 | . | .",
         "@z B7 with `pitch .12`"),
        ("sound z wave 11* adsr 09/a8 pitch +0.999*\n| @z B7:16 | . | .", "only C0 to B7"),
        ("sound z wave 11* adsr 09/a8 arp 2\n| @z [A7 C8]:16 | . | .", "only C0 to B7"),
        ("| . | . | .", "no notes"),
        ("tempo 260\nsound z wave 11* adsr 09/a8\n| @z C4:16 | . | .", "tempo below 256"),
        ("sound z wave 11* adsr 09/a8\n| @z C4:8 /C8:8 | . | .", "only C0 to B7"),
        ("sound z wave 11* adsr 09/a8\n| @z C4:16 | . | .\n"
         + "".join(f"tempo {1 + n / 100}\n| > | . | .\n" for n in range(256)), "256 tempos"),
        ("tempo 255\nbar 300\nsound z wave 11* adsr 09/a8\n| @z C4:300 | . | .", "65535 ticks"),
        ("tempo 8 6\nsound z wave 11* adsr 09/a8\n| @z C4:16 | . | .\n"
         + "".join(f"tempo {1 + n / 100}\n| > | . | .\n" for n in range(64)), "64 tempos"),
        ("tick 70000\nsound z wave 11* adsr 09/a8\n| @z C4:16 | . | .", "65536 cycles"),
        ("sound z wave 11* adsr 09/a8 vib 200 1\nsound y wave 11* adsr 09/a8 vib 100 1\n"
         "| @z C4:16 | @y C4:16 | .", "together 256 ticks"),
        ("sound z wave 41* width " + " ".join(f"{n:x}" for n in range(1, 260)) + " adsr 09/a8\n"
         "| @z C4:16 | . | .", "a width table is too long"),
        ("sound z wave 41* 40*200 adsr 09/a8\nsound y wave 21* 20*200 adsr 09/a8\n"
         "| @z C4:16 | @y C4:16 | .", "ends of `wave` are too long"),
    ],
)  # fmt: skip
def test_what_the_player_cannot_play(line: str, message: str, tmp_path: Path) -> None:
    t = music.parse("tempo 5\nbar 16\n" + line)
    with pytest.raises(ValueError, match=message):
        t.export(tmp_path / "x.inc")


def test_a_part_of_a_tune_is_no_program(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="holds all bars"):
        music.parse(SMALL).export(tmp_path / "x.prg", last=2)
