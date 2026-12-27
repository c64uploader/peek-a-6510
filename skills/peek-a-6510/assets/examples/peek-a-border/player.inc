; SID player for 3 voices: drums, filtered bass, one-note-per-frame arpeggio chords, lead
;   music_init   reset the SID and start the song
;   play         once per frame
; Output: M_NEW_BAR. The notes are in tune.inc, the drum and vibrato tables below.
;
; Voice 1 plays kick and bass, voice 2 chords, snare and hat, voice 3 the lead. `effects`
; runs every frame (drums, arpeggio, vibrato, pulse width, filter); the rest of the work is
; spread over the frames of a row:
;   tick 6: start voice 1, hard restart voice 3     tick 2: advance the row
;   tick 5: start voice 2                           tick 1: hard restart voice 1
;   tick 4: start voice 3                           tick 0: hard restart voice 2
; Hard restart: gate off and ADSR = $0F00 two frames before a note, then one frame of
; gate + test bit ($09). Without it the SID starts envelopes late at random.

M_NEW_BAR   = ZP_MUSIC          ; output: 1 when a new bar starts, cleared by the reader
P_TICK      = ZP_MUSIC + 1      ; frames left in this row
P_ROW       = ZP_MUSIC + 2
P_BAR       = ZP_MUSIC + 3
P_EV1       = ZP_MUSIC + 4      ; next event of voice 1 and 2, fetched early
P_EV2       = ZP_MUSIC + 5
P_DRUM1     = ZP_MUSIC + 6      ; index into the drum tables, $ff = none
P_DRUM2     = ZP_MUSIC + 7
P_WAVE1     = ZP_MUSIC + 8      ; control register of the voice when no drum plays
P_WAVE2     = ZP_MUSIC + 9
P_CUT       = ZP_MUSIC + 10     ; position in the bass filter envelope
P_ARP       = ZP_MUSIC + 11     ; 2, 1, 0: chord note of this frame
P_CHORD     = ZP_MUSIC + 12     ; index into chord_notes
P_LEAD_CNT  = ZP_MUSIC + 13
P_LEAD_POS  = ZP_MUSIC + 14
P_LEAD_LO   = ZP_MUSIC + 15
P_LEAD_HI   = ZP_MUSIC + 16
P_VIB       = ZP_MUSIC + 17
P_LFO_PULSE = ZP_MUSIC + 18     ; phase of the slow pulse width and filter sweeps
P_LFO_CUT   = ZP_MUSIC + 19
MUSIC_ZP    = 20                ; bytes used

KICK  = 1                   ; events of voice 1
BASS  = 2
OCT   = BASS + 12
CHORD = 1                   ; events of voice 2
SNARE = 2
HAT   = 3

FILTER_BASS = $f1           ; full resonance, voice 1 through the filter
FILTER_OFF  = $f0

.macro hard_restart voice, wave     ; `wave` keeps the waveform, without the gate bit
    lda #$0f
    sta $d405 + 7*voice
    lda #$00
    sta $d406 + 7*voice
    .ifnblank wave
        lda wave
        and #$fe
        sta wave
    .else
        lda #$40
    .endif
    sta $d404 + 7*voice
.endmacro

.macro start_note voice, ad, sr
    lda #ad
    sta $d405 + 7*voice
    lda #sr
    sta $d406 + 7*voice
    lda #$09
    sta $d404 + 7*voice
.endmacro

music_init:
    ldx #MUSIC_ZP - 1
    lda #0
@clear:
    sta ZP_MUSIC,x
    dex
    bpl @clear

    ldx #$18
@regs:
    lda sid_init,x
    sta $d400,x
    dex
    bpl @regs
    ldx #$ff
    stx P_DRUM1
    stx P_DRUM2
    lda #SPEED_ROW          ; the first call starts row 0
    sta P_TICK
    lda #KICK
    sta P_EV1
    lda #CHORD
    sta P_EV2
    sta P_LEAD_CNT
    rts

play:
    jsr effects
    ldy P_TICK
    dey
    bpl :+
    ldy #SPEED_ROW - 1
:   sty P_TICK
    lda tick_lo,y
    sta ZP_LO
    lda tick_hi,y
    sta ZP_LO + 1
    jmp (ZP_LO)

tick_lo:
    .byte <restart2, <restart1, <advance, <no_tick, <lead, <start2, <start1
tick_hi:
    .byte >restart2, >restart1, >advance, >no_tick, >lead, >start2, >start1

advance:
    ldx P_ROW
    inx
    txa
    and #15
    sta P_ROW
    bne no_tick
    ldx P_BAR
    inx
    txa
    and #15
    sta P_BAR
no_tick:
    rts

restart1:
    jsr pattern_row
    lda rhythm1,x
    sta P_EV1
    beq no_tick
    lda #$ff
    sta P_DRUM1
    hard_restart 0, P_WAVE1
    rts

restart2:
    jsr pattern_row
    lda rhythm2,x
    sta P_EV2
    beq no_tick
    cmp #HAT
    beq no_tick
    lda #$ff
    sta P_DRUM2
    hard_restart 1, P_WAVE2
    rts

pattern_row:
    ldy P_BAR
    lda bar_rhythm,y
    clc
    adc P_ROW
    tax
    rts

start1:
    dec P_LEAD_CNT          ; voice 3 ends its note here if the next one starts at tick 4
    bne :+
    hard_restart 2
:   lda P_EV1
    beq no_tick
    cmp #KICK
    beq @kick
    ldy P_BAR
    clc                     ; BASS or BASS + 12
    adc bar_root,y
    tax
    lda freq_lo - BASS,x
    sta $d400
    lda freq_hi - BASS,x
    sta $d401
    lda #0
    sta P_CUT
    lda #$21                ; sawtooth: many harmonics for the filter
    sta P_WAVE1
    lda #FILTER_BASS
    sta $d417
    start_note 0, $09, $c5
    rts
@kick:
    lda #drum_kick - drum_wave
    sta P_DRUM1
    lda #FILTER_OFF
    sta $d417
    start_note 0, $00, $f7
    rts

start2:
    lda P_ROW
    bne :+
    inc M_NEW_BAR
:   lda P_EV2
    beq @done
    cmp #SNARE
    beq @snare
    bcs @hat
    ldy P_BAR
    lda bar_chord,y
    sta P_CHORD
    lda #$41
    sta P_WAVE2
    start_note 1, $0a, $69
@done:
    rts
@hat:
    lda #drum_hat - drum_wave
    sta P_DRUM2
    rts
@snare:
    lda #drum_snare - drum_wave
    sta P_DRUM2
    lda #$80
    sta P_WAVE2
    start_note 1, $00, $f8
    rts

lead:                       ; voice 3: note, length in rows
    lda P_LEAD_CNT
    bne @done
    ldy P_LEAD_POS
    lda lead_notes + 1,y
    sta P_LEAD_CNT
    lda lead_notes,y
    iny
    iny
    cpy #lead_end - lead_notes
    bcc :+
    ldy #0
:   sty P_LEAD_POS
    tax
    beq @done               ; rest
    lda freq_lo,x
    sta P_LEAD_LO
    lda freq_hi,x
    sta P_LEAD_HI
    start_note 2, $3a, $79
    lda #0
    sta P_VIB
@done:
    rts

effects:
    ldy P_DRUM1             ; voice 1: next step of the kick, or the bass waveform
    bmi @bass
    lda drum_pitch,y
    sta $d401
    lda drum_wave,y
    sta $d404
    iny
    lda drum_wave,y
    bne :+
    ldy #$ff
    lda #$10
    sta P_WAVE1
:   sty P_DRUM1
    jmp @voice2
@bass:
    lda P_WAVE1
    sta $d404

@voice2:
    ldx P_ARP               ; the arpeggio keeps running under the drums
    dex
    bpl :+
    ldx #2
:   stx P_ARP
    ldy P_DRUM2
    bmi @chord
    lda drum_pitch,y
    sta $d408
    lda drum_wave,y
    sta $d40b
    iny
    lda drum_wave,y
    bne :+
    ldy #$ff
:   sty P_DRUM2
    jmp @voice3
@chord:
    txa                     ; one chord note per frame
    clc
    adc P_CHORD
    tax
    ldy chord_notes,x
    lda freq_lo,y
    sta $d407
    lda freq_hi,y
    sta $d408
    lda P_WAVE2
    sta $d40b

@voice3:
    ldy P_VIB               ; vibrato, starting after 16 frames
    bne :+
    lda #$41                ; the first frame of a note replaces the test bit
    sta $d412
:
    lda vib_next,y
    sta P_VIB
    lda P_LEAD_LO
    clc
    adc vib_lo,y
    sta $d40e
    lda P_LEAD_HI
    adc vib_hi,y
    sta $d40f

    inc P_LFO_PULSE         ; +2 per frame
    inc P_LFO_PULSE
    lda P_LFO_PULSE
    and #$02
    beq :+
    inc P_LFO_CUT           ; +1 every 2 frames
:   ldy P_LFO_PULSE         ; pulse width of the chords: 2.5 s per sweep
    ldx WOBBLE,y
    lda nibble_lo,x
    sta $d409
    lda nibble_hi,x
    sta $d40a

    ldy P_LFO_CUT           ; bass filter: a fast decay per note on top of a 10 s sweep
    lda WOBBLE,y
    lsr
    lsr
    lsr
    lsr
    ldy P_CUT
    clc
    adc cutoff,y
    sta $d416
    cpy #CUT_LEN - 1
    bcs :+
    inc P_CUT

:   rts

sid_init:
    .byte 0, 0, 0, $08, $08, 0, 0           ; voice 1
    .byte 0, 0, 0, $08, $08, 0, 0           ; voice 2
    .byte 0, 0, 0, $06, $08, 0, 0           ; voice 3
    .byte 0, $30, FILTER_BASS, $1f          ; low-pass, volume 15

; Bass filter envelope ($D416), one step per frame. It suits both chips: a 6581 closes from
; $70 to $20 (2 kHz to 250 Hz) and stays there, an 8580 (47 Hz per step) all the way down.
; Software cannot tell which filter an emulated SID uses.
CUT_LEN = 16
cutoff:
    .byte $70, $70, $60, $52, $45, $39, $2f, $26, $1f, $19, $14, $10, $0d, $0a, $08, $06

nibble_lo:                  ; 0..98 -> pulse width $200..$820
    .repeat 100, n
        .byte <(n * 16)
    .endrepeat
nibble_hi:
    .repeat 100, n
        .byte >(n * 16 + $200)
    .endrepeat

; One step per frame: noise for the attack, then a falling pulse and triangle tone.
drum_wave:                  ; 0 = end
drum_kick:
    .byte $81, $41, $41, $11, $11, $11, $11, $11, $10, $10, 0
drum_snare:
    .byte $81, $41, $41, $81, $81, $81, $80, $80, $80, $80, $80, 0
drum_hat:
    .byte $81, $81, 0
drum_pitch:                 ; high byte: 15 Hz per step
    .byte $48, $20, $15, $0f, $0c, $09, $07, $05, $04, $04, 0
    .byte $60, $1a, $13, $48, $54, $60, $60, $68, $68, $70, $70, 0
    .byte $d0, $f0, 0

vib_next:                   ; 16 frames of rest, then loop over 8
    .repeat 23, n
        .byte n + 1
    .endrepeat
    .byte 16
vib_lo:
    .res 16, 0
    .byte 24, 48, 48, 24, <-24, <-48, <-48, <-24
vib_hi:
    .res 16, 0
    .byte 0, 0, 0, 0, $ff, $ff, $ff, $ff

.include "freqs.inc"
