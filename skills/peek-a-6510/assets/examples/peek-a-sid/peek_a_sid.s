; ============================================================================
; Peek-a-SID: Standalone 200 Hz Vintage-Analog Filter and Unison Lab
; ============================================================================
; Build:
;   cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Wa -D,PATCH=1 \
;     -Ln peek_a_sid.lbl -o peek_a_sid.prg peek_a_sid.s
;
; PAL 4x speed: 19656 / 4 = 4914 cycles/tick -> CIA1 Timer A latch = 4913 ($1331).
; PATCH=0 (default): SPACE cycles all seven patches.
; PATCH=1..7: build the selected patch only.
; ============================================================================

.ifndef PATCH
PATCH = 0
.endif

.include "defs.inc"

.if PATCH = 0
ACTIVE_PATCH    = $97
SPACE_HELD      = $98
SPACE_LAST      = $99
.endif

.segment "CODE"
start:
    sei
    lda #$35                    ; RAM + I/O, bank out BASIC and KERNAL ROMs
    sta $01

    ; Silence all interrupt sources
    lda #$7f
    sta $dc0d                   ; disable CIA1 IRQs
    sta $dd0d                   ; disable CIA2 NMIs
    lda #$00
    sta $d01a                   ; disable VIC-II IRQs
    lda $dc0d                   ; ack any pending CIA1/CIA2/VIC IRQs
    lda $dd0d
    lda $d019
    sta $d019

    ; Clean dark screen (music-only, no live visualizer)
    lda #$00
    sta $d020
    sta $d021
    ldx #0
    lda #$20                    ; space
@clr_scr:
    sta $0400,x
    sta $0500,x
    sta $0600,x
    sta $0700,x
    inx
    bne @clr_scr

    ; Static title and patch-switch hint.
.if PATCH = 0
    lda #0
    sta ACTIVE_PATCH
    sta SPACE_HELD
    sta SPACE_LAST
    jsr draw_active_title
.else
    ldx #patch_title_end - patch_title - 1
@draw_title:
    lda patch_title,x
    and #$3f
    sta $0400 + 40*12 + 4,x
    lda #$0f                    ; light grey
    sta $d800 + 40*12 + 4,x
    dex
    bpl @draw_title
.endif

    ; Initialize 200 Hz synth engine and selected patch.
    jsr synth_init
.if PATCH = 0
    jsr dispatch_patch_init
.else
    jsr patch_init
.endif

    ; Install direct hardware IRQ vector ($FFFE/$FFFF)
    lda #<irq_200hz
    sta $fffe
    lda #>irq_200hz
    sta $ffff

    ; Configure CIA1 Timer A for 4x PAL (200.5 Hz = 4914 cycles -> latch 4913)
    lda #<4913
    sta $dc04
    lda #>4913
    sta $dc05
    lda #$81                    ; enable Timer A underflow IRQ
    sta $dc0d
    lda #$11                    ; start Timer A, continuous, force load
    sta $dc0e

.if PATCH = 0
    ; CIA1 Port A scans all columns; SPACE is row 7, column 4.
    lda #$ff
    sta $dc02
    lda #$00
    sta $dc03
    lda #$7f
    sta $dc00
    lda #0
    sta $c6
.endif

    cli
main_loop:
.if PATCH = 0
    jsr poll_space
.endif
    jmp main_loop

; ============================================================================
; CIA1 Timer A 200 Hz IRQ handler
; ============================================================================
irq_200hz:
    pha
    txa
    pha
    tya
    pha

    bit $dc0d                   ; acknowledge CIA1 IRQ
    jsr synth_tick

    pla
    tay
    pla
    tax
    pla
    rti

.if PATCH = 0
.scope p1
PATCH = 1
.include "lab_filter.inc"
.endscope
.scope p2
PATCH = 2
.include "lab_filter.inc"
.endscope
.scope p3
PATCH = 3
.include "lab_filter.inc"
.endscope
.scope p4
PATCH = 4
.include "lab_filter.inc"
.endscope
.scope p5
PATCH = 5
.include "lab_polymod.inc"
.endscope
.scope p6
PATCH = 6
.include "lab_polymod.inc"
.endscope
.scope p7
PATCH = 7
.include "lab_polymod.inc"
.endscope

dispatch_patch_init:
    ldx ACTIVE_PATCH
    lda patch_tick_lo,x
    sta seq_tick + 1
    lda patch_tick_hi,x
    sta seq_tick + 2
    lda patch_init_lo,x
    sta PTR_LO
    lda patch_init_hi,x
    sta PTR_HI
    jmp (PTR_LO)

; synth_tick calls this 200 times a second, so dispatch_patch_init patches the target in.
seq_tick:
    jmp $ffff

poll_space:
    ; VICE keyboard-feed input arrives in the C64 key buffer; real keys use CIA1.
    lda $c6
    beq @cia
    lda #0
    sta $c6
    lda $0277
    cmp #$20
    beq @pressed
@cia:
    lda $dc01
    and #$10
    bne @released
@pressed:
    ; Switch on the first press; remember when SPACE was last seen down.
    lda TICK_LO
    sta SPACE_LAST
    lda SPACE_HELD
    bne @done
    inc SPACE_HELD
    jmp switch_patch
@released:
    ; Re-arm only after 20 ticks (100 ms) of continuous release, so neither
    ; contact bounce nor TICK_LO wraparound can add or drop a press.
    lda SPACE_HELD
    beq @done
    sec
    lda TICK_LO
    sbc SPACE_LAST
    cmp #20
    bcc @done
    lda #0
    sta SPACE_HELD
@done:
    rts

switch_patch:
    sei
    inc ACTIVE_PATCH
    lda ACTIVE_PATCH
    cmp #7
    bcc :+
    lda #0
    sta ACTIVE_PATCH
:
    jsr synth_init
    lda #0
    sta SPACE_LAST
    jsr dispatch_patch_init
    jsr draw_active_title
    cli
    rts

draw_active_title:
    lda #$20
    ldx #39
@clear:
    sta $0400 + 40*12,x
    sta $0400 + 40*13,x
    dex
    bpl @clear

    ldx ACTIVE_PATCH
    lda title_len,x
    sta TMP0
    lda title_lo,x
    sta PTR_LO
    lda title_hi,x
    sta PTR_HI
    ldy #0
@title:
    lda (PTR_LO),y
    and #$3f
    sta $0400 + 40*12 + 2,y
    iny
    cpy TMP0
    bne @title

    ldx #hint_end - hint_text - 1
@hint:
    lda hint_text,x
    and #$3f
    sta $0400 + 40*13 + 7,x
    dex
    bpl @hint
    rts

patch_init_lo:
    .byte <p1::patch_init, <p2::patch_init, <p3::patch_init, <p4::patch_init
    .byte <p5::patch_init, <p6::patch_init, <p7::patch_init
patch_init_hi:
    .byte >p1::patch_init, >p2::patch_init, >p3::patch_init, >p4::patch_init
    .byte >p5::patch_init, >p6::patch_init, >p7::patch_init
patch_tick_lo:
    .byte <p1::seq_tick, <p2::seq_tick, <p3::seq_tick, <p4::seq_tick
    .byte <p5::seq_tick, <p6::seq_tick, <p7::seq_tick
patch_tick_hi:
    .byte >p1::seq_tick, >p2::seq_tick, >p3::seq_tick, >p4::seq_tick
    .byte >p5::seq_tick, >p6::seq_tick, >p7::seq_tick
title_lo:
    .byte <p1::patch_title, <p2::patch_title, <p3::patch_title, <p4::patch_title
    .byte <p5::patch_title, <p6::patch_title, <p7::patch_title
title_hi:
    .byte >p1::patch_title, >p2::patch_title, >p3::patch_title, >p4::patch_title
    .byte >p5::patch_title, >p6::patch_title, >p7::patch_title
title_len:
    .byte p1::patch_title_end - p1::patch_title
    .byte p2::patch_title_end - p2::patch_title
    .byte p3::patch_title_end - p3::patch_title
    .byte p4::patch_title_end - p4::patch_title
    .byte p5::patch_title_end - p5::patch_title
    .byte p6::patch_title_end - p6::patch_title
    .byte p7::patch_title_end - p7::patch_title
hint_text:
    .byte "PRESS SPACE FOR NEXT PATCH"
hint_end:

.elseif PATCH <= 4
.include "lab_filter.inc"
.elseif PATCH <= 7
.include "lab_polymod.inc"
.else
    .error "PATCH must be 1..7"
.endif
.include "synth.inc"
.include "freqs.inc"
.include "tables.inc"
