# C64 Open Borders (PAL 6569)

Verified live on `x64sc` (PAL 6569). Working full example: [../examples/raster_sprite.s](../examples/raster_sprite.s).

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
- Verified schedule for `SPR_Y = 140` (`140..160`, restoring `YSCROLL=3` for line `163`):
  - After line `145` (runs on `146`, `&7=2`): `$D011 = $19` (`YSCROLL=1`, skips `147..151`)
  - After line `151` (runs on `152`, `&7=0`): `$D011 = $1F` (`YSCROLL=7`, skips `152..157`)
  - After line `157` (runs on `158`, `&7=6`): `$D011 = $1B` (`YSCROLL=3`, restores cleanly)

## 5. 1-Turn Verification (`vice_driver`)

```python
with v.paused():
    v.reload(build_cmd, "/tmp/p.prg", symbols="/tmp/p.lbl", run_at="start")
    print(v.collect(["open_lines", "after_open"], ("sym", "LIN", "CYC"), count=8))
    print(v.raster_map())  # expect L140-L160 L=blue,yellow ... R=blue (zero red lines)
```

Expect identical `('open_lines', 140, 53)` every frame (or `[8x (140, 53)]` with a single-location `collect()`). If off by `Δ` cycles, adjust pre-`open_lines` delay by `53 - actual_cyc` (`bit $ea` = 3 cyc for odd deltas); use `v.trace(8)` to spot badline (`+45`) or DMA (`+7`) stalls.
