# Verifying Timing and Performance

Verified live on `x64sc` (PAL). Worked example: [peek_a_border.s](../assets/examples/peek-a-border/peek_a_border.s).

## 1. Frame budget

| Question | Call |
|---|---|
| Does the vblank work fit? | `v.perf("after_open", "vblank_done", count=50)`; compare `max` with the cycles to the next IRQ |
| Is it locked to 50/60 Hz? | `v.perf("irq1", "irq1", count=6)`: `max` is `100% frame`, a dropped frame shows `200%` |
| What costs the most? | add `top=5`; the table describes the slowest run |

- PAL: `63` cyc/line, `312` lines, `19656` cyc/frame. Badlines and sprite DMA are included in the count.
- `end` defaults to the `RTS` of `start`. IRQ handlers leave by `RTI` or `jmp $ea81`: pass `end`.
- Interrupts during the run count toward the total and appear as `[irq]` in the table.
- History holds roughly 25,000 instructions. Longer runs keep exact totals, but the table says it is partial.
- Inputs drive cost: sample enough frames (`count`) to cover the worst case of an animation or a game state.

## 2. Soak tests

`v.always(loc, cond, frames)` checks every execution at full speed and stops at the first violation.

```python
v.always("kernel", "(CY == $32) && (RL == $14)", frames=4000)    # raster code starts on time
v.always("update", "RL >= $11c", frames=500)                     # never starts before line 284
```

- Conditions use VICE registers (`A X Y SP RL CY`) and hex values. Parenthesize: `(A < $08) && (X != $00)`.
- It fails if `loc` is never reached, so a wrong label cannot pass.
- Unrolled code: find the instruction that must be on time and check every copy of it.
  `v.always(v.find([0xCE, 0x16, 0xD0], 0x4000, 0x7000), "CY == $32", frames=520)` checks all 264 `DEC $D016` at once.
- Cover a full cycle of the motion, not a sample: sprite DMA depends on every sprite's position.
- On failure the target is paused at the violation: use `v.history(20)`, or `v.bisect()` for bad memory state.
- Tune delays only after startup is stable: check that the *first* frame starts on the same cycle as later ones.
- Test a cold start (`autostart`) and a hot reload (`reload`): leftover chip state and latched interrupts differ.

**Simulated input:** `joy()` has no effect on VICE's default joystick device. Launch with `extra_args=("-controlport1device", "37")` and pass raw active-low levels: `joy(1, 0x1F)` released (set this first), `joy(1, 0x0F)` fire. On port 1, fire is also the SPACE line, so it tests programs that scan `$DC01`; `keys()` only fills the KERNAL buffer.

## 3. What timing checks miss

- **Pixels:** a color write can be locked and still land a cycle early. Compare the first and last pixels of each `v.frame("full").raster_row(line)` with the rest of the line; the default crop hides the outermost ones. Mask sprites that touch the edge.
- **Values:** compare hardware registers with positions computed in Python from the same inputs.
- **Chip revision:** repeat with `v.set_resource("VICIIModel", 0)` (6569) and `1` (8565, shows grey dots).

## 4. Making 6502 code faster

1. Measure with `top=`, and change only the largest rows.
2. Precompute page-aligned tables at startup instead of shifting and adding per item.
3. Replace indexed loops over hardware registers with unrolled absolute writes.
4. Select only what is needed (the 2 smallest of 8) instead of sorting everything.
5. Draw with padding that erases the previous position instead of a separate clear pass.
6. Keep timed loops within one page: a taken branch across pages costs 1 extra cycle.
