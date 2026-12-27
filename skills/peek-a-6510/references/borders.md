# C64 Open Borders (PAL 6569)

Verified live on `x64sc` (PAL 6569). Working full example: [peek_a_border.s](../assets/examples/peek-a-border/peek_a_border.s).

External ground truth: see [sources.md](./sources.md) (`Bauer §3.8.1`, `VICE-testprogs/VICII/`).

## PAL 6569 Timing Facts

| Constant | Value | Note |
|---|---|---|
| Frame | `312` lines (`0..311`), `63` cyc/line (`CYC=0..62`) | 19,656 cyc/frame |
| Visible screen | Lines `51..250` (25-row `$D011=$1B`) | 24-row (`$13`): `55..246` |
| Badline | `48 <= LIN <= 247` and `(LIN & 7) == ($D011 & 7)` | BA stalls cyc `12..54` (~43 cyc lost) |
| Idle byte | `$3FFF` (bank 0) | Shown in open borders (`$00`=BG0, `$FF`=black) |
| Sprite 3 DMA | Active `SPR_Y..SPR_Y+20`, steals `5` cyc at `61..2` | Safe for `$D016`; Sprites 0–2 overlap `55..60` |

## 1. Double-IRQ 0-Jitter Stabilizer

Pick `RASTER_IRQ1` and `RASTER_IRQ2 = RASTER_IRQ1 + 2` on **non-badlines** (e.g. `246/248` for bottom border, `133/135` for middle screen):

```asm
irq1:
    lda #$01            ; ack + arm irq2 over a NOP slide (reduces jitter to 0..1 cyc)
    sta $d019
    lda #<irq2
    sta $0314
    lda #>irq2
    sta $0315
    lda #RASTER_IRQ2
    sta $d012
    tsx
    cli
    .repeat 36
        nop
    .endrepeat
    jmp $ea81

irq2:
    txs                 ; discard irq1 stack frame
    .repeat 6           ; 12 + 3 = 15 cyc -> cmp $d012 reads at exact cyc 62 or 0
        nop
    .endrepeat
    bit $ea
    lda $d012
    cmp $d012
    beq @stable         ; 3 cyc if early (cyc 62), 2 cyc if late (cyc 0) -> 0-cyc jitter
@stable:
```

## 2. Bottom Border (`$D011` RSEL)

- Switch `$D011` from `$1B` (25-row) → `$13` (24-row) on line `249` (after `247`, before `251`).
- Restore `$D011 = $1B` after line `255` (before next frame's line `51`).
- Lines `252..272` have **no badlines**: uniform `63 - 5 (Spr3) = 58` CPU cyc/line.

## 3. Left + Right Sideborders (`$D016` CSEL)

Preload `LDX #$C0` (38-col) and `LDA #$C8` (40-col), then align `STX $D016` to **`CYC = 53`**:

```asm
open_lines:             ; enter at (first_line, CYC=53); Sprite 3 active -> 50 burn cyc/line
    stx $d016           ; 4 cyc: writes $C0 at cyc 56 (bypasses 40-col right-border trigger)
    sta $d016           ; 4 cyc: writes $C8 at cyc 60 (restores 40-col before left border)
    .repeat 25          ; 50 cyc (+ 5 cyc Sprite 3 DMA at 61..2 = 63 cyc total)
        nop
    .endrepeat
```

## 4. Middle-Screen Sideborders (FLD Badline Suppression)

Inside `51..247`, badlines stall the CPU until `CYC=55` (too late for `STX $D016` at `53`). Shift `YSCROLL` (`$D011` bits 0–2) inside the burn (`ldy #val; sty $d011` = 6 cyc + 44 burn cyc = 50 cyc) so `(LIN & 7) != YSCROLL` across the sprite band:

- **Pitfall:** code *after* `STX/STA $D016` on line `N` runs at **cyc `3..8` of line `N+1`**. Choose `N` so `(N+1) & 7` matches **neither** the old nor new `YSCROLL`; otherwise a mid-line badline advances `VC` past `$07E7` onto row 24.
- Verified schedule for `SPR_Y = 141` (`140..162`, restoring `YSCROLL=3` for line `163`):
  - After line `145` (runs on `146`, `&7=2`): `$D011 = $19` (`YSCROLL=1`, skips `147..151`)
  - After line `151` (runs on `152`, `&7=0`): `$D011 = $1F` (`YSCROLL=7`, skips `152..157`)
  - After line `157` (runs on `158`, `&7=6`): `$D011 = $1B` (`YSCROLL=3`, restores cleanly)

## 5. Right-Border Sprite Quirks (PAL 6569, Verified Live in `x64sc`)

Two distinct effects occur as sprites approach the right border (`Bauer §3.6.3`, `§3.8.1`):

| Sprite | First pixel smear / clip | First 1-line early trigger (`top shift`) | Notes |
|---|---|---|---|
| `spr0` | **`X = 331`** (rightmost px smears/clips) | `X = 347` | Own DMA at cyc `58` hits shift register |
| `spr1` | **`X = 347`** (`+16` px = `+2` cyc later) | `X = 356` | Own DMA at cyc `60` |
| `spr2`–`spr7` | `None` (clean through `X = 355`) | **`X = 356` (`$164`)** | Cycle-58 display latch |

- **Cycle-58 `X >= 356` (`$164`) quirk:** Cycles `55–56` check `MxE` (`$D015`) + `SPR_Y == RASTER` for DMA; cycle `58` turns sprite *display* on. For `X <= 355`, row 0 starts on `SPR_Y + 1`. For `X >= 356`, display turns on *before* the beam reaches `X`, triggering **1 scanline early** and shifting out **`$FF` (byte 0) + `IDLE_BYTE` (`$3FFF`, byte 1)**.
- **Workarounds:**
  - Single sprite (`spr2–7`): keep `SPR_Y` constant, blank row 20 (`$00`), mask the premature line with `BG0` color on `VIC_SPRx_CL`, restore next line (`0` cycle drift).
  - All 8 sprites simultaneously: keep horizontal range **`X <= 330`** so even `spr0` never smears (as in [peek_a_border.s](../assets/examples/peek-a-border/peek_a_border.s)).

## 6. All-Borders with All 8 Sprites (`DEC/INC $D016` + CIA1 Self-Sync)

Implemented and verified in [sideborder.inc](../assets/examples/peek-a-border/sideborder.inc) (CYC-locked on every line `L020..L283`):
- **Sideborders with active sprites:** `STX/STA $D016` blocks on Sprites `0–1`. Instead, execute **`DEC $D016` (`$C8→$C7`) at `CYC=050`**: it writes `$C7` at `55` and opens the right border. With the right border open the left one never closes, so the restore to `$C8` (`STX $D016`) may land anywhere before the next `DEC`.
- **Variable sprite DMA compensation:** run CIA1 Timer A (`$DC04/$DC05`) free-running at period **`63` cycles (`$003E`)**, phased so it reads `31` at the sync point on a line without sprites. Then `lda $dc04; eor #$1f; lsr; bcc @even` (`bcc`, **not** `bcs`, gives exact monotonic 1-cycle parity!) yields the cycles to skip in a NOP slide. Set the phase without moving code: start the timer from a different first value, then write `62` to the latch.
- **Cycle budget:** unroll the loop (one code block per line). Border, `$D021` and sync then absorb `13` stolen cycles and leave `9` free per line, plus `6` where `$D011` does not change. Work placed there must take a constant time: no page-crossing indexed reads.
- **Branches in timed code must not cross a page** (1 extra cycle): `jmp` to the next page when a line block does not fit.
- **Badline suppression across `48..247`:** toggle `$D011` between `$1F` (`YSCROLL=7`) and `$1A` (`YSCROLL=2`) only when `(L+1) & 7` is `0` or `4` (matches neither old nor new `YSCROLL`).
- **Vblank ghost-sprite wraparound:** because the VIC-II Y-comparator only checks the lower 8 bits of `RASTER`, sprites at **`Y = 35..55`** also trigger at `LIN = 291..311` and wrap through vblank into `LIN = 0..19`, stealing DMA cycles from `irq1`/`irq2`. Fix: clear `$D015 = $00` in `after_open` and restore `$D015 = $FF` in `irq2` (after starting CIA1 Timer A at its fixed cycle phase).
- **First frame:** acknowledge `$D019` and clear `$D015` before `cli`. A raster interrupt latched earlier starts `irq1` on a random line, and the first frame runs unstabilized.

## 7. Full-Width Raster Bars Behind Sprites

With all borders open, `$D021` colors the whole line. Implemented in [rasterbars.inc](../assets/examples/peek-a-border/rasterbars.inc):
- **Write position:** `DEC $D016` at `CYC=050`, `STX $D016`, then `STA $D021` (writes at cyc `0` of the next line, later with sprite DMA). Writing at cyc `59` is too early: the last 8 px show the next color plus a grey dot on the 8565.
- **No erase pass:** draw each bar into a 256-byte line buffer with backdrop-colored padding on both sides, at least as wide as its largest move per frame. The padding erases the old position and outlines overlapping bars.
- **3D order:** for bars trailing each other on a sine, draw the leader first in one half of the screen and last in the other. Flip when the middle bar is at the center, where neighbours do not overlap.
- **Vblank budget:** `v.perf("after_open", "vblank_done", count=400, top=8)`. Move table lookups into free sideborder cycles when it runs out.

### Sprite text in the bottom border

Implemented in [scroller.inc](../assets/examples/peek-a-border/scroller.inc).

- Reuse all 8 sprites below the last flying one: rewrite X, pointers and Y on lines without sprite DMA. Sprite Y is 8 bits, so line `259` is `Y = 3`: disable sprites in vblank or they show up at the top.
- With 8 sprites on a line, DMA holds the CPU from cyc `56` to `10`. That is constant, so no sync is needed, but `$D021` can no longer change in blanking: keep the background solid and color the text through sprite colors.
- Per-line text colors: the write lands at cyc `14`, about 9 px inside the left border. Draw even rows with `$D025` and odd rows with `$D026`, and write each register while the other one is shown.
- Seamless scroll: X-expanded letters `54` px apart cover the visible `384` px plus one letter. Assign sprites left to right (`spr0` leftmost), which keeps `spr0`/`spr1` away from the right edge. Left of the screen, X continues from `503` downwards.
- For `X >= 356` the garbage row (section 5) uses `$D026`: set it to the background color until line `Y + 1`.

## 8. 1-Turn Verification (`vice_driver`)

```python
with v.paused():
    v.reload(build_cmd, "/tmp/p.prg", symbols="/tmp/p.lbl", run_at="start")
    print(v.collect(["open_lines", "after_open"], ("sym", "LIN", "CYC"), count=8))
    print(v.raster_map())  # expect no line where only L or R shows the border color
```

Expect identical `('open_lines', 140, 53)` every frame (or `[8x (140, 53)]` with a single-location `collect()`). If off by `Δ` cycles, adjust pre-`open_lines` delay by `53 - actual_cyc` (`bit $ea` = 3 cyc for odd deltas); use `v.trace(8)` to spot badline (`+45`) or DMA (`+7`) stalls.
