; PAL C64 open-border sprite demo (ca65): opens bottom + left/right sideborders.
; Sprite 3 glides across the entire border width below the 320x200 text screen.
; Build: cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln raster_sprite.lbl -o raster_sprite.prg raster_sprite.s

.segment "CODE"
.export start, irq1, irq2, open_lines, sprite_x, sprite_x_hi, frame_cnt

VIC_SPR3_X  = $d006
VIC_SPR3_Y  = $d007
VIC_SPR_MSB = $d010
VIC_CTRL1   = $d011
VIC_RASTER  = $d012
VIC_SPR_EN  = $d015
VIC_CTRL2   = $d016
VIC_IRR     = $d019
VIC_IMR     = $d01a
VIC_BORDER  = $d020
VIC_BG0     = $d021
VIC_SPR3_CL = $d02a
SPR3_PTR    = $07fb
SPR_DATA    = $2000
IDLE_BYTE   = $3fff
IRQ_VEC     = $0314

; First IRQ at 246 arms second IRQ at 248 (guaranteed mid-NOP-slide, 0..1 cyc jitter).
RASTER_IRQ1 = 246
RASTER_IRQ2 = 248
SPR_Y       = 252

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
    lda #$02            ; Red border
    sta VIC_BORDER
    lda #$06            ; Blue screen background
    sta VIC_BG0

    ldx #$3f
    lda #$ff
@fill:
    sta SPR_DATA,x
    dex
    bpl @fill
    lda #(SPR_DATA / 64)
    sta SPR3_PTR
    lda #$08            ; Sprite 3 (DMA at cyc 61..3, clear of $D016 switch at cyc 56)
    sta VIC_SPR_EN
    lda #$07            ; Yellow
    sta VIC_SPR3_CL
    lda #$00
    sta VIC_SPR3_X
    sta VIC_SPR_MSB
    lda #SPR_Y
    sta VIC_SPR3_Y

    lda #<irq1
    sta IRQ_VEC
    lda #>irq1
    sta IRQ_VEC+1
    lda #$1b
    sta VIC_CTRL1
    lda #RASTER_IRQ1
    sta VIC_RASTER
    lda #$01
    sta VIC_IMR
    cli

main:
    jmp main

; First IRQ at line 246: arm second IRQ at line 248 over a long NOP slide (0..1 cyc jitter).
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

; Second IRQ at line 248 (enters at cyc 38 or 39): absorb 1-cyc jitter on 248->249 boundary.
irq2:
    txs
    burn 12
    bit $ea             ; 15 cyc -> cmp VIC_RASTER reads at exact cyc 62 (248) or 0 (249)
    lda VIC_RASTER      ; reads 248 on line 248
    cmp VIC_RASTER      ; 62 -> equal (beq 3 cyc), 0 -> not equal (beq 2 cyc)
    beq @stable
@stable:
    lda #$13            ; 24-row mode on line 249 -> opens bottom border
    sta VIC_CTRL1
    burn 118
    ldx #$c0            ; 38-column mode
    lda #$c8            ; 40-column mode
    burn 108
    bit $ea             ; align STX $D016 to line 252, cycle 53 (writes at 56)

open_lines:
    ; Lines 252..272: zero badlines, Sprite 3 active -> 63 - 8 - 5 = 50 burn cycles/line.
    .repeat 21
        stx VIC_CTRL2   ; 4 cyc (writes $C0 at cyc 56)
        sta VIC_CTRL2   ; 4 cyc (writes $C8 at cyc 60)
        burn 50
    .endrepeat
    stx VIC_CTRL2
    sta VIC_CTRL2

    ; Restore 25-row mode for next frame (safe after line 255).
    lda #$1b
    sta VIC_CTRL1

    ; Advance 9-bit Sprite 3 X smoothly across 0..384 (left border -> screen -> right border).
    clc
    lda sprite_x
    adc #$02
    sta sprite_x
    bcc @check_wrap
    inc sprite_x_hi
@check_wrap:
    lda sprite_x_hi
    beq @set_x
    lda sprite_x
    cmp #$80            ; wrap at $0180 (384)
    bcc @set_x
    lda #$00
    sta sprite_x
    sta sprite_x_hi
@set_x:
    lda sprite_x
    sta VIC_SPR3_X
    lda sprite_x_hi
    beq @msb_off
    lda #$08
@msb_off:
    sta VIC_SPR_MSB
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

sprite_x:    .byte 0
sprite_x_hi: .byte 0
frame_cnt:   .byte 0
