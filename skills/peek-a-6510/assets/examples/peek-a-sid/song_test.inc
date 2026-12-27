; ============================================================================
; Peek-a-SID: engine test songs. verify.py knows this score and checks it.
; ============================================================================
.enum
    INST_LEAD
    INST_CANON
    INST_TIMPANI
    INST_DRUM_ABS
    INST_CHORD
    INST_FLOURISH
    INST_HYPER
    INST_SWELL
    INST_VIBRATO
    INST_ARP
    INST_BASS
.endenum
.enum
    SCENE_BRASS
    SCENE_NOTCH
    SCENE_HEAVY
    SCENE_SLEW
.endenum
.enum
    PAT_THEME
    PAT_TIMPANI
    PAT_TABLES
    PAT_SWELL
    PAT_HEAVY_A
    PAT_HEAVY_B
.endenum

; Song 0: canon with delay, legato, tempo change, tuned and absolute timpani,
; every table mode, drawn swell. Song 1: the densest texture we
; expect (32nds, lead + chord arp + bass, busy filter), for timing.
SONG_COUNT = 2
song_lo:    .lobytes song_features, song_heavy
song_hi:    .hibytes song_features, song_heavy
song_fm:    .byte 96, 96
title_lo:   .lobytes title_features, title_heavy
title_hi:   .hibytes title_features, title_heavy
title_features:
    .byte "      PEEK-A-SID  ENGINE FEATURES       "
title_heavy:
    .byte "      PEEK-A-SID  ENGINE LOAD TEST      "

song_features:
    .byte 24
    .addr order_theme, order_canon, order_drums
song_heavy:
    .byte 13
    .addr order_heavy_0, order_heavy_1, order_heavy_2

order_theme:
    or_inst INST_LEAD
    or_play PAT_THEME, 0, 0
    or_play PAT_THEME, 12, 0
    or_loop order_theme, order_theme
order_canon:                    ; the theme, 4 steps later, an octave lower
    or_inst INST_CANON
    or_play PAT_THEME, -12, 4
    or_play PAT_THEME, 0, 0
    or_stop
order_drums:
    or_play PAT_TIMPANI, 0, 0
    or_play PAT_TABLES, 0, 0
    or_play PAT_SWELL, 0, 0     ; voice 2, so that ENV3 shows the envelope
    or_loop order_drums, order_drums

order_heavy_0:
    or_inst INST_VIBRATO
@loop:
    or_play PAT_HEAVY_A, 0, 0
    or_play PAT_HEAVY_B, 0, 0
    or_loop order_heavy_0, @loop
order_heavy_1:
    or_inst INST_ARP
@loop:
    or_play PAT_HEAVY_A, 12, 0
    or_play PAT_HEAVY_B, 12, 0
    or_loop order_heavy_1, @loop
order_heavy_2:
    or_inst INST_BASS
@loop:
    or_play PAT_HEAVY_A, -12, 0
    or_play PAT_HEAVY_B, -12, 0
    or_loop order_heavy_2, @loop

pattern_lo: .lobytes pat_theme, pat_timpani, pat_tables, pat_swell, pat_heavy_a, pat_heavy_b
pattern_hi: .hibytes pat_theme, pat_timpani, pat_tables, pat_swell, pat_heavy_a, pat_heavy_b

pat_theme:                      ; 16 steps
    .byte DUR+2, 36, LEG+43, 41, LEG+39, DUR+4, 38, DUR+2, 35, EV_RELEASE, PAT_END
pat_timpani:                    ; 16 steps, faster from step 8
    ev_scene SCENE_BRASS
    ev_inst INST_TIMPANI
    .byte DUR+2, 12, 12, 7, 12
    ev_tempo 18
    ev_inst INST_DRUM_ABS
    .byte 12, 12, DUR+4, EV_REST, PAT_END
pat_tables:                     ; 16 steps
    ev_scene SCENE_NOTCH
    ev_inst INST_CHORD
    .byte DUR+6, 48
    ev_inst INST_FLOURISH
    .byte DUR+4, 48
    ev_inst INST_HYPER
    .byte DUR+4, 36
    ev_tempo 24
    .byte DUR+2, EV_RELEASE, PAT_END
pat_swell:                      ; 16 steps: re-attack from the held level
    ev_inst INST_SWELL
    .byte DUR+2, 36, EV_RELEASE, LEG+36, EV_RELEASE, LEG+36, DUR+6, EV_RELEASE
    .byte PAT_END
pat_heavy_a:
    ev_scene SCENE_HEAVY
    .byte DUR+1, 36, 48, LEG+43, 55, PAT_END
pat_heavy_b:
    ev_scene SCENE_SLEW
    .byte DUR+1, 31, LEG+58, 34, 46, PAT_END

inst_lo:    .lobytes i_lead, i_canon, i_timpani, i_drum_abs, i_chord, i_flourish, i_hyper, i_swell, i_vibrato, i_arp, i_bass
inst_hi:    .hibytes i_lead, i_canon, i_timpani, i_drum_abs, i_chord, i_flourish, i_hyper, i_swell, i_vibrato, i_arp, i_bass
;                    ctrl  AD   SR  glide det  PW   rate depth phase table    flags
i_lead:     instrument $20, $09, $b8, 0,  10, $800, 0,  0,    0, 0,          I_FILTER
i_canon:    instrument $40, $09, $b8, 2, -12, $800, 1,  3,  $80, 0,          I_PWM_RUN
i_timpani:  instrument $10, $00, $c9, 0,   0, $800, 0,  0,    0, tb_timpani, 0
i_drum_abs: instrument $10, $00, $c9, 0,  15, $800, 0,  0,    0, tb_abs_g1,  0
i_chord:    instrument $40, $0a, $a9, 0,   0, $800, 2,  2,    0, tb_minor,   0
i_flourish: instrument $40, $09, $a9, 0,   8, $400, 0,  0,    0, tb_grace,   0
i_hyper:    instrument $40, $09, $a9, 0,   0, $800, 0,  0,    0, tb_hyper,   0
i_swell:    instrument $20, $c0, $ff, 0,  10, $800, 0,  0,    0, 0,          I_FILTER
i_vibrato:  instrument $20, $09, $b8, 3,  10, $800, 0,  0,    0, tb_vibrato, I_FILTER
i_arp:      instrument $40, $0a, $a9, 0,  -8, $800, 1,  3,    0, tb_minor,   I_PWM_RUN
i_bass:     instrument $40, $09, $b8, 4, -12, $800, 2,  3,    0, 0,          I_PWM_RUN

tb_timpani:                     ; noise click, then a fall onto the written note
    tb_ofs $81, $2000, 1
    tb_ofs KEEP, 600, 2
    tb_ofs KEEP, 280, 2
    tb_ofs KEEP, 110, 3
    tb_ofs KEEP, 40, 4
    tb_end
tb_abs_g1:                      ; G-1 whatever the note
    tb_abs $81, $3000, 1
    tb_abs $11, 1200, 3
    tb_abs $11, $0342, 1
    tb_loop 2
tb_minor:                       ; 50 Hz chord
    tb_rel KEEP, 0, 4
    tb_rel KEEP, 3, 4
    tb_rel KEEP, 7, 4
    tb_loop 0
tb_grace:                       ; one-shot harpsichord flourish
    tb_rel $21, 12, 3
    tb_rel $21, 7, 3
    tb_end
tb_hyper:                       ; 200 Hz
    tb_rel KEEP, 0, 1
    tb_rel KEEP, 12, 1
    tb_rel $21, 19, 1
    tb_loop 0
tb_vibrato:                     ; ~6 Hz
    tb_ofs KEEP, 20, 8
    tb_ofs KEEP, 40, 8
    tb_ofs KEEP, 20, 8
    tb_ofs KEEP, 0, 8
    tb_loop 0

scene_lo:   .lobytes s_brass, s_notch, s_heavy, s_slew
scene_hi:   .hibytes s_brass, s_notch, s_heavy, s_slew
;                cutoff  res  mode kt  atk dec sus rel dep lfo rate dep shr slew poly dep cgl
s_brass:    scene $0100, $a3, $1f, 1,  30, 6,  $30, 8, 1,  0,  0,   0,  0,  0,   0,   0,   0
s_notch:    scene $0300, $d7, $5f, 0,  0,  0,  0,   0, $ff, 1, 1,   2,  0,  0,   0,   0,   0
s_heavy:    scene $0300, $f7, $1f, 2,  1,  1,  $10, 1, 1,  1,  3,   3,  0,  0,   $01, 1,   0
s_slew:     scene $0300, $f7, $5f, 2,  1,  1,  $10, 1, 1,  3,  3,   3,  9,  3,   0,   0,   0
