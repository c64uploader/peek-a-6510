; ============================================================================
; Peek-a-SID Task 2: analog filter and unison lab
; Selected with -D PATCH=1..4 from peek_a_sid.s.
; ============================================================================

SEQ_TIMER   = $90
SEQ_STEP    = $91
SEQ_NOTE    = $92
SEQ_AUX     = $93
SEQ_BAR     = $94
SEQ_HALF    = $95
SEQ_ACCENT  = $96

.if PATCH = 1

; Patch 1: Minimoog / Oberheim unison and glide.
patch_init:
    lda #0
    sta SEQ_TIMER
    sta SEQ_STEP

    lda #$21                    ; saw
    sta V_CTRL
    lda #$41                    ; pulse
    sta V_CTRL + 1
    lda #$11                    ; unfiltered triangle sub
    sta V_CTRL + 2
    lda #$09
    sta V_AD
    sta V_AD + 1
    lda #$08
    sta V_AD + 2
    lda #$b8
    sta V_SR
    sta V_SR + 1
    lda #$b6
    sta V_SR + 2

    lda #$fd
    sta V_DETUNE
    lda #$80
    sta V_PWM_PHASE + 1
    lda #1
    sta V_PWM_RATE + 1
    lda #3
    sta V_PWM_DEPTH + 1
    lda #4
    sta V_GLIDE
    sta V_GLIDE + 1
    sta V_GLIDE + 2

    lda #$40
    sta F_BASE_LO
    lda #$01
    sta F_BASE_HI
    lda #$c3
    sta F_RES_ROUTE
    lda #$1f
    sta F_MODE_VOL
    lda #2
    sta F_KEYTRACK
    lda #28
    sta F_ENV_ATK
    lda #5
    sta F_ENV_DEC
    lda #$28
    sta F_ENV_SUS
    lda #6
    sta F_ENV_REL
    lda #1
    sta F_ENV_DEPTH
    sta F_LFO_MODE
    sta F_LFO_RATE
    sta F_LFO_DEPTH
    rts

seq_tick:
    ; Thermal drift: derive +2..+5 from the low sine-table harmonics every 16 ticks.
    lda TICK_LO
    and #$0f
    bne @timed
    lda TICK_LO
    lsr
    lsr
    lsr
    lsr
    tay
    lda sine_tab,y
    lsr
    lsr
    and #3
    clc
    adc #2
    sta V_DETUNE + 1
@timed:
    lda SEQ_TIMER
    beq @step
    dec SEQ_TIMER
    rts
@step:
    lda #44
    sta SEQ_TIMER
    ldy SEQ_STEP
    lda patch1_notes,y
    sta SEQ_NOTE
    lda patch1_legato,y
    sta SEQ_AUX
    iny
    cpy #patch1_len
    bcc :+
    ldy #0
:   sty SEQ_STEP

    ldx #0
    lda SEQ_NOTE
    ldy SEQ_AUX
    jsr voice_note
    ldx #1
    lda SEQ_NOTE
    ldy SEQ_AUX
    jsr voice_note
    ldx #2
    sec
    lda SEQ_NOTE
    sbc #12
    ldy SEQ_AUX
    jsr voice_note
    lda SEQ_AUX
    bne @done
    jsr filter_trigger
@done:
    rts

patch1_notes:
    .byte 36,36,38,43,46,43,38,34,36,43,48,46,43,41,38,34
patch1_legato:
    .byte 0,1,0,1,0,1,0,1,0,1,0,1,0,1,0,0
patch1_len = * - patch1_notes
patch_title:
    .byte "PEEK-A-SID  1: MOOG OBERHEIM UNISON"
patch_title_end:

.elseif PATCH = 2

; Patch 2: ARP Odyssey / VCS3 high-Q drone and alternating S&H.
patch_init:
    lda #0
    sta SEQ_TIMER
    lda #$ff
    sta SEQ_BAR
    lda #1
    sta SEQ_HALF

    lda #$21
    sta V_CTRL
    lda #$41
    sta V_CTRL + 1
    lda #$21
    sta V_CTRL + 2
    lda #$29
    sta V_AD
    sta V_AD + 1
    sta V_AD + 2
    lda #$e9
    sta V_SR
    sta V_SR + 1
    sta V_SR + 2
    lda #4
    sta V_DETUNE + 1
    lda #$fe
    sta V_DETUNE + 2
    lda #5
    sta V_GLIDE
    sta V_GLIDE + 1
    sta V_GLIDE + 2
    lda #1
    sta V_PWM_RATE + 1
    lda #3
    sta V_PWM_DEPTH + 1

    lda #$40
    sta F_BASE_LO
    lda #$03
    sta F_BASE_HI
    lda #$f7
    sta F_RES_ROUTE
    lda #2
    sta F_LFO_MODE
    sta F_LFO_DEPTH
    lda #18
    sta F_SH_RATE
    lda #3
    sta F_SH_SLEW
    lda #$2f
    sta F_MODE_VOL
    rts

seq_tick:
    lda SEQ_TIMER
    beq @bar
    dec SEQ_TIMER
    rts
@bar:
    lda #199
    sta SEQ_TIMER
    lda SEQ_HALF
    eor #1
    sta SEQ_HALF
    bne @mode_only
    inc SEQ_BAR

    lda SEQ_BAR
    and #3
    bne @mode_only
    lda SEQ_BAR
    beq @first_note
    lda #1
    bne @set_legato
@first_note:
    lda #0
@set_legato:
    sta SEQ_AUX
    lda SEQ_BAR
    and #4
    beq @low
    jsr patch2_set_high
    jmp @mode_only
@low:
    jsr patch2_set_low
@mode_only:
    ; BP/LP every two bars; stepped/slew S&H every four bars.
    lda SEQ_BAR
    and #2
    beq @lp
    lda #$2f
    bne @set_mode
@lp:
    lda #$1f
@set_mode:
    sta F_MODE_VOL
    lda SEQ_BAR
    and #4
    beq @stepped
    lda #3
    bne @set_lfo
@stepped:
    lda #2
@set_lfo:
    sta F_LFO_MODE
    rts

patch2_set_low:
    ldx #0
    lda #12
    ldy SEQ_AUX
    jsr voice_note
    ldx #1
    lda #19
    ldy SEQ_AUX
    jsr voice_note
    ldx #2
    lda #0
    ldy SEQ_AUX
    jmp voice_note

patch2_set_high:
    ldx #0
    lda #17
    ldy SEQ_AUX
    jsr voice_note
    ldx #1
    lda #24
    ldy SEQ_AUX
    jsr voice_note
    ldx #2
    lda #5
    ldy SEQ_AUX
    jmp voice_note

patch_title:
    .byte "PEEK-A-SID  2: ODYSSEY VCS3 S+H"
patch_title_end:

.elseif PATCH = 3

; Patch 3: Analog notch phaser and formant morphing chord pad.
patch_init:
    lda #0
    sta SEQ_TIMER
    sta SEQ_STEP
    sta SEQ_BAR
    sta SEQ_HALF

    lda #$61
    sta V_CTRL
    lda #$51
    sta V_CTRL + 1
    lda #$41
    sta V_CTRL + 2
    lda #$4a
    sta V_AD
    sta V_AD + 1
    sta V_AD + 2
    lda #$ca
    sta V_SR
    sta V_SR + 1
    sta V_SR + 2
    lda #$fe
    sta V_DETUNE
    lda #2
    sta V_DETUNE + 1
    lda #5
    sta V_GLIDE
    sta V_GLIDE + 1
    sta V_GLIDE + 2
    lda #$80
    sta V_PWM_PHASE + 1
    lda #$40
    sta V_PWM_PHASE + 2
    lda #1
    sta V_PWM_RATE
    sta V_PWM_RATE + 1
    lda #2
    sta V_PWM_RATE + 2
    lda #3
    sta V_PWM_DEPTH
    sta V_PWM_DEPTH + 1
    lda #2
    sta V_PWM_DEPTH + 2

    lda #$80
    sta F_BASE_LO
    lda #$03
    sta F_BASE_HI
    lda #$d7
    sta F_RES_ROUTE
    lda #$5f
    sta F_MODE_VOL
    lda #1
    sta F_LFO_MODE
    sta F_LFO_RATE
    lda #2
    sta F_LFO_DEPTH
    rts

seq_tick:
    lda SEQ_TIMER
    beq @step
    dec SEQ_TIMER
    rts
@step:
    lda #199
    sta SEQ_TIMER
    lda SEQ_HALF
    bne @second_half
    lda #1
    sta SEQ_HALF
    jmp @change_chord
@second_half:
    lda #0
    sta SEQ_HALF
    rts
@change_chord:
    lda SEQ_BAR
    beq @first_note
    lda #1
    bne @set_legato
@first_note:
    lda #0
@set_legato:
    sta SEQ_AUX
    ldy SEQ_STEP
    tya
    asl
    clc
    adc SEQ_STEP
    tay
    ldx #0
    lda patch3_chords,y
    sta SEQ_NOTE
    ldy SEQ_AUX
    jsr voice_note
    ldx SEQ_STEP
    txa
    asl
    clc
    adc SEQ_STEP
    tay
    iny
    ldx #1
    lda patch3_chords,y
    ldy SEQ_AUX
    jsr voice_note
    ldx SEQ_STEP
    txa
    asl
    clc
    adc SEQ_STEP
    tay
    iny
    iny
    ldx #2
    lda patch3_chords,y
    ldy SEQ_AUX
    jsr voice_note

    lda SEQ_BAR
    lsr
    and #3
    tay
    lda patch3_modes,y
    sta F_MODE_VOL
    inc SEQ_BAR
    inc SEQ_STEP
    lda SEQ_STEP
    cmp #4
    bcc @done
    lda #0
    sta SEQ_STEP
@done:
    rts

patch3_chords:
    .byte 48,55,62, 44,51,58, 41,48,55, 43,50,59
patch3_modes:
    .byte $5f,$2f,$4f,$3f
patch_title:
    .byte "PEEK-A-SID  3: NOTCH PHASER PAD"
patch_title_end:

.elseif PATCH = 4

; Patch 4: 303-style acid pattern with alternating accent overdrive.
patch_init:
    lda #0
    sta SEQ_TIMER
    sta SEQ_STEP

    lda #$21
    sta V_CTRL
    sta V_CTRL + 1
    lda #$41
    sta V_CTRL + 2
    lda #$08
    sta V_AD
    sta V_AD + 1
    lda #$06
    sta V_AD + 2
    lda #$94
    sta V_SR
    lda #$84
    sta V_SR + 1
    lda #$44
    sta V_SR + 2
    lda #5
    sta V_DETUNE + 1
    lda #3
    sta V_GLIDE
    sta V_GLIDE + 1
    sta V_GLIDE + 2

    lda #$00
    sta F_BASE_LO
    lda #$01
    sta F_BASE_HI
    lda #$f3
    sta F_RES_ROUTE
    lda #$1f
    sta F_MODE_VOL
    lda #1
    sta F_KEYTRACK
    lda #6
    sta F_ENV_REL
    rts

seq_tick:
    lda SEQ_TIMER
    beq @step
    dec SEQ_TIMER
    rts
@step:
    lda #25
    sta SEQ_TIMER
    ldy SEQ_STEP
    lda patch4_notes,y
    sta SEQ_NOTE
    lda patch4_slide,y
    sta SEQ_AUX
    lda patch4_accent,y
    sta SEQ_ACCENT
    iny
    cpy #16
    bcc :+
    ldy #0
:   sty SEQ_STEP

    ldx #0
    lda SEQ_NOTE
    ldy SEQ_AUX
    jsr voice_note
    lda SEQ_NOTE
    sec
    sbc #12
    ldx #2
    ldy SEQ_AUX
    jsr voice_note

    lda SEQ_ACCENT
    beq @normal
    lda #120
    sta F_ENV_ATK
    lda #10
    sta F_ENV_DEC
    lda #$20
    sta F_ENV_SUS
    lda #0
    sta F_ENV_DEPTH
    ldx #1
    lda SEQ_NOTE
    ldy #0
    jsr voice_note
    jmp @trigger
@normal:
    lda #80
    sta F_ENV_ATK
    lda #14
    sta F_ENV_DEC
    lda #$10
    sta F_ENV_SUS
    lda #1
    sta F_ENV_DEPTH
    ldx #1
    jsr voice_release
@trigger:
    lda SEQ_AUX
    bne @done
    jsr filter_trigger
@done:
    rts

patch4_notes:
    .byte 36,36,48,43,46,36,34,36
    .byte 48,43,36,39,41,39,34,31
patch4_slide:
    .byte 0,1,0,0,1,0,0,1, 0,0,1,0,1,0,0,0
patch4_accent:
    .byte 0,0,1,0,0,0,1,0, 0,1,0,0,0,1,0,0
patch_title:
    .byte "PEEK-A-SID  4: 303 ACID 6581 DRIVE"
patch_title_end:

.else
    .error "PATCH must be 1..4"
.endif
