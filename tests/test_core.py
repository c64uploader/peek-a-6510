"""Live integration tests against VICE x64sc Binary Monitor."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from peek6510 import vice
from peek6510.vice import Stop, Vice


def test_memory_and_hexdump(vice: Vice) -> None:
    payload = bytes(range(0x10, 0x30))
    vice.poke(0xC000, payload, bank="cpu")
    assert vice.mem(0xC000, len(payload), bank="cpu") == payload
    assert vice.mem(0xC000, len(payload), bank="ram") == payload
    assert vice.u8(0xC000) == 0x10
    assert vice.u16(0xC000) == 0x1110

    vice.poke(0xC020, 0xAB)
    assert vice.u8(0xC020) == 0xAB

    vice.poke(0xC021, [0xA9, 0x05, 0x60])
    assert vice.mem(0xC021, 3) == bytes([0xA9, 0x05, 0x60])

    dump = vice.hexdump(0xC000, 32)
    text = repr(dump)
    assert "$c000:" in text
    assert "10 11 12 13" in text


def test_regs_and_set_reg(vice: Vice) -> None:
    updated = vice.set_reg(a=0x42, x=0x11, y=0x22, pc=0xC000)
    assert updated["A"] == 0x42
    assert updated["X"] == 0x11
    assert updated["Y"] == 0x22
    assert updated["PC"] == 0xC000

    regs = vice.regs()
    assert isinstance(regs, dict)
    assert regs["A"] == 0x42
    assert regs["PC"] == 0xC000
    assert "PC=$c000" in repr(regs)
    assert "A=$42" in repr(regs)
    assert "LIN=" in repr(regs)


def test_step_next_stepout(vice: Vice) -> None:
    # $C000: LDA #$05   (A9 05)
    # $C002: JSR $C010  (20 10 C0)
    # $C005: NOP        (EA)
    # $C010: INX        (E8)
    # $C011: RTS        (60)
    main = bytes([0xA9, 0x05, 0x20, 0x10, 0xC0, 0xEA])
    sub = bytes([0xE8, 0x60])
    vice.poke(0xC000, main)
    vice.poke(0xC010, sub)
    vice.set_reg(pc=0xC000, a=0x00, x=0x00)

    s1 = vice.step()
    assert isinstance(s1, Stop)
    assert s1.pc == 0xC002
    assert vice.regs()["A"] == 0x05

    s2 = vice.next()
    assert s2.pc == 0xC005
    assert vice.regs()["X"] == 0x01

    vice.set_reg(pc=0xC002, x=0x00)
    s3 = vice.step()
    assert s3.pc == 0xC010
    s4 = vice.stepout()
    assert s4.pc == 0xC005
    assert vice.regs()["X"] == 0x01


def test_cont_timeout_and_resume_halt(vice: Vice) -> None:
    # $C000: JMP $C000
    vice.poke(0xC000, bytes([0x4C, 0x00, 0xC0]))
    vice.set_reg(pc=0xC000)

    with pytest.raises(TimeoutError):
        vice.cont(timeout=0.15)
    assert vice.regs()["PC"] == 0xC000

    fut = vice.resume()
    assert not fut.done()
    with pytest.raises(TimeoutError):
        vice.wait(timeout=0.1)
    assert vice.regs()["PC"] == 0xC000

    s = vice.halt()
    assert isinstance(s, Stop)
    assert s.pc == 0xC000

    with vice.running():
        time.sleep(0.05)
    assert vice.regs()["PC"] == 0xC000

    stopped = vice.run(0.05)
    assert stopped.reason == "halted"
    assert stopped.pc == 0xC000
    assert "A=$" in repr(stopped)


def test_paused_and_find(vice: Vice) -> None:
    vice.poke(0xC000, bytes([0x4C, 0x00, 0xC0]))
    vice.set_reg(pc=0xC000)

    with vice.paused():
        assert vice.regs()["PC"] == 0xC000
    assert vice.regs()["PC"] == 0xC000

    vice.resume()
    with pytest.raises(RuntimeError, match="boom"), vice.paused():
        assert vice.regs()["PC"] == 0xC000
        raise RuntimeError("boom")
    with pytest.raises(RuntimeError, match="target is running"):
        vice.regs()
    assert vice.halt().pc == 0xC000

    vice.poke(0xC040, bytes([0xAA, 0xAA, 0xAA, 0x00, 0xAA, 0xAA]))
    assert vice.find(bytes([0xAA, 0xAA]), start=0xC040, end=0xC046) == [0xC040, 0xC041, 0xC044]
    assert vice.find([0xDE, 0xAD, 0xBE], start=0xC040, end=0xC046) == []
    assert len(vice.mem(0, 0x10000)) == 0x10000
    marker = bytes([0x13, 0x37, 0xC6, 0x40, 0x99, 0x66])
    vice.poke(0xC048, marker)
    assert 0xC048 in vice.find(marker)
    with pytest.raises(ValueError):
        vice.find(b"", start=0xC040, end=0xC046)
    with pytest.raises(ValueError):
        vice.find(b"\xaa", start=0xC050, end=0xC040)


def test_history(vice: Vice) -> None:
    vice.step(count=5)
    hist = repr(vice.history(count=5))
    lines = hist.splitlines()
    assert len(lines) >= 1
    assert lines[0].startswith("$")
    assert "cyc=" in lines[0]
    assert "A=" in lines[0]


def test_launch_headless_and_missing_binary() -> None:
    with pytest.raises(FileNotFoundError):
        Vice.launch(binary="nonexistent-vice-binary-xyz")

    with Vice.launch(headless=True, warp=True) as v:
        proc = v._proc
        assert proc is not None
        assert proc.poll() is None
        assert v.vice_version[0] == 3
    assert proc.poll() is not None


@pytest.mark.parametrize("state", ["paused", "resumed"])
def test_launch_does_not_outlive_python(state: str) -> None:
    if shutil.which("x64sc") is None:
        pytest.skip("x64sc not found on PATH")
    code = "from peek6510.vice import Vice; v = Vice.launch(); print(v._proc.pid, flush=True)"
    if state == "resumed":
        code += "; f = v.resume()"
    env = {**os.environ, "PYTHONPATH": str(Path(vice.__file__).parents[2])}
    out = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    with pytest.raises(ProcessLookupError):
        os.kill(int(out.stdout), 0)


def test_autostart_missing_file(vice: Vice, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="nope.prg"):
        vice.autostart(tmp_path / "nope.prg")


def test_timeout_at_basic_prompt_is_explained(vice: Vice) -> None:
    vice.reset(hard=True)
    with pytest.raises(TimeoutError, match="BASIC prompt"):
        vice.until(0xC123, timeout=1.0)
    vice.until(0xEA87)  # KERNAL keyboard scan, in the interrupt of the waiting loop
    assert vice._at_basic_prompt()
    vice.poke(0xC000, [0x58, 0x4C, 0x01, 0xC0])  # cli; jmp *
    vice.set_reg(pc=0xC000, sp=0x80)
    vice.until(0xEA87)
    assert not vice._at_basic_prompt()


def test_fast_and_is_running(vice: Vice) -> None:
    before = (vice.resource("Speed"), vice.resource("Sound"))
    assert not vice.is_running
    vice.resume()
    try:
        assert vice.is_running
        with vice.fast():
            assert not vice.is_running
            assert (vice.resource("Speed"), vice.resource("Sound")) == (1000, 0)
        assert vice.is_running
    finally:
        vice.halt()
    assert (vice.resource("Speed"), vice.resource("Sound")) == before


def test_sound_recording(tmp_path: Path) -> None:
    if shutil.which("x64sc") is None:
        pytest.skip("x64sc not found on PATH")
    with pytest.raises(ValueError, match="warp=False"):
        Vice.launch(sound=True)
    with pytest.raises(ValueError, match="sidlog"):
        Vice.launch(warp=False, sound=tmp_path / "out.mp3")
    out = tmp_path / "out.wav"
    v = Vice.launch(warp=False, sound=out)
    try:
        with pytest.raises(RuntimeError, match="recording"), v.fast():
            pass
        v.run(1.0)
    finally:
        v.quit()
    assert out.stat().st_size > 48000  # 16-bit samples, at least half a second
