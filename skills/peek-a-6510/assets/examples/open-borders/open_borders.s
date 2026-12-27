; PAL C64 all-borders demo: 8 sprites over 3D raster bars (ca65).
; Opens ALL 4 borders (top, bottom, left, right) across lines 20..283 using:
;   - Double-IRQ 0-jitter stabilizer on lines 14 -> 16 (no badlines)
;   - Bottom + top border: $D011 RSEL 1->0 ($13) on line 249, restore $1B on line 255
;   - Left + right sideborders: DEC/STX $D016 with CIA1 Timer A (period 63) self-sync
;     (absorbs 0..13 stolen DMA cycles per line; this ribbon needs at most 10)
;   - Badline suppression across 48..247 via YSCROLL toggling ($1F / $1A)
;   - 8 distinct funny 24x21 pixel-art sprites flowing in an evolving sine ribbon
;   - 5 shaded raster bars rolling around a virtual cylinder behind the sprites:
;     $D021 is written once per line in horizontal blank, so with the borders open
;     the bars span the full width of the screen
;
; Build: cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln open_borders.lbl -o open_borders.prg open_borders.s

.segment "CODE"
.export start, irq1, irq2, open_lines, open_loop, tail_loop, after_open, vblank_done, frame_cnt

VIC_SPR_MSB = $d010
VIC_CTRL1   = $d011
VIC_RASTER  = $d012
VIC_SPR_EN  = $d015
VIC_CTRL2   = $d016
VIC_SPR_MC  = $d01c
VIC_IRR     = $d019
VIC_IMR     = $d01a
VIC_BORDER  = $d020
VIC_BG0     = $d021
VIC_SPR_MC0 = $d025
VIC_SPR_MC1 = $d026
SPR_PTRS    = $07f8
SPR_DATA    = $2000     ; 8 sprites x 64 bytes = $2000..$21ff (pointers 128..135)
IDLE_BYTE   = $3fff
IRQ_VEC     = $0314

; Zero-page temporaries
ZP_LO       = $fb
ZP_MSB      = $fc
ZP_MIN1     = $fd
ZP_MIN2     = $fe

; Page-aligned RAM tables, built at startup
BAR_BUF     = $2200     ; $D021 per line: BAR_BUF+n is raster line 277-n (n = 1..255)
BAR_Y       = $2300     ; bar position in BAR_BUF per phase (8..231)
SPR_Y       = $2400     ; sprite Y per phase (51..243)
SPR_WOB     = $2500     ; horizontal wobble added to sprite X per phase (4..98)

BASE        = $00       ; backdrop behind the bars (black)

RASTER_IRQ1 = 14
RASTER_IRQ2 = 16
LINE_COUNT  = 255       ; lines 20..274 (255 iterations, Y counts 255 down to 1)

.macro burn cycles
    .repeat cycles / 2
        nop
    .endrepeat
.endmacro

; Pad so the next byte lands at page offset `ofs` (CODE is linked at $080D)
.macro page_offset ofs
    .res (ofs - (* - start) - $0d) & $ff, $ea
.endmacro

; Wait out the rest of the line. Timer A reads 31 here on a line without sprites and
; 1 less for each cycle stolen by sprite DMA, so 31 - timer = cycles to skip.
; 29 cycles minus the stolen ones. All branches must stay within one page.
.macro sync_line
    .local even, jump, slide
    lda $dc04           ; 4 cyc
    eor #$1f            ; 2 cyc: 31 - timer
    lsr                 ; 2 cyc (bit 0 -> carry for exact 1-cycle parity)
    bcc even            ; 3 cyc if even, 2 cyc if odd
even:
    sta jump+1          ; 4 cyc
jump:
    bpl slide           ; 3 cyc (self-modified branch offset!)
slide:
    .repeat 6           ; 12..0 cyc
        nop
    .endrepeat
.endmacro

start:
    sei
    lda #$7f
    sta $dc0d
    sta $dd0d
    lda $dc0d
    lda $dd0d

    lda #$00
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

    ; Copy 8 sprite shapes (512 bytes) to $2000..$21ff
    ldx #$00
@cp0:
    lda sprite_gfx,x
    sta SPR_DATA,x
    lda sprite_gfx+$100,x
    sta SPR_DATA+$100,x
    inx
    bne @cp0

    ; Build the lookup tables, and an empty bar buffer
    ldx #$00
@tables:
    lda sin_tbl,x
    lsr
    lsr
    sta SPR_WOB,x       ; sin/4 ...
    lsr
    sta ZP_LO
    clc
    adc SPR_WOB,x       ; ... + sin/8 + 4
    adc #4
    tay
    lda sin_tbl,x
    sec
    sbc SPR_WOB,x       ; sin - sin/4 + 51
    clc
    adc #51
    sta SPR_Y,x
    tya
    sta SPR_WOB,x
    lda sin_tbl,x
    sec
    sbc ZP_LO           ; sin - sin/8 + 8
    clc
    adc #8
    sta BAR_Y,x
    lda #BASE
    sta BAR_BUF,x
    inx
    bne @tables

    ; Multicolor mode (pointers and colors are set by update_sprites)
    lda #$ff
    sta VIC_SPR_MC      ; ALL 8 sprites multicolor (12x21 double-wide = 24x21)
    lda #$00
    sta VIC_SPR_MC0     ; shared multicolor 1: black outlines/features
    lda #$01
    sta VIC_SPR_MC1     ; shared multicolor 2: white highlights/eyes/teeth

    ; Initialize sprite positions cleanly
    jsr update_sprites
    jsr draw_bars

    lda #$ff            ; Enable ALL 8 sprites!
    sta VIC_SPR_EN

    lda #<irq1
    sta IRQ_VEC
    lda #>irq1
    sta IRQ_VEC+1
    lda #$1f            ; RSEL=1, DEN=1, YSCROLL=7
    sta VIC_CTRL1
    lda #RASTER_IRQ1
    sta VIC_RASTER
    lda #$01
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

    page_offset 0       ; irq2 and the line loops share one page: no branch crosses
irq2:
    txs
    burn 12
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
    ; The first countdown starts from SYNC_PHASE, which sets the phase for sync_line.
    lda #$00
    sta $dc0e
    sta $dc05
    lda #SYNC_PHASE
    sta $dc04
    lda #$11            ; force load + start continuous
    sta $dc0e
    lda #62             ; reload value from the first underflow on
    sta $dc04

    lda #$ff            ; Re-enable ALL 8 sprites for the active frame (after vblank)
    sta VIC_SPR_EN

    ; Delay from line 17 to line 20 so that the first DEC $D016 starts at CYC=50
    ldx #36
@delay:
    dex
    bne @delay
    bit $ea

open_lines:
    ldx #$c8            ; 40-col $D016 value, kept in X through both loops
    ldy #LINE_COUNT
    lda #BASE           ; color of line 21
open_loop:
    dec VIC_CTRL2       ; 6 cyc: $C8 -> $C7 (CYC=50..55 -> opens RIGHT border!)
    stx VIC_CTRL2       ; 4 cyc: back to $C8, ready for the next DEC
    sta VIC_BG0         ; 4 cyc: color of the next line, written in horizontal blank
    lda d011_tbl-1,y    ; 4 cyc: YSCROLL toggle / bottom+top RSEL open
    sta VIC_CTRL1       ; 4 cyc
    sync_line
    lda BAR_BUF,y       ; 4 cyc: color of line L+2 (L = 275 - Y)
    dey                 ; 2 cyc
    beq tail_go         ; 3 cyc taken, + 2 below = 5 cyc
    jmp open_loop       ; 3 cyc, + 2 not taken  = 5 cyc
tail_go:
    ldy #9              ; 2 cyc

    ; Tail loop: 9 more lines (275..283) so the bottom-left/right corners are 100% open
tail_loop:
    dec VIC_CTRL2       ; 6 cyc
    stx VIC_CTRL2       ; 4 cyc
    sta VIC_BG0         ; 4 cyc
    bit $ea             ; 3 cyc
    bit $ea             ; 3 cyc
    nop                 ; 2 cyc (matches 8 cyc d011 load/store)
    sync_line
    lda #BASE           ; 2 cyc (bars never reach lines 277+)
    nop                 ; 2 cyc
    nop                 ; 2 cyc
    dey                 ; 2 cyc
    bne tail_loop       ; 3 cyc
    .assert >* = >irq2, error, "line loops must stay within one page"

after_open:
    lda #$00            ; Disable sprites during vblank (prevents Y=35..55 ghost-wrapping
    sta VIC_SPR_EN      ; through LIN=291..311 -> 0..19 and stalling irq2!)
    lda #$1b            ; restore clean $1B (RSEL=1, YSCROLL=3) during vblank
    sta VIC_CTRL1
    lda #$c8
    sta VIC_CTRL2

    ; Advance evolving sine-wave phases
    inc phase_x
    inc phase_x         ; +2/frame
    lda frame_cnt
    and #$01
    bne @skip_slow
    inc phase_y         ; +1 every 2 frames
    inc phase_w         ; slow wave shape evolution
@skip_slow:
    inc phase_y         ; +1.5/frame average
    jsr update_sprites
    inc bar_phase
    jsr draw_bars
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

; Copy character Y to hardware sprite `slot`. Its X bit 8 is shifted into ZP_MSB, so
; after slots 0..7 in order every bit is in place.
.macro set_slot slot
    lda spr_ptrs,y
    sta SPR_PTRS+(slot)
    lda spr_colors,y
    sta $d027+(slot)
    lda char_x_lo,y
    sta $d000+2*(slot)
    lda char_y,y
    sta $d001+2*(slot)
    lda char_x_hi,y
    lsr
    ror ZP_MSB
.endmacro

; Advance Y to the next character that is not already in slot 0 or 1
.macro next_char
    .local next
next:
    iny
    cpy ZP_MIN1
    beq next
    cpy ZP_MIN2
    beq next
.endmacro

; Update all 8 characters along an evolving 2D sine-wave ribbon spanning
; X = 4..353 (left border -> screen -> deep right border, right to screen edge!)
; Y = 51..243 (top edge -> screen -> open bottom border!)
; Uses lookup tables and unrolled register writes to leave vblank time for the bars.
; Places the 2 leftmost characters in spr0/spr1 (avoiding spr0 X=331 / spr1 X=347
; own-DMA smear) and the 6 rightmost in spr2..spr7 (clean through X=355).
update_sprites:
    ; 1. Compute logical positions for characters 0..7
    ldx #$07
@calc_loop:
    lda mul32_tbl,x     ; c * 32
    clc
    adc phase_x
    tay
    lda sin_tbl,y       ; 0..255 (main horizontal wave)
    sta ZP_LO
    lda mul64_tbl,x     ; c * 64
    clc
    adc phase_w
    tay
    lda SPR_WOB,y       ; 4..98 (slow wobble)
    clc
    adc ZP_LO           ; 4..353, bit 8 in carry
    sta char_x_lo,x
    lda #$00
    rol
    sta char_x_hi,x

    lda mul32_tbl,x     ; c * 32
    clc
    adc phase_y
    tay
    lda SPR_Y,y         ; 51..243 (extends to L263 inside open bottom border!)
    sta char_y,x

    dex
    bpl @calc_loop

    ; 2. Fast single-pass 2-min scan in zero page (no char_order buffer!)
    lda #0
    sta ZP_MIN1
    lda #1
    sta ZP_MIN2
    ldx #1
@find_mins:
    ldy ZP_MIN1
    lda char_x_hi,x
    cmp char_x_hi,y
    bcc @is_min1
    bne @chk_min2
    lda char_x_lo,x
    cmp char_x_lo,y
    bcs @chk_min2
@is_min1:
    lda ZP_MIN1
    sta ZP_MIN2
    stx ZP_MIN1
    jmp @fm_next
@chk_min2:
    cpx #1
    beq @fm_next
    ldy ZP_MIN2
    lda char_x_hi,x
    cmp char_x_hi,y
    bcc @is_min2
    bne @fm_next
    lda char_x_lo,x
    cmp char_x_lo,y
    bcs @fm_next
@is_min2:
    stx ZP_MIN2
@fm_next:
    inx
    cpx #8
    bne @find_mins

    ; 3. Assign min1->spr0, min2->spr1, remaining 6->spr2..spr7 directly!
    ldy ZP_MIN1
    set_slot 0
    ldy ZP_MIN2
    set_slot 1
    ldy #$ff
    .repeat 6, n
        next_char
        set_slot n+2
    .endrepeat
    lda ZP_MSB
    sta VIC_SPR_MSB
    rts

; Draw the 5 bars into BAR_BUF. They follow each other around a cylinder, so the front
; one must be drawn last: the leader passes behind the others at the top of the
; screen and in front of them at the bottom. The order flips when the middle bar is
; halfway between, where neighbours are too far apart to overlap.
; Each bar carries 3 BASE lines on both sides. They erase its previous position (it
; moves at most 3 lines per frame) and outline it against the bar behind it.
BAR_GAP  = 22           ; phase distance between bars

.macro bar_sub leader_ofs, c0, c1, c2, c3, c4, c5, c6, c7, c8
    lda bar_phase
    clc
    adc #leader_ofs
    tay
    ldx BAR_Y,y
    lda #BASE
    .repeat 3, k
        sta BAR_BUF+k,x
        sta BAR_BUF+22-k,x
    .endrepeat
    bar_pair 3, c0
    bar_pair 4, c1
    bar_pair 5, c2
    bar_pair 6, c3
    bar_pair 7, c4
    bar_pair 8, c5
    bar_pair 9, c6
    bar_pair 10, c7
    lda #c8
    sta BAR_BUF+11,x
    rts
.endmacro

.macro bar_pair k, color
    lda #color
    sta BAR_BUF+k,x
    sta BAR_BUF+22-k,x
.endmacro

draw_bars:
    lda bar_phase
    clc
    adc #2*BAR_GAP
    tay
    lda BAR_Y,y         ; middle bar: high = upper half of the screen
    bpl @lower
    jsr bar4
    jsr bar3
    jsr bar2
    jsr bar1
    jmp bar0
@lower:
    jsr bar0
    jsr bar1
    jsr bar2
    jsr bar3
    jmp bar4

; Shades ordered by luminance, edge to center
bar0: bar_sub 0*BAR_GAP, $06, $06, $04, $0e, $0e, $03, $03, $0d, $01  ; ice blue
bar1: bar_sub 1*BAR_GAP, $06, $0b, $04, $04, $0e, $0a, $0f, $0f, $01  ; violet
bar2: bar_sub 2*BAR_GAP, $09, $02, $02, $08, $08, $0a, $0a, $07, $01  ; ember
bar3: bar_sub 3*BAR_GAP, $09, $09, $08, $08, $0a, $0f, $07, $07, $01  ; gold
bar4: bar_sub 4*BAR_GAP, $09, $0b, $0b, $05, $05, $03, $0d, $0d, $01  ; emerald

SYNC_PHASE  = 67        ; tuned live in x64sc: Timer A reads 31 in sync_line without sprites

mul32_tbl:
    .byte 0, 32, 64, 96, 128, 160, 192, 224

mul64_tbl:
    .byte 0, 64, 128, 192, 0, 64, 128, 192

spr_ptrs:
    .byte 128, 129, 130, 131, 132, 133, 134, 135    ; SPR_DATA / 64 + c

spr_colors:
    .byte $07, $08, $03, $0d, $0a, $04, $07, $0e

phase_x:   .byte 0
phase_y:   .byte 40
phase_w:   .byte 0
frame_cnt: .byte 0
bar_phase: .byte 0
char_x_lo:  .res 8
char_x_hi:  .res 8
char_y:     .res 8

; Per-line $D011 table for Y=1..255 (index Y corresponds to raster line L = 275 - Y).
; Written after $D016 on line L, so takes effect on line L+1 (CYC=12..20)!
; Rules:
;   - Lines 20..47:   $1F (RSEL=1, YSCROLL=7)
;   - Lines 48..247:  suppress badlines by switching YSCROLL 7 <-> 2 safely:
;                       switch to $1A (YSCROLL=2) after line L where (L&7)==5 (runs on 6)
;                       switch to $1F (YSCROLL=7) after line L where (L&7)==0 (runs on 1)
;   - Line 248 (takes effect on 249): $13 (RSEL=0 -> opens BOTTOM border at line 251!)
;   - Line 254 (takes effect on 255): $1B (RSEL=1 -> keeps next frame's TOP border open!)
    page_offset 1       ; d011_tbl-1,y never crosses a page
d011_tbl:
    .repeat 255, idx
        .if (274 - idx) >= 254
            .byte $1b
        .elseif (274 - idx) >= 248
            .byte $13
        .elseif (275 - idx) < 48
            .byte $1f
        .elseif ((275 - idx) & 7) < 4
            .byte $1f
        .else
            .byte $1a
        .endif
    .endrepeat

; Sprite pixel data (8 x 64 bytes = 512 bytes) + 256-entry sine table
sprite_gfx:
.include "sprites_data.inc"

.assert * <= SPR_DATA, lderror, "program overlaps sprite data"
