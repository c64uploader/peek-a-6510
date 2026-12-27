; ============================================================================
; Peek-a-SID: instruments, scenes, and a 3-stream lookahead sequencer
; ============================================================================
; Song data provides these tables (formats: macros in defs.inc):
;   inst_lo/hi, scene_lo/hi, pattern_lo/hi, song_lo/hi
;   song: .byte ticks per step, then .addr order list of voice 0, 1, 2
;   song_fm: depth of the filter FM table for each song (see build_fmtab)
;
; All voices share one step clock, so tempo changes never pull them apart.
; Q_CLK counts down to the next step at tick T:
;   T-11, -10, -9   read events of voice 0, 1, 2 (one voice per tick)
;   T-8             gate off voices that start a new note, AD = SR = 0 (40 ms)
;   T-7, -6, -5     look up pitch and detune of voice 0, 1, 2
;   T               commit tempo, scene, and all voices together
;   T+1             waveforms of new notes and the new scene become audible
; ============================================================================

.segment "BSS"
Q_ON:       .res 1                  ; 0 = stopped
Q_CLK:      .res 1                  ; ticks to the next step
Q_TEMPO:    .res 1                  ; ticks per step, from the next commit
Q_SCENE:    .res 1                  ; scene to load at the next commit, $FF = none
Q_FM:       .res 1                  ; filter FM at the next commit: 0/1, $FF = keep
S_LEFT:     .res 3                  ; steps to the next event, 0 = voice stopped
S_DUR:      .res 3                  ; current duration in steps
S_KIND:     .res 3                  ; event waiting for the commit (K_*)
S_NEXT:     .res 3                  ; its note
S_PITCH_LO: .res 3                  ; its frequency
S_PITCH_HI: .res 3
S_DET_LO:   .res 3                  ; its detune
S_DET_HI:   .res 3
S_INST:     .res 3                  ; instrument for the next hard note
S_DETK:     .res 3                  ; detune factor of the loaded instrument
S_FLAGS:    .res 3                  ; I_* flags of the loaded instrument
S_TRANS:    .res 3
S_PAT_LO:   .res 3                  ; next event
S_PAT_HI:   .res 3
S_ORD_LO:   .res 3                  ; order list
S_ORD_HI:   .res 3
S_POS:      .res 3                  ; offset in the order list

K_NONE      = 0
K_NOTE      = 1
K_LEGATO    = 2
K_RELEASE   = 3

.segment "CODE"

; ============================================================================
; seq_start: play song A. Call after synth_init, with the IRQ masked.
; ============================================================================
seq_start:
    tay
    lda song_lo,y
    sta PTR_LO
    lda song_hi,y
    sta PTR_HI
    ldy #0
    lda (PTR_LO),y
    sta Q_TEMPO
    iny
    ldx #0
@voice:
    lda (PTR_LO),y
    sta S_ORD_LO,x
    iny
    lda (PTR_LO),y
    sta S_ORD_HI,x
    iny
    lda #<@no_pattern           ; first event: fetch from the order list
    sta S_PAT_LO,x
    lda #>@no_pattern
    sta S_PAT_HI,x
    lda #0
    sta S_POS,x
    sta S_KIND,x
    sta S_INST,x
    sta S_DETK,x
    sta S_FLAGS,x
    sta S_TRANS,x
    lda #1
    sta S_LEFT,x
    sta S_DUR,x
    inx
    cpx #3
    bne @voice
    stx Q_ON
    lda #$ff
    sta Q_SCENE
    sta Q_FM
    lda #MIN_TEMPO
    sta Q_CLK
    rts
@no_pattern:
    .byte PAT_END

; ============================================================================
; seq_tick: called by synth_tick before the voices are updated
; ============================================================================
seq_tick:
    lda Q_ON
    beq @done
    dec Q_CLK
    lda Q_CLK
    beq seq_commit
    cmp #12
    bcs @done
    cmp #9
    bcs @read
    cmp #8
    beq @gate_off
    cmp #5
    bcs @pitch
@done:
    rts
@read:
    lda #11
    sbc Q_CLK                   ; C is set
    tax
    jmp seq_read
@pitch:
    lda #7
    sbc Q_CLK                   ; C is set
    tax
    jmp seq_pitch
@gate_off:
    ldx #2
@off_loop:
    lda S_KIND,x
    cmp #K_NOTE
    bne :+
    jsr voice_gate_off
:   dex
    bpl @off_loop
    rts

; ============================================================================
; seq_commit: start everything that was prepared for this step
; ============================================================================
seq_commit:
    lda Q_TEMPO
    sta Q_CLK
    lda Q_SCENE
    bmi :+
    jsr load_scene
    lda #$ff
    sta Q_SCENE
:   lda Q_FM
    bmi @voices
    beq :+
    jsr enable_filter_fm
    jmp @fm_done
:   jsr disable_filter_fm
@fm_done:
    lda #$ff
    sta Q_FM
@voices:
    ldx #2
@voice:
    lda S_KIND,x
    beq @next
    cmp #K_RELEASE
    beq @release
    cmp #K_NOTE
    bne @pitch
    lda S_INST,x
    jsr load_instrument
@pitch:
    lda S_NEXT,x
    sta V_NOTE,x
    lda S_PITCH_LO,x
    sta V_TARG_LO,x
    lda S_PITCH_HI,x
    sta V_TARG_HI,x
    lda S_DET_LO,x
    sta V_DETUNE_LO,x
    lda S_DET_HI,x
    sta V_DETUNE_HI,x
    lda S_KIND,x
    cmp #K_NOTE
    bne @legato
    jsr voice_start
    lda S_FLAGS,x
    and #I_FILTER
    beq @clear
    jsr filter_trigger
    jmp @clear
@legato:
    jsr voice_legato
    jmp @clear
@release:
    jsr voice_release
    lda S_FLAGS,x
    and #I_FILTER
    beq @clear
    jsr filter_release
@clear:
    lda #K_NONE
    sta S_KIND,x
@next:
    dex
    bpl @voice
    rts

; ============================================================================
; seq_read: count down one step on voice X; read its events when it is due
; ============================================================================
seq_read:
    lda S_LEFT,x
    beq @idle                   ; stopped
    dec S_LEFT,x
    beq @due
@idle:
    rts
@due:
    lda S_PAT_LO,x
    sta PTR_LO
    lda S_PAT_HI,x
    sta PTR_HI
    ldy #0
@event:
    lda (PTR_LO),y
    iny
    cmp #EV_REST
    bcc @note
    cmp #LEG
    bcc @command
    cmp #DUR + 1
    bcc @legato
    cmp #PAT_END
    bcc @set_duration
    jmp @order
@set_duration:
    sbc #DUR - 1                ; C is clear
    sta S_DUR,x
    jmp @event

@legato:
    and #$7f
    clc
    adc S_TRANS,x
    sta S_NEXT,x
    lda #K_LEGATO
    bne @timed
@note:
    clc
    adc S_TRANS,x
    sta S_NEXT,x
    lda #K_NOTE
    bne @timed
@command:
    cmp #EV_REST
    beq @rest
    cmp #EV_RELEASE
    beq @release
    sta TMP0
    lda (PTR_LO),y              ; all others take one argument
    iny
    pha
    lda TMP0
    cmp #EV_SCENE
    bcc @instrument
    beq @scene
    cmp #EV_TEMPO
    beq @tempo
    cmp #EV_DUR
    beq @duration
    cmp #EV_FM
    beq @fm
    pla
    sta SONG
    jmp @event
@fm:
    pla
    sta Q_FM
    jmp @event
@duration:
    pla
    sta S_DUR,x
    jmp @event
@instrument:
    pla
    sta S_INST,x
    jmp @event
@scene:
    pla
    sta Q_SCENE
    jmp @event
@tempo:
    pla
    sta Q_TEMPO
    jmp @event
@release:
    lda #K_RELEASE
    bne @timed
@rest:
    lda #K_NONE
@timed:
    sta S_KIND,x
    lda S_DUR,x
@save:
    sta S_LEFT,x
    tya
    clc
    adc PTR_LO
    sta S_PAT_LO,x
    lda PTR_HI
    adc #0
    sta S_PAT_HI,x
    rts

@order:
    lda S_ORD_LO,x
    sta PTR_LO
    lda S_ORD_HI,x
    sta PTR_HI
    ldy S_POS,x
@entry:
    lda (PTR_LO),y
    iny
    cmp #OR_JUMP
    bcs @special
    sta TMP0                    ; pattern
    lda (PTR_LO),y
    iny
    sta S_TRANS,x
    lda (PTR_LO),y
    iny
    sta TMP1                    ; delay
    tya
    sta S_POS,x
    ldy TMP0
    lda pattern_lo,y
    sta PTR_LO
    lda pattern_hi,y
    sta PTR_HI
    ldy #0
    lda TMP1
    bne @save                   ; delay: come back to this pattern later
    jmp @event
@special:
    beq @jump
    cmp #OR_STOP
    beq @stop
    cmp #OR_INST
    bne @loop
    lda (PTR_LO),y
    iny
    sta S_INST,x
    jmp @entry
@loop:
    lda (PTR_LO),y
    tay
    jmp @entry
@jump:
    lda (PTR_LO),y
    sta S_ORD_LO,x
    iny
    lda (PTR_LO),y
    sta S_ORD_HI,x
    lda #0
    sta S_POS,x
    jmp @order
@stop:
    lda #K_RELEASE              ; S_LEFT is 0: the voice stays stopped
    sta S_KIND,x
    rts

; ============================================================================
; seq_pitch: frequency and proportional detune of the note waiting on voice X
; ============================================================================
; detune = k * (frequency / 1024), k = -15..15, computed as (k * (f >> 4)) >> 6
seq_pitch:
    lda S_KIND,x
    beq @done
    cmp #K_RELEASE
    beq @done
    cmp #K_NOTE
    bne @frequency
    ldy S_INST,x                ; legato keeps the loaded instrument's factor
    lda inst_lo,y
    sta PTR_LO
    lda inst_hi,y
    sta PTR_HI
    ldy #4
    lda (PTR_LO),y
    sta S_DETK,x
@frequency:
    ldy S_NEXT,x
    lda freq_lo,y
    sta S_PITCH_LO,x
    sta TMP0
    lda freq_hi,y
    sta S_PITCH_HI,x
    ldy #4
@shift:
    lsr a
    ror TMP0
    dey
    bne @shift
    sta TMP1                    ; TMP1:TMP0 = f >> 4 (12 bits)

    sty TMP2                    ; TMP3:TMP2 = product (16 bits)
    sty TMP3
    lda S_DETK,x
    bpl :+
    eor #$ff
    clc
    adc #1
:   sta PTR_LO                  ; |k|
@multiply:
    lsr PTR_LO
    bcc @double
    clc
    lda TMP2
    adc TMP0
    sta TMP2
    lda TMP3
    adc TMP1
    sta TMP3
@double:
    asl TMP0
    rol TMP1
    lda PTR_LO
    bne @multiply

    ; >> 6 is << 2, dropping the low byte; A = 0
    asl TMP2
    rol TMP3
    rol a
    asl TMP2
    rol TMP3
    rol a
    ldy S_DETK,x
    bmi @negative
    sta S_DET_HI,x
    lda TMP3
    sta S_DET_LO,x
@done:
    rts
@negative:
    sta TMP1
    sec
    lda #0
    sbc TMP3
    sta S_DET_LO,x
    lda #0
    sbc TMP1
    sta S_DET_HI,x
    rts

; ============================================================================
; load_instrument: instrument A on voice X (keeps X)
; ============================================================================
; Detune is prepared by seq_pitch; AD/SR reach the SID in the tick of voice_start.
load_instrument:
    tay
    lda inst_lo,y
    sta PTR_LO
    lda inst_hi,y
    sta PTR_HI
    ldy #0
    lda (PTR_LO),y
    sta V_CTRL,x
    iny
    lda (PTR_LO),y
    sta V_AD,x
    iny
    lda (PTR_LO),y
    sta V_SR,x
    iny
    lda (PTR_LO),y
    sta V_GLIDE,x
    iny
    iny                         ; detune factor
    lda (PTR_LO),y
    sta V_PW_LO,x
    iny
    lda (PTR_LO),y
    sta V_PW_HI,x
    iny
    lda (PTR_LO),y
    sta V_PWM_RATE,x
    iny
    lda (PTR_LO),y
    sta V_PWM_DEPTH,x
    ldy #12
    lda (PTR_LO),y
    sta S_FLAGS,x
    and #I_PWM_RUN
    bne :+
    ldy #9
    lda (PTR_LO),y
    sta V_PWM_PHASE,x
:   ldy #10
    lda (PTR_LO),y
    sta V_TB_PTR_LO,x
    iny
    lda (PTR_LO),y
    sta V_TB_PTR_HI,x
    beq @no_table
    jmp table_start
@no_table:
    sta V_TB_ACTIVE,x
    sta V_TB_MODE,x
    rts

; ============================================================================
; load_scene: global filter / modulation scene A. LFO phase and the running
; filter envelope carry on, so scenes can change under held notes.
; ============================================================================
load_scene:
    tay
    lda scene_lo,y
    sta PTR_LO
    lda scene_hi,y
    sta PTR_HI
    ldy #0
.macro scene_field target
    lda (PTR_LO),y
    sta target
    iny
.endmacro
    scene_field F_BASE_LO
    scene_field F_BASE_HI
    scene_field F_RES_ROUTE
    scene_field F_MODE_VOL
    scene_field F_KEYTRACK
    scene_field F_ENV_ATK
    scene_field F_ENV_DEC
    scene_field F_SUS_LO
    scene_field F_SUS_HI
    scene_field F_ENV_REL
    scene_field F_ENV_DEPTH
    scene_field F_LFO_MODE
    scene_field F_LFO_RATE
    scene_field F_LFO_DEPTH
    scene_field F_SH_RATE
    scene_field F_SH_SLEW
    scene_field POLYMOD_CFG
    scene_field POLYMOD_DEPTH
    scene_field F_GLIDE
    lda #1
    sta SCENE_LOADED
    rts
