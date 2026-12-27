"""Unit and live integration tests for symbols, disassembly, checkpoints, and where()."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest
from vice_driver import SymbolTable, Vice, ViceError, disasm_bytes, disasm_one
from vice_driver.disasm import OPCODE_CYCLES, OPCODES


@pytest.fixture(autouse=False)
def clean_bps(vice: Vice) -> Generator[None]:
    vice.clear_all()
    try:
        yield
    finally:
        vice.clear_all()


@pytest.fixture(scope="module")
def sample_prg(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    cl65 = shutil.which("cl65")
    if cl65 is None:
        pytest.skip("cl65 not found on PATH")
    tmp = tmp_path_factory.mktemp("c64dbg")
    asm = tmp / "sample.s"
    prg = tmp / "sample.prg"
    lbl = tmp / "sample.lbl"
    asm.write_text(
        """
.segment "CODE"
.export main, loop, helper, done, counter

counter = $c080

main:
    ldx #$00
    stx counter
loop:
    txa
    jsr helper
    sta counter
    inx
    cpx #$05
    bne loop
done:
    lda counter
    jmp done

helper:
    clc
    adc #$01
    rts
""".lstrip(),
        encoding="utf-8",
    )
    subprocess.run(
        [
            cl65,
            "-t",
            "c64",
            "-C",
            "c64-asm.cfg",
            "-u",
            "__EXEHDR__",
            "-Ln",
            str(lbl),
            "-o",
            str(prg),
            str(asm),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return prg, lbl


def test_symbol_table_parse_and_resolve(tmp_path: Path) -> None:
    lbl = tmp_path / "test.lbl"
    lbl.write_text(
        "\n".join(
            [
                "# comment",
                "; another comment",
                "",
                "al C:080d .main",
                "al 8:1000 drive_fn",
                "add_label 0900 .helper",
                "al C:badhex .ignored",
            ]
        ),
        encoding="utf-8",
    )
    st = SymbolTable()
    count = st.load_lbl(lbl)
    assert count == 3
    assert len(st) == 3
    assert st.resolve(0x080D) == 0x080D
    assert st.resolve("$080d") == 0x080D
    assert st.resolve("0x0900") == 0x0900
    assert st.resolve("main") == 0x080D
    assert st.resolve(".main") == 0x080D
    assert st["main"] == 0x080D
    assert st[".main"] == 0x080D
    assert "main" in st
    assert ".main" in st
    assert "missing" not in st
    assert 0x080D not in st
    assert st.resolve("drive_fn") == 0x1000
    assert st.resolve("helper") == 0x0900
    assert st.name_for(0x080D) == "main"
    assert st.name_for(0xDEAD) is None
    with pytest.raises(KeyError):
        st.resolve("missing")
    st.clear()
    assert len(st) == 0


def test_disasm_all_modes_and_undocumented() -> None:
    assert len(OPCODES) == 256
    assert len(OPCODE_CYCLES) == 256
    st = SymbolTable()
    st._by_name["target"] = 0x1234
    st._by_addr[0x1234] = "target"
    st._by_name["back"] = 0x0FFE
    st._by_addr[0x0FFE] = "back"

    cases: list[tuple[bytes, int, str, int]] = [
        (bytes([0xEA]), 0x1000, "NOP", 1),
        (bytes([0x0A]), 0x1000, "ASL A", 1),
        (bytes([0xA9, 0x42]), 0x1000, "LDA #$42", 2),
        (bytes([0xA5, 0xFB]), 0x1000, "LDA $fb", 2),
        (bytes([0xB5, 0x10]), 0x1000, "LDA $10,X", 2),
        (bytes([0xB6, 0x10]), 0x1000, "LDX $10,Y", 2),
        (bytes([0xA1, 0x20]), 0x1000, "LDA ($20,X)", 2),
        (bytes([0xB1, 0x20]), 0x1000, "LDA ($20),Y", 2),
        (bytes([0x20, 0x34, 0x12]), 0x1000, "JSR $1234 ; target", 3),
        (bytes([0xBD, 0x34, 0x12]), 0x1000, "LDA $1234,X ; target", 3),
        (bytes([0xB9, 0x34, 0x12]), 0x1000, "LDA $1234,Y ; target", 3),
        (bytes([0x6C, 0x34, 0x12]), 0x1000, "JMP ($1234) ; target", 3),
        (bytes([0xD0, 0xFC]), 0x1000, "BNE $0ffe ; back", 2),
        (bytes([0xF0, 0x04]), 0x1000, "BEQ $1006", 2),
        (bytes([0xA7, 0x40]), 0x1000, "LAX $40", 2),
        (bytes([0x8F, 0x00, 0xD0]), 0x1000, "SAX $d000", 3),
        (bytes([0xC7, 0x10]), 0x1000, "DCP $10", 2),
        (bytes([0xE7, 0x10]), 0x1000, "ISB $10", 2),
        (bytes([0x04, 0x10]), 0x1000, "NOOP $10", 2),
        (bytes([0x02]), 0x1000, "JAM", 1),
        (bytes([0x20, 0x34]), 0x1000, ".byte $20", 1),
    ]
    for data, pc, expected_text, expected_size in cases:
        text, size = disasm_one(data, 0, pc, symbols=st)
        assert text == expected_text
        assert size == expected_size

    lines = disasm_bytes(
        bytes([0xA9, 0x05, 0x20, 0x34, 0x12]),
        0x080D,
        2,
        symbols=st,
        highlight_pc=0x080D,
    )
    assert lines[0] == "> $080d  a9 05     LDA #$05"
    assert lines[1] == "  $080f  20 34 12  JSR $1234 ; target"

    cyc_lines = disasm_bytes(
        bytes([0xA9, 0x05, 0x20, 0x34, 0x12, 0x20]),
        0x080D,
        3,
        symbols=st,
        highlight_pc=0x080D,
        cycles=True,
    )
    assert cyc_lines[0].endswith("[2]")
    assert cyc_lines[1].endswith("[6]")
    assert "[" not in cyc_lines[2]


def test_checkpoints_symbols_cond_watch_trace(
    vice: Vice,
    clean_bps: None,
    sample_prg: tuple[Path, Path],
) -> None:
    prg, lbl = sample_prg
    loaded = vice.load_symbols(lbl, clear=True)
    assert loaded >= 5

    main_addr = vice.symbols.resolve("main")
    loop_addr = vice.symbols.resolve("loop")
    counter_addr = vice.symbols.resolve("counter")

    vice.autostart(str(prg), run=True)

    bp_main = vice.bp("main")
    listed = vice.bps()
    assert isinstance(listed, list)
    assert f"#{bp_main['id']} exec" in repr(listed)
    assert "main" in repr(listed)
    assert "hits=" in repr(listed)
    listed_by_id = {cp["id"]: cp for cp in listed}
    assert listed_by_id[bp_main["id"]]["kind"] == "exec"
    assert "main" in listed_by_id[bp_main["id"]]["addr"]
    stop = vice.cont(timeout=5.0)
    assert stop.pc == main_addr
    assert stop.cp_id == bp_main["id"]
    assert stop.sym == "main"
    assert "(main)" in repr(stop)
    assert "A=$" in repr(stop)
    vice.clear(bp_main["id"])

    bp_cond = vice.bp("loop", cond="X == $03")
    assert bp_cond["has_cond"] is True
    stop = vice.cont(timeout=5.0)
    assert stop.pc == loop_addr
    assert stop.regs["X"] == 3

    vice.toggle(bp_cond["id"], False)
    listed = {cp["id"]: cp for cp in vice.bps()}
    assert listed[bp_cond["id"]]["enabled"] is False
    vice.clear(bp_cond["id"])

    tp = vice.tracepoint("helper")
    assert tp["stop"] is False
    listed = {cp["id"]: cp for cp in vice.bps()}
    assert listed[tp["id"]]["kind"] == "trace"
    assert "helper" in listed[tp["id"]]["addr"]

    wp = vice.watch("counter", wtype="write")
    listed = {cp["id"]: cp for cp in vice.bps()}
    assert listed[wp["id"]]["kind"] == "write"
    stop = vice.cont(timeout=5.0)
    assert stop.cp_id == wp["id"]
    vice.clear(wp["id"])

    rp = vice.watch("counter", wtype="read")
    stop = vice.cont(timeout=5.0)
    assert stop.cp_id == rp["id"]
    assert vice.u8("counter") == 5
    vice.clear(rp["id"])

    rwp = vice.watch(counter_addr, end=counter_addr, wtype="rw")
    stop = vice.cont(timeout=5.0)
    assert stop.cp_id == rwp["id"]
    vice.clear_all()
    empty_bps = vice.bps()
    assert empty_bps == []
    assert repr(empty_bps) == "[]"

    with pytest.raises(ViceError):
        vice.bp("loop", cond="???")
    assert vice.bps() == []

    with pytest.raises(ValueError, match="condition too long"):
        vice.bp("loop", cond="A == 1" + " && A == 1" * 30)
    assert vice.bps() == []


def test_collect_disasm_and_where(
    vice: Vice,
    clean_bps: None,
    sample_prg: tuple[Path, Path],
) -> None:
    prg, lbl = sample_prg
    vice.load_symbols(lbl, clear=True)
    main_addr = vice.symbols.resolve("main")

    vice.autostart(str(prg), run=True)
    with vice.temp_bp("main"):
        stop = vice.cont(timeout=5.0)
        assert stop.pc == main_addr

    rows = vice.collect(
        "loop",
        fn=lambda _v, s: s.regs["X"],
        count=10,
        until=lambda x: x == 2,
        timeout=5.0,
    )
    assert isinstance(rows, list)
    assert rows == [0, 1, 2]
    assert repr(rows) == "[0, 1, 2]"
    assert vice.bps() == []

    vice.set_reg(pc="main")
    const_rows = vice.collect("loop", lambda _v, _s: (140, 53), count=3, timeout=5.0)
    assert repr(const_rows) == "[3x (140, 53)]"
    assert vice.bps() == []
    vice.set_reg(pc="main")
    const_rows = vice.collect("loop", lambda _v, _s: {"a": 1}, count=3, timeout=5.0)
    assert repr(const_rows) == "[3x {'a': 1}]"
    assert vice.bps() == []

    tuple_rows = vice.collect("loop", ("LIN", "CYC", "counter"), count=2, timeout=5.0)
    assert len(tuple_rows) == 2
    assert len(tuple_rows[0]) == 3
    assert all(isinstance(v, int) for v in tuple_rows[0])
    assert vice.bps() == []

    with pytest.raises(TypeError):
        vice.collect("loop", fn="LIN")

    d_text = repr(vice.disasm(addr="loop", count=4, cycles=True))
    assert "loop:" in d_text
    assert "JSR" in d_text
    assert "; helper" in d_text
    assert "[6]" in d_text

    w_text = repr(vice.where(disasm_lines=4))
    assert "PC=" in w_text
    assert "loop" in w_text
    assert "FL=" in w_text
    assert "01=" in w_text
    assert "LIN=" in w_text
    assert "CYC=" in w_text


def test_hot_reload_until_and_symbolic_set_reg(
    vice: Vice,
    clean_bps: None,
    sample_prg: tuple[Path, Path],
) -> None:
    prg, lbl = sample_prg
    load_addr = vice.load_prg(prg, symbols=lbl, run_at="main")
    assert load_addr == 0x0801
    assert vice.regs()["PC"] == vice.symbols.resolve("main")

    with pytest.raises(TypeError):
        vice.set_reg(a="main")

    stop = vice.until("done", timeout=None)
    assert stop.pc == vice.symbols.resolve("done")
    assert vice.u8("counter") == 5
    assert vice.bps() == []

    vice.set_reg(pc="main")
    assert len(vice.collect("loop", ("A",), count=2, timeout=None)) == 2
    assert vice.bps() == []


def test_trace_multiloc_collect_and_reload(
    vice: Vice,
    clean_bps: None,
    sample_prg: tuple[Path, Path],
) -> None:
    prg, lbl = sample_prg
    vice.load_prg(prg, symbols=lbl, run_at="main")

    with pytest.raises(ValueError, match="loc must not be empty"):
        vice.collect([], ("sym",))

    rows = vice.collect(["loop", "helper"], ("sym", "LIN", "CYC"), count=4, timeout=5.0)
    assert [r[0] for r in rows] == ["loop", "helper", "loop", "helper"]
    assert all(isinstance(r[1], int) and isinstance(r[2], int) for r in rows)
    assert vice.bps() == []

    vice.set_reg(pc="loop")
    tr_in = repr(vice.trace(count=2, step_over=False)).splitlines()
    assert "TXA" in tr_in[0] and "+2" in tr_in[0]
    assert "JSR" in tr_in[1] and "+6" in tr_in[1]

    vice.set_reg(pc="loop")
    tr_over = repr(vice.trace(count=2, step_over=True)).splitlines()
    assert "TXA" in tr_over[0] and "+2" in tr_over[0]
    # JSR(6) + CLC(2) + ADC #$01(2) + RTS(6) = 16 cycles
    assert "JSR" in tr_over[1] and "+16" in tr_over[1]

    saved_pc = vice.regs()["PC"]
    with pytest.raises(RuntimeError, match="build failed"):
        vice.reload(["sh", "-c", "echo boom >&2; exit 2"], prg, symbols=lbl, run_at="main")
    assert vice.regs()["PC"] == saved_pc

    load_addr = vice.reload(["sh", "-c", "exit 0"], prg, symbols=lbl, run_at="main")
    assert load_addr == 0x0801
    assert vice.regs()["PC"] == vice.symbols.resolve("main")

    # NOP NOP NOP INX NOP (avoid PAL badlines)
    vice.until_raster(10)
    vice.poke(0xC020, bytes([0xEA, 0xEA, 0xEA, 0xE8, 0xEA]))
    vice.set_reg(pc=0xC020, x=0x00)
    collapsed = repr(vice.trace(count=5, collapse=True)).splitlines()
    assert len(collapsed) == 3
    assert "$c020..$c022  3x NOP" in collapsed[0] and "+6" in collapsed[0]
    assert "INX" in collapsed[1] and "X=01" in collapsed[1]
    assert "NOP" in collapsed[2] and "+2" in collapsed[2]

    vice.set_reg(pc=0xC020, x=0x00)
    expanded = repr(vice.trace(count=5, collapse=False)).splitlines()
    assert len(expanded) == 5


def test_until_hits_raster_step_frames_and_watch_collect(
    vice: Vice,
    clean_bps: None,
    sample_prg: tuple[Path, Path],
) -> None:
    prg, lbl = sample_prg
    vice.load_prg(prg, symbols=lbl, run_at="main")

    with pytest.raises(ValueError, match="hits"):
        vice.until("loop", hits=0)
    stop = vice.until("loop", hits=3, timeout=5.0)
    assert stop.pc == vice.symbols["loop"]
    assert stop.regs["X"] == 2
    assert vice.bps() == []

    vice.set_reg(pc="main")
    with pytest.raises(ValueError, match="kind"):
        vice.collect("counter", ("counter",), count=1, kind="bad")  # ty: ignore[invalid-argument-type]
    writes = vice.collect("counter", ("sym", "counter"), count=3, kind="write", timeout=5.0)
    assert len(writes) == 3
    assert [r[1] for r in writes] == [0, 1, 2]
    assert vice.bps() == []

    # I/O write watchpoint on $d016 (post-store PC; register readable)
    vice.poke(
        0xC040,
        [0xA9, 0xC0, 0x8D, 0x16, 0xD0, 0xA9, 0xC8, 0x8D, 0x16, 0xD0, 0x4C, 0x40, 0xC0],
    )
    vice.set_reg(pc=0xC040)
    io_writes = vice.collect(0xD016, ("A", "$d016"), count=2, kind="write", timeout=5.0)
    assert io_writes == [(0xC0, 0xC0), (0xC8, 0xC8)]
    assert vice.bps() == []

    with pytest.raises(ValueError, match="line"):
        vice.until_raster(-1)
    with pytest.raises(ValueError, match="cyc"):
        vice.until_raster(100, cyc=-1)
    with pytest.raises(ValueError, match="hits"):
        vice.until_raster(100, hits=0)
    with pytest.raises(ValueError, match="n must be"):
        vice.step_frames(0)

    s1 = vice.until_raster(120, timeout=5.0)
    assert s1.regs["LIN"] == 120
    s2 = vice.until_raster(140, cyc=20, timeout=5.0)
    assert s2.regs["LIN"] == 140
    assert s2.regs["CYC"] >= 20
    assert vice.bps() == []

    start_lin = vice.regs()["LIN"]
    sf = vice.step_frames(2, timeout=5.0)
    assert sf.regs["LIN"] == start_lin
    assert vice.bps() == []


def test_snapshot_step_back_and_bisect(
    vice: Vice,
    clean_bps: None,
    sample_prg: tuple[Path, Path],
) -> None:
    prg, lbl = sample_prg
    vice.load_prg(prg, symbols=lbl, run_at="main")
    vice.until("loop")

    # Reusable Snapshot handle
    s = vice.snapshot()
    assert repr(s).startswith("Snapshot(pc=$")
    snap_path = s.path
    assert snap_path.exists()
    saved_pc = vice.regs()["PC"]
    vice.poke(0xC091, 0x42)
    vice.step(5)
    assert vice.u8(0xC091) == 0x42
    stop = s.restore()
    assert stop.reason == "snapshot"
    assert stop.pc == saved_pc
    assert vice.u8(0xC091) != 0x42

    # step_back(count=...) lands on exact prior PC and register state
    pc0 = vice.regs()["PC"]
    x0 = vice.regs()["X"]
    vice.step(1)
    pc1 = vice.regs()["PC"]
    vice.step(2)
    assert vice.regs()["PC"] != pc1
    back = vice.step_back(2)
    assert back.reason == "step_back"
    assert back.pc == pc1
    back0 = vice.step_back(1)
    assert back0.pc == pc0
    assert back0.regs["X"] == x0
    with pytest.raises(ValueError, match="count"):
        vice.step_back(0)
    s.close()
    assert not snap_path.exists()

    # snapshot() immediately after restore() must preserve the restored cycle, not stale history
    s1 = vice.snapshot()
    vice.step(10)
    s1.restore()
    s2 = vice.snapshot()
    assert s2.cycle == s1.cycle
    vice.step(3)
    target_pc = vice.regs()["PC"]
    vice.step(2)
    back_s2 = vice.step_back(2, snapshot=s2)
    assert back_s2.pc == target_pc
    s1.close()
    s2.close()

    # step_back() across a >128-cycle gap exercises delta // 64 replay leaps
    vice.poke(0xC060, [0xEA] * 80 + [0x4C, 0x60, 0xC0])
    vice.set_reg(pc=0xC060)
    s_far = vice.snapshot()
    vice.step(75)
    pc_75 = vice.regs()["PC"]
    vice.step(1)
    back_far = vice.step_back(1, snapshot=s_far)
    assert back_far.pc == pc_75
    s_far.close()

    # Rollback context manager restores even after exception + deletes temp file
    vice.poke(0xC092, 0x11)
    ctx_path: Path | None = None
    with pytest.raises(RuntimeError, match="boom"), vice.snapshot() as ctx_snap:
        ctx_path = ctx_snap.path
        assert ctx_path.exists()
        vice.poke(0xC092, 0x99)
        raise RuntimeError("boom")
    assert ctx_path is not None and not ctx_path.exists()
    assert vice.u8(0xC092) == 0x11

    # O(log N) bisect finds exact failing frame k and returns snapshot at k-1
    # Minimal frame counter incremented on rasterline 100 in a loop at $c050:
    # wait via normal execution? Even simpler: IRQ-free ROM-friendly check using
    # a tiny raster-line-driven loop already running on C64!
    vice.reset(hard=True)
    vice.step_frames(1)
    # Count frame transitions using VICE's built-in software jiffy clock ($00a2)
    vice.poke(0x00A2, 0x00)
    target_jiffy = 4
    result = vice.bisect(lambda v: v.u8(0x00A2) >= target_jiffy, frames=10, timeout=10.0)
    assert result is not None
    bad_frame, s_prev = result
    assert bad_frame >= 1
    assert vice.u8(0x00A2) >= target_jiffy
    s_prev.restore()
    assert vice.u8(0x00A2) < target_jiffy
    s_prev.close()

    # When bad_fn never triggers, bisect returns None and restores start state
    vice.poke(0x00A2, 0x00)
    assert vice.bisect(lambda v: v.u8(0x00A2) == 0xFF, frames=3, timeout=10.0) is None
    assert vice.u8(0x00A2) == 0x00
