; ============================================================================
; Clockwork SID: a chromatic lament in four movements, for the 8580
; ============================================================================
; One ground bass, C B Bb A Ab G F G, one note per bar, carries every movement:
;   I    Funeral Brass      75 BPM   timpani, then the bass, then brass swells
;   II   Surreal Choir      84 BPM   vowel choir and notch phaser take turns
;   III  Modular Automaton  94 BPM   ring-mod bells, sample & hold, filter FM
;   IV   Grand Finale      116 BPM   suspense bar, walking bass, echo, C major
; The order lists run on from one movement to the next. SPACE starts any of them.
; ============================================================================
.enum
    INST_TIMPANI
    INST_ROLL
    INST_SUB
    INST_SWELL_A
    INST_SWELL_B
    INST_STAB_A
    INST_STAB_B
    INST_FORMANT
    INST_SINGER
    INST_PITCH
    INST_SHIMMER
    INST_PAD_A
    INST_PAD_B
    INST_PAD_C
    INST_CASCADE
    INST_DRONE
    INST_BELL
    INST_PLUCK
    INST_SPARKLE
    INST_ENGINE
    INST_HORN
    INST_MODULATOR
    INST_WALK
    INST_LEAD
    INST_ECHO
    INST_SOAR
    INST_ARP_MAJOR
    INST_ARP_MINOR
    INST_ARP_SEVENTH
    INST_LAST_HIGH
    INST_LAST_MID
    INST_LAST_LOW
.endenum
.define instruments_1 i_timpani, i_roll, i_sub, i_swell_a, i_swell_b, i_stab_a, i_stab_b
.define instruments_2 i_formant, i_singer, i_pitch, i_shimmer, i_pad_a, i_pad_b, i_pad_c, i_cascade
.define instruments_3 i_drone, i_bell, i_pluck, i_sparkle, i_engine, i_horn, i_modulator
.define instruments_4 i_walk, i_lead, i_echo, i_soar, i_arp_major, i_arp_minor, i_arp_seventh
.define instruments_5 i_last_high, i_last_mid, i_last_low

SONG_COUNT = 4
song_lo:    .lobytes movement_1, movement_2, movement_3, movement_4
song_hi:    .hibytes movement_1, movement_2, movement_3, movement_4
song_fm:    .byte 112, 112, 112, 112
title_lo:   .lobytes title_1, title_2, title_3, title_4
title_hi:   .hibytes title_1, title_2, title_3, title_4
title_1:
    title "    CLOCKWORK SID    I. FUNERAL BRASS"
title_2:
    title "    CLOCKWORK SID   II. SURREAL CHOIR"
title_3:
    title "   CLOCKWORK SID  III. MODULAR AUTOMATON"
title_4:
    title "    CLOCKWORK SID   IV. GRAND FINALE"

; Scenes: number, then parameters, in one place
.enum
    SCENE_DARK
    SCENE_WARM
    SCENE_BRIGHT
    SCENE_FULL
    SCENE_STAB
    SCENE_A
    SCENE_E
    SCENE_O
    SCENE_U
    SCENE_A2                    ; voice 2 audible
    SCENE_I2
    SCENE_O2
    SCENE_NOTCH
    SCENE_NOTCH_LPBP
    SCENE_NOTCH_BP
    SCENE_SLEW
    SCENE_STEP
    SCENE_FM_OPEN
    SCENE_FM_CLOSE
    SCENE_HUSH
    SCENE_HUSH_OPEN
    SCENE_HUSH_RISE
    SCENE_WALK
    SCENE_CLIMAX
    SCENE_RADIANT
    SCENE_CLOSING_1
    SCENE_CLOSING_2
    SCENE_CLOSING_3
    SCENE_CLOSING_4
    SCENE_CLOSING_5
    SCENE_CLOSING_6
.endenum
.define scenes_1 s_dark, s_warm, s_bright, s_full, s_stab, s_a, s_e, s_o, s_u, s_a2, s_i2, s_o2
.define scenes_2 s_notch, s_notch_lpbp, s_notch_bp, s_slew, s_step, s_fm_open, s_fm_close
.define scenes_3 s_hush, s_hush_open, s_hush_rise, s_walk, s_climax, s_radiant
.define scenes_4 s_closing_1, s_closing_2, s_closing_3, s_closing_4, s_closing_5, s_closing_6

.enum
    PAT_FUNERAL
    PAT_FUNERAL_ROLL
    PAT_I_TOP
    PAT_I_SUB
    PAT_I_LOW
    PAT_II_VOWELS_1
    PAT_II_SINGER_1
    PAT_II_PITCH_1
    PAT_II_VOWELS_2
    PAT_II_SINGER_2
    PAT_II_PITCH_2
    PAT_II_PADS_1A
    PAT_II_PADS_1B
    PAT_II_PADS_2A
    PAT_II_PADS_2B
    PAT_GROUND_1
    PAT_GROUND_2
    PAT_GROUND_3
    PAT_GROUND_4
    PAT_WALK_C
    PAT_WALK_B
    PAT_WALK_BB
    PAT_WALK_A
    PAT_WALK_AB
    PAT_WALK_G
    PAT_WALK_F
    PAT_WALK_G7
    PAT_III_START
    PAT_III_STEP
    PAT_III_SILENCE
    PAT_III_SPARKLE
    PAT_III_FM_BASS
    PAT_III_FM_HORN
    PAT_III_FM_MOD
    PAT_IV_HUSH_ROLL
    PAT_IV_HUSH_TOP
    PAT_IV_HUSH_LOW
    PAT_IV_START
    PAT_IV_THEME
    PAT_IV_SOAR
    PAT_IV_ARPS
    PAT_IV_CLIMAX
    PAT_IV_SLOWER
    PAT_IV_LAST_HIGH
    PAT_IV_LAST_MID
    PAT_IV_LAST_LOW
.endenum
.define patterns_1 pat_funeral, pat_funeral_roll, pat_i_top, pat_i_sub, pat_i_low
.define patterns_2 pat_ii_vowels_1, pat_ii_singer_1, pat_ii_pitch_1
.define patterns_3 pat_ii_vowels_2, pat_ii_singer_2, pat_ii_pitch_2
.define patterns_4 pat_ii_pads_1a, pat_ii_pads_1b, pat_ii_pads_2a, pat_ii_pads_2b
.define patterns_5 pat_ground_1, pat_ground_2, pat_ground_3, pat_ground_4
.define patterns_6 pat_walk_c, pat_walk_b, pat_walk_bb, pat_walk_a
.define patterns_7 pat_walk_ab, pat_walk_g, pat_walk_f, pat_walk_g7
.define patterns_8 pat_iii_start, pat_iii_step, pat_iii_silence, pat_iii_sparkle
.define patterns_9 pat_iii_fm_bass, pat_iii_fm_horn, pat_iii_fm_mod
.define patterns_10 pat_iv_hush_roll, pat_iv_hush_top, pat_iv_hush_low, pat_iv_start
.define patterns_11 pat_iv_theme, pat_iv_soar, pat_iv_arps, pat_iv_climax, pat_iv_slower
.define patterns_12 pat_iv_last_high, pat_iv_last_mid, pat_iv_last_low
pattern_lo:
    .lobytes patterns_1
    .lobytes patterns_2
    .lobytes patterns_3
    .lobytes patterns_4
    .lobytes patterns_5
    .lobytes patterns_6
    .lobytes patterns_7
    .lobytes patterns_8
    .lobytes patterns_9
    .lobytes patterns_10
    .lobytes patterns_11
    .lobytes patterns_12
pattern_hi:
    .hibytes patterns_1
    .hibytes patterns_2
    .hibytes patterns_3
    .hibytes patterns_4
    .hibytes patterns_5
    .hibytes patterns_6
    .hibytes patterns_7
    .hibytes patterns_8
    .hibytes patterns_9
    .hibytes patterns_10
    .hibytes patterns_11
    .hibytes patterns_12
inst_lo:
    .lobytes instruments_1
    .lobytes instruments_2
    .lobytes instruments_3
    .lobytes instruments_4
    .lobytes instruments_5
inst_hi:
    .hibytes instruments_1
    .hibytes instruments_2
    .hibytes instruments_3
    .hibytes instruments_4
    .hibytes instruments_5
scene_lo:
    .lobytes scenes_1
    .lobytes scenes_2
    .lobytes scenes_3
    .lobytes scenes_4
scene_hi:
    .hibytes scenes_1
    .hibytes scenes_2
    .hibytes scenes_3
    .hibytes scenes_4

; ============================================================================
; I. Funeral Brass. Step = 32nd, 32 steps per bar.
; ============================================================================
movement_1:
    .byte 20
    .addr order_1_0, order_1_1, order_1_2
order_1_0:
    or_play PAT_I_TOP, 0, 0
    or_jump order_2_0
order_1_1:
    or_play PAT_I_SUB, 0, 0
    or_play PAT_I_LOW, 0, 0
    or_jump order_2_1
order_1_2:                      ; the ground on tuned timpani
    or_play PAT_FUNERAL, 12, 0
    or_play PAT_FUNERAL, 11, 0
    or_play PAT_FUNERAL, 10, 0
    or_play PAT_FUNERAL_ROLL, 9, 0
    or_play PAT_FUNERAL, 8, 0
    or_play PAT_FUNERAL, 7, 0
    or_play PAT_FUNERAL, 5, 0
    or_play PAT_FUNERAL_ROLL, 7, 0
    or_jump order_2_2

pat_funeral:                    ; dum - - - - dum dum
    ev_inst INST_TIMPANI
    .byte DUR+20, 0, DUR+4, 0, DUR+8, 0, PAT_END
pat_funeral_roll:
    ev_inst INST_TIMPANI
    .byte DUR+12, 0, DUR+4, 0
    ev_inst INST_ROLL
    .byte DUR+1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, PAT_END
pat_i_top:
    ev_song 0
    ev_tempo 20
    ev_fm 0
    ev_scene SCENE_DARK
    ev_long 64
    .byte EV_RELEASE
    ev_scene SCENE_WARM
    .byte EV_RELEASE
    ev_scene SCENE_BRIGHT       ; bar 5: Eb, one drawn crescendo to G
    ev_inst INST_SWELL_A
    .byte DUR+14, 27, DUR+4, EV_RELEASE, DUR+14, LEG+27
    ev_scene SCENE_FULL
    .byte DUR+4, EV_RELEASE, DUR+28, LEG+31
    ev_scene SCENE_STAB         ; Ab C | B D
    ev_inst INST_STAB_A
    .byte DUR+16, 32, 36, DUR+24, 35, DUR+8, 38, PAT_END
pat_i_sub:                      ; the ground, C B
    ev_inst INST_SUB
    ev_long 32
    .byte 24, LEG+23, PAT_END
pat_i_low:
    ev_inst INST_SWELL_B        ; bar 3: D C
    .byte DUR+18, 26, DUR+6, EV_RELEASE, DUR+8, LEG+26
    .byte DUR+6, EV_RELEASE, DUR+26, LEG+24
    .byte DUR+14, 24, DUR+4, EV_RELEASE, DUR+14, LEG+24
    .byte DUR+4, EV_RELEASE, DUR+28, LEG+24
    ev_inst INST_STAB_B
    .byte DUR+16, 24, 29, DUR+24, 26, DUR+8, 29, PAT_END

; ============================================================================
; II. Surreal Choir. Step = 16th from here on, 16 steps per bar.
; ============================================================================
; Choir: voice 2 sets the pitch and hard-syncs voice 0, a triangle whose own
; frequency is the second formant. Voice 1, a saw through the band-pass, sings
; the first formant, first in unison and then a part of its own, the ground.
movement_2:
    .byte 36
    .addr order_2_0, order_2_1, order_2_2
order_2_0:
    or_play PAT_II_VOWELS_1, 0, 0
    or_play PAT_II_PADS_1A, 0, 0
    or_play PAT_II_VOWELS_2, 0, 0
    or_play PAT_II_PADS_2A, 0, 0
    or_jump order_3_0
order_2_1:
    or_inst INST_SINGER
    or_play PAT_II_SINGER_1, 0, 0
    or_play PAT_II_PADS_1B, 0, 0
    or_inst INST_SINGER
    or_play PAT_II_SINGER_2, 0, 0
    or_play PAT_II_PADS_2B, 0, 0
    or_jump order_3_1
order_2_2:
    or_inst INST_PITCH
    or_play PAT_II_PITCH_1, 0, 0
    or_inst INST_PAD_C
    or_play PAT_GROUND_2, 12, 0
    or_inst INST_SHIMMER
    or_play PAT_II_PITCH_2, 0, 0
    or_inst INST_PAD_C
    or_play PAT_GROUND_4, 12, 0
    or_jump order_3_2

F2_A = 60                       ; second formant as the nearest note, for the 8580
F2_E = 68
F2_I = 69
F2_O = 54
F2_U = 50
pat_ii_vowels_1:
    ev_song 1
    ev_tempo 36
    ev_inst INST_FORMANT
    ev_scene SCENE_A
    .byte DUR+8, F2_A
    ev_scene SCENE_O
    .byte LEG+F2_O
    ev_scene SCENE_E
    .byte F2_E
    ev_scene SCENE_U
    .byte DUR+7, LEG+F2_U, DUR+1, EV_RELEASE, PAT_END
pat_ii_pitch_1:                 ; C  Eb D | G  F D
    .byte DUR+8, 24, DUR+4, LEG+27, LEG+26, DUR+8, LEG+31, DUR+4, LEG+29, LEG+26, PAT_END
pat_ii_singer_1:                ; unison  | B, the ground
    .byte DUR+8, 24, DUR+4, LEG+27, LEG+26, DUR+15, 23, DUR+1, EV_RELEASE, PAT_END
pat_ii_vowels_2:
    ev_inst INST_FORMANT
    ev_scene SCENE_I2
    .byte DUR+8, F2_I
    ev_scene SCENE_A2
    .byte LEG+F2_A
    ev_scene SCENE_O2
    .byte F2_O
    ev_scene SCENE_A2
    .byte DUR+7, LEG+F2_A, DUR+1, EV_RELEASE, PAT_END
pat_ii_pitch_2:                 ; Ab  G Eb | C  B
    .byte DUR+8, 32, DUR+4, LEG+31, LEG+27, DUR+8, LEG+36, LEG+35, PAT_END
pat_ii_singer_2:                ; unison   | G, the ground
    .byte DUR+8, 32, DUR+4, LEG+31, LEG+27, DUR+15, 19, DUR+1, EV_RELEASE, PAT_END
pat_ii_pads_1a:                 ; G - F over Bb - A
    ev_scene SCENE_NOTCH
    ev_inst INST_PAD_A
    .byte DUR+16, 31
    ev_scene SCENE_NOTCH_LPBP
    .byte LEG+29, PAT_END
pat_ii_pads_1b:                 ; D - C
    ev_inst INST_PAD_B
    .byte DUR+16, 38, LEG+36, PAT_END
pat_ii_pads_2a:                 ; Ab, then arpeggios lift into the next movement
    ev_scene SCENE_NOTCH_BP
    ev_inst INST_PAD_A
    .byte DUR+16, 32
    ev_scene SCENE_NOTCH
    ev_inst INST_CASCADE
    .byte DUR+8, 43, 55, PAT_END
pat_ii_pads_2b:                 ; C - D
    ev_inst INST_PAD_B
    .byte DUR+16, 36, LEG+38, PAT_END

; The ground, one note per bar
pat_ground_1:
    .byte DUR+16, 12, LEG+11, PAT_END
pat_ground_2:
    .byte DUR+16, 10, LEG+9, PAT_END
pat_ground_3:
    .byte DUR+16, 8, LEG+7, PAT_END
pat_ground_4:
    .byte DUR+16, 5, LEG+7, PAT_END

; ============================================================================
; III. Modular Automaton. The bells play the finale's walking bass three octaves
; up; a second voice answers one 16th later. Then two bars of filter FM.
; ============================================================================
movement_3:
    .byte 32
    .addr order_3_0, order_3_1, order_3_2
order_3_0:
    or_inst INST_DRONE          ; also the ring modulator of the bells
    or_play PAT_III_START, 0, 0
    or_play PAT_GROUND_1, 0, 0
    or_play PAT_GROUND_2, 0, 0
    or_play PAT_III_STEP, 0, 0
    or_play PAT_GROUND_3, 0, 0
    or_play PAT_III_FM_BASS, 0, 0
    or_jump order_4_0
order_3_1:
    or_inst INST_BELL
    or_play PAT_WALK_C, 36, 0
    or_play PAT_WALK_B, 36, 0
    or_play PAT_WALK_BB, 36, 0
    or_play PAT_WALK_A, 36, 0
    or_play PAT_WALK_AB, 36, 0
    or_play PAT_WALK_G, 36, 0
    or_play PAT_III_FM_HORN, 0, 0
    or_jump order_4_1
order_3_2:
    or_play PAT_III_SILENCE, 0, 0
    or_inst INST_PLUCK
    or_play PAT_WALK_B, 24, 1
    or_play PAT_WALK_BB, 24, 0
    or_play PAT_WALK_A, 24, 0
    or_play PAT_III_SPARKLE, 0, 0
    or_play PAT_III_FM_MOD, 0, 0
    or_jump order_4_2
pat_iii_start:
    ev_song 2
    ev_tempo 32
    ev_scene SCENE_SLEW
    .byte PAT_END
pat_iii_step:
    ev_scene SCENE_STEP
    .byte PAT_END
pat_iii_silence:
    .byte DUR+16, EV_RELEASE, PAT_END
pat_iii_sparkle:                ; 31 steps: back in time after the delay
    ev_inst INST_SPARKLE
    .byte DUR+3, 44, DUR+4, 51, 48, 56
    .byte 43, 48, 51, 55, PAT_END
pat_iii_fm_bass:                ; F - Ab C | G - B D
    ev_scene SCENE_FM_OPEN
    ev_inst INST_ENGINE
    .byte DUR+6, 17, DUR+2, 24, DUR+4, 20, 17
    ev_scene SCENE_FM_CLOSE
    .byte DUR+6, 19, DUR+2, 26, DUR+4, 23, DUR+3, 19, DUR+1, EV_RELEASE, PAT_END
pat_iii_fm_horn:
    ev_inst INST_HORN
    .byte DUR+8, 44, DUR+4, LEG+41, LEG+48, DUR+8, LEG+47, DUR+7, LEG+50, DUR+1, EV_RELEASE, PAT_END
pat_iii_fm_mod:
    ev_inst INST_MODULATOR
    ev_fm 1
    ev_long 32
    .byte 24, PAT_END

; ============================================================================
; IV. Grand Finale. One hushed bar in 32nds, then 116 BPM.
; ============================================================================
movement_4:
    .byte 20
    .addr order_4_0, order_4_1, order_4_2
order_4_0:
    or_play PAT_IV_HUSH_TOP, 0, 0
    or_play PAT_IV_START, 0, 0
    or_inst INST_LEAD
    or_play PAT_IV_THEME, 0, 0
    or_play PAT_IV_CLIMAX, 0, 0
    or_inst INST_SOAR
    or_play PAT_IV_SOAR, 0, 0
    or_play PAT_IV_LAST_HIGH, 0, 0
    or_jump order_1_0
order_4_1:
    or_play PAT_IV_HUSH_LOW, 0, 0
    or_inst INST_ECHO
    or_play PAT_IV_THEME, 0, 3  ; the lead again, 3 steps later
    or_play PAT_IV_ARPS, 0, 0
    or_play PAT_IV_LAST_MID, 0, 0
    or_jump order_1_1
order_4_2:
    or_play PAT_IV_HUSH_ROLL, 0, 0
    or_inst INST_WALK
    or_play PAT_WALK_C, 0, 0
    or_play PAT_WALK_B, 0, 0
    or_play PAT_WALK_BB, 0, 0
    or_play PAT_WALK_A, 0, 0
    or_play PAT_WALK_AB, 0, 0
    or_play PAT_WALK_G, 0, 0
    or_play PAT_WALK_F, 0, 0
    or_play PAT_IV_SLOWER, 0, 0
    or_play PAT_WALK_G7, 0, 0
    or_play PAT_IV_LAST_LOW, 0, 0
    or_jump order_1_2
pat_iv_hush_roll:               ; 32 strokes, out of nothing
    ev_song 3
    ev_tempo 20
    ev_fm 0
    ev_scene SCENE_HUSH
    ev_inst INST_ROLL
    .byte DUR+1, 7, 7, 7, 7, 7, 7, 7, 7
    ev_scene SCENE_HUSH_OPEN
    .byte 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7
    ev_scene SCENE_HUSH_RISE
    .byte 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, PAT_END
pat_iv_hush_top:
    .byte DUR+16, EV_RELEASE
    ev_inst INST_SWELL_A
    .byte 31, PAT_END
pat_iv_hush_low:
    .byte DUR+20, EV_RELEASE
    ev_inst INST_SWELL_B
    .byte DUR+12, 19, PAT_END
pat_iv_start:
    ev_tempo 26
    ev_scene SCENE_WALK
    .byte PAT_END
pat_iv_climax:
    ev_scene SCENE_CLIMAX
    .byte PAT_END

pat_walk_c:                     ; 8ths
    .byte DUR+2, 12, 24, 19, 15, 12, 15, 19, 24, PAT_END
pat_walk_b:
    .byte DUR+2, 11, 23, 19, 14, 11, 14, 19, 23, PAT_END
pat_walk_bb:
    .byte DUR+2, 10, 22, 19, 14, 10, 14, 19, 22, PAT_END
pat_walk_a:
    .byte DUR+2, 9, 21, 17, 12, 9, 12, 17, 21, PAT_END
pat_walk_ab:
    .byte DUR+2, 8, 20, 15, 12, 8, 12, 15, 20, PAT_END
pat_walk_g:
    .byte DUR+2, 7, 19, 15, 12, 7, 12, 15, 19, PAT_END
pat_walk_f:
    .byte DUR+2, 5, 17, 12, 8, 5, 8, 12, 17, PAT_END
pat_walk_g7:                    ; slowing down
    .byte DUR+2, 7, 19, 14, 11
    ev_tempo 34
    .byte 7, 11
    ev_tempo 40
    .byte 14, 17, PAT_END
pat_iv_slower:
    ev_tempo 29
    .byte PAT_END

pat_iv_theme:                   ; 4 bars, a falling sequence over C B Bb A
    .byte DUR+4, 43, DUR+2, 48, LEG+47, 48, 51, DUR+4, 43
    .byte 50, DUR+2, 47, LEG+45, 47, 50, DUR+4, 43
    .byte 46, DUR+2, 50, LEG+48, 46, 43, DUR+4, 38
    .byte 48, DUR+2, 45, LEG+43, 45, 48, DUR+4, 41, PAT_END
pat_iv_soar:                    ; Ab | Cm/G | Fm | G7
    .byte DUR+6, 51, DUR+2, LEG+48, DUR+8, LEG+56
    .byte DUR+6, LEG+55, DUR+2, LEG+51, DUR+8, LEG+48
    .byte DUR+4, 53, LEG+56, DUR+8, LEG+60
    .byte LEG+59, DUR+4, LEG+55, LEG+50, PAT_END
pat_iv_arps:                    ; 61 steps, after the 3 of the echo
    .byte DUR+1, EV_REST
    ev_inst INST_ARP_MAJOR
    .byte DUR+4, 32, 32, 32
    ev_inst INST_ARP_MINOR
    .byte 36, 36, 36, 36, 41, 41, 41, 41
    ev_inst INST_ARP_SEVENTH
    .byte 43, 43, 31, 31, PAT_END

pat_iv_last_high:               ; C major: E, G, C; 40 steps of 40 ticks, 8 s
    ev_scene SCENE_RADIANT
    ev_inst INST_LAST_HIGH
    .byte DUR+8, 52, DUR+4
    .repeat 6, i
        ev_scene SCENE_CLOSING_1 + i
        .byte EV_REST
    .endrepeat
    .byte EV_REST, EV_RELEASE, PAT_END
pat_iv_last_mid:
    ev_inst INST_LAST_MID
    ev_long 36
    .byte 43, DUR+4, EV_RELEASE, PAT_END
pat_iv_last_low:
    ev_inst INST_LAST_LOW
    ev_long 36
    .byte 12, DUR+4, EV_RELEASE, PAT_END

; ============================================================================
; Instruments
; ============================================================================
;                         ctrl  AD   SR  glide det  PW   rate depth phase table   flags
i_timpani:     instrument $10, $0b, $0b, 0,   0, $800, 0,  0,    0, tb_skin,      0
i_roll:        instrument $10, $09, $09, 0,   0, $800, 0,  0,    0, tb_skin,      0
i_sub:         instrument $10, $a9, $c9, 4,   0, $800, 0,  0,    0, 0,            0
i_swell_a:     instrument $20, $c0, $ff, 3,  10, $800, 0,  0,    0, 0,            0
i_swell_b:     instrument $40, $c0, $ff, 3, -10, $800, 1,  3,    0, 0,            I_PWM_RUN
i_stab_a:      instrument $20, $09, $f9, 0,  10, $800, 0,  0,    0, 0,            I_FILTER
i_stab_b:      instrument $40, $09, $f9, 0, -10, $800, 1,  3,    0, 0,            I_PWM_RUN

i_formant:     instrument $12, $8a, $79, 4,   0, $800, 0,  0,    0, 0,            0
i_singer:      instrument $20, $7a, $f9, 3,   4, $800, 0,  0,    0, tb_vibrato,   0
i_pitch:       instrument $10, $00, $f0, 3,   0, $800, 0,  0,    0, tb_vibrato,   0
i_shimmer:     instrument $50, $9a, $79, 3,   0, $800, 1,  3,    0, tb_vibrato,   0
i_pad_a:       instrument $60, $4a, $ca, 5,  -4, $800, 1,  3,    0, 0,            I_PWM_RUN
i_pad_b:       instrument $50, $4a, $ca, 5,   4, $800, 1,  3,  $80, 0,            I_PWM_RUN
i_pad_c:       instrument $40, $4a, $ca, 5,   0, $800, 2,  2,  $40, 0,            I_PWM_RUN
i_cascade:     instrument $40, $09, $a9, 0,   4, $600, 1,  2,    0, tb_cascade,   0

i_drone:       instrument $20, $49, $f9, 5,   3, $800, 0,  0,    0, 0,            0
i_bell:        instrument $54, $0a, $0a, 0,   0, $800, 2,  3,    0, 0,            I_PWM_RUN
i_pluck:       instrument $40, $08, $08, 0,   6, $300, 0,  0,    0, tb_grace,     0
i_sparkle:     instrument $40, $09, $49, 0,   0, $600, 2,  2,    0, tb_sparkle,   I_PWM_RUN
i_engine:      instrument $20, $08, $f7, 0,   6, $800, 0,  0,    0, 0,            0
i_horn:        instrument $40, $28, $d8, 4,  -6, $800, 1,  3,    0, 0,            I_PWM_RUN
i_modulator:   instrument $10, $00, $f0, 0,   0, $800, 0,  0,    0, tb_modulator, 0

i_walk:        instrument $20, $09, $96, 0,   0, $800, 0,  0,    0, 0,            I_FILTER
i_lead:        instrument $40, $09, $a8, 2,   4, $600, 1,  3,    0, 0,            I_PWM_RUN
i_echo:        instrument $40, $09, $36, 2,  -4, $300, 0,  0,    0, 0,            0
i_soar:        instrument $40, $2a, $c9, 3,   4, $700, 1,  3,    0, tb_vibrato_hi, I_PWM_RUN
i_arp_major:   instrument $40, $0a, $89, 0,  -4, $800, 1,  3,    0, tb_major,     I_PWM_RUN
i_arp_minor:   instrument $40, $0a, $89, 0,  -4, $800, 1,  3,    0, tb_minor,     I_PWM_RUN
i_arp_seventh: instrument $40, $0a, $89, 0,  -4, $800, 1,  3,    0, tb_seventh,   I_PWM_RUN
i_last_high:   instrument $20, $2a, $fa, 0,   5, $800, 0,  0,    0, tb_sag_high,  I_FILTER
i_last_mid:    instrument $40, $2a, $fa, 0,  -5, $800, 1,  3,    0, tb_sag_mid,   0
i_last_low:    instrument $20, $0a, $fa, 0,   0, $800, 0,  0,    0, tb_sag_low,   0

; ============================================================================
; Tables
; ============================================================================
tb_skin:                        ; mallet click, then a fall onto the written note
    tb_ofs $81, $1800, 1
    tb_ofs KEEP, 500, 2
    tb_ofs KEEP, 220, 2
    tb_ofs KEEP, 90, 3
    tb_ofs KEEP, 30, 5
    tb_end
tb_vibrato:                     ; straight for 0.25 s, then about 5.6 Hz
    tb_rel KEEP, 0, 50
    tb_ofs KEEP, 7, 6
    tb_ofs KEEP, 12, 6
    tb_ofs KEEP, 7, 6
    tb_ofs KEEP, -7, 6
    tb_ofs KEEP, -12, 6
    tb_ofs KEEP, -7, 6
    tb_loop 1
tb_vibrato_hi:                  ; the same width for notes two octaves higher
    tb_rel KEEP, 0, 40
    tb_ofs KEEP, 40, 6
    tb_ofs KEEP, 70, 6
    tb_ofs KEEP, 40, 6
    tb_ofs KEEP, -40, 6
    tb_ofs KEEP, -70, 6
    tb_ofs KEEP, -40, 6
    tb_loop 1
tb_cascade:                     ; 25 Hz Baroque runs over G7
    tb_rel KEEP, 12, 8
    tb_rel KEEP, 10, 8
    tb_rel KEEP, 7, 8
    tb_rel KEEP, 4, 8
    tb_rel KEEP, 0, 8
    tb_rel KEEP, 4, 8
    tb_rel KEEP, 7, 8
    tb_rel KEEP, 10, 8
    tb_loop 0
tb_grace:                       ; one-shot harpsichord flourish
    tb_rel KEEP, 12, 3
    tb_rel KEEP, 7, 3
    tb_end
tb_sparkle:                     ; hyper-arp that settles
    tb_rel KEEP, 24, 1
    tb_rel KEEP, 19, 1
    tb_rel KEEP, 12, 1
    tb_rel KEEP, 24, 1
    tb_rel KEEP, 19, 1
    tb_rel KEEP, 12, 1
    tb_rel KEEP, 12, 4
    tb_rel KEEP, 7, 4
    tb_rel KEEP, 0, 4
    tb_loop 6
tb_modulator:                   ; 1/47 of the FM sample rate
    tb_abs KEEP, $08b7, 63
    tb_loop 0
tb_major:                       ; 50 Hz chords
    tb_rel KEEP, 0, 4
    tb_rel KEEP, 4, 4
    tb_rel KEEP, 7, 4
    tb_rel KEEP, 12, 4
    tb_loop 0
tb_minor:
    tb_rel KEEP, 0, 4
    tb_rel KEEP, 3, 4
    tb_rel KEEP, 7, 4
    tb_rel KEEP, 12, 4
    tb_loop 0
tb_seventh:
    tb_rel KEEP, 0, 4
    tb_rel KEEP, 4, 4
    tb_rel KEEP, 7, 4
    tb_rel KEEP, 10, 4
    tb_loop 0
; The power fails: in tune for 1.6 s, then falling faster and faster
.macro sag slope
    tb_ofs KEEP, 0, 63
    tb_ofs KEEP, 0, 63
    tb_ofs KEEP, 0, 63
    tb_ofs KEEP, 0, 63
    tb_ofs KEEP, 0, 63
    .repeat 40, i
        tb_slide KEEP, -((slope) * (i + 1) / 40), 6
    .endrepeat
    tb_loop 44
.endmacro
tb_sag_high:
    sag 30
tb_sag_mid:
    sag 10
tb_sag_low:
    sag 3

; ============================================================================
; Scenes
; ============================================================================
; First formants for the 8580: A 600, E 400, I 250, O 400, U 350 Hz
.macro vowel cutoff, mode
    scene cutoff, $f2, mode, 0,  0, 0, 0, 0, $ff,  0, 0, 0, 0, 0,  0, 0,  4
.endmacro
;                 cutoff  res  mode kt  atk dec sus rel dep lfo rate dep shr slew poly dep cgl
s_dark:       scene   40, $57, $1b, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  6
s_warm:       scene   60, $57, $1c, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_bright:     scene  130, $57, $1d, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_full:       scene  300, $57, $1e, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_stab:       scene  200, $47, $1f, 0, 90,  4, 60,  3,  0,  0,  0,   0,  0,  0,   0,   0,  4
s_a:          vowel   66, $af
s_e:          vowel   44, $af
s_o:          vowel   44, $af
s_u:          vowel   38, $af
s_a2:         vowel   66, $2f
s_i2:         vowel   27, $2f
s_o2:         vowel   44, $2f
s_notch:      scene  896, $d7, $5b, 0,  0,  0,  0,  0, $ff, 1,  1,   2,  0,  0,   0,   0,  5
s_notch_lpbp: scene  700, $d7, $3b, 0,  0,  0,  0,  0, $ff, 1,  1,   2,  0,  0,   0,   0,  6
s_notch_bp:   scene  600, $d3, $2b, 0,  0,  0,  0,  0, $ff, 1,  1,   2,  0,  0,   0,   0,  6
s_slew:       scene  200, $f1, $3f, 0,  0,  0,  0,  0, $ff, 3,  0,   0, 15,  3,   0,   0,  5
s_step:       scene  300, $f1, $3f, 0,  0,  0,  0,  0, $ff, 2,  0,   1, 15,  0,   0,   0,  5
s_fm_open:    scene  400, $f3, $bf, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_fm_close:   scene   40, $f3, $bf, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_hush:       scene   16, $47, $14, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  0
s_hush_open:  scene   60, $47, $17, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_hush_rise:  scene  260, $47, $1b, 0,  0,  0,  0,  0, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_walk:       scene   90, $74, $1f, 0, 120, 8, 20,  6,  2,  0,  0,   0,  0,  0,   0,   0,  0
s_climax:     scene  150, $74, $1f, 0, 120, 6, 30,  6,  1,  0,  0,   0,  0,  0,   0,   0,  5
s_radiant:    scene  700, $27, $1f, 0, 60,  2, 90,  2,  1,  0,  0,   0,  0,  0,   0,   0,  4
; The last filter sweep, in stages: one glide alone would close within a second
s_closing_1:  scene  400, $27, $1f, 0, 60,  2, 90,  2, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_closing_2:  scene  220, $27, $1f, 0, 60,  2, 90,  2, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_closing_3:  scene  120, $27, $1f, 0, 60,  2, 90,  2, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_closing_4:  scene   60, $27, $1f, 0, 60,  2, 90,  2, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_closing_5:  scene   25, $27, $1f, 0, 60,  2, 90,  2, $ff, 0,  0,   0,  0,  0,   0,   0,  7
s_closing_6:  scene    0, $27, $1f, 0, 60,  2, 90,  2, $ff, 0,  0,   0,  0,  0,   0,   0,  7
