; ============================================================================
; Peek-a-SID Task 3: Poly-Mod, hard sync, ring modulation, and percussion
; Selected with -Wa -D,PATCH=5..7 from peek_a_sid.s.
; ============================================================================

SEQ_TIMER   = $90
SEQ_STEP    = $91
SEQ_NOTE    = $92
SEQ_AUX     = $93
SEQ_BAR     = $94
SEQ_HALF    = $95
SEQ_ACCENT  = $96

.if PATCH = 5

; Patch 5: Prophet-5 OSC3/ENV3 Poly-Mod and hard-synced lead.
patch_init:
    lda #0
    sta SEQ_TIMER
    sta SEQ_STEP
    sta SEQ_BAR

    lda #$23
    sta V_CTRL
    lda #$51
    sta V_CTRL + 1
    lda #$11
    sta V_CTRL + 2
    lda #$0a
    sta V_AD
    lda #$a8
    sta V_SR
    lda #$4a
    sta V_AD + 1
    lda #$ba
    sta V_SR + 1
    lda #$3b
    sta V_AD + 2
    lda #$48
    sta V_SR + 2
    lda #4
    sta V_GLIDE
    sta V_GLIDE + 1
    sta V_GLIDE + 2
    lda #1
    sta V_PWM_RATE + 1
    lda #3
    sta V_PWM_DEPTH + 1

    lda #$c0
    sta F_BASE_LO
    lda #$02
    sta F_BASE_HI
    lda #$b1
    sta F_RES_ROUTE
    lda #$9f
    sta F_MODE_VOL
    lda #2
    sta F_KEYTRACK
    lda #$08
    sta POLYMOD_CFG
    lda #3
    sta POLYMOD_DEPTH
    rts

seq_tick:
    lda SEQ_TIMER
    beq @step
    dec SEQ_TIMER
    rts
@step:
    lda #63
    sta SEQ_TIMER
    ldy SEQ_STEP
    lda patch5_notes,y
    sta SEQ_NOTE
    iny
    cpy #patch5_len
    bcc :+
    ldy #0
:   sty SEQ_STEP

    ; The first pair of notes initializes hardware ADSR; later changes glide.
    lda SEQ_BAR
    beq @first
    lda #1
    bne @legato
@first:
    lda #0
@legato:
    sta SEQ_AUX

    ldx #2
    lda SEQ_NOTE
    ldy SEQ_AUX
    jsr voice_note
    ldx #0
    clc
    lda SEQ_NOTE
    adc #12
    ldy SEQ_AUX
    jsr voice_note
    ldx #1
    sec
    lda SEQ_NOTE
    sbc #5
    ldy SEQ_AUX
    jsr voice_note

    lda SEQ_BAR
    and #3
    bne @done
    lda SEQ_BAR
    and #4
    beq @env_only
    lda #$09
    bne @set_poly
@env_only:
    lda #$08
@set_poly:
    sta POLYMOD_CFG
@done:
    inc SEQ_BAR
    rts

patch5_notes:
    .byte 48,55,51,50,53,48,46,43
patch5_len = * - patch5_notes
patch_title:
    .byte "PEEK-A-SID  5: PROPHET POLYMOD"
patch_title_end:

.elseif PATCH = 6

; Patch 6: ring-modulated West-Coast bells over a notch-filtered drone.
patch_init:
    lda #0
    sta SEQ_TIMER
    sta SEQ_STEP
    sta SEQ_BAR
    sta SEQ_AUX
    lda #95
    sta SEQ_HALF
    lda #1
    sta SEQ_ACCENT

    lda #$21
    sta V_CTRL
    lda #$55
    sta V_CTRL + 1
    lda #$15
    sta V_CTRL + 2
    lda #$3a
    sta V_AD
    lda #$da
    sta V_SR
    lda #$0b
    sta V_AD + 1
    lda #$29
    sta V_SR + 1
    lda #$2c
    sta V_AD + 2
    lda #$6a
    sta V_SR + 2
    lda #5
    sta V_GLIDE
    lda #3
    sta V_GLIDE + 1
    lda #2
    sta V_PWM_RATE + 1
    lda #3
    sta V_PWM_DEPTH + 1

    lda #$40
    sta F_BASE_LO
    lda #$03
    sta F_BASE_HI
    lda #$d1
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
    jsr patch6_drone
    jsr patch6_bell
    jmp patch6_ghost

patch6_drone:
    lda SEQ_TIMER
    beq @drone
    dec SEQ_TIMER
    rts
@drone:
    lda #127
    sta SEQ_TIMER
    lda SEQ_ACCENT
    bne @change_drone
    lda #1
    sta SEQ_ACCENT
    rts
@change_drone:
    lda #0
    sta SEQ_ACCENT
    ldy SEQ_STEP
    lda patch6_roots,y
    sta SEQ_NOTE
    iny
    tya
    and #3
    sta SEQ_STEP
    lda SEQ_BAR
    beq @first
    lda #1
    bne @legato
@first:
    lda #0
@legato:
    tay
    ldx #0
    lda SEQ_NOTE
    jsr voice_note
    inc SEQ_BAR
    rts

patch6_bell:
    lda SEQ_AUX
    beq @bell
    dec SEQ_AUX
    rts
@bell:
    lda #47
    sta SEQ_AUX
    ldx SEQ_STEP
    lda patch6_bells,x
    ldx #1
    ldy #0
    jmp voice_note

patch6_ghost:
    lda SEQ_HALF
    beq @ghost
    dec SEQ_HALF
    rts
@ghost:
    lda #95
    sta SEQ_HALF
    ldx SEQ_STEP
    lda patch6_ghosts,x
    ldx #2
    ldy #0
    jmp voice_note

patch6_roots:
    .byte 24,29,32,31
patch6_bells:
    .byte 43,50,48,42
patch6_ghosts:
    .byte 67,74,72,69
patch_title:
    .byte "PEEK-A-SID  6: RINGMOD GLASS BELLS"
patch_title_end:

.elseif PATCH = 7

; Patch 7: 16-step 200 Hz analog percussion groove.
patch_init:
    lda #0
    sta SEQ_TIMER
    sta SEQ_STEP

    lda #$10
    sta V_CTRL
    lda #$80
    sta V_CTRL + 1
    lda #$54
    sta V_CTRL + 2
    lda #$00
    sta V_AD
    sta V_AD + 1
    sta V_AD + 2
    lda #$c7
    sta V_SR
    lda #$b6
    sta V_SR + 1
    lda #$56
    sta V_SR + 2
    lda #$00
    sta V_PW_LO + 2
    lda #$05
    sta V_PW_HI + 2

    lda #$80
    sta F_BASE_LO
    lda #$01
    sta F_BASE_HI
    lda #$e0
    sta F_RES_ROUTE
    lda #$1f
    sta F_MODE_VOL
    lda #120
    sta F_ENV_ATK
    lda #18
    sta F_ENV_DEC
    lda #0
    sta F_ENV_SUS
    sta F_ENV_DEPTH
    lda #6
    sta F_ENV_REL
    rts

seq_tick:
    lda SEQ_TIMER
    beq @step
    dec SEQ_TIMER
    rts
@step:
    lda #31
    sta SEQ_TIMER
    ldy SEQ_STEP
    lda kick_pattern,y
    beq @bongo
    ldx #0
    lda #<kick_wt
    sta V_WT_PTR_LO,x
    lda #>kick_wt
    sta V_WT_PTR_HI,x
    jsr start_wavetable
    lda #$e0
    sta F_RES_ROUTE
    jmp @voice1
@bongo:
    lda bongo_pattern,y
    beq @voice1
    ldx #0
    lda #<bongo_wt
    sta V_WT_PTR_LO,x
    lda #>bongo_wt
    sta V_WT_PTR_HI,x
    jsr start_wavetable
    lda #$e1
    sta F_RES_ROUTE
    jsr filter_trigger

@voice1:
    ldy SEQ_STEP
    lda snare_pattern,y
    beq @hat
    ldx #1
    lda #<snare_wt
    sta V_WT_PTR_LO,x
    lda #>snare_wt
    sta V_WT_PTR_HI,x
    jsr start_wavetable
    jmp @voice2
@hat:
    lda hat_pattern,y
    beq @voice2
    ldx #1
    lda #<hat_wt
    sta V_WT_PTR_LO,x
    lda #>hat_wt
    sta V_WT_PTR_HI,x
    jsr start_wavetable

@voice2:
    ldy SEQ_STEP
    lda cow_pattern,y
    beq @advance
    ldx #2
    and #1
    beq @cow_low
    lda #<cow_hi_wt
    sta V_WT_PTR_LO,x
    lda #>cow_hi_wt
    sta V_WT_PTR_HI,x
    jsr start_wavetable
    jmp @advance
@cow_low:
    lda #<cow_lo_wt
    sta V_WT_PTR_LO,x
    lda #>cow_lo_wt
    sta V_WT_PTR_HI,x
    jsr start_wavetable

@advance:
    inc SEQ_STEP
    lda SEQ_STEP
    and #$0f
    sta SEQ_STEP
    rts

; In: X = voice, V_WT_PTR_LO/HI loaded with a wave/frequency-hi table.
start_wavetable:
    lda #0
    sta V_WT_IDX,x
    lda #1
    sta V_WT_ACTIVE,x
    ldy sid_voff,x
    lda V_AD,x
    sta $d405,y
    lda V_SR,x
    sta $d406,y
    rts

kick_pattern:
    .byte 1,0,0,0,1,0,0,0, 1,0,0,0,1,0,0,0
bongo_pattern:
    .byte 0,0,1,0,0,0,1,0, 0,0,1,0,0,0,1,0
snare_pattern:
    .byte 0,0,0,0,1,0,0,0, 0,0,0,0,1,0,0,0
hat_pattern:
    .byte 1,1,1,1,0,1,1,1, 1,1,1,1,0,1,1,1
cow_pattern:
    .byte 0,1,0,2,0,1,0,2, 0,1,0,2,0,1,0,2

kick_wt:
    .byte $81,$30, $11,$30, $11,$22, $11,$18, $11,$12
    .byte $11,$0e, $11,$0b, $11,$09, $11,$07, $11,$06
    .byte $11,$05, $11,$05, $11,$04, $11,$04, $11,$04
    .byte $11,$04, $11,$04, $11,$04, $11,$04, $11,$04
    .byte $11,$04, $11,$04, $11,$04, $11,$04, $11,$04
    .byte $11,$04, $11,$04, $11,$04
    .byte $10,$04, 0,0
bongo_wt:
    .byte $11,$32, $11,$26, $11,$1c, $11,$17, $11,$13
    .byte $11,$10, $11,$0e, $11,$0c, $11,$0b, $11,$0a
    .byte $11,$09, $11,$09, $11,$09, $11,$09, $11,$09
    .byte $11,$09, $11,$09, $11,$09, $11,$09, $11,$09
    .byte $11,$09, $11,$09, $11,$09, $11,$09, $10,$09, 0,0
snare_wt:
    .byte $81,$68, $11,$1a, $11,$14, $81,$68, $81,$74
    .byte $81,$7c, $80,$80, $80,$88, $80,$80, $80,$78
    .byte $80,$70, 0,0
hat_wt:
    .byte $81,$e8, $81,$f4, $81,$e8, $81,$f4
    .byte $81,$e8, $81,$f4, $81,$e8, $80,$80, 0,0
cow_lo_wt:
    .byte $55,$38, $55,$38, $55,$38, $55,$38
    .byte $55,$38, $55,$38, $55,$38, $55,$38
    .byte $55,$38, $55,$38, $55,$38, $55,$38
    .byte $55,$38, $55,$38, $54,$38, 0,0
cow_hi_wt:
    .byte $55,$52, $55,$52, $55,$52, $55,$52
    .byte $55,$52, $55,$52, $55,$52, $55,$52
    .byte $55,$52, $55,$52, $55,$52, $55,$52
    .byte $55,$52, $55,$52, $54,$52, 0,0
patch_title:
    .byte "PEEK-A-SID  7: ANALOG DRUM LAB"
patch_title_end:

.endif
