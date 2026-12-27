; Peek-a-Border, a PAL C64 all-borders demo: flying sprites, raster bars that follow the
; music, and giant text in the bottom border (ca65). All 4 borders are open on lines 20..283.
;   - Double-IRQ 0-jitter stabilizer on lines 14 -> 16 (no badlines)
;   - Bottom + top border: $D011 RSEL 1->0 on line 249, restored on line 255
;   - Left + right borders: DEC/STX $D016 at CYC=50 on every line
;   - Badline suppression across 48..247 via YSCROLL toggling ($1F / $1A)
;   - The sideborder code is unrolled: one block of code per raster line
;       20..251   8 flying sprites over 5 raster bars. Sprite DMA varies per line, so
;                 CIA1 Timer A (period 63) resyncs each line. Free slots look up the
;                 next sprite positions
;       252..258  no sprites; all 8 are set up again as letters
;       259..279  8 X-expanded letters scroll through the open bottom border. DMA is the
;                 same on every line, so no sync. Free time computes the next scroll step
;   - With every new chord of the music the next bar swells slowly and fades again
;
; Files, all included below. Each module lists its interface at the top and keeps its own
; state; this file owns startup, interrupts and the memory layout.
;   defs.inc        registers, memory map, macros
;   sinus.inc       sine and motion tables
;   spritewave.inc  flying characters     (images: sprites.inc)
;   rasterbars.inc  raster bars
;   scroller.inc    border scroller       (letters: font.inc)
;   player.inc      SID player            (song: tune.inc, frequencies: freqs.inc)
;   sideborder.inc  cycle-exact display code
;
; Build: cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln peek_a_border.lbl -o peek_a_border.prg peek_a_border.s

.segment "CODE"
.export start, irq1, irq2, sideborder, after_open, play, draw_bars, vblank_done, frame_cnt

.include "defs.inc"

RASTER_IRQ1 = 14
RASTER_IRQ2 = 16

; Tuned live in x64sc
SYNC_PHASE  = 65        ; Timer A reads 31 at the sync point of a line without sprites
DELAY       = 36        ; first DEC $D016 at line 20, CYC=50
DELAY_FINE  = 2

start:
    sei
    ldx #$ff            ; BASIC is never returned to
    txs
    lda #$7f
    sta $dc0d
    sta $dd0d
    lda $dc0d
    lda $dd0d

    lda #$00
    sta VIC_SPR_EN      ; irq2 turns them on; their DMA would upset the first frame
    sta IDLE_BYTE
    lda #BASE           ; Border matches BG0 so lines outside 20..283 blend seamlessly
    sta VIC_BORDER
    sta VIC_BG0

    ; Clear screen ($0400-$07e7) and set light-blue color RAM ($d800-$dbe7)
    ldx #$00
@clr:
    lda #$20
    sta $0400,x
    sta $0500,x
    sta $0600,x
    sta $06e8,x
    lda #$0e
    sta $d800,x
    sta $d900,x
    sta $da00,x
    sta $dae8,x
    inx
    bne @clr

    jsr waves_init
    jsr sprites_init
    jsr music_init
    jsr bars_init
    jsr text_init

    lda #<irq1
    sta IRQ_VEC
    lda #>irq1
    sta IRQ_VEC+1
    lda #$1f            ; RSEL=1, DEN=1, YSCROLL=7
    sta VIC_CTRL1
    lda #RASTER_IRQ1
    sta VIC_RASTER
    lda #$01
    sta VIC_IRR         ; drop a raster interrupt latched earlier: it would start irq1 late
    sta VIC_IMR
    cli

main:
    jmp main

irq1:
    lda #$01
    sta VIC_IRR
    lda #<irq2
    sta IRQ_VEC
    lda #>irq2
    sta IRQ_VEC+1
    lda #RASTER_IRQ2
    sta VIC_RASTER
    tsx
    cli
    .repeat 36
        nop
    .endrepeat
    jmp $ea81

    next_page               ; no branch in irq2 may cross a page
irq2:
    txs
    pad 12
    bit $ea             ; 15 cyc -> cmp VIC_RASTER reads at cyc 62 (16) or 0 (17)
    lda VIC_RASTER
    cmp VIC_RASTER
    beq @stable
@stable:
    lda #$1f            ; RSEL=1, DEN=1, YSCROLL=7 (no badlines in 20..47)
    sta VIC_CTRL1
    lda #$c8            ; 40-col mode
    sta VIC_CTRL2

    ; Start CIA1 Timer A free-running at exact period 63 cycles ($003E).
    ; The first countdown starts from SYNC_PHASE, which sets the phase for the sideborder code.
    lda #$00
    sta $dc0e
    sta $dc05
    lda #SYNC_PHASE
    sta $dc04
    lda #$11            ; force load + start continuous
    sta $dc0e
    lda #62             ; reload value from the first underflow on
    sta $dc04

    lda #$ff            ; Re-enable all 8 sprites for the active frame (after vblank)
    sta VIC_SPR_EN

    ; Delay from line 17 to line 20 so that the first DEC $D016 starts at CYC=50
    ldx #DELAY
@delay:
    dex
    bne @delay
    pad DELAY_FINE
    ldx #$c8            ; 40-col $D016 value, kept in X through the sideborder code
    lda #BASE
    jmp sideborder

after_open:
    lda #$00            ; Disable sprites during vblank (prevents Y=35..55 ghost-wrapping
    sta VIC_SPR_EN      ; through LIN=291..311 -> 0..19 and stalling irq2!)
    jsr animate_sprites
    jsr play
    jsr animate_bars
    inc frame_cnt
vblank_done:            ; must be reached before RASTER_IRQ1 (line 14)

    lda #$01
    sta VIC_IRR
    lda #RASTER_IRQ1
    sta VIC_RASTER
    lda #<irq1
    sta IRQ_VEC
    lda #>irq1
    sta IRQ_VEC+1
    jmp $ea81

frame_cnt:
    .byte 0

.include "player.inc"
.include "tune.inc"
.include "spritewave.inc"
.include "rasterbars.inc"

    at SPR_DATA
sprite_gfx:
.include "sprites.inc"
    next_page
.include "sinus.inc"
.include "scroller.inc"
    .assert * - start + $080d <= BAR_BUF, error, "data overlaps BAR_BUF"

    at SIDEBORDER
.include "sideborder.inc"
