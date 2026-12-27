; ============================================================================
; Peek-a-SID: Standalone 200 Hz Vintage-Analog Filter and Unison Lab
; ============================================================================
; Build:
;   cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Wa -D,PATCH=1 \
;     -Ln peek_a_sid.lbl -o peek_a_sid.prg peek_a_sid.s
;
; PAL 4x speed: 19656 / 4 = 4914 cycles/tick -> CIA1 Timer A latch = 4913 ($1331).
; Select one of seven vintage-analog patches with PATCH=1..7.
; ============================================================================

.ifndef PATCH
PATCH = 1
.endif

.include "defs.inc"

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

    ; Static 1-line title in soft grey
    ldx #patch_title_end - patch_title - 1
@draw_title:
    lda patch_title,x
    and #$3f
    sta $0400 + 40*12 + 4,x
    lda #$0f                    ; light grey
    sta $d800 + 40*12 + 4,x
    dex
    bpl @draw_title

    ; Initialize 200 Hz synth engine and selected filter lab patch
    jsr synth_init
    jsr patch_init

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

    cli
main_loop:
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

.if PATCH <= 4
.include "lab_filter.inc"
.elseif PATCH <= 7
.include "lab_polymod.inc"
.else
    .error "PATCH must be 1..7"
.endif
.include "synth.inc"
.include "freqs.inc"
.include "tables.inc"
