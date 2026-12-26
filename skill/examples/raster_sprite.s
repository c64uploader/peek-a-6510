; Raster IRQ border split + animated sprite demo (ca65).
; Build: cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln raster_sprite.lbl -o raster_sprite.prg raster_sprite.s

.segment "CODE"
.export start, irq_top, irq_bot, sprite_x, frame_cnt

VIC_SPR0_X  = $d000
VIC_SPR0_Y  = $d001
VIC_SPR_MSB = $d010
VIC_CTRL1   = $d011
VIC_RASTER  = $d012
VIC_SPR_EN  = $d015
VIC_IRR     = $d019
VIC_IMR     = $d01a
VIC_BORDER  = $d020
VIC_SPR0_CL = $d027
SPR0_PTR    = $07f8
SPR_DATA    = $2000
IRQ_VEC     = $0314

RASTER_TOP  = $32
RASTER_BOT  = $b4

start:
    sei
    lda #$7f
    sta $dc0d
    sta $dd0d
    lda $dc0d
    lda $dd0d

    ldx #$3f
    lda #$ff
@fill:
    sta SPR_DATA,x
    dex
    bpl @fill
    lda #(SPR_DATA / 64)
    sta SPR0_PTR
    lda #$01
    sta VIC_SPR_EN
    lda #$07
    sta VIC_SPR0_CL
    lda #100
    sta VIC_SPR0_X
    lda #120
    sta VIC_SPR0_Y

    lda #<irq_top
    sta IRQ_VEC
    lda #>irq_top
    sta IRQ_VEC+1
    lda #$1b
    sta VIC_CTRL1
    lda #RASTER_TOP
    sta VIC_RASTER
    lda #$01
    sta VIC_IMR
    cli

main:
    jmp main

irq_top:
    lda #$01
    sta VIC_IRR
    lda #$06
    sta VIC_BORDER
    inc sprite_x
    lda sprite_x
    sta VIC_SPR0_X
    lda #$00
    sta VIC_SPR_MSB
    inc frame_cnt
    lda #RASTER_BOT
    sta VIC_RASTER
    lda #<irq_bot
    sta IRQ_VEC
    lda #>irq_bot
    sta IRQ_VEC+1
    jmp $ea81

irq_bot:
    lda #$01
    sta VIC_IRR
    lda #$02
    sta VIC_BORDER
    lda #RASTER_TOP
    sta VIC_RASTER
    lda #<irq_top
    sta IRQ_VEC
    lda #>irq_top
    sta IRQ_VEC+1
    jmp $ea81

sprite_x:   .byte 100
frame_cnt:  .byte 0
