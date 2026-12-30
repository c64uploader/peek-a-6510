"""Needs numpy and py65: uv run --all-extras pytest"""

from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("py65")

from peek6510 import sound as so  # noqa: E402

# init: volume = song number (A); play: count in $1100, then gate on, pitch A4 (PAL)
INIT = bytes.fromhex("8d18d4 60")
PLAY = bytes.fromhex("ee0011 a945 8d00d4 a91d 8d01d4 a921 8d04d4 60")


def sid(
    path: Path,
    init: bytes = INIT,
    play: bytes = PLAY,
    *,
    magic: bytes = b"PSID",
    load: int = 0x1000,
    play_at: int | None = None,
    speed: int = 0,
    flags: int = 0x14,  # PAL, 6581
    second: int = 0,
) -> Path:
    def word(n: int) -> bytes:
        return n.to_bytes(2, "big")

    play_at = load + len(init) if play_at is None else play_at
    head = magic + b"".join(map(word, (3, 0x7C, 0, load, play_at, 3, 2)))
    head += speed.to_bytes(4, "big")
    head += b"".join(s.ljust(32, b"\0") for s in (b"Tune", b"M\xe9", b"2026"))
    head += word(flags) + bytes(2) + bytes([second, 0])
    assert len(head) == 0x7C
    path = path / "t.sid"
    path.write_bytes(head + load.to_bytes(2, "little") + init + play)
    return path


def test_run(tmp_path: Path) -> None:
    run = so.run_sid(sid(tmp_path), seconds=1)
    assert (run.title, run.author, run.released) == ("Tune", "Mé", "2026")
    assert (run.song, run.songs, run.chip, run.clock, run.tick) == (2, 3, 6581, so.PAL, 19656)
    assert run.dump[0] == (0, 0x18, 1)  # init gets the song from 0
    # INC 6, LDA 2, STA 4: written in the last cycle
    assert run.dump[1:4] == [(11, 0, 0x45), (17, 1, 0x1D), (23, 4, 0x21)]
    assert run.dump[4] == (19656 + 11, 0, 0x45)
    assert run.play_cycles == [30] * 50
    assert run.memory[0x1100] == 50
    assert str(so.notes(run.dump, 2 * run.tick)[0]) == "A4"
    assert "song 2 of 3, 1.0 s, 151 writes" in repr(run)
    assert so.run_sid(sid(tmp_path), song=3, seconds=0.1).dump[0] == (0, 0x18, 2)


def test_ntsc_and_timer_speed(tmp_path: Path) -> None:
    run = so.run_sid(sid(tmp_path, flags=0x28), seconds=0.1)
    assert (run.chip, run.clock, run.tick) == (8580, so.NTSC, 17095)
    assert so.run_sid(sid(tmp_path, flags=0), seconds=0.1).chip is None
    timer = bytes.fromhex("a931 8d04dc a913 8d05dc 60")  # $1331 = 4914 - 1: 200 Hz
    run = so.run_sid(sid(tmp_path, timer, speed=0b010), seconds=1)
    assert (run.tick, len(run.play_cycles)) == (4914, 200)
    assert so.run_sid(sid(tmp_path, speed=0b010), seconds=0.1).tick == 0x4025 + 1  # KERNAL
    assert so.run_sid(sid(tmp_path, timer, speed=0b101), seconds=0.1).tick == 19656


def test_writes_to_ram_under_io_are_not_sound(tmp_path: Path) -> None:
    hidden = bytes.fromhex("a934 8501 8d18d4 a937 8501 60")
    assert so.run_sid(sid(tmp_path, play=hidden), seconds=0.1).dump == [(0, 0x18, 1)]


@pytest.mark.parametrize(
    ("play", "options", "reason"),
    [
        ("60", {"magic": b"RSID"}, "RSID"),
        ("60", {"play_at": 0}, "interrupt"),
        ("60", {"second": 0x42}, "more than one SID"),
        ("60", {"flags": 1}, "MUS"),
        ("60", {"load": 0xCFFF}, "under the I/O"),
        ("a700 60", {}, r"opcode \$A7 at \$1004"),
        ("4c31ea", {}, r"BRK at \$EA31"),
        ("ad12d0 60", {}, r"\$D012"),
        ("ad1bd4 60", {}, r"\$D41B"),
        ("8d05dc 60", {"speed": 2}, "speed"),
        ("4c0410", {}, "does not return"),
    ],
)
def test_unsupported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, play: str, options: dict, reason: str
) -> None:
    monkeypatch.setattr(so, "CALL_LIMIT", 10_000)
    with pytest.raises(so.UnsupportedSid, match=reason):
        so.run_sid(sid(tmp_path, play=bytes.fromhex(play), **options), seconds=0.1)


def test_wrong_input(tmp_path: Path) -> None:
    for song in (0, 4):
        with pytest.raises(ValueError, match=r"1\.\.3"):
            so.run_sid(sid(tmp_path), song=song)
    with pytest.raises(ValueError, match="seconds"):
        so.run_sid(sid(tmp_path), seconds=0)
    other = tmp_path / "x.prg"
    other.write_bytes(b"\x01\x08")
    with pytest.raises(ValueError, match=r"not a \.sid"):
        so.run_sid(other)


def test_save_as_a_log(tmp_path: Path) -> None:
    run = so.run_sid(sid(tmp_path, flags=0x28), seconds=0.1)
    title = f"{run.title}, {run.author}, {run.released}"
    so.save_dump(tmp_path / "x.dump", run.dump, run.tick, run.clock, title)
    assert so.read_dump(tmp_path / "x.dump", 0) == run.dump
    about = so.dump_header(tmp_path / "x.dump")
    assert about == {"title": "Tune, Mé, 2026", "tick": "17095", "clock": str(so.NTSC)}
