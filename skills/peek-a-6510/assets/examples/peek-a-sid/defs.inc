; ============================================================================
; Peek-a-SID: Zero-page layout ($02..$85) and table-row macros
; ============================================================================
; The KERNAL is banked out, so everything from $02 up is free.
ZP_BASE         = $02

TICK_LO         = ZP_BASE + 0       ; 16-bit 200 Hz tick counter
TICK_HI         = ZP_BASE + 1
LFSR_LO         = ZP_BASE + 2       ; 16-bit Galois LFSR for S&H / VCO drift
LFSR_HI         = ZP_BASE + 3
HW_OSC3         = ZP_BASE + 4       ; latched $D41B (OSC3)
HW_ENV3         = ZP_BASE + 5       ; latched $D41C (ENV3)

; Scratch registers
TMP0            = ZP_BASE + 6
TMP1            = ZP_BASE + 7
TMP2            = ZP_BASE + 8
TMP3            = ZP_BASE + 9
PTR_LO          = ZP_BASE + 10
PTR_HI          = ZP_BASE + 11

; Filter state (11-bit cutoff: $000..$7FF)
F_BASE_LO       = ZP_BASE + 12      ; 11-bit base cutoff (0..2047), glide target
F_BASE_HI       = ZP_BASE + 13
F_RES_ROUTE     = ZP_BASE + 14      ; $D417 shadow (res << 4 | voice bits)
F_MODE_VOL      = ZP_BASE + 15      ; $D418 shadow (OFF3 | HP | BP | LP | vol)
F_KEYTRACK      = ZP_BASE + 16      ; 0=off, 1..4 = keytrack amount (from voice 0)

; Software Filter ADSR (11-bit: $000..$7FF)
F_ENV_STATE     = ZP_BASE + 17      ; 0=idle, 1=atk, 2=dec, 3=sus, 4=rel
F_ENV_LO        = ZP_BASE + 18
F_ENV_HI        = ZP_BASE + 19
F_ENV_ATK       = ZP_BASE + 20      ; attack rate (1..255, added << 2 per tick)
F_ENV_DEC       = ZP_BASE + 21      ; decay rate (1..255, sub << 1 per tick)
F_SUS_LO        = ZP_BASE + 22      ; 11-bit sustain level (F_SUS_HI below)
F_ENV_REL       = ZP_BASE + 23      ; release rate (1..255, sub << 1 per tick)
F_ENV_DEPTH     = ZP_BASE + 24      ; shift right 0..3 (0=full, 1=half, 2=quarter, $FF=off)

; Filter LFO & Sample-and-Hold
F_LFO_MODE      = ZP_BASE + 25      ; 0=off, 1=sine, 2=stepped S&H, 3=slew S&H
F_LFO_PHASE     = ZP_BASE + 26
F_LFO_RATE      = ZP_BASE + 27      ; phase increment per tick
F_LFO_DEPTH     = ZP_BASE + 28      ; shift-left / scale (0=off, 1..4)
F_SH_TIMER      = ZP_BASE + 29      ; ticks until next S&H sample
F_SH_RATE       = ZP_BASE + 30      ; ticks between S&H samples
F_SH_SLEW       = ZP_BASE + 31      ; slew shift (1..5, larger = slower glide)
F_SH_TARG_LO    = ZP_BASE + 32      ; signed 16-bit S&H target
F_SH_TARG_HI    = ZP_BASE + 33
F_SH_CUR_LO     = ZP_BASE + 34      ; signed 16-bit S&H current value
F_SH_CUR_HI     = ZP_BASE + 35

; Prophet-5 Poly-Mod ($D41B OSC3 / $D41C ENV3 routing)
; bits: 0=OSC3->Cut, 1=ENV3->Cut, 2=OSC3->V1Freq, 3=ENV3->V1Freq, 4=OSC3->V1PW
POLYMOD_CFG     = ZP_BASE + 36
POLYMOD_DEPTH   = ZP_BASE + 37      ; 0..3 shift scale

; Computed 11-bit cutoff output (for inspection / debugging)
F_CUT_OUT_LO    = ZP_BASE + 38
F_CUT_OUT_HI    = ZP_BASE + 39

; Per-voice state arrays (3 bytes each: voice 0, 1, 2)
V_FREQ_LO       = ZP_BASE + 40      ; 40..42 current 16-bit SID frequency
V_FREQ_HI       = ZP_BASE + 43      ; 43..45
V_TARG_LO       = ZP_BASE + 46      ; 46..48 target 16-bit SID frequency
V_TARG_HI       = ZP_BASE + 49      ; 49..51
V_GLIDE         = ZP_BASE + 52      ; 52..54 0=snap, 1..7=exp glide shift
V_DETUNE_LO     = ZP_BASE + 55      ; 55..57 signed 16-bit detune (HI at +85)
V_CTRL          = ZP_BASE + 58      ; 58..60 waveform + control shadow ($D404+7x)
V_AD            = ZP_BASE + 61      ; 61..63 Attack/Decay shadow ($D405+7x)
V_SR            = ZP_BASE + 64      ; 64..66 Sustain/Release shadow ($D406+7x)
V_HR_STATE      = ZP_BASE + 67      ; 67..69 hard restart: 3->2->1->0 (see update_voice)
V_PW_LO         = ZP_BASE + 70      ; 70..72 base 12-bit pulse width
V_PW_HI         = ZP_BASE + 73      ; 73..75
V_PWM_PHASE     = ZP_BASE + 76      ; 76..78 PWM LFO phase
V_PWM_RATE      = ZP_BASE + 79      ; 79..81 PWM LFO rate
V_PWM_DEPTH     = ZP_BASE + 82      ; 82..84 0=off, 1..4=scale
V_DETUNE_HI     = ZP_BASE + 85      ; 85..87

; Unified table engine: waveform + pitch program (arps, flourishes, drums)
V_TB_ACTIVE     = ZP_BASE + 88      ; 88..90 0=off, 1=running
V_TB_PTR_LO     = ZP_BASE + 91      ; 91..93 table address
V_TB_PTR_HI     = ZP_BASE + 94      ; 94..96
V_TB_IDX        = ZP_BASE + 97      ; 97..99 byte offset of the next row
V_TB_TIMER      = ZP_BASE + 100     ; 100..102 ticks left in this row
V_TB_CTRL       = ZP_BASE + 103     ; 103..105 row waveform, 0 = use V_CTRL
V_TB_MODE       = ZP_BASE + 106     ; 106..108 TB_NOTE / TB_REL / TB_ABS / TB_OFS
V_TB_P_LO       = ZP_BASE + 109     ; 109..111 row pitch or offset
V_TB_P_HI       = ZP_BASE + 112     ; 112..114

V_GATE          = ZP_BASE + 115     ; 115..117 AND mask for table waveforms: $FF on, $FE released
V_NOTE          = ZP_BASE + 118     ; 118..120 note index (base of relative rows)
V_OUT           = ZP_BASE + 121     ; 121..123 last control byte written

; CIA2 NMI filter FM
FM_ACTIVE       = ZP_BASE + 124     ; 1 = the NMI owns $D416
FM_BASE         = ZP_BASE + 125     ; added to fmtab; follows the computed cutoff
FM_LIMIT        = ZP_BASE + 126     ; highest FM_BASE that cannot wrap

SCENE_LOADED    = ZP_BASE + 127     ; 1 = load_scene ran in this tick

F_SUS_HI        = ZP_BASE + 128

; Cutoff glide: F_CUR follows F_BASE
F_CUR_LO        = ZP_BASE + 129
F_CUR_HI        = ZP_BASE + 130
F_GLIDE         = ZP_BASE + 131     ; 0=snap, 1..7=exp glide shift

SYNTH_ZP_LEN    = 132               ; $02..$85

; Main program (not touched by synth_init)
SONG            = $90               ; current song index (ev_song changes it)
SPACE_HELD      = $91
SPACE_LAST      = $92
SONG_SHOWN      = $93               ; song whose title is on screen
TITLE_PTR       = $94               ; 2 bytes, main program only (PTR belongs to the IRQ)
.assert ZP_BASE + SYNTH_ZP_LEN <= SONG, error, "zero page overlap"

fmtab           = $cf00             ; 256-byte FM depth table, built at run time

; ----------------------------------------------------------------------------
; Table rows: 4 bytes [control, mode | ticks, lo, hi], at most 63 rows + end.
;   control  KEEP = the instrument's own waveform, otherwise a $D404 value
;   ticks    1..63 (200 Hz): 4 = 50 Hz arp, 8 = 25 Hz arp, 1..2 = hyper-arp
; tb_rel: semitones from the note   tb_abs: exact SID frequency, no detune
; tb_ofs: signed SID frequency offset from the note (follows glide)
; tb_slide: add to the offset of the row before; loop it for a steady bend
; tb_loop: continue at row n        tb_end: back to plain waveform and note
; ----------------------------------------------------------------------------
KEEP            = 0
TB_NOTE         = $00               ; no row pitch: V_FREQ + detune
TB_REL          = $01               ; V_TB_P + detune
TB_ABS          = $40               ; V_TB_P
TB_OFS          = $80               ; V_FREQ + detune + V_TB_P
TB_SLIDE        = $c0               ; row code only: runs as TB_OFS
TB_END_CODE     = $fe
TB_LOOP_CODE    = $ff

.macro tb_row_ ctrl, mode, value, ticks
    .assert (ticks) >= 1 && (ticks) <= 63, error, "table row: ticks must be 1..63"
    .assert ((ctrl) & $80) = 0 || ((ctrl) & $70) = 0, error, "noise combined with another waveform"
    .byte ctrl, (mode) | (ticks), <(value), >(value)
.endmacro
.macro tb_rel ctrl, semitones, ticks
    tb_row_ ctrl, 0, semitones, ticks
.endmacro
.macro tb_abs ctrl, freq, ticks
    tb_row_ ctrl, TB_ABS, freq, ticks
.endmacro
.macro tb_ofs ctrl, offset, ticks
    tb_row_ ctrl, TB_OFS, offset, ticks
.endmacro
.macro tb_slide ctrl, delta, ticks
    tb_row_ ctrl, TB_SLIDE, delta, ticks
.endmacro
.macro tb_loop row
    .byte TB_LOOP_CODE, (row) * 4
.endmacro
.macro tb_end
    .byte TB_END_CODE
.endmacro

; ----------------------------------------------------------------------------
; Event streams (patterns). Time is counted in steps; EV_TEMPO sets ticks/step.
; ----------------------------------------------------------------------------
;   0..83            note (see freqs.inc), hard restart, lasts the set duration
;   LEG + note       legato: no restart; glides if the instrument glides.
;                    After ev_release it attacks again from the current level.
;   EV_REST          wait; the note keeps sounding
;   EV_RELEASE       gate off, then wait
;   DUR + 1..31      duration of the following notes and rests, in steps
;   ev_long n        the same for 1..255 steps
;   ev_inst n        instrument, from the next hard-restarted note
;   ev_scene n       filter scene    \ these take effect with the
;   ev_tempo n       ticks per step  | note or rest that follows
;   ev_fm 0/1        filter FM off/on; on also blanks the screen
;   ev_song n        song index for the title and SPACE, when one song runs into the next
;   PAT_END          next order-list entry
LEG             = $80
EV_REST         = $60
EV_RELEASE      = $61
EV_INST         = $62
EV_SCENE        = $63
EV_TEMPO        = $64
EV_DUR          = $65
EV_FM           = $66
EV_SONG         = $67
DUR             = $df
PAT_END         = $ff
MIN_TEMPO       = 12                ; the lookahead starts 11 ticks before a step

.macro ev_inst n
    .byte EV_INST, n
.endmacro
.macro ev_scene n
    .byte EV_SCENE, n
.endmacro
.macro ev_tempo n
    .assert (n) >= MIN_TEMPO, error, "tempo below MIN_TEMPO ticks per step"
    .byte EV_TEMPO, n
.endmacro
.macro ev_fm on
    .byte EV_FM, on
.endmacro
.macro ev_song n
    .byte EV_SONG, n
.endmacro
.macro ev_long n
    .byte EV_DUR, n
.endmacro

; ----------------------------------------------------------------------------
; Order lists: one per voice, at most 255 bytes.
; ----------------------------------------------------------------------------
; or_play pattern, transpose, delay: wait `delay` steps (the last note keeps
; sounding), then play. The same patterns on another voice, delayed: a canon.
OR_JUMP         = $fc
OR_STOP         = $fd
OR_INST         = $fe
OR_LOOP         = $ff
.macro or_play pattern, transpose, delay
    .byte pattern, <(transpose), delay
.endmacro
.macro or_inst n
    .byte OR_INST, n
.endmacro
.macro or_loop list, target         ; continue at label `target` in `list`
    .byte OR_LOOP, (target) - (list)
.endmacro
.macro or_jump list                ; continue with another order list
    .byte OR_JUMP, <(list), >(list)
.endmacro
.macro or_stop
    .byte OR_STOP
.endmacro

; ----------------------------------------------------------------------------
; Instruments and scenes
; ----------------------------------------------------------------------------
; detune: -15..15 in steps of frequency / 1024 (1.7 cents) at every pitch
; table: address of a table, or 0
I_FILTER        = $01               ; trigger/release the filter envelope
I_PWM_RUN       = $02               ; do not restart the PWM LFO on each note
.macro instrument ctrl, ad, sr, glide, detune, pw, pwm_rate, pwm_depth, pwm_phase, table, flags
    .assert (detune) >= -15 && (detune) <= 15, error, "detune must be -15..15"
    .assert (glide) <= 7, error, "glide must be 0..7"
    .byte (ctrl) & $fe, ad, sr, glide, <(detune), <(pw), >(pw)
    .byte pwm_rate, pwm_depth, pwm_phase, <(table), >(table), flags
.endmacro

; cutoff: 0..2047 (8580: about 9 Hz per step; 6581: little below 160). mode: $D418 (OFF3 | HP | BP | LP | volume)
; atk, dec, rel: 1..255, per tick x4, x2, x2. sus: 0..255. env_depth: 0 full, 1 half, 2 quarter, $FF off. lfo: 0 off, 1 sine, 2 S&H, 3 slewed S&H
; cut_glide: 0 jump to the new cutoff, 1..7 glide there, larger is slower
.macro scene cutoff, res_route, mode, keytrack, atk, dec, sus, rel, env_depth, lfo, lfo_rate, lfo_depth, sh_rate, sh_slew, poly_cfg, poly_depth, cut_glide
    .byte <(cutoff), >(cutoff), res_route, mode, keytrack
    .byte atk, dec, <((sus) << 3), >((sus) << 3), rel, env_depth
    .byte lfo, lfo_rate, lfo_depth, sh_rate, sh_slew, poly_cfg, poly_depth, cut_glide
.endmacro

; Song titles: 40 screen columns, centred by hand
.macro title text
    .assert .strlen(text) <= 40, error, "title too long"
    .byte text
    .res 40 - .strlen(text), $20
.endmacro
