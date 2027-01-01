---
name: peek-a-6510
description: "Build, run, inspect, and debug Commodore 64 software in VICE (x64sc). Use for 6510 assembly, raster and VIC-II effects, cycle-accurate debugging, screenshots, converting images to C64 graphics, composing or analyzing SID music, SID speech and singing, or C64 hardware inspection."
license: Apache-2.0
---

# Peek-a-6510

The interactive workflows below use [pysess](https://github.com/tsaarni/pysess) for persistent Python sessions.

One Python package, [scripts/peek6510](./scripts/peek6510/), has a module per subject. Read its guide before you use it:

| Module | For | Guide |
|---|---|---|
| `peek6510.vice` | run, inspect and debug programs in VICE | this file |
| `peek6510.sound` | analyze `.sid` files; SID dumps (register writes) to sound, measurements, note tables | [sound.md](./references/sound.md) |
| `peek6510.music` | transcribe any SID music to text, as a reference; compose a tune as a SID score, a short text; check it; export it as `.sid`, `.prg` or `.mp3` | SID songs into references: [music-transcribe.md](./references/music-transcribe.md). Compose with them: [music-compose.md](./references/music-compose.md) and [music-score.md](./references/music-score.md). Listen, export, show: [music-playback.md](./references/music-playback.md). Play in your own assembly program: [music-assembly.md](./references/music-assembly.md) |
| `peek6510.speech` | English text, spoken or sung by the SID | only for words: [speech.md](./references/speech.md) |
| `peek6510.image` | PNG or JPEG to C64 bitmaps | [image.md](./references/image.md) |

`sound` and `image` install their packages on first use, into the shared pysess venv `peek-a-6510`: give that step `-t 90`.
If `import_file` says `No such file` for the folder, update pysess: `uv tool upgrade pysess`.

## 1. Start & connect

```bash
# Quick managed headless session in Python:
pysess new -n vice -c 'pysess.import_file("<skill-dir>/scripts/peek6510")
from peek6510 import vice; v = vice.Vice.launch()'

# Or launch externally via runagent and attach:
runagent run -n vice -- x64sc -console -default -sounddev dummy -warp \
    -binarymonitor -binarymonitoraddress ip4://127.0.0.1:6502
pysess exec vice -c 'v = vice.Vice("127.0.0.1:6502")'
```

When the user wants to watch, use one visible window (`launch(headless=False, warp=False)`, `sound=True` for audio) and hot-reload into it; `with v.fast():` speeds up checks. Otherwise stay headless.

## 2. Workflows

### Boot & inspect
```bash
cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln /tmp/hello.lbl -o /tmp/hello.prg <skill-dir>/examples/demos/hello/hello.s
pysess exec vice -t 15 -c 'v.load_symbols("/tmp/hello.lbl", clear=True); v.autostart("/tmp/hello.prg"); v.until("loop")'
pysess exec vice -c 'v.where()'
pysess exec vice -c 'v.screen_text()'
pysess exec vice -c 'v.screenshot("/tmp/hello.png")'   # crop: "visible" | "inner" | "full"
pysess exec vice -c 'v.quit()' && pysess kill vice
```

### ~5ms hot-reload (1-turn build + verify)
Reserve `autostart()` for a fresh BASIC/KERNAL boot. Build, reload, and verify in one call; assert/sweep in Python (e.g. `cl65 -D...` loops) and save `screenshot()` for final sign-off:
```python
with v.paused():  # halts if resumed, restores running on exit (even on exception)
    v.reload(["cl65", "-g", "-t", "c64", "-C", "c64-asm.cfg", "-u", "__EXEHDR__",
              "-Ln", "/tmp/p.lbl", "-o", "/tmp/p.prg", "/tmp/prog.s"],
             "/tmp/p.prg", symbols="/tmp/p.lbl", run_at="start")
    rows = v.collect(["irq1", "irq2"], ("sym", "LIN", "CYC"), count=8)  # RLE repr
    rmap = v.raster_map()
```

### Inspection, diffing & Python assertions
```python
v.trace(12, step_over=True, collapse=True)  # exact +dCYC, RLE NOP runs
v.disasm("irq2", count=10, cycles=True)     # base 6502/6510 [cycles]
v.vic(); v.sid(); v.cia(); v.history(20)    # muted SID collapses to 1 line
prev = v.frame(); v.joy(2, "right"); v.run(0.2); v.frame_diff(prev)  # game input delta
assert "OK" in v.screen_text() and v.u8("result") == 42              # C/asm check
```

### Timing & performance
```python
v.perf("update", count=50)                       # exact cycles to its RTS: min/avg/max, lines, % frame
v.perf("irq1", "irq1", count=6)                  # 100% frame = no dropped frames
v.perf("after_open", "vblank_done", top=5)       # + most expensive routines, [irq] separate
v.always("open_loop", "CY == $32", frames=4000)  # raises at the first violation
assert v.perf("update", count=50).max < 2000
```
Budgets, soak tests and pitfalls: [timing.md](./references/timing.md).

### Breakpoints, memory & snapshots
```python
v.bp("loop", cond="X == $03"); v.watch("counter", wtype="rw"); v.bps()  # dicts: id/addr/kind
v.find([0x8D, 0x16, 0xD0], start=0x0800, end=0x2000)
v.poke(0xC000, [0xA9, 0x05, 0x60]); v.set_reg(a=0x01, pc="start")
v.keys("PRINT 1+1\n"); v.joy(2)             # empty = release
v.save_snapshot("/tmp/s.vsf"); v.load_snapshot("/tmp/s.vsf")
with v.snapshot(): v.step_frames(1)         # temp rollback handle (or s = v.snapshot(); s.restore())
bad_f, s_prev = v.bisect(lambda v: v.u8("err") != 0, frames=60)  # O(log N) first bad frame
v.step_back(2)                              # reverse-step from latest snapshot <= target cycle
```

### Batch / CI
```bash
x64sc -console -default -sounddev dummy -warp -debugcart -limitcycles 5000000 \
    -exitscreenshot /tmp/out.png -autostart-warp -autostart /tmp/prog.prg
```
Writing a byte to `$D7FF` triggers `-debugcart` and exits with that byte as the exit code (`0` = pass).

## 3. API quick reference

Constants: `JOY_UP`, `JOY_DOWN`, `JOY_LEFT`, `JOY_RIGHT`, `JOY_FIRE`. Attributes: `vice_version`, `banks`, `reg_meta`, `palette`, `symbols`.

| Group | Methods |
|---|---|
| Run | `launch(headless=True, warp=True, port=0, extra_args=(), binary="x64sc", timeout=10.0, sound=False)`, `cont(timeout=None)`, `run(seconds)`, `resume()`, `wait(timeout=None)`, `halt()`, `is_running`, `running()`, `paused()`, `fast()`, `step(count=1)`, `next(count=1)`, `stepout(timeout=None)`, `until(loc, cond=None, hits=1, timeout=5.0)`, `until_raster(line, cyc=None, hits=1, timeout=5.0)`, `step_frames(n=1, timeout=5.0)`, `reset(hard=False)`, `cycle()`, `quit()`, `close()` |
| Measure / verify | `perf(start, end=None, count=1, top=0, timeout=10.0)` (`.min`, `.max`, `.avg`, `.cycles`, `.rows`), `always(loc, cond, frames=50, timeout=60.0)` |
| Load / symbols | `autostart(path, run=True, file_index=0)`, `load_prg(path, symbols=None, run_at=None)`, `reload(cmd, prg, symbols=None, run_at=None)`, `load_symbols(path, clear=False)` (`symbols[name]`, `name in symbols`) |
| Checkpoints | `bp(loc, cond=None, temp=False, memspace=0)`, `watch(start, end=None, wtype="write", cond=None, temp=False, memspace=0)`, `tracepoint(loc, cond=None, memspace=0)`, `temp_bp(...)`, `temp_watch(...)`, `bps()`, `toggle(cp_id, enabled)`, `clear(cp_id)`, `clear_all()`, `collect(loc, fn=None, count=10, cond=None, until=None, timeout=5.0, kind="exec")` |
| Memory / CPU | `mem(addr, length, bank="cpu", memspace=0, sidefx=False)`, `poke(addr, data, ...)`, `find(pattern, start=0, end=0xFFFF, ...)`, `u8(addr, ...)`, `u16(addr, ...)`, `hexdump(addr, length=64, ...)`, `regs(memspace=0)`, `set_reg(memspace=0, **values)`, `disasm(addr=None, count=12, bank="cpu", memspace=0, cycles=False)`, `trace(count=10, step_over=False, collapse=True)`, `history(count=20, memspace=0)`, `where(disasm_lines=6, bank="cpu")` |
| HW / I/O / state | `screen_text()`, `frame(crop="visible")` (`Frame`: `.raster_row(line)`, `.pixel(x, y)`), `frame_diff(prev, crop="visible")`, `raster_map(margin=32, lines=None)`, `screenshot(path, crop="visible")`, `vic()`, `sid()`, `cia()`, `keys(text)`, `joy(port, *inputs)`, `snapshot()`, `step_back(count=1, snapshot=None)`, `bisect(bad_fn, frames=60, timeout=10.0)`, `save_snapshot(path, roms=False, disks=False)`, `load_snapshot(path)`, `resource(name)`, `set_resource(name, value)` |

## 4. Toolchains

| Tool | Build + VICE label file |
|---|---|
| **cc65 (`cl65`/`ca65`)** | `cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln prog.lbl -o prog.prg prog.s` |
| **oscar64** | `oscar64 -v -o=prog.prg prog.c` (emits `prog.lbl`) |
| **64tass** | `64tass -a --vice-labels -l prog.lbl -o prog.prg prog.asm` |
| **KickAssembler** | `java -jar KickAss.jar -vicesymbols prog.asm` (emits `prog.vs`) |
| **ACME** | `acme -f cbm -l prog.lbl -o prog.prg prog.asm` |
| **c1541** | `c1541 -format disk,id d64 disk.d64 -write prog.prg prog` |

## 5. Gotchas

- `-console` skips the GTK3 window while `screenshot()` still captures the full framebuffer.
- Build with `-g`: without it `cl65` writes only exported labels, and `perf(top=)` blames the wrong routine.
- `until()`, `until_raster()` and `step_frames()` raise if another checkpoint stops the target first; `clear()` or `toggle()` it.
- Parallel VICE instances share one autostart disk image: start them a few seconds apart, or `autostart()` can fail.
- `$01` banking: `cpu` (default) follows 6510 mapping; use `ram` under ROM/I/O, `io` for VIC/SID/CIA, `rom` for ROM.
- `mem()`, `u8()`, `u16()`, `vic()`, `sid()`, and `cia()` default to `sidefx=False` so `$D019`/`$DC0D` IRQs are not cleared.
- VICE 3.10 cannot toggle warp at runtime: use `with v.fast():` (`Speed` is a percentage; `0` does not mean unlimited).
- VICE monitor conditions have no operator precedence: parenthesize compound expressions (e.g. `(RL == $8c) && (CY >= $10)`).
- Write watchpoints stop *after* the store (`PC` = next instruction; write-only I/O like SID cannot be read back).
- macOS: `x64sc` needs `~/.config/vice` and loopback TCP (outside the default sandbox).

## 6. References

Music and sound effects: [sid.md](./references/sid.md). Composing tunes, also with other songs as references: `peek6510.music` in the table above. Capturing sound or video: [vice-recording.md](./references/vice-recording.md). Pictures from PNG or JPEG: [image.md](./references/image.md). A photo with a main subject that must be sharp: [image-redraw.md](./references/image-redraw.md). New pictures and logos drawn by Nano Banana (Google Gemini): [image-nano-banana.md](./references/image-nano-banana.md). Graphics modes, bad lines, FLI, sprites: [vic.md](./references/vic.md).

Check [references/](./references/) for topic guides (e.g. open borders, raster tricks) before implementing specialized C64 effects.
