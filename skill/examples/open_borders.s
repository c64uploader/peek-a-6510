; PAL C64 all-borders 8-sprite evolving sine-wave demo (ca65).
; Opens ALL 4 borders (top, bottom, left, right) across lines 20..274 using:
;   - Double-IRQ 0-jitter stabilizer on lines 14 -> 16 (no badlines)
;   - Bottom + top border: $D011 RSEL 1->0 ($13) on line 249, restore $1B on line 255
;   - Left + right sideborders: DEC/INC $D016 with CIA1 Timer A (period 63) self-sync
;     (handles 0..8 arbitrary sprites per scanline!)
;   - Badline suppression across 48..247 via YSCROLL toggling ($1F / $1A)
;   - 8 distinct funny 24x21 pixel-art sprites flowing in an evolving sine ribbon
;
; Build: cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln open_borders.lbl -o open_borders.prg open_borders.s

.segment "CODE"
.export start, irq1, irq2, open_lines, after_open, frame_cnt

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

RASTER_IRQ1 = 14
RASTER_IRQ2 = 16
LINE_COUNT  = 255       ; lines 20..274 (255 iterations, Y counts 255 down to 1)

.macro burn cycles
    .repeat cycles / 2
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
    lda #$06            ; Blue border (matches BG0 so lines outside 20..283 blend seamlessly)
    sta VIC_BORDER
    lda #$06            ; Blue background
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

    ; Set sprite pointers (128..135), colors, and multicolor mode
    lda #$ff
    sta VIC_SPR_MC      ; ALL 8 sprites multicolor (12x21 double-wide = 24x21)
    lda #$00
    sta VIC_SPR_MC0     ; shared multicolor 1: black outlines/features
    lda #$01
    sta VIC_SPR_MC1     ; shared multicolor 2: white highlights/eyes/teeth
    ldx #7
@sp:
    txa
    clc
    adc #(SPR_DATA / 64)
    sta SPR_PTRS,x
    lda spr_colors,x
    sta $d027,x
    dex
    bpl @sp

    ; Initialize sprite positions cleanly
    jsr update_sprites

    lda #$ff            ; Enable ALL 8 sprites!
    sta VIC_SPR_EN

    ; Build per-line $D011 table for Y=255..1 (covering raster lines 20..274)
    ; Note: d011_tbl is indexed by Y (255 = line 20, ..., 1 = line 274).
    ; Wait: store inside code segment as a precomputed table below.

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

    ; Start CIA1 Timer A free-running at exact period 63 cycles ($003E)
    ; (MUST stay at exact original cycle phase!)
    lda #$00
    sta $dc0e
    lda #62
    sta $dc04
    lda #0
    sta $dc05
    lda #$11            ; force load + start continuous
    sta $dc0e

    lda #$ff            ; Re-enable ALL 8 sprites for the active frame (after vblank)
    sta VIC_SPR_EN

    ; Delay from line 17 to line 20 CYC=48 (LDX+LDY=4 cyc -> first DEC $d016 at CYC=50)
    burn 190

open_lines:
    ldx #9              ; pre-load tail counter (no 2-cyc bump between loops!)
    ldy #LINE_COUNT
@loop:
    dec VIC_CTRL2       ; 6 cyc: $C8 -> $C7 (CYC=50..55 -> opens RIGHT border!)
    inc VIC_CTRL2       ; 6 + stolen cyc: $C7 -> $C8 (before CYC=17 -> opens LEFT border!)
    lda d011_tbl-1,y    ; 4 cyc: YSCROLL toggle / bottom+top RSEL open
    sta VIC_CTRL1       ; 4 cyc
    ; Self-sync to exact next CYC=050 using CIA1 Timer A ($DC04)
    lda #SYNC_CONST     ; 2 cyc
    sec                 ; 2 cyc
    sbc $dc04           ; 4 cyc (higher when more sprites stole DMA -> fewer NOPs!)
    lsr                 ; 2 cyc (bit 0 -> carry for exact 1-cycle parity)
    bcc @even           ; 3 cyc if even (C=0), 2 cyc if odd (C=1) -> exact monotonic 1 cyc!
@even:
    sta @jmp+1          ; 4 cyc
@jmp:
    bpl @slide          ; 3 cyc (self-modified branch offset!)
@slide:
    .repeat 16          ; up to 32 cyc variable delay (covers 0..8 sprites!)
        nop
    .endrepeat
    dey                 ; 2 cyc
    beq @tail_go        ; 3 cyc taken -> @tail_go adds 2 = 7 cyc total!
    jmp @loop           ; 3 cyc (+2 not-taken +2 dey = 7 cyc total!)
@tail_go:
    nop                 ; 2 cyc -> exact 7 cyc match with loop path!

    ; Tail loop: 9 more lines (275..283) so the bottom-left/right corners are 100% open
@tail:
    dec VIC_CTRL2       ; 6 cyc
    inc VIC_CTRL2       ; 6 + stolen cyc
    bit $ea             ; 3 cyc
    bit $ea             ; 3 cyc
    nop                 ; 2 cyc (matches 8 cyc d011 load/store)
    lda #SYNC_CONST
    sec
    sbc $dc04
    lsr
    bcc @t_even
@t_even:
    sta @t_jmp+1
@t_jmp:
    bpl @t_slide
@t_slide:
    .repeat 16
        nop
    .endrepeat
    nop                 ; 2 cyc (matches 7-cyc exit in main @loop!)
    dex
    bne @tail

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
    inc frame_cnt

    lda #$01
    sta VIC_IRR
    lda #RASTER_IRQ1
    sta VIC_RASTER
    lda #<irq1
    sta IRQ_VEC
    lda #>irq1
    sta IRQ_VEC+1
    jmp $ea81

; Update all 8 characters along an evolving 2D sine-wave ribbon spanning
; X = 4..353 (left border -> screen -> deep right border, right to screen edge!)
; Y = 51..243 (top edge -> screen -> open bottom border!)
; Fast zero-page version: finishes well before LIN=311 (solid 50 Hz PAL!).
; Places the 2 leftmost characters in spr0/spr1 (avoiding spr0 X=331 / spr1 X=347
; own-DMA smear) and the 6 rightmost in spr2..spr7 (clean through X=355).
ZP_LO    = $fb
ZP_HI    = $fc
ZP_MOD   = $fd
ZP_MIN1  = $fe
ZP_MIN2  = $ff

update_sprites:
    ; 1. Compute logical positions for characters 0..7 (~700 cyc total = ~11 lines!)
    ldx #$07
@calc_loop:
    lda mul32_tbl,x     ; c * 32
    clc
    adc phase_x
    tay
    lda sin_tbl,y       ; 0..255 (main horizontal wave)
    sta ZP_LO
    lda #$00
    sta ZP_HI

    lda mul64_tbl,x     ; c * 64
    clc
    adc phase_w
    tay
    lda sin_tbl,y       ; 0..255
    lsr
    lsr                 ; /4 (0..63)
    sta ZP_MOD
    clc
    adc ZP_LO
    sta ZP_LO
    bcc :+
    inc ZP_HI
:   lda ZP_MOD
    lsr                 ; /8 (0..31)
    clc
    adc ZP_LO
    bcc :+
    inc ZP_HI
    clc
:   adc #4              ; +4 -> 4..353
    bcc :+
    inc ZP_HI
:   sta char_x_lo,x
    lda ZP_HI
    sta char_x_hi,x

    ; Y coordinate (51..243): sin - sin/4 + 51
    lda mul32_tbl,x     ; c * 32
    clc
    adc phase_y
    tay
    lda sin_tbl,y       ; 0..255
    sta ZP_LO
    lsr
    lsr                 ; /4 (0..63)
    sta ZP_MOD
    lda ZP_LO
    sec
    sbc ZP_MOD          ; 0..192
    clc
    adc #51             ; 51..243 (extends to L263 inside open bottom border!)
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
    lda #$00
    sta ZP_MOD          ; tmp_msb

    ; Slot 0 = ZP_MIN1
    ldy ZP_MIN1
    tya
    clc
    adc #(SPR_DATA / 64)
    sta SPR_PTRS
    lda spr_colors,y
    sta $d027
    lda char_x_lo,y
    sta $d000
    lda char_y,y
    sta $d001
    lda char_x_hi,y
    beq :+
    lda #$01
    ora ZP_MOD
    sta ZP_MOD
:
    ; Slot 1 = ZP_MIN2
    ldy ZP_MIN2
    tya
    clc
    adc #(SPR_DATA / 64)
    sta SPR_PTRS+1
    lda spr_colors,y
    sta $d028
    lda char_x_lo,y
    sta $d002
    lda char_y,y
    sta $d003
    lda char_x_hi,y
    beq :+
    lda #$02
    ora ZP_MOD
    sta ZP_MOD
:
    ; Slots 2..7 = remaining 6 characters
    ldx #2              ; hardware slot s = 2..7
    ldy #0              ; logical char c = 0..7
@assign_rest:
    cpy ZP_MIN1
    beq @ar_next
    cpy ZP_MIN2
    beq @ar_next
    tya
    clc
    adc #(SPR_DATA / 64)
    sta SPR_PTRS,x
    lda spr_colors,y
    sta $d027,x
    lda char_x_hi,y
    beq :+
    lda bit_tbl,x
    ora ZP_MOD
    sta ZP_MOD
:   lda char_x_lo,y
    sta ZP_LO
    lda char_y,y
    sta ZP_HI
    txa
    asl
    sta tmp_off
    tya
    pha
    ldy tmp_off
    lda ZP_LO
    sta $d000,y
    lda ZP_HI
    sta $d001,y
    pla
    tay
    inx
@ar_next:
    iny
    cpy #8
    bne @assign_rest

    lda ZP_MOD
    sta VIC_SPR_MSB
    rts

SYNC_CONST = 42         ; tuned live in x64sc so DEC $D016 hits exact CYC=050

bit_tbl:
    .byte $01, $02, $04, $08, $10, $20, $40, $80

mul32_tbl:
    .byte 0, 32, 64, 96, 128, 160, 192, 224

mul64_tbl:
    .byte 0, 64, 128, 192, 0, 64, 128, 192

spr_colors:
    .byte $07, $08, $03, $0d, $0a, $04, $07, $0e

phase_x:   .byte 0
phase_y:   .byte 40
phase_w:   .byte 0
frame_cnt: .byte 0
tmp_off:   .byte 0
tmp_lo:    .byte 0
tmp_hi:    .byte 0
tmp_msb:   .byte 0
tmp_y:     .byte 0
tmp_y_sub: .byte 0
tmp_mod:    .byte 0
min1_idx:   .byte 0
min2_idx:   .byte 0
char_x_lo:  .res 8
char_x_hi:  .res 8
char_y:     .res 8
char_order: .res 8

; Per-line $D011 table for Y=1..255 (index Y corresponds to raster line L = 275 - Y).
; Wait: written AFTER INC $D016 on line L, so takes effect on line L+1 (CYC=12..20)!
; Rules:
;   - Lines 20..47:   $1F (RSEL=1, YSCROLL=7)
;   - Lines 48..247:  suppress badlines by switching YSCROLL 7 <-> 2 safely:
;                       switch to $1A (YSCROLL=2) after line L where (L&7)==5 (runs on 6)
;                       switch to $1F (YSCROLL=7) after line L where (L&7)==0 (runs on 1)
;   - Line 248 (takes effect on 249): $13 (RSEL=0 -> opens BOTTOM border at line 251!)
;   - Line 254 (takes effect on 255): $1B (RSEL=1 -> keeps next frame's TOP border open!)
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
