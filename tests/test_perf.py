"""Tests for perf(), always(), and checkpoint attribution in until()."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from peek6510.vice import SymbolTable, Vice
from peek6510.vice.perf import breakdown

SOURCE = """
.segment "CODE"
.export main, loop, work, inner, tail, slow, idle, never_run
main:
    sei
loop:
    ldx #$00
    jsr work
idle:
    nop
    cli
    jsr slow
    sei
    jmp loop

work:                   ; 2 + 10*(6+10+2+3) - 1 + 6 = 217 cycles
    ldy #10
@l: jsr inner
    dey
    bne @l
    rts
inner:                  ; 2 + 2 + 6 = 10 cycles
    nop
    nop
    rts

tail:
    pla
    pla
    jmp idle
never_run:
    rts

slow:                   ; > 2 frames, with KERNAL timer interrupts
    ldy #40
@o: ldx #0
@i: dex
    bne @i
    dey
    bne @o
    rts
"""


@pytest.fixture(scope="module")
def prog(vice: Vice, tmp_path_factory: pytest.TempPathFactory) -> Vice:
    if shutil.which("cl65") is None:
        pytest.skip("cl65 not found on PATH")
    tmp = tmp_path_factory.mktemp("perf")
    src, prg, lbl = tmp / "p.s", tmp / "p.prg", tmp / "p.lbl"
    src.write_text(SOURCE, encoding="utf-8")
    cmd = ["cl65", "-g", "-t", "c64", "-C", "c64-asm.cfg", "-u", "__EXEHDR__"]
    subprocess.run([*cmd, "-Ln", lbl, "-o", prg, src], check=True, capture_output=True)
    vice.clear_all()
    vice.load_symbols(lbl, clear=True)
    vice.autostart(prg)
    vice.until("loop", timeout=20.0)
    return vice


def test_routine_names(tmp_path: Path) -> None:
    lbl = tmp_path / "r.lbl"
    lbl.write_text(
        "al 001000 .outer\nal 001010 .@inner\nal 001012 .LOCAL-MACRO_SYMBOL-0001\n"
        "al 001014 .L0002\nal 001020 .next\nal 00D020 .BORDER\n"
    )
    t = SymbolTable()
    assert t.routine(0x1000) == "$10xx"
    t.load_lbl(lbl)
    assert t.routine(0x1015) == "outer"
    assert t.routine(0x1020) == "next"
    assert t.routine(0x0FFF) == "$0fxx"
    assert t.routine(0xEA31) == "$eaxx"  # an I/O equate must not claim the KERNAL


def test_breakdown_separates_nested_irq_and_marks_partial() -> None:
    t = SymbolTable()
    t._by_name = {"code": 0x1000, "isr": 0x2000}

    def e(pc: int, sp: int, cyc: int, op: int, x: int = 0) -> tuple[dict[str, int], int, bytes]:
        return {"PC": pc, "SP": sp, "X": x}, cyc, bytes([op])

    entries = [
        e(0x0F00, 0xF0, 98, 0xEA),
        e(0x1000, 0xF0, 100, 0xEA),  # nop, then irq entry (2 + 7)
        e(0x2000, 0xED, 109, 0x48),  # pha (3), then a nested irq (7)
        e(0x2000, 0xE9, 119, 0xEA),
        e(0x2001, 0xE9, 121, 0x9A, x=0xEC),  # txs drops the nested frame
        e(0x2002, 0xEC, 123, 0x68),  # pla
        e(0x2003, 0xED, 127, 0x40),  # rti
        e(0x1001, 0xF0, 133, 0xEA),
        e(0x1002, 0xF0, 135, 0x60),
    ]
    assert breakdown(entries, 0x1000, 41, t) == {"[irq]": 31, "code": 10}
    # A stale timeline before a snapshot restore is ignored.
    stale = [e(0x3000, 0xF0, 9000, 0xEA)]
    assert breakdown(stale + entries[1:], 0x1000, 41, t) == {"[irq]": 31, "code": 10}
    # History that does not reach the start covers only part of the run.
    assert sum(breakdown(entries[3:], 0x1000, 41, t).values()) < 41
    assert breakdown([], 0x1000, 41, t) == {}


def test_perf_exact_cycles(prog: Vice) -> None:
    p = prog.perf("work", count=3, top=5)
    assert p.min == 217  # badlines may add cycles to a run
    assert sum(p.rows.values()) == p.max
    assert set(p.rows) == {"work", "inner"}
    assert p.max < 400
    assert "work..rts 3x min=217" in repr(p)
    assert "\n" not in repr(prog.perf("inner"))


def test_perf_multi_frame_irq_and_limits(prog: Vice) -> None:
    p = prog.perf("slow", top=1)
    _, frame = prog._timing_geom()
    assert p.max > 2 * frame
    assert sum(p.rows.values()) == p.max
    assert p.rows["[irq]"] > 100
    assert "more)" in repr(p)
    prog.until("loop")
    whole = prog.perf("loop", "loop", count=2)
    assert whole.min > 2 * frame
    assert prog.regs()["PC"] == prog.symbols["loop"]


def test_perf_rejects_non_rts_exit(prog: Vice) -> None:
    prog.until("loop")
    with pytest.raises(ValueError, match="count"):
        prog.perf("work", count=0)
    with prog.temp_bp("inner"), pytest.raises(RuntimeError, match="did not reach its RTS"):
        prog.perf("work")
    # The interrupted stepout is still armed in VICE; until() must not trip over it.
    assert prog.until("loop").sym == "loop"
    prog.poke("work", [0x4C, prog.symbols["tail"] & 0xFF, prog.symbols["tail"] >> 8])
    with pytest.raises((RuntimeError, TimeoutError)):
        prog.perf("work", timeout=1.0)
    prog.poke("work", [0xA0, 0x0A, 0x20])


def test_until_rejects_other_checkpoint(prog: Vice) -> None:
    prog.until("loop")
    with prog.temp_bp("inner"), pytest.raises(RuntimeError, match=r"hit 1/2.*inner"):
        prog.until("idle", hits=2)
    with prog.temp_bp("idle"):  # a second checkpoint at the same address is still a hit
        assert prog.until("idle").sym == "idle"


def test_always(prog: Vice) -> None:
    before = {b["id"] for b in prog.bps()}
    assert "held for" in prog.always(["work", "inner"], "X == $00", frames=20)
    with pytest.raises(AssertionError, match=r"inner: Y > \$03 violated"):
        prog.always("inner", "Y > $03", frames=20)
    assert prog.regs()["PC"] == prog.symbols["inner"]
    assert prog.regs()["Y"] == 3
    with pytest.raises(AssertionError, match="never_run not reached in 5 frames"):
        prog.always(["work", "never_run"], "X == $00", frames=5)
    with prog.temp_bp("idle"), pytest.raises(RuntimeError, match="interrupted"):
        prog.always("inner", "X == $00", frames=20)
    many = [prog.symbols["inner"] + n for n in (0, 1, 2)] + ["work", "loop"]
    assert "(5 locations)" in prog.always(many, "SP > $00", frames=3)
    assert {b["id"] for b in prog.bps()} == before
