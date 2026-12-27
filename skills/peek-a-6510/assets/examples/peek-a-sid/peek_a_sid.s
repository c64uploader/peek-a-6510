; ============================================================================
; Peek-a-SID: 200 Hz vintage-analog synth engine and sequencer for the SID
; ============================================================================
; Build:
;   cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ \
;     -Ln peek_a_sid.lbl -o peek_a_sid.prg peek_a_sid.s
;
; PAL 4x speed: 19656 / 4 = 4914 cycles/tick -> CIA1 Timer A latch = 4913 ($1331).
; SPACE starts the next song or movement.
;
;   defs.inc       zero page, macros for tables, patterns, instruments, scenes
;   synth.inc      voices, table engine, filter, Poly-Mod, filter FM
;   sequencer.inc  instruments, scenes, event streams
;   song_clockwork.inc  "Clockwork SID", the showcase in four movements
;   song_proto.inc sound prototypes, built with -Wa -D,SONG_PROTO=1
;   song_test.inc  engine test songs, built with -Wa -D,SONG_TEST=1
; ============================================================================

.include "defs.inc"

.segment "CODE"
start:
    sei
    ; RESTORE would jump through $FFFA in RAM once the KERNAL is banked out.
    lda #<nmi_safe
    sta $fffa
    lda #>nmi_safe
    sta $fffb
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

    ; Dark screen, light grey text (music only)
    lda #$00
    sta $d020
    sta $d021
    ldx #0
@clr_scr:
    lda #$20
    sta $0400,x
    sta $0500,x
    sta $0600,x
    sta $0700,x
    lda #$0f
    sta $d800 + 40*12,x
    inx
    bne @clr_scr

    stx SONG
    stx SPACE_HELD
    stx $c6                     ; empty the KERNAL key buffer
    jsr start_song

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

    ; SPACE is row 4 of keyboard column 7
    lda #$ff
    sta $dc02
    lda #$00
    sta $dc03
    lda #$7f
    sta $dc00

    cli
main_loop:
    jsr poll_space
    lda SONG
    cmp SONG_SHOWN              ; the music moved on to the next song
    beq main_loop
    jsr draw_title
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
irq_done:
    pla
    tay
    pla
    tax
    pla
    rti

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
    jmp next_song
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

next_song:
    sei
    ldx SONG
    inx
    cpx #SONG_COUNT
    bcc :+
    ldx #0
:   stx SONG
    jsr start_song
    cli
    rts

; ============================================================================
; start_song: reset the synth, start song SONG, show its title (IRQ masked)
; ============================================================================
start_song:
    jsr synth_init              ; also stops filter FM
    lda #0
    sta SPACE_LAST              ; synth_init restarted TICK_LO
    lda SONG
    jsr seq_start
    ldx SONG
    lda song_fm,x
    jsr build_fmtab
    ; falls through

draw_title:
    ldx SONG
    stx SONG_SHOWN
    lda title_lo,x
    sta TITLE_PTR
    lda title_hi,x
    sta TITLE_PTR + 1
    ldy #0
@title:
    lda (TITLE_PTR),y           ; 40 characters
    and #$3f
    sta $0400 + 40*12,y
    iny
    cpy #40
    bne @title
    ldx #hint_end - hint_text - 1
@hint:
    lda hint_text,x
    and #$3f
    sta $0400 + 40*14 + 10,x
    dex
    bpl @hint
    rts

hint_text:
    .byte "PRESS SPACE TO SKIP"
hint_end:

.include "synth.inc"
.include "sequencer.inc"
.include "freqs.inc"
.include "tables.inc"
.ifdef SONG_TEST
.include "song_test.inc"
.elseif .defined(SONG_PROTO)
.include "song_proto.inc"
.else
.include "song_clockwork.inc"
.endif
.segment "BSS"
bss_end:
.assert bss_end <= fmtab, lderror, "program overlaps fmtab"
