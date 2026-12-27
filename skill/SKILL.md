---
name: c64-vice-debugging
description: "Build, run, inspect, and debug Commodore 64 programs interactively in VICE (x64sc) from pysess."
---

# C64 VICE Debugging

Use `x64sc` with Binary Monitor v2 driven by the stdlib-only [vice_driver](./scripts/vice_driver/) package inside `pysess`.

## Pitfalls before you start

- **Headless by default**: pass `-console -sounddev dummy -warp` so `x64sc` skips creating a GTK3 window (no focus stealing on macOS) and runs silently at full speed. `DISPLAY_GET` screenshots still render the full C64 framebuffer. Omit `-console` only when the user wants a visible window.
- **`$01` CPU banking**: `bank="cpu"` (default) sees what the 6510 currently maps (RAM/BASIC/KERNAL/I/O). Use `bank="ram"` to read/write RAM underneath ROM or I/O (e.g. `load_prg()`, `screen_text()`), `bank="io"` for VIC-II/SID/CIA, and `bank="rom"` for ROM.
- **Interrupt side effects**: reading `$DC0D` (CIA1 ICR) or `$D019` (VIC-II IRR) with side effects clears pending IRQs. `mem()`, `u8()`, `u16()`, `vic()`, `sid()`, and `cia()` all pass `sidefx=False` by default.
- **VICE 3.10 quirks**:
  - `WarpMode` returns `OBJECT_MISSING (0x01)`; use `resource("Speed")` / `set_resource("Speed", ...)`.
  - `KEYMATRIX_SET (0x74)` and `JOYSTICK_SET (0xa3)` return `INVALID_TYPE (0x83)`; use `keys()` (`0x72`) and `joy()` (`0xa2`).
  - `DISPLAY_GET (0x84)` omits the last 4 overscan bytes of `504x312`; `screenshot()` pads them automatically.
- **macOS**: `x64sc` needs access to `~/.config/vice` and localhost TCP (outside the default sandbox).
- **`autostart()` vs `load_prg()`**: reserve `autostart()` for fresh BASIC/KERNAL boots (it takes ~2s and only auto-runs a `$0801` `SYS` stub). For fast ~5ms edit-rebuild-run loops, use `load_prg(path, symbols=..., run_at=...)`.

## Start VICE with `runagent`

```bash
runagent run -n vice -- x64sc -console -default -sounddev dummy -warp \
    -binarymonitor -binarymonitoraddress ip4://127.0.0.1:6502
```

## Drive VICE from `pysess`

```bash
pysess new -n vice -c 'import sys; sys.path.insert(0, "<skill-dir>/scripts"); import vice_driver as vd'
pysess exec vice -c 'v = vd.Vice("127.0.0.1:6502")'
```

Exported constants: `JOY_UP`, `JOY_DOWN`, `JOY_LEFT`, `JOY_RIGHT`, `JOY_FIRE`.

| Call | Does |
|---|---|
| `v.vice_version`, `v.banks`, `v.reg_meta`, `v.palette` | Discovered on connect via `VICE_INFO`, `BANKS_AVAILABLE`, `REGISTERS_AVAILABLE`, `PALETTE_GET`. |
| `v.cont(timeout=None)` | Resume until checkpoint/JAM/timeout/`KeyboardInterrupt`; pauses cleanly on interrupt or timeout. |
| `v.run(seconds)` | Resume for up to `seconds`, returning early on stop or halting cleanly (never raises `TimeoutError`). |
| `v.resume()` / `v.wait(timeout=None)` / `v.halt()` | Async run across `pysess` turns; `halt()` is idempotent when paused. |
| `v.running()` / `v.paused()` | Context managers: `running()` resumes and halts on exit; `paused()` halts a resumed target and restores running on exit. |
| `v.step(count=1)` / `v.next(count=1)` / `v.stepout(timeout=None)` | Step into, step over subroutines, or run until `RTS`. |
| `v.until(loc, cond=None, timeout=5.0)` | Run until hitting `loc` via a temporary breakpoint in one call. |
| `v.reset(hard=False)` / `v.quit()` / `v.close()` | Soft/hard reset, clean emulator exit (`rc=0`), or close socket. |
| `v.autostart(path, run=True, file_index=0)` | Full BASIC/KERNAL boot + autostart of PRG/D64/T64. |
| `v.load_prg(path, symbols=None, run_at=None)` | ~5ms hot-reload directly into RAM; optionally clears & loads `.lbl`/`.vs` and sets `PC = run_at` (int or symbol). |
| `v.load_symbols(path, clear=False)` / `v.symbols` | Load VICE `.lbl`/`.vs` labels (`al`, `add_label`) for symbolic addresses and annotations. |
| `v.bp(loc, cond=None, temp=False, memspace=0)` | Execution breakpoint at int, `"$xxxx"`, `"0xxxxx"`, or symbol name. |
| `v.watch(start, end=None, wtype="write", cond=None, temp=False, memspace=0)` | Watchpoint (`"read"`, `"write"`, or `"rw"`). |
| `v.tracepoint(loc, cond=None, memspace=0)` | Non-stopping execution tracepoint. |
| `v.temp_bp(...)` / `v.temp_watch(...)` | Context managers that always delete the checkpoint on exit. |
| `v.bps()` / `v.toggle(cp_id, enabled)` / `v.clear(cp_id)` / `v.clear_all()` | List (with `addr` and `kind`), toggle, or delete checkpoints. |
| `v.collect(loc, fn=None, count=10, cond=None, until=None, timeout=5.0)` | Hit a temporary bp up to `count` times. `fn` may be a callable, a field sequence like `("LIN", "CYC", "sprite_x")` (regs or `u8(sym)`), or `None`. |
| `v.mem(addr, length, bank="cpu", memspace=0, sidefx=False)` | Read bytes (`addr` accepts int/hex/symbol). |
| `v.poke(addr, data, bank="cpu", memspace=0, sidefx=False)` | Write `int`, `bytes`, `bytearray`, or `Iterable[int]` (e.g. `[0xa9, 0x05, 0x60]`). |
| `v.find(pattern, start=0, end=0xFFFF, bank="cpu", memspace=0)` | Search memory range for a byte pattern (`bytes`/`Iterable[int]`) and return matching addresses. |
| `v.u8(addr, ...)` / `v.u16(addr, ...)` / `v.hexdump(addr, length=64, ...)` | Read unsigned byte, little-endian word, or formatted hex + ASCII dump. |
| `v.regs(memspace=0)` / `v.set_reg(memspace=0, **values)` | Read or set registers (case-insensitive; `pc` accepts symbols/hex strings, e.g. `set_reg(pc="start")`). |
| `v.disasm(addr=None, count=12, bank="cpu", memspace=0, cycles=False)` | Client-side 6502/6510 disassembly (with undocumented opcodes, labels, and optional `[cycles]`). |
| `v.history(count=20, memspace=0)` | Formatted disassembly lines for recent executed instructions (`A`/`X`/`Y`/`SP`, `cyc`). |
| `v.where(disasm_lines=6, bank="cpu")` | One-shot summary: PC + symbol, `A`/`X`/`Y`/`SP`, `NV-BDIZC`, `$00`/`$01`, `LIN`/`CYC`, disassembly. |
| `v.screen_text()` | Decode the active 40x25 text screen respecting `$DD00` VIC bank and `$D018`. |
| `v.screenshot(path, crop="visible")` | Write stdlib-only 8-bit indexed PNG (`"inner"`, `"visible"`, or `"full"`). |
| `v.vic()` / `v.sid()` / `v.cia()` | Formatted VIC-II (including `25row`/`24row`, `40col`/`38col`, `xscroll`/`yscroll`), SID, and CIA1/CIA2 state (`sidefx=False`). |
| `v.keys(text)` / `v.joy(port, *inputs)` | Feed PETSCII keys (`\n` → `\r`, uppercased for `str`; raw `bytes` verbatim) or joystick directions/bitmasks (empty = release). |
| `v.save_snapshot(path, roms=False, disks=False)` / `v.load_snapshot(path)` | Save/restore `.vsf` snapshot (`load_snapshot` returns new PC). |
| `v.resource(name)` / `v.set_resource(name, value)` | Read/write VICE integer or string resources. |

### Hot-reload loop (~5ms) vs `autostart()`

Use `autostart()` once for a fresh BASIC/KERNAL boot. After editing and reassembling, reload straight into the same running `x64sc` window without restarting or waiting for boot:

```python
with v.paused():
    v.load_prg("/tmp/raster_sprite.prg", symbols="/tmp/raster_sprite.lbl", run_at="start")
```

When the target is running interactively (`v.resume()`), `with v.paused():` halts on enter, lets you inspect or reload, and automatically resumes on exit—even if an exception occurs.

### Multi-frame raster stability check

A single `screenshot()` can hide 1-cycle raster jitter or flicker. Sample the IRQ entry point across several frames with field tuples:

```python
v.collect("open_lines", ("LIN", "CYC"), count=8)
```

For cycle-exact timing work, pass `cycles=True` to `v.disasm("irq2", count=10, cycles=True)`.

### Quick loop example

Build [examples/hello.s](./examples/hello.s) and debug it:

```bash
cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln /tmp/hello.lbl -o /tmp/hello.prg skill/examples/hello.s

pysess exec vice -t 15 <<'EOF'
v.load_symbols("/tmp/hello.lbl", clear=True)
v.autostart("/tmp/hello.prg", run=True)
v.until("loop", timeout=5)
EOF

pysess exec vice -c 'v.where()'
pysess exec vice -c 'v.screen_text()'
pysess exec vice -c 'v.screenshot("/tmp/hello.png")'
pysess exec vice -c 'v.quit()'
pysess kill vice
```

## Toolchains & VICE symbols

| Toolchain | Build + VICE label file |
|---|---|
| **cc65 (`cl65`/`ca65`)** | `cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln prog.lbl -o prog.prg prog.s` |
| **oscar64** | `oscar64 -v -o=prog.prg prog.c` (emits `prog.lbl` alongside `prog.prg`) |
| **64tass** | `64tass -a --vice-labels -l prog.lbl -o prog.prg prog.asm` |
| **KickAssembler** | `java -jar KickAss.jar -vicesymbols prog.asm` (emits `prog.vs`) |
| **ACME** | `acme -f cbm -l prog.lbl -o prog.prg prog.asm` |
| **c1541 (`.d64` image)** | `c1541 -format disk,id d64 disk.d64 -write prog.prg prog` |

## Batch / CI runs

For non-interactive smoke tests without connecting a monitor:

```bash
x64sc -console -default -sounddev dummy -warp -debugcart -limitcycles 5000000 \
    -exitscreenshot /tmp/out.png -autostart-warp -autostart /tmp/prog.prg
```

Writing a byte to `$D7FF` triggers `-debugcart` and exits `x64sc` with that byte as its process exit code (`0` = pass).
