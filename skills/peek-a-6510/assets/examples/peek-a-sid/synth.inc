; ============================================================================
; Peek-a-SID: 200 Hz (4x PAL) Vintage-Analog Synth Engine
; ============================================================================
; Requires defs.inc included before CODE.
; ============================================================================

; SID register offsets for voice X (0, 7, 14)
sid_voff:
    .byte 0, 7, 14

; ============================================================================
; synth_init: zero all synth state and reset SID registers
; ============================================================================
synth_init:
    jsr disable_filter_fm
    ldx #SYNTH_ZP_LEN
    lda #0
@clr_zp:
    sta ZP_BASE - 1,x
    dex
    bne @clr_zp

    ldx #$18
@clr_sid:
    sta $d400,x
    dex
    bpl @clr_sid

    ; Non-zero LFSR seed
    lda #$e1
    sta LFSR_LO
    lda #$ac
    sta LFSR_HI

    ; Default filter: LP, max volume 15, env depth off until configured
    lda #$1f
    sta F_MODE_VOL
    sta $d418
    lda #$ff
    sta F_ENV_DEPTH

    ; Default pulse width = $0800 (50% square) for all 3 voices
    ldx #2
    lda #$08
@pw_init:
    sta V_PW_HI,x
    dex
    bpl @pw_init
    rts

; ============================================================================
; voice_gate_off: silence voice X ahead of a hard-restarted note (keeps X)
; ============================================================================
; Call at least 7 ticks before voice_start: the ADSR rate counter can take
; 33 ms to wrap before the envelope starts to fall.
voice_gate_off:
    ldy sid_voff,x
    lda V_OUT,x                 ; keep the sounding waveform: a change clicks
    and #$fe
    sta $d404,y
    lda #$00                    ; fastest release. AD = 0 too: for a moment after the
    sta $d405,y                 ; gate opens the decay rate counts, and a slow one can
    sta $d406,y                 ; still delay the attack by 33 ms
    lda #3
    sta V_HR_STATE,x
    rts

; ============================================================================
; voice_start: begin the note in V_TARG on voice X (keeps X)
; ============================================================================
; This tick writes AD/SR and gate+test, the next one engages the waveform.
voice_start:
    lda #2
    sta V_HR_STATE,x
    ; falls through

; ============================================================================
; voice_legato: move voice X to V_TARG without a restart (keeps X)
; ============================================================================
; A released voice is gated again and attacks from its current level.
voice_legato:
    lda V_CTRL,x
    ora #$01
    sta V_CTRL,x
    lda #$ff
    sta V_GATE,x
    lda V_FREQ_HI,x             ; first note ever: do not glide up from 0 Hz
    bne :+
    lda V_TARG_LO,x
    sta V_FREQ_LO,x
    lda V_TARG_HI,x
    sta V_FREQ_HI,x
:   rts

; ============================================================================
; voice_release: clear gate on voice X (0..2)
; ============================================================================
voice_release:
    lda V_CTRL,x
    and #$fe
    sta V_CTRL,x
    lda #$fe
    sta V_GATE,x
    ldy sid_voff,x
    and V_OUT,x                 ; keep the waveform that is sounding (table or not)
    sta $d404,y
    lda #0
    sta V_HR_STATE,x
    rts

; ============================================================================
; table_start: run the table at V_TB_PTR on voice X from row 0 (keeps X)
; ============================================================================
table_start:
    lda #0
    sta V_TB_IDX,x
    sta V_TB_MODE,x
    lda #1
    sta V_TB_TIMER,x            ; first row on the next waveform tick
    sta V_TB_ACTIVE,x
    rts

; ============================================================================
; filter_trigger / filter_release: control 11-bit software Filter ADSR
; ============================================================================
filter_trigger:
    lda #1
    sta F_ENV_STATE
    rts

filter_release:
    lda #4
    sta F_ENV_STATE
    rts

; ============================================================================
; lfsr_next: advance 16-bit Galois LFSR (polynomial $B400), returns A = LFSR_LO
; ============================================================================
lfsr_next:
    lda LFSR_LO
    lsr LFSR_HI
    ror a
    sta LFSR_LO
    bcc @no_tap
    lda LFSR_HI
    eor #$b4
    sta LFSR_HI
@no_tap:
    lda LFSR_LO
    rts

; ============================================================================
; synth_tick: main 200 Hz synth update (called from CIA1 Timer A IRQ)
; ============================================================================
synth_tick:
    inc TICK_LO
    bne :+
    inc TICK_HI
:
    ; Latch hardware OSC3 and ENV3 before voice updates
    lda $d41b
    sta HW_OSC3
    lda $d41c
    sta HW_ENV3

    ; RESTORE shares the NMI line and can swallow a CIA2 edge: re-arm it here.
    lda FM_ACTIVE
    beq :+
    bit $dd0d
:
    ; Read events and start notes
    jsr seq_tick

    ; Update all 3 voices
    jsr update_voices

    ; Update 11-bit analog filter engine. A scene loaded in this tick starts with
    ; the next one, together with the waveforms of its notes.
    lda SCENE_LOADED
    bne :+
    jmp update_filter
:   lda #0
    sta SCENE_LOADED
    rts

; ============================================================================
; update_voices: hard restart, table, glide, detune, PWM for voices 0, 1, 2
; ============================================================================
; Assembled once per voice (v = 0..2): direct addressing saves ~80 cycles each.
; V_HR_STATE: 3 = gated off, waiting for voice_start
;             2 = write gate+test and AD/SR   1 = engage waveform   0 = playing
update_voices:
.repeat 3, v
.ident(.sprintf("update_voice_%d", v)):
    ; --- 1. Hard restart state machine ---
    lda V_HR_STATE + v
    beq @playing
    cmp #2                      ; C clear for state 1
    beq @hr_test
    bcs @skip_ctrl              ; state 3
    bcc @hr_engage
@hr_test:
    ; Gate+test first, then the real AD/SR. The other way round, the new release
    ; rate runs for a few cycles, the rate counter passes the period of a fast
    ; attack, and the note starts 33 ms late (ADSR delay bug).
    lda #$09
    sta $d404 + 7 * v
    lda V_AD + v
    sta $d405 + 7 * v
    lda V_SR + v
    sta $d406 + 7 * v
    lda V_GLIDE + v
    bne :+
    lda V_TARG_LO + v
    sta V_FREQ_LO + v
    lda V_TARG_HI + v
    sta V_FREQ_HI + v
:   lda #1
    sta V_HR_STATE + v
    jmp @voice_done             ; silent: pitch and PWM start with the waveform
@hr_engage:
    lda #0
    sta V_HR_STATE + v

    ; --- 2. Table engine, then the control register ---
@playing:
    lda V_TB_ACTIVE + v
    beq @inst_ctrl
    dec V_TB_TIMER + v
    bne @table_ctrl
    ldx #v
    jsr table_next
@table_ctrl:
    lda V_TB_CTRL + v
    beq @inst_ctrl
    and V_GATE + v
    jmp @write_ctrl
@inst_ctrl:
    lda V_CTRL + v
@write_ctrl:
    sta $d404 + 7 * v
    sta V_OUT + v
@skip_ctrl:

    ; Rows with their own pitch bypass glide.
    lda V_TB_MODE + v
    beq @glide
    bmi @glide                  ; TB_OFS follows the note
    lsr a                       ; TB_REL -> carry set
    lda V_TB_P_LO + v
    sta TMP2
    lda V_TB_P_HI + v
    sta TMP3
    bcs @detune_row
    jmp @pitch_ready
@detune_row:
    clc
    lda TMP2
    adc V_DETUNE_LO + v
    sta TMP2
    lda TMP3
    adc V_DETUNE_HI + v
    sta TMP3
    jmp @pitch_ready

@glide:
    ; --- 3. 16-bit exponential portamento / glide ---
    lda V_GLIDE + v
    beq @snap_freq

    ; diff = V_TARG - V_FREQ (signed 16-bit in TMP0/TMP1)
    sec
    lda V_TARG_LO + v
    sbc V_FREQ_LO + v
    sta TMP0
    lda V_TARG_HI + v
    sbc V_FREQ_HI + v
    sta TMP1
    ora TMP0
    beq @freq_ready             ; already at target

    ; Arithmetic shift right TMP1:TMP0 by V_GLIDE + v bits
    ; (high byte stays in A: these loops run on every voice of a gliding chord)
    ldy V_GLIDE + v
    lda TMP1
@glide_shift:
    cmp #$80                    ; carry = sign bit
    ror a
    ror TMP0
    dey
    bne @glide_shift
    sta TMP1

    ; A small positive difference shifts to 0: step by 1 so the glide arrives.
    ; (A negative one ends at -1 by itself.)
    ora TMP0
    bne @add_step
    inc TMP0
@add_step:
    clc
    lda V_FREQ_LO + v
    adc TMP0
    sta V_FREQ_LO + v
    lda V_FREQ_HI + v
    adc TMP1
    sta V_FREQ_HI + v
    jmp @freq_ready

@snap_freq:
    lda V_TARG_LO + v
    sta V_FREQ_LO + v
    lda V_TARG_HI + v
    sta V_FREQ_HI + v

@freq_ready:
    ; Apply signed 16-bit detune, then a table row's frequency offset
    clc
    lda V_FREQ_LO + v
    adc V_DETUNE_LO + v
    sta TMP2
    lda V_FREQ_HI + v
    adc V_DETUNE_HI + v
    sta TMP3
    lda V_TB_MODE + v
    bpl @pitch_ready
    clc
    lda TMP2
    adc V_TB_P_LO + v
    sta TMP2
    lda TMP3
    adc V_TB_P_HI + v
    sta TMP3
@pitch_ready:

.if v = 0
    ; Optional Prophet-5 Poly-Mod -> Voice 0 pitch
    lda POLYMOD_CFG
    and #$0c                    ; bit 2 (OSC3) or bit 3 (ENV3)
    beq :+
    jsr apply_polymod_pitch
:
.endif
    lda TMP2
    sta $d400 + 7 * v
    lda TMP3
    sta $d401 + 7 * v

    ; --- 4. 12-bit Pulse Width + PWM LFO ---
    lda V_PWM_DEPTH + v
    beq @write_base_pw

    clc
    lda V_PWM_PHASE + v
    adc V_PWM_RATE + v
    sta V_PWM_PHASE + v
    tay
    ; Signed LFO: sine_tab[y] - 128 in TMP0 (lo), TMP1 (sign-ext)
    lda sine_tab,y
    eor #$80                    ; -128..+127
    sta TMP0
    lda #0
    bit TMP0
    bpl :+
    lda #$ff
:
    ; Scale by V_PWM_DEPTH + v (shift left depth bits, high byte in A)
    ldy V_PWM_DEPTH + v
@pwm_scale:
    asl TMP0
    rol a
    dey
    bne @pwm_scale
    sta TMP1

    clc
    lda V_PW_LO + v
    adc TMP0
    sta TMP2
    lda V_PW_HI + v
    adc TMP1

    ; Clamp 12-bit PW to $0080..$0F80 so pulse never disappears
    bmi @pw_clamp_lo
    cmp #$0f
    bcs @pw_clamp_hi
    sta $d403 + 7 * v
    lda TMP2
    sta $d402 + 7 * v
    jmp @voice_done
@pw_clamp_lo:
    lda #$00
    beq @pw_clamped
@pw_clamp_hi:
    lda #$0f
@pw_clamped:
    sta $d403 + 7 * v
    lda #$80
    sta $d402 + 7 * v
    jmp @voice_done

@write_base_pw:
    lda V_PW_LO + v
    sta $d402 + 7 * v
    lda V_PW_HI + v
    sta $d403 + 7 * v
@voice_done:
.endrepeat
    rts

; ============================================================================
; table_next: load the next table row for voice X
; ============================================================================
table_next:
    lda V_TB_PTR_LO,x
    sta PTR_LO
    lda V_TB_PTR_HI,x
    sta PTR_HI
    ldy V_TB_IDX,x
@row:
    lda (PTR_LO),y
    cmp #TB_END_CODE
    bcs @special
    sta V_TB_CTRL,x
    iny
    lda (PTR_LO),y
    and #$3f
    sta V_TB_TIMER,x
    lda (PTR_LO),y
    iny
    and #$c0
    beq @relative
    cmp #TB_SLIDE
    beq @slide
    sta V_TB_MODE,x
    lda (PTR_LO),y
    sta V_TB_P_LO,x
    iny
    lda (PTR_LO),y
    sta V_TB_P_HI,x
    iny
    sty V_TB_IDX,x
    rts
@slide:
    clc
    lda (PTR_LO),y
    adc V_TB_P_LO,x
    sta V_TB_P_LO,x
    iny
    lda (PTR_LO),y
    adc V_TB_P_HI,x
    sta V_TB_P_HI,x
    iny
    sty V_TB_IDX,x
    lda #TB_OFS
    sta V_TB_MODE,x
    rts
@relative:
    lda (PTR_LO),y              ; signed semitones
    iny
    iny
    sty V_TB_IDX,x
    tay
    beq @set_mode               ; 0 = the note itself, glide included
    clc
    adc V_NOTE,x
    tay
    lda freq_lo,y
    sta V_TB_P_LO,x
    lda freq_hi,y
    sta V_TB_P_HI,x
    lda #TB_REL
@set_mode:
    sta V_TB_MODE,x
    rts
@special:
    bne @loop                   ; not TB_END_CODE
    lda #0
    sta V_TB_ACTIVE,x
    sta V_TB_CTRL,x
    sta V_TB_MODE,x
    rts
@loop:
    iny
    lda (PTR_LO),y
    tay
    jmp @row

; Helper: add Poly-Mod OSC3/ENV3 offset to TMP2/TMP3 (Voice 0 frequency)
apply_polymod_pitch:
    lda POLYMOD_CFG
    and #$04                    ; OSC3 -> V1 pitch
    beq @pm_p_env
    lda HW_OSC3
    eor #$80                    ; signed -128..+127
    sta TMP0
    lda #0
    bit TMP0
    bpl :+
    lda #$ff
:   sta TMP1
    ldy POLYMOD_DEPTH
    beq @pm_p_add1
@pm_p_sh1:
    asl TMP0
    rol TMP1
    dey
    bne @pm_p_sh1
@pm_p_add1:
    clc
    lda TMP2
    adc TMP0
    sta TMP2
    lda TMP3
    adc TMP1
    sta TMP3
@pm_p_env:
    lda POLYMOD_CFG
    and #$08                    ; ENV3 -> V1 pitch
    beq @pm_p_done
    lda HW_ENV3
    sta TMP0
    lda #0
    sta TMP1
    ldy POLYMOD_DEPTH
    beq @pm_p_add2
@pm_p_sh2:
    asl TMP0
    rol TMP1
    dey
    bne @pm_p_sh2
@pm_p_add2:
    clc
    lda TMP2
    adc TMP0
    sta TMP2
    lda TMP3
    adc TMP1
    sta TMP3
@pm_p_done:
    rts

; ============================================================================
; update_filter: 11-bit cutoff = Base + Env + KeyTrack + LFO/S&H + PolyMod
; ============================================================================
update_filter:
    ; --- 1. Software Filter ADSR (11-bit: $000..$7FF) ---
    lda F_ENV_STATE
    bne :+
    jmp @f_env_done
:   cmp #1
    beq @f_atk
    cmp #2
    beq @f_dec
    cmp #4
    bne :+
    jmp @f_rel
:   jmp @f_env_done             ; state 3 = sustain (hold)

@f_atk:
    ; Add F_ENV_ATK << 2
    lda F_ENV_ATK
    sta TMP0
    lda #0
    asl TMP0
    rol a
    asl TMP0
    rol a
    sta TMP1
    clc
    lda F_ENV_LO
    adc TMP0
    sta F_ENV_LO
    lda F_ENV_HI
    adc TMP1
    sta F_ENV_HI
    cmp #$08
    bcc @f_atk_done
    ; Hit peak $07FF -> enter Decay
    lda #$ff
    sta F_ENV_LO
    lda #$07
    sta F_ENV_HI
    lda #2
    sta F_ENV_STATE
@f_atk_done:
    jmp @f_env_done

@f_dec:
    ; Subtract F_ENV_DEC << 1
    lda F_ENV_DEC
    asl a
    sta TMP0
    lda #0
    rol a
    sta TMP1
    sec
    lda F_ENV_LO
    sbc TMP0
    sta F_ENV_LO
    lda F_ENV_HI
    sbc TMP1
    sta F_ENV_HI
    bmi @f_dec_clamp

    ; Compare against the sustain level
    cmp F_SUS_HI
    bcc @f_dec_clamp
    bne @f_env_done
    lda F_ENV_LO
    cmp F_SUS_LO
    bcs @f_env_done
@f_dec_clamp:
    ; Latch sustain level and enter Sustain (3)
    lda F_SUS_HI
    sta F_ENV_HI
    lda F_SUS_LO
    sta F_ENV_LO
    lda #3
    sta F_ENV_STATE
    bne @f_env_done

@f_rel:
    lda F_ENV_REL
    asl a
    sta TMP0
    lda #0
    rol a
    sta TMP1
    sec
    lda F_ENV_LO
    sbc TMP0
    sta F_ENV_LO
    lda F_ENV_HI
    sbc TMP1
    sta F_ENV_HI
    bpl @f_env_done
    lda #0
    sta F_ENV_LO
    sta F_ENV_HI
    sta F_ENV_STATE
@f_env_done:

    ; --- 2. Glide F_CUR to F_BASE and start the accumulator TMP3:TMP2 with it ---
    lda F_GLIDE
    beq @cut_snap
    sec
    lda F_BASE_LO
    sbc F_CUR_LO
    sta TMP0
    lda F_BASE_HI
    sbc F_CUR_HI
    sta TMP1
    ora TMP0
    beq @cut_ready
    ldy F_GLIDE
    lda TMP1
@cut_shift:
    cmp #$80
    ror a
    ror TMP0
    dey
    bne @cut_shift
    sta TMP1
    ora TMP0
    bne :+
    inc TMP0                    ; as in the pitch glide
:   clc
    lda F_CUR_LO
    adc TMP0
    sta F_CUR_LO
    lda F_CUR_HI
    adc TMP1
    sta F_CUR_HI
@cut_ready:
    lda F_CUR_LO
    sta TMP2
    lda F_CUR_HI
    sta TMP3
    jmp @cut_done
@cut_snap:
    lda F_BASE_LO
    sta F_CUR_LO
    sta TMP2
    lda F_BASE_HI
    sta F_CUR_HI
    sta TMP3
@cut_done:

    ; --- 3. Add scaled Filter ADSR ---
    lda F_ENV_DEPTH
    bmi @skip_f_env             ; $FF = disabled
    tay
    lda F_ENV_LO
    sta TMP0
    lda F_ENV_HI
    cpy #0
    beq @add_f_env
@f_env_shr:
    lsr a
    ror TMP0
    dey
    bne @f_env_shr
@add_f_env:
    sta TMP1
    clc
    lda TMP2
    adc TMP0
    sta TMP2
    lda TMP3
    adc TMP1
    sta TMP3
@skip_f_env:

    ; --- 4. Add Key Tracking (from Voice 0 freq_hi) ---
    lda F_KEYTRACK
    beq @skip_kt
    tay
    lda V_FREQ_HI
    sta TMP0
    lda #0
@kt_shl:
    asl TMP0
    rol a
    dey
    bne @kt_shl
    sta TMP1
    clc
    lda TMP2
    adc TMP0
    sta TMP2
    lda TMP3
    adc TMP1
    sta TMP3
@skip_kt:

    ; --- 5. Filter LFO / Sample & Hold ---
    lda F_LFO_MODE
    bne :+
    jmp @skip_f_lfo
:   cmp #1
    bne :+
    jmp @f_lfo_sine
:

    ; Mode 2 (stepped S&H) or Mode 3 (slew-limited S&H)
    dec F_SH_TIMER
    bpl @f_sh_update
    lda F_SH_RATE
    sta F_SH_TIMER
    jsr lfsr_next               ; A = 0..255 pseudo-random
    eor #$80                    ; signed -128..+127
    sta F_SH_TARG_LO
    lda #0
    bit F_SH_TARG_LO
    bpl :+
    lda #$ff
:   sta F_SH_TARG_HI
    ldy F_LFO_DEPTH
    beq @f_sh_check_step
@f_sh_scale:
    asl F_SH_TARG_LO
    rol F_SH_TARG_HI
    dey
    bne @f_sh_scale
@f_sh_check_step:
    lda F_LFO_MODE
    cmp #2
    bne @f_sh_update
    ; Mode 2: stepped S&H snaps immediately
    lda F_SH_TARG_LO
    sta F_SH_CUR_LO
    lda F_SH_TARG_HI
    sta F_SH_CUR_HI
    jmp @f_sh_add

@f_sh_update:
    lda F_LFO_MODE
    cmp #3
    bne @f_sh_add
    ; Mode 3: slew-limited S&H glides F_SH_CUR toward F_SH_TARG
    sec
    lda F_SH_TARG_LO
    sbc F_SH_CUR_LO
    sta TMP0
    lda F_SH_TARG_HI
    sbc F_SH_CUR_HI
    ldy F_SH_SLEW
    beq @f_sh_slew_add
@f_sh_slew_sh:
    cmp #$80
    ror a
    ror TMP0
    dey
    bne @f_sh_slew_sh
@f_sh_slew_add:
    sta TMP1
    clc
    lda F_SH_CUR_LO
    adc TMP0
    sta F_SH_CUR_LO
    lda F_SH_CUR_HI
    adc TMP1
    sta F_SH_CUR_HI
@f_sh_add:
    clc
    lda TMP2
    adc F_SH_CUR_LO
    sta TMP2
    lda TMP3
    adc F_SH_CUR_HI
    sta TMP3
    jmp @skip_f_lfo

@f_lfo_sine:
    clc
    lda F_LFO_PHASE
    adc F_LFO_RATE
    sta F_LFO_PHASE
    tay
    lda sine_tab,y
    eor #$80                    ; signed -128..+127
    sta TMP0
    lda #0
    bit TMP0
    bpl :+
    lda #$ff
:   ldy F_LFO_DEPTH
    beq @f_lfo_add
@f_lfo_sh:
    asl TMP0
    rol a
    dey
    bne @f_lfo_sh
@f_lfo_add:
    sta TMP1
    clc
    lda TMP2
    adc TMP0
    sta TMP2
    lda TMP3
    adc TMP1
    sta TMP3
@skip_f_lfo:

    ; --- 6. Prophet-5 Poly-Mod -> Filter Cutoff ---
    lda POLYMOD_CFG
    and #$01                    ; bit 0: OSC3 -> cutoff
    beq @pm_f_env
    lda HW_OSC3
    eor #$80
    sta TMP0
    lda #0
    bit TMP0
    bpl :+
    lda #$ff
:   sta TMP1
    ldy POLYMOD_DEPTH
    beq @pm_f_add1
@pm_f_sh1:
    asl TMP0
    rol TMP1
    dey
    bne @pm_f_sh1
@pm_f_add1:
    clc
    lda TMP2
    adc TMP0
    sta TMP2
    lda TMP3
    adc TMP1
    sta TMP3
@pm_f_env:
    lda POLYMOD_CFG
    and #$02                    ; bit 1: ENV3 -> cutoff
    beq @clamp_cut
    lda HW_ENV3
    sta TMP0
    lda #0
    sta TMP1
    ldy POLYMOD_DEPTH
    beq @pm_f_add2
@pm_f_sh2:
    asl TMP0
    rol TMP1
    dey
    bne @pm_f_sh2
@pm_f_add2:
    clc
    lda TMP2
    adc TMP0
    sta TMP2
    lda TMP3
    adc TMP1
    sta TMP3

    ; --- 7. Clamp to 11-bit ($000..$7FF) and write $D415..$D418 ---
@clamp_cut:
    lda TMP3
    bpl :+
    lda #0
    sta TMP2
    sta TMP3
    beq @write_cut
:   cmp #$08
    bcc @write_cut
    lda #$ff
    sta TMP2
    lda #$07
    sta TMP3
@write_cut:
    lda TMP2
    sta F_CUT_OUT_LO
    lda TMP3
    sta F_CUT_OUT_HI
    ; High 8 bits = (TMP3:TMP2) >> 3
    lda TMP2
    lsr TMP3
    ror a
    lsr TMP3
    ror a
    lsr TMP3
    ror a
    ldy FM_ACTIVE
    bne @cut_to_fm
    sta $d416                   ; high 8 bits of 11-bit cutoff
    lda TMP2
    and #$07
    sta $d415                   ; low 3 bits
    jmp @write_mode
@cut_to_fm:
    ; The NMI owns $D415/$D416: move its centre instead, without wrapping.
    cmp FM_LIMIT
    bcc :+
    lda FM_LIMIT
:   sta FM_BASE
@write_mode:

    lda F_RES_ROUTE
    sta $d417
    lda F_MODE_VOL
    sta $d418
    rts

; ============================================================================
; Filter FM: a CIA2 NMI copies fmtab[OSC3] + FM_BASE to $D416 at ~6.16 kHz.
; ============================================================================
; Use voice 2 as a triangle below ~500 Hz. $08B7 (C-3 + 2 cents) gives exactly
; 47 samples per cycle, so aliases fall on harmonics. Costs ~30% CPU. Bad lines
; delay samples, so the screen is blank while it runs.
FM_PERIOD       = 160               ; cycles per sample

; build_fmtab: A = depth: fmtab[i] = i * depth / 256. ~7000 cycles: call it from
; the main program, not from an IRQ (safe while synth_tick runs).
.segment "BSS"
FM_DEPTH:   .res 1                  ; own bytes: synth_tick interrupts this and uses TMP*
FM_FRAC:    .res 1
.segment "CODE"
build_fmtab:
    sta FM_DEPTH
    eor #$ff
    sta FM_LIMIT                ; 255 - depth, so fmtab + FM_BASE never wraps
    lda #0
    sta FM_FRAC
    tax
    tay
@entry:
    tya
    sta fmtab,x
    clc
    lda FM_FRAC
    adc FM_DEPTH
    sta FM_FRAC
    bcc :+
    iny
:   inx
    bne @entry
    rts

enable_filter_fm:
    jsr disable_filter_fm       ; masks CIA2 before the vector changes
    lda #<nmi_filter_fm
    sta $fffa
    lda #>nmi_filter_fm
    sta $fffb
    lda #0
    sta $d415
    lda #<(FM_PERIOD - 1)
    sta $dd04
    lda #>(FM_PERIOD - 1)
    sta $dd05
    lda #1
    sta FM_ACTIVE
    lda #$0b                    ; screen off
    sta $d011
    lda #$81
    sta $dd0d
    lda #$11
    sta $dd0e
    rts

disable_filter_fm:
    lda #$7f
    sta $dd0d
    lda #0
    sta $dd0e
    sta FM_ACTIVE
    bit $dd0d
    lda #$1b                    ; screen on
    sta $d011
    lda #<nmi_safe
    sta $fffa
    lda #>nmi_safe
    sta $fffb
    rts

nmi_filter_fm:
    pha
    txa
    pha
    bit $dd0d
    ldx $d41b
    lda fmtab,x
    clc
    adc FM_BASE
    sta $d416
    pla
    tax
    pla
nmi_safe:
    rti                         ; RESTORE lands here while FM is off
