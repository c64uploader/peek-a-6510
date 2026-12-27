; ============================================================================
; Peek-a-SID: three sound prototypes, about 11 seconds each, looping
; ============================================================================
.enum
    INST_FORMANT                ; choir
    INST_SINGER
    INST_PITCH
    INST_ENGINE                 ; filter FM
    INST_HORN
    INST_MODULATOR
    INST_SWELL_A                ; brass
    INST_SWELL_B
    INST_STAB_A
    INST_STAB_B
    INST_TIMPANI
    INST_ROLL
.endenum
.enum
    SCENE_A
    SCENE_E
    SCENE_I
    SCENE_O
    SCENE_U
    SCENE_FM_LOW
    SCENE_FM_RISE
    SCENE_DARK
    SCENE_WARM
    SCENE_BRIGHT
    SCENE_STAB
    SCENE_FADE
.endenum
.enum
    PAT_VOWELS
    PAT_MELODY
    PAT_ALTO
    PAT_PITCH
    PAT_RIFF
    PAT_HORN
    PAT_MOD_OFF
    PAT_MOD_ON
    PAT_CRESCENDO
    PAT_STAB_A
    PAT_STAB_B
    PAT_TIMPANI
.endenum

SONG_COUNT = 3
song_lo:    .lobytes song_choir, song_fm_ab, song_brass
song_hi:    .hibytes song_choir, song_fm_ab, song_brass
song_fm:    .byte 0, 112, 0
title_lo:   .lobytes title_choir, title_fm, title_brass
title_hi:   .hibytes title_choir, title_fm, title_brass
title_choir:
    title "    PEEK-A-SID  A: VOWEL CHOIR"
title_fm:
    title "    PEEK-A-SID  B: FILTER FM  OFF / ON"
title_brass:
    title "    PEEK-A-SID  C: BRASS AND TIMPANI"

pattern_lo: .lobytes pat_vowels, pat_melody, pat_alto, pat_pitch, pat_riff, pat_horn, pat_mod_off, pat_mod_on, pat_crescendo, pat_stab_a, pat_stab_b, pat_timpani
pattern_hi: .hibytes pat_vowels, pat_melody, pat_alto, pat_pitch, pat_riff, pat_horn, pat_mod_off, pat_mod_on, pat_crescendo, pat_stab_a, pat_stab_b, pat_timpani

; ----------------------------------------------------------------------------
; A. Two-formant choir, 4 bars. Voice 2 is silent and only sets the pitch: it
; hard-syncs voice 0, a triangle whose own frequency is the second formant.
; Voice 1, a saw through the band-pass, sings the first formant: in unison for
; two bars, then a second part. Vowel = note of voice 0 + scene.
; ----------------------------------------------------------------------------
song_choir:
    .byte 36                    ; 84 BPM, step = 16th
    .addr order_vowels, order_singer, order_pitch
order_vowels:
    or_inst INST_FORMANT
@loop:
    or_play PAT_VOWELS, 0, 0
    or_loop order_vowels, @loop
order_singer:
    or_inst INST_SINGER
@loop:
    or_play PAT_MELODY, 0, 0
    or_play PAT_ALTO, 0, 0
    or_loop order_singer, @loop
order_pitch:
    or_inst INST_PITCH
@loop:
    or_play PAT_PITCH, 0, 0
    or_loop order_pitch, @loop

; second formant as the nearest note: A 1047, E 1661, I 1760, O 740, U 587 Hz
F2_A = 60
F2_E = 68
F2_I = 69
F2_O = 54
F2_U = 50
pat_vowels:
    ev_scene SCENE_A
    .byte DUR+8, F2_A
    ev_scene SCENE_E
    .byte DUR+4, LEG+F2_E
    ev_scene SCENE_I
    .byte LEG+F2_I
    ev_scene SCENE_O
    .byte F2_O
    ev_scene SCENE_U
    .byte LEG+F2_U
    ev_scene SCENE_A
    .byte DUR+7, LEG+F2_A, DUR+1, EV_RELEASE
    .byte DUR+8, F2_A
    ev_scene SCENE_O
    .byte DUR+4, LEG+F2_O
    ev_scene SCENE_E
    .byte LEG+F2_E
    ev_scene SCENE_I
    .byte F2_I
    ev_scene SCENE_U
    .byte LEG+F2_U
    ev_scene SCENE_O
    .byte DUR+7, LEG+F2_O, DUR+1, EV_RELEASE, PAT_END
pat_melody:                     ; C - Eb D | C B C
    .byte DUR+8, 24, DUR+4, LEG+27, LEG+26
    .byte 24, LEG+23, DUR+7, LEG+24, DUR+1, EV_RELEASE, PAT_END
pat_alto:                       ; Eb - D C | B G G, under G - F Eb | D B C
    .byte DUR+8, 27, DUR+4, LEG+26, LEG+24
    .byte 23, LEG+19, DUR+7, LEG+19, DUR+1, EV_RELEASE, PAT_END
pat_pitch:
    .byte DUR+8, 24, DUR+4, LEG+27, LEG+26, LEG+24, LEG+23, DUR+8, LEG+24
    .byte LEG+31, DUR+4, LEG+29, LEG+27, LEG+26, LEG+23, DUR+8, LEG+24, PAT_END

; ----------------------------------------------------------------------------
; B. Filter FM: the same 2 bars without and with it. Voice 2 is a silent
; triangle on $08B7, exactly 1/47 of the FM sample rate.
; ----------------------------------------------------------------------------
song_fm_ab:
    .byte 32                    ; 94 BPM, step = 16th
    .addr order_riff, order_horn, order_mod
order_riff:
    or_inst INST_ENGINE
@loop:
    or_play PAT_RIFF, 0, 0
    or_loop order_riff, @loop
order_horn:
    or_inst INST_HORN
@loop:
    or_play PAT_HORN, 0, 0
    or_loop order_horn, @loop
order_mod:
    or_inst INST_MODULATOR
@loop:
    or_play PAT_MOD_OFF, 0, 0
    or_play PAT_MOD_ON, 0, 0
    or_loop order_mod, @loop
pat_riff:                       ; 2 bars of held notes; the filter opens and closes
    ev_scene SCENE_FM_RISE
    .byte DUR+6, 12, DUR+2, 19, DUR+4, 15, 18
    ev_scene SCENE_FM_LOW
    .byte DUR+6, 12, DUR+2, 11, DUR+8, 7, PAT_END
pat_horn:
    .byte DUR+8, 31, LEG+30, LEG+27, LEG+26, PAT_END
pat_mod_off:
    ev_fm 0
    ev_long 32
    .byte 24, PAT_END
pat_mod_on:
    ev_fm 1
    ev_long 32
    .byte EV_REST, PAT_END

; ----------------------------------------------------------------------------
; C. Drawn brass swell over tuned timpani, 4 bars. The crescendo is one note:
; attack, hold (release F), attack again, while the scenes open the filter.
; ----------------------------------------------------------------------------
song_brass:
    .byte 20                    ; 75 BPM, step = 32nd
    .addr order_brass_a, order_brass_b, order_timpani
order_brass_a:
    or_inst INST_SWELL_A
    or_play PAT_CRESCENDO, 0, 0
    or_inst INST_STAB_A
    or_play PAT_STAB_A, 0, 0
    or_loop order_brass_a, order_brass_a
order_brass_b:
    or_inst INST_SWELL_B
    or_play PAT_CRESCENDO, 0, 0
    or_inst INST_STAB_B
    or_play PAT_STAB_B, 0, 0
    or_loop order_brass_b, order_brass_b
order_timpani:
    or_play PAT_TIMPANI, 0, 0
    or_loop order_timpani, order_timpani
pat_crescendo:                  ; C ........ | C B Bb A
    ev_scene SCENE_DARK
    .byte DUR+12, 24, DUR+6, EV_RELEASE
    ev_scene SCENE_WARM
    .byte DUR+8, LEG+24, DUR+6, EV_RELEASE
    ev_scene SCENE_BRIGHT
    .byte DUR+12, LEG+24, DUR+8, LEG+23, DUR+6, LEG+22, LEG+21, PAT_END
pat_stab_a:                     ; Ab | G | Cm
    ev_scene SCENE_STAB
    .byte DUR+8, 27, DUR+4, 27, 24, DUR+8, 26, 23
    .byte DUR+20, 27
    ev_scene SCENE_FADE
    .byte DUR+4, EV_REST, DUR+8, EV_RELEASE, PAT_END
pat_stab_b:
    .byte DUR+8, 20, DUR+4, 20, 20, DUR+8, 19, 19
    .byte DUR+24, 24, DUR+8, EV_RELEASE, PAT_END
pat_timpani:
    ev_inst INST_TIMPANI
    .byte DUR+24, EV_REST, DUR+8, 12, 12, 7        ; the swell starts alone
    ev_inst INST_ROLL           ; 32nds, 16 strokes
    .byte DUR+1, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7
    ev_inst INST_TIMPANI
    .byte DUR+8, 8, DUR+4, 8, 8, DUR+8, 7
    ev_inst INST_ROLL
    .byte DUR+1, 7, 7, 7, 7, 7, 7, 7, 7
    ev_inst INST_TIMPANI
    .byte DUR+4, 12, 7, DUR+8, 12, DUR+16, 12, PAT_END

inst_lo:    .lobytes i_formant, i_singer, i_pitch, i_engine, i_horn, i_modulator, i_swell_a, i_swell_b, i_stab_a, i_stab_b, i_timpani, i_roll
inst_hi:    .hibytes i_formant, i_singer, i_pitch, i_engine, i_horn, i_modulator, i_swell_a, i_swell_b, i_stab_a, i_stab_b, i_timpani, i_roll
;                       ctrl  AD   SR  glide det  PW   rate depth phase table       flags
i_formant:   instrument $12, $8a, $79, 4,   0, $800, 0,  0,    0, 0,             0
i_singer:    instrument $20, $7a, $f9, 3,   4, $800, 0,  0,    0, tb_vibrato,    0
i_pitch:     instrument $10, $00, $f0, 3,   0, $800, 0,  0,    0, tb_vibrato,    0
i_engine:    instrument $20, $08, $f7, 0,   6, $800, 0,  0,    0, 0,             0
i_horn:      instrument $40, $48, $d8, 4,  -6, $800, 1,  3,    0, 0,             I_PWM_RUN
i_modulator: instrument $10, $00, $f0, 0,   0, $800, 0,  0,    0, tb_modulator,  0
i_swell_a:   instrument $20, $c0, $ff, 3,  10, $800, 0,  0,    0, 0,             0
i_swell_b:   instrument $40, $c0, $ff, 3, -10, $800, 1,  3,    0, 0,             I_PWM_RUN
i_stab_a:    instrument $20, $09, $f9, 0,  10, $800, 0,  0,    0, 0,             I_FILTER
i_stab_b:    instrument $40, $09, $f9, 0, -10, $800, 1,  3,    0, 0,             I_PWM_RUN
i_timpani:   instrument $10, $0b, $0b, 0,   0, $800, 0,  0,    0, tb_skin,       0
i_roll:      instrument $10, $09, $09, 0,   0, $800, 0,  0,    0, tb_skin,       0

tb_vibrato:                     ; straight for 0.25 s, then about 5.6 Hz
    tb_rel KEEP, 0, 50
@wave:
    tb_ofs KEEP, 7, 6
    tb_ofs KEEP, 12, 6
    tb_ofs KEEP, 7, 6
    tb_ofs KEEP, -7, 6
    tb_ofs KEEP, -12, 6
    tb_ofs KEEP, -7, 6
    tb_loop 1
tb_modulator:
    tb_abs KEEP, $08b7, 63
    tb_loop 0
tb_skin:                        ; mallet click, then a fall onto the written note
    tb_ofs $81, $1800, 1
    tb_ofs KEEP, 500, 2
    tb_ofs KEEP, 220, 2
    tb_ofs KEEP, 90, 3
    tb_ofs KEEP, 30, 5
    tb_end

scene_lo:   .lobytes s_a, s_e, s_i, s_o, s_u, s_fm_low, s_fm_rise, s_dark, s_warm, s_bright, s_stab, s_fade
scene_hi:   .hibytes s_a, s_e, s_i, s_o, s_u, s_fm_low, s_fm_rise, s_dark, s_warm, s_bright, s_stab, s_fade
; First formants for the 8580: 600, 400, 250, 400, 350 Hz. OFF3 | BP, voice 1 only.
;               cutoff  res  mode kt  atk dec sus rel dep lfo rate dep shr slew poly dep cgl
s_a:        scene   66, $f2, $af, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  4
s_e:        scene   44, $f2, $af, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  4
s_i:        scene   27, $f2, $af, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  4
s_o:        scene   44, $f2, $af, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  4
s_u:        scene   38, $f2, $af, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  4
s_fm_low:   scene   40, $f3, $bf, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_fm_rise:  scene  400, $f3, $bf, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_dark:     scene   30, $57, $17, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  6
s_warm:     scene   90, $57, $1a, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_bright:   scene  260, $57, $1d, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_stab:     scene  200, $47, $1f, 0, 90,  4, 60,  3,  0,  0,  0,   0,  0,  0,   0,   0,  4
s_fade:     scene   30, $67, $1f, 0, 60,  5, 40,  3,  1,  0,  0,   0,  0,  0,   0,   0,  7
