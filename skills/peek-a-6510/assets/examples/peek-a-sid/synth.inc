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
    ldx #SYNTH_ZP_LEN - 1
    lda #0
@clr_zp:
    sta ZP_BASE,x
    dex
    bpl @clr_zp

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
; voice_note: trigger note on voice X (0..2)
;   In: X = voice (0..2), A = note index (0..83), Y = 0 hard restart, 1 legato
; ============================================================================
voice_note:
    sty TMP0
    tay
    lda freq_lo,y
    sta V_TARG_LO,x
    lda freq_hi,y
    sta V_TARG_HI,x

    ; If voice has never played (V_FREQ_HI == 0), snap immediately
    lda V_FREQ_HI,x
    bne :+
    lda V_TARG_LO,x
    sta V_FREQ_LO,x
    lda V_TARG_HI,x
    sta V_FREQ_HI,x
:
    ; Ensure gate bit is set in V_CTRL
    lda V_CTRL,x
    ora #$01
    sta V_CTRL,x

    ; Legato? Skip hard restart
    lda TMP0
    bne @done

    ; Start 2-tick hard restart: clear gate (keep old waveform), AD=$0F, SR=$00
    ldy sid_voff,x
    lda #$0f
    sta $d405,y
    lda #$00
    sta $d406,y
    lda V_CTRL,x
    and #$fe
    sta $d404,y
    lda #3
    sta V_HR_STATE,x
@done:
    rts

; ============================================================================
; voice_release: clear gate on voice X (0..2)
; ============================================================================
voice_release:
    lda V_CTRL,x
    and #$fe
    sta V_CTRL,x
    ldy sid_voff,x
    sta $d404,y
    lda #0
    sta V_HR_STATE,x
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

    ; Run user/demo sequencer hook
    jsr seq_tick

    ; Update all 3 voices
    ldx #0
@voice_loop:
    jsr update_voice
    inx
    cpx #3
    bne @voice_loop

    ; Update 11-bit analog filter engine
    jsr update_filter
    rts

; ============================================================================
; update_voice: update hard restart, wavetable, glide, detune, PWM for voice X
; ============================================================================
update_voice:
    ldy sid_voff,x

    ; --- 1. Hard restart state machine (3 -> 2 -> 1 -> 0) ---
    lda V_HR_STATE,x
    beq @hr_done
    cmp #3
    bne @hr_check2
    ; State 3 -> 2: keep gate=0 / AD=$0F / SR=$00 untouched for a full 5 ms tick
    lda #2
    sta V_HR_STATE,x
    jmp @skip_ctrl
@hr_check2:
    cmp #2
    bne @hr_step1
    ; State 2 -> 1: load real AD/SR, snap freq if no glide, write $09 (gate+test)
    lda V_AD,x
    sta $d405,y
    lda V_SR,x
    sta $d406,y
    lda V_GLIDE,x
    bne :+
    lda V_TARG_LO,x
    sta V_FREQ_LO,x
    lda V_TARG_HI,x
    sta V_FREQ_HI,x
:   lda #$09
    sta $d404,y
    lda #1
    sta V_HR_STATE,x
    jmp @skip_ctrl
@hr_step1:
    ; State 1 -> 0: engage waveform + gate
    lda #0
    sta V_HR_STATE,x
    lda V_CTRL,x
    sta $d404,y
    jmp @skip_ctrl
@hr_done:

    ; --- 2. Wavetable override (2-byte steps: [wave, freq_hi], 0 = end) ---
    lda V_WT_ACTIVE,x
    beq @normal_ctrl
    lda V_WT_PTR_LO,x
    sta PTR_LO
    lda V_WT_PTR_HI,x
    sta PTR_HI
    ldy V_WT_IDX,x
    lda (PTR_LO),y
    beq @wt_end
    sta TMP0                    ; wave
    iny
    lda (PTR_LO),y
    sta TMP1                    ; freq_hi
    iny
    tya
    sta V_WT_IDX,x
    ldy sid_voff,x
    lda #0
    sta $d400,y
    lda TMP1
    sta $d401,y
    lda TMP0
    sta $d404,y
    rts                         ; wavetable owns this tick
@wt_end:
    lda #0
    sta V_WT_ACTIVE,x
    ldy sid_voff,x
@normal_ctrl:
    lda V_CTRL,x
    sta $d404,y
@skip_ctrl:

    ; --- 3. 16-bit exponential portamento / glide ---
    lda V_GLIDE,x
    beq @snap_freq

    ; diff = V_TARG - V_FREQ (signed 16-bit in TMP0/TMP1)
    sec
    lda V_TARG_LO,x
    sbc V_FREQ_LO,x
    sta TMP0
    lda V_TARG_HI,x
    sbc V_FREQ_HI,x
    sta TMP1
    ora TMP0
    beq @freq_ready             ; already at target

    ; Arithmetic shift right TMP1:TMP0 by V_GLIDE,x bits
    ; (high byte stays in A: these loops run on every voice of a gliding chord)
    ldy V_GLIDE,x
    lda TMP1
@glide_shift:
    cmp #$80                    ; carry = sign bit
    ror a
    ror TMP0
    dey
    bne @glide_shift
    sta TMP1

    ; Guarantee minimum step of +1 or -1 so glide never stalls short of target
    ora TMP0
    bne @add_step
    ; diff was non-zero but shifted to 0 -> step by +/-1 based on original sign
    sec
    lda V_TARG_LO,x
    sbc V_FREQ_LO,x
    lda V_TARG_HI,x
    sbc V_FREQ_HI,x
    bmi @step_neg1
    lda #1
    sta TMP0
    lda #0
    sta TMP1
    beq @add_step
@step_neg1:
    lda #$ff
    sta TMP0
    sta TMP1
@add_step:
    clc
    lda V_FREQ_LO,x
    adc TMP0
    sta V_FREQ_LO,x
    lda V_FREQ_HI,x
    adc TMP1
    sta V_FREQ_HI,x
    jmp @freq_ready

@snap_freq:
    lda V_TARG_LO,x
    sta V_FREQ_LO,x
    lda V_TARG_HI,x
    sta V_FREQ_HI,x

@freq_ready:
    ; Apply signed 8-bit detune (V_DETUNE,x)
    ldy #0                      ; Y = sign extension
    lda V_DETUNE,x
    bpl :+
    dey
:   clc
    adc V_FREQ_LO,x
    sta TMP2
    tya
    adc V_FREQ_HI,x
    sta TMP3

    ; Optional Prophet-5 Poly-Mod -> Voice 0 pitch
    cpx #0
    bne @write_freq
    lda POLYMOD_CFG
    and #$0c                    ; bit 2 (OSC3) or bit 3 (ENV3)
    beq @write_freq
    jsr apply_polymod_pitch
@write_freq:
    ldy sid_voff,x
    lda TMP2
    sta $d400,y
    lda TMP3
    sta $d401,y

    ; --- 4. 12-bit Pulse Width + PWM LFO ---
    lda V_PWM_DEPTH,x
    beq @write_base_pw

    clc
    lda V_PWM_PHASE,x
    adc V_PWM_RATE,x
    sta V_PWM_PHASE,x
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
    ; Scale by V_PWM_DEPTH,x (shift left depth bits, high byte in A)
    ldy V_PWM_DEPTH,x
@pwm_scale:
    asl TMP0
    rol a
    dey
    bne @pwm_scale
    sta TMP1

    clc
    lda V_PW_LO,x
    adc TMP0
    sta TMP2
    lda V_PW_HI,x
    adc TMP1
    sta TMP3

    ; Clamp 12-bit PW to $0080..$0F80 so pulse never disappears
    lda TMP3
    bmi @pw_clamp_lo
    cmp #$0f
    bcc @write_pw_mod
    lda #$0f
    sta TMP3
    lda #$80
    sta TMP2
    bne @write_pw_mod
@pw_clamp_lo:
    lda #$00
    sta TMP3
    lda #$80
    sta TMP2
@write_pw_mod:
    ldy sid_voff,x
    lda TMP2
    sta $d402,y
    lda TMP3
    sta $d403,y
    rts

@write_base_pw:
    ldy sid_voff,x
    lda V_PW_LO,x
    sta $d402,y
    lda V_PW_HI,x
    sta $d403,y
    rts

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

    ; Compare against sustain target (F_ENV_SUS << 3)
    lda F_ENV_SUS
    sta TMP0
    lda #0
    asl TMP0
    rol a
    asl TMP0
    rol a
    asl TMP0
    rol a
    sta TMP1                    ; sustain target in TMP1:TMP0
    lda F_ENV_HI
    cmp TMP1
    bcc @f_dec_clamp
    bne @f_env_done
    lda F_ENV_LO
    cmp TMP0
    bcs @f_env_done
@f_dec_clamp:
    ; Latch sustain level and enter Sustain (3)
    lda F_ENV_SUS
    sta TMP0
    lda #0
    asl TMP0
    rol a
    asl TMP0
    rol a
    asl TMP0
    rol a
    sta F_ENV_HI
    lda TMP0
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

    ; --- 2. Start 16-bit signed accumulator TMP2:TMP3 with F_BASE ---
    lda F_BASE_LO
    sta TMP2
    lda F_BASE_HI
    sta TMP3

    ; --- 3. Add scaled Filter ADSR ---
    lda F_ENV_DEPTH
    bmi @skip_f_env             ; $FF = disabled
    tay
    lda F_ENV_LO
    sta TMP0
    lda F_ENV_HI
    sta TMP1
    cpy #0
    beq @add_f_env
@f_env_shr:
    lsr TMP1
    ror TMP0
    dey
    bne @f_env_shr
@add_f_env:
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
    sta TMP1
@kt_shl:
    asl TMP0
    rol TMP1
    dey
    bne @kt_shl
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
    sta TMP1
    ldy F_SH_SLEW
    beq @f_sh_slew_add
@f_sh_slew_sh:
    lda TMP1
    cmp #$80
    ror TMP1
    ror TMP0
    dey
    bne @f_sh_slew_sh
@f_sh_slew_add:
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
:   sta TMP1
    ldy F_LFO_DEPTH
    beq @f_lfo_add
@f_lfo_sh:
    asl TMP0
    rol TMP1
    dey
    bne @f_lfo_sh
@f_lfo_add:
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
    and #$07
    sta $d415                   ; low 3 bits of 11-bit cutoff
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
    sta $d416                   ; high 8 bits of 11-bit cutoff

    lda F_RES_ROUTE
    sta $d417
    lda F_MODE_VOL
    sta $d418
    rts
