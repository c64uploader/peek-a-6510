; ============================================================================
; Plays a tune compiled by player.py. The code is the same for every tune.
;
;   jsr tune_init       once, with the interrupts off
;   jsr tune_play       once per tick
;
; tune_play first writes the 25 SID registers that the call before prepared, so
; their timing does not depend on the work. Then it calculates the next tick.
; The rules are those of Tune.registers in tune.py: change both together.
;
; Zero page: 17 bytes at TUNE_ZP, 23 if BANKS is not 0. The program must leave them alone.
; TUNE_SQUARES: 2 KB of RAM, from the start of a page. A tune with `fm` in a filter
; needs 256 bytes more for each depth, timer A of CIA 2, and the NMI: `tune_nmi`
; goes into $0318. Without the KERNAL, put it into $fffa yourself.
; ============================================================================
.ifndef TUNE_ZP
TUNE_ZP = $02
.endif
.ifndef TUNE_SQUARES
TUNE_SQUARES = $c000
.endif
.assert <TUNE_SQUARES = 0, error, "TUNE_SQUARES must be the start of a page"
sq_lo   = TUNE_SQUARES          ; f(n) = n * n / 4, for n = 0 to 511
sq_hi   = TUNE_SQUARES + $200
df_lo   = TUNE_SQUARES + $400   ; f(n - 255)
df_hi   = TUNE_SQUARES + $600
FM_TABLES = TUNE_SQUARES + $800
FM_PERIOD = 160                 ; cycles between two samples, about 6160 Hz

ptr     = TUNE_ZP               ; 2 bytes
mlo     = TUNE_ZP + 2
mhi     = TUNE_ZP + 3
frac    = TUNE_ZP + 4
tmp     = TUNE_ZP + 5
mb      = TUNE_ZP + 6
m_sl    = TUNE_ZP + 7           ; pointers into the tables, see `scale`
m_sh    = TUNE_ZP + 9
m_dl    = TUNE_ZP + 11
m_dh    = TUNE_ZP + 13
fq      = TUNE_ZP + 15          ; frequency, from `note_frequency`

; A table of more than 256 rows is in banks of 256: `bank` sets four pointers to one of them
t_ticks = TUNE_ZP + 17
t_lo    = TUNE_ZP + 19
t_hi    = TUNE_ZP + 21
BANKS   = pt_banks + wt_banks + ft_banks

; Bank A of table `pt`, `wt` or `ft`. Changes A and the carry, keeps X and Y.
.macro bank table
    .local ticks, lo, hi
    ticks = .ident(.concat(.string(table), "_ticks"))
    lo = .ident(.concat(.string(table), "_lo"))
    hi = .ident(.concat(.string(table), "_hi"))
    clc
    adc #>ticks
    sta t_ticks+1
    adc #(>lo - >ticks)
    sta t_lo+1
    adc #(>hi - >lo)
    sta t_hi+1
    lda #<ticks
    sta t_ticks
    lda #<lo
    sta t_lo
    lda #<hi
    sta t_hi
.endmacro

; Column `ticks`, `lo` or `hi` in row Y of a table
.macro load table, column
.if .ident(.concat(.string(table), "_banks"))
    lda (.ident(.concat("t_", .string(column)))),y
.else
    lda .ident(.concat(.string(table), "_", .string(column))),y
.endif
.endmacro
.macro add table, column
.if .ident(.concat(.string(table), "_banks"))
    adc (.ident(.concat("t_", .string(column)))),y
.else
    adc .ident(.concat(.string(table), "_", .string(column))),y
.endif
.endmacro

; Events in a voice
E_REST  = $60                   ; below: notes, C-0 = 0
E_TIE   = $61                   ; new pitch without an attack; the note follows
E_LONG  = $62                   ; length in rows follows
E_INS   = $63                   ; instrument follows
E_SLIDE = $64                   ; a tie that slides: step, 3 bytes; the note follows
E_TEMPO = $65                   ; the number of a tempo follows
E_CHORD = $66                   ; row of the pitch table for the next note or tie follows
E_END   = $7f                   ; end of the bar
                                ; $80-$bf: length 1-64, $c0-$ff: instrument 0-63
JUMP    = 63                    ; ticks of a table row: go to the row in its value
STEP    = $40                   ; with the ticks: a step in each tick, not a value
                                ; $80: a frequency register, not semitones
STREAMS = 3 + FILTER_COLUMN + SKIPS ; three voices, the filters of the fourth column, the rows
K_NOTE  = 0
K_TIE   = 1
K_REST  = 2
K_END   = 3                     ; a rest too, after the end of the voice

.segment "BSS"
tune_bss:
sh_flo: .res 3                  ; the SID registers of the next call
sh_fhi: .res 3
sh_plo: .res 3
sh_phi: .res 3
sh_ctl: .res 3
sh_ad:  .res 3
sh_sr:  .res 3
.if WAITS
sh_wait: .res 3                 ; the gate is written after `adsr`
.endif
sh_vol: .res 1
turn:   .res 1                  ; voice that may calculate its swing in this tick
busy:   .res 1                  ; larger work done in this tick

left_lo: .res STREAMS                 ; ticks left in this event
left_hi: .res STREAMS
active: .res 3                  ; a note sounds
ins:    .res 3
pitch:  .res 3
base_lo: .res 3                 ; frequency without vibrato
base_hi: .res 3
step_lo: .res 3                 ; to the next semitone
step_hi: .res 3
wide_lo: .res 3                 ; how far the vibrato swings now
wide_hi: .res 3
fixed:  .res 3                  ; no vibrato: a frequency register from the table
moved:  .res 3                  ; a new note or row of the pitch table
dirty:  .res 3                  ; `wide` must be calculated
todo:   .res 3                  ; a table runs, or `moved` is set
c_pos:  .res 3                  ; rows of the tables, and ticks left in them
c_left: .res 3
p_pos:  .res 3
p_left: .res 3
.if pt_banks
p_bank: .res 3
.endif
pv_lo:  .res 3                  ; value of the pitch table now
pv_hi:  .res 3
w_pos:  .res 3
w_left: .res 3
.if wt_banks
w_bank: .res 3
.endif
.if ENVELOPES
e_pos:  .res 3
e_left: .res 3
.endif
w_wait: .res 3                  ; pulse sweep: ticks to the next step
w_down: .res 3
phase:  .res 3                  ; of the vibrato, in ticks
delay:  .res 3
grow_lo: .res 3
grow_hi: .res 3

pending: .res STREAMS                 ; the next event: 1 not read yet, 2 without its time
n_kind: .res STREAMS
n_pitch: .res STREAMS
n_ins:  .res STREAMS
n_lo:   .res STREAMS
n_hi:   .res STREAMS
n_flo:  .res 3                  ; its frequency, and the step to the next semitone
n_fhi:  .res 3
n_slo:  .res 3
n_shi:  .res 3
n_fixed: .res 3
.if CHORDS
n_has:  .res STREAMS            ; the next event has its own row of the pitch table
n_row:  .res STREAMS
.if pt_banks
n_bank: .res STREAMS
.endif
.endif
length: .res STREAMS                  ; in rows
time0:  .res STREAMS                  ; end of the next event: ticks, 16.16 bits
time1:  .res STREAMS
time2:  .res STREAMS
time3:  .res STREAMS
last_lo: .res STREAMS                 ; the same, rounded to a tick
last_hi: .res STREAMS
ev_lo:  .res STREAMS                  ; next byte
ev_hi:  .res STREAMS
ord_lo: .res STREAMS                  ; next bar in the list of the voice
ord_hi: .res STREAMS

.if FILTERS
f_mode: .res 1                  ; $D418 without the volume
f_type: .res 1                  ; its table of types
f_wait: .res 1                  ; ticks until the next type
f_res:  .res 1                  ; $D417 without the voices
f_bits: .res 1                  ; voices whose last note has a filter
f_route: .res 1                 ; voices that are filtered now
f_new:  .res 1                  ; filter of a note that starts, plus 1
f_alone: .res 1                 ; a filter of the fourth column plays
f_pos:  .res 1                  ; its cutoff table
f_left: .res 1
.if ft_banks
f_bank: .res 1
.endif
f_lo:   .res 1                  ; cutoff in the upper 11 of 16 bits
f_hi:   .res 1
sh_cut: .res 1                  ; $D415
.endif
.if FM
f_fm:   .res 1                  ; table of the filter's depth, upper byte; 0: no `fm`
f_limit: .res 1                 ; highest centre that leaves room for it
fm_on:  .res 1                  ; what the interrupt does now, as in f_fm
fm_centre: .res 1
.endif
.if GLIDES
g_by:   .res 3                  ; glide of the instrument
g_lo:   .res 3                  ; what is left of the way, signed
g_hi:   .res 3
g_new:  .res 3                  ; a tie starts a glide
.endif
.if TEMPOS > 1
s_tempo: .res STREAMS
.endif
.if SWING
s_row:  .res STREAMS            ; row at the end of the event; a bar starts at a multiple of 4,
.endif                          ; or of 2 if no tempo has 4 numbers
.if VIB_STEPS
b_lo:   .res 3                  ; what a vibrato of constant steps adds now
b_hi:   .res 3
.endif
.if SKIPS
row_tick: .res 1                ; 1 on the first tick of a row
.endif
.if SLIDES
n_slide: .res STREAMS                 ; the next event slides
n_s0:   .res 3                  ; its step: 1/65536, 1/256 and whole semitones
n_s1:   .res 3
n_s2:   .res 3
s_on:   .res 3                  ; the voice slides
s_0:    .res 3
s_1:    .res 3
s_2:    .res 3
s_to:   .res 3
s_part: .res 3                  ; fraction of `pitch`: 1/65536 and 1/256
s_fine: .res 3
.endif
v_pos:  .res 1                  ; volume
v_bars: .res 1
v_lo:   .res 1
v_hi:   .res 1
v_time: .res 4
v_last: .res 2
tune_bss_end:
pw_lo:  .res INSTRUMENTS        ; pulse sweeps go on from note to note
pw_hi:  .res INSTRUMENTS

.segment "CODE"
; ============================================================================
tune_play:
.repeat 3, V
    lda sh_flo+V
    sta $d400+7*V
    lda sh_fhi+V
    sta $d401+7*V
    lda sh_plo+V
    sta $d402+7*V
    lda sh_phi+V
    sta $d403+7*V
.if WAITS
    lda sh_wait+V
    bne :+
.endif
    lda sh_ctl+V
    sta $d404+7*V
:   lda sh_ad+V
    sta $d405+7*V
    lda sh_sr+V
    sta $d406+7*V
.if WAITS                       ; 14 cycles later: the counter of the envelope is then past the
    lda sh_wait+V               ; period of attack 0, but not yet at the one of any release over 0
    beq :+
    lda sh_ctl+V
    sta $d404+7*V
:
.endif
.endrepeat
.if FILTERS
.if FM
    lda f_fm
    cmp fm_on
    beq :+
    jsr fm_switch
:   lda f_fm
    beq @plain
    sta ptr+1
    lda f_hi
    cmp f_limit
    bcc :+
    lda f_limit
:   sta fm_centre
    lda #0
    sta $d415
    sta ptr
    ldy $d41b
    clc
    lda (ptr),y
    adc fm_centre
    sta $d416
    jmp @cutoff_done
@plain:
.endif
    lda sh_cut
    sta $d415
    lda f_hi
    sta $d416
.if FM
@cutoff_done:
.endif
    lda f_res
    ora f_route
    sta $d417
    lda sh_vol
    ora f_mode
.else
    lda sh_vol
.endif
    sta $d418

prepare:
    ldx turn                    ; 0, 1, 2, 0, ...
    inx
    cpx #3
    bcc :+
    ldx #0
:   stx turn
    lda #0
    sta busy
.if SKIPS                       ; the last stream has one event in each row
    ldx #STREAMS - 1
    lda left_lo,x
    ora left_hi,x
    bne @in_row
    lda pending,x
    beq :+
    jsr read_all
:   lda n_lo,x
    sta left_lo,x
    lda n_hi,x
    sta left_hi,x
    lda #1
    sta pending,x
    bne @row                    ; always
@in_row:
    lda #0
@row:
    sta row_tick
    jsr count
.endif
    ldx #2                      ; voices share pulse sweeps: the order matters
    jsr voice
    dex
    jsr voice
    dex
    jsr voice
.if FILTERS
    jsr filter
.endif
    jsr volume
    lda busy                    ; read one event ahead, for one voice, in a quiet tick
    bne @done
    ldx #STREAMS - 1
@pending:
    lda pending,x
    bne @read
    dex
    bpl @pending
@done:
    rts
@read:
    cmp #2
    beq :+
    jmp read_event
:   jmp read_time

.if FM
; ============================================================================
; The output of voice 3 moves the cutoff, FM_PERIOD cycles from sample to sample
; ============================================================================
tune_nmi:
    pha
    txa
    pha
    bit $dd0d
    ldx $d41b
    clc
fm_table = * + 1
    lda FM_TABLES,x
    adc fm_centre
    sta $d416
    pla
    tax
    pla
    rti

fm_switch:                      ; to table A, or off with 0
    sta fm_on
    tay
    lda #$7f
    sta $dd0d
    bit $dd0d
    tya
    beq @off
    sta fm_table+1              ; tune_play sets fm_centre before the first sample
    lda #<(FM_PERIOD - 1)
    sta $dd04
    lda #>(FM_PERIOD - 1)
    sta $dd05
    lda #$81
    sta $dd0d
    lda #$11
@off:
    sta $dd0e
    rts
.endif

; ============================================================================
tune_init:
.if FM
    lda #0
    jsr fm_switch
    lda #<tune_nmi
    sta $0318
    lda #>tune_nmi
    sta $0319
.endif
    ldx #0
    txa
@clear:
    sta tune_bss,x
.if tune_bss_end - tune_bss > 256
    sta tune_bss_end - 256,x
.endif
    inx
.if tune_bss_end - tune_bss < 256
    cpx #<(tune_bss_end - tune_bss)
.endif
    bne @clear
    .assert tune_bss_end - tune_bss <= 512, error, "too many variables"
    ldx #$18
@sid:
    sta $d400,x
    dex
    bpl @sid

    ldx #0                      ; f(n+1) = f(n) + (n+1)/2
    stx sq_lo
    stx sq_hi
    stx tmp                     ; high byte of n
@square:
    txa
    clc
    adc #1
    sta mlo                     ; low byte of n+1
    lda tmp
    adc #0
    lsr
    lda mlo
    ror
    ldy tmp
    bne @upper
    clc
    adc sq_lo,x
    sta sq_lo+1,x
    lda sq_hi,x
    adc #0
    sta sq_hi+1,x
    inx
    bne @square
    inc tmp
    bne @square
@upper:
    clc
    adc sq_lo+$100,x
    sta sq_lo+$101,x
    lda sq_hi+$100,x
    adc #0
    sta sq_hi+$101,x
    inx
    cpx #$ff
    bne @square
    ldy #$ff                    ; f(n - 255), the same table mirrored around 255
    ldx #0
@mirror:
    lda sq_lo,x
    sta df_lo,y
    lda sq_hi,x
    sta df_hi,y
    lda sq_lo+1,x
    sta df_lo+$100,x
    lda sq_hi+1,x
    sta df_hi+$100,x
    dey
    inx
    bne @mirror
    lda #>sq_lo
    sta m_sl+1
    lda #>sq_hi
    sta m_sh+1
    lda #>df_lo
    sta m_dl+1
    lda #>df_hi
    sta m_dh+1

.if FM                          ; for each depth: n * depth / 256
    ldx #FM - 1
@depth:
    clc
    txa
    adc #>FM_TABLES
    sta ptr+1
    ldy #0
    sty ptr
    sty frac
    sty tmp
@entry:
    lda tmp
    sta (ptr),y
    clc
    lda frac
    adc fm_depths,x
    sta frac
    bcc :+
    inc tmp
:   iny
    bne @entry
    dex
    bpl @depth
.endif

    ldx #<INSTRUMENTS           ; 0 means 256
@width:
    dex
    lda i_start_lo,x
    sta pw_lo,x
    lda i_start_hi,x
    sta pw_hi,x
    cpx #0
    bne @width

    ldx #STREAMS - 1
@start:
    lda order_lo,x
    sta ord_lo,x
    lda order_hi,x
    sta ord_hi,x
    lda #<end_mark
    sta ev_lo,x
    lda #>end_mark
    sta ev_hi,x
    lda #1
    sta pending,x
    jsr read_all
    dex
    bpl @start
    lda vol_bars
    sta v_bars
    lda vol_value
    sta sh_vol
    jsr volume_time
.if FILTERS                     ; before the first note: a later change can click
    ldy #FIRST_FILTER
    jsr filter_start
    lda #0
    sta f_left
.if TYPES
    sta f_wait
.endif
    lda #FIRST_VOICES
    sta f_bits
.endif
    lda #2
    sta turn
    jmp prepare

end_mark:
    .byte E_END

; ============================================================================
; One tick of voice X. Keeps X.
; ============================================================================
voice:
    lda left_lo,x
    bne @same
    lda left_hi,x
    beq :+
@same:
    lda active,x
    bne @on
    jmp count
@on:
    jmp later
:   lda pending,x
    beq :+
    jsr read_all
:   lda n_lo,x
    sta left_lo,x
    lda n_hi,x
    sta left_hi,x
    lda #1
    sta pending,x
    ldy n_kind,x
    beq @note
    dey
    beq @tie
    lda #0
    sta active,x
    lda sh_ctl,x
    and #$fe
    sta sh_ctl,x
    jmp count
@tie:
.if SLIDES
    lda n_slide,x
    beq @jump
    lda n_s0,x
    sta s_0,x
    lda n_s1,x
    sta s_1,x
    lda n_s2,x
    sta s_2,x
    lda n_pitch,x
    sta s_to,x
    lda #1
    sta s_on,x
    sta todo,x
    jmp later
@jump:
    sta s_on,x
    sta s_part,x
    sta s_fine,x
.endif
.if GLIDES
    lda n_pitch,x               ; the same: a held note, cut by player.py
    cmp pitch,x
    beq :+
    lda g_by,x
    sta g_new,x
:
.endif
    lda n_pitch,x
    sta pitch,x
    lda #1
    sta moved,x
    sta todo,x
.if CHORDS
    lda n_has,x
    beq :++
    jsr chord_row
    beq :+                      ; one value
    inc p_left,x                ; `later` takes this tick off
:
:
.endif
    jmp later

; ---- first tick of a note
@note:
    inc busy
    lda #1
    sta active,x
    sta todo,x
.if SLIDES
    lda #0
    sta s_on,x
    sta s_part,x
    sta s_fine,x
.endif
    lda n_pitch,x
    sta pitch,x
    lda n_flo,x
    sta sh_flo,x
    lda n_fhi,x
    sta sh_fhi,x
    lda n_ins,x
    sta ins,x
    tay
.if GLIDES
    lda i_glide,y
    and #$7f
    sta g_by,x
    beq @from_here
    lda base_lo,x
    ora base_hi,x
    beq @from_here              ; the voice had no frequency yet
    jsr glide_left
    lda i_glide,y
    bpl @still                  ; `now`: one step on this tick
    lda g_lo,x
    ora g_hi,x
    beq @still
    jsr glide_step
    sec
    lda n_flo,x
    sbc g_lo,x
    sta base_lo,x
    lda n_fhi,x
    sbc g_hi,x
    sta base_hi,x
    ldy ins,x
@still:
    lda base_lo,x
    sta sh_flo,x
    lda base_hi,x
    sta sh_fhi,x
    jmp @glides
@from_here:
    lda #0
    sta g_lo,x
    sta g_hi,x
    lda n_flo,x
    sta base_lo,x
    lda n_fhi,x
    sta base_hi,x
@glides:
.endif
.if !ENVELOPES
    lda i_ad,y
    sta sh_ad,x
    lda i_sr,y
    sta sh_sr,x
.endif
.if FILTERS
    lda i_filter,y
    beq @unfiltered
    sta f_new
    lda f_bits
    ora voice_bit,x
    bne @routed
@unfiltered:
    lda voice_bit,x
    eor #$ff
    and f_bits
@routed:
    sta f_bits
.endif
    lda i_period,y
    beq @tables
    lda i_after,y
    sta delay,x
.if !GLIDES
    lda n_flo,x
    sta base_lo,x
    lda n_fhi,x
    sta base_hi,x
.endif
    lda n_slo,x
    sta step_lo,x
    lda n_shi,x
    sta step_hi,x
    lda n_fixed,x
    sta fixed,x
    lda #1
    sta dirty,x
    lda #0
    sta grow_lo,x
    sta grow_hi,x
    sta wide_lo,x
    sta wide_hi,x
    sta phase,x
.if VIB_STEPS
    sta b_lo,x
    sta b_hi,x
.endif
@tables:
.if ENVELOPES
    lda i_envelope,y
    sta e_pos,x
.endif
.if WAITS
    lda i_wait,y
    sta sh_wait,x
.endif
    lda i_control,y
    sta c_pos,x
.if !CHORDS
    lda i_pitch,y
    sta p_pos,x
.if pt_banks
    lda i_pitch_bank,y
    sta p_bank,x
.endif
.endif
    lda i_width,y
    sta w_pos,x
    beq @sweep                  ; 0: a sweep
.if wt_banks
    lda i_width_bank,y
    sta w_bank,x
    jsr wt_bank
.endif
    ldy w_pos,x
    load wt, ticks
    sta w_left,x
    load wt, lo
    sta sh_plo,x
    load wt, hi
    sta sh_phi,x
    jmp @rows
@sweep:
.if RESETS
    lda i_reset,y
    beq @shared
    sec
    sbc #1
    sta w_down,x
    lda #0
    sta w_wait,x
    lda i_start_lo,y
    sta sh_plo,x
    lda i_start_hi,y
    sta sh_phi,x
    jmp @rows
@shared:
.endif
    lda pw_lo,y
    sta sh_plo,x
    lda pw_hi,y
    sta sh_phi,x
@rows:
    ldy c_pos,x
    lda ct_ticks,y
    sta c_left,x
    lda ct_value,y
    sta sh_ctl,x
.if ENVELOPES
    ldy e_pos,x
    lda et_ticks,y
    sta e_left,x
    lda et_ad,y
    sta sh_ad,x
    lda et_sr,y
    sta sh_sr,x
.endif
.if CHORDS
    jsr chord_row
.else
.if pt_banks
    lda p_bank,x
    jsr pt_bank
.endif
    jsr pitch_row
.endif
    jmp count

; ---- the ticks after it
later:
    lda todo,x
    bne @table
    jmp @steady
@table:
    lda c_left,x
    beq @pitch
    dec c_left,x
    bne @pitch
    inc c_pos,x
    ldy c_pos,x
    lda ct_ticks,y
    cmp #JUMP
    bne :+
    lda ct_value,y
    sta c_pos,x
    tay
    lda ct_ticks,y
:   sta c_left,x
    lda ct_value,y
    sta sh_ctl,x
@pitch:
.if ENVELOPES
    lda e_left,x
    beq @decided
    dec e_left,x
    bne @decided
    inc e_pos,x
    ldy e_pos,x
    lda et_ticks,y
    cmp #JUMP
    bne :+
    lda et_sr,y
    sta e_pos,x
    tay
    lda et_ticks,y
:   sta e_left,x
    lda et_ad,y
    sta sh_ad,x
    lda et_sr,y
    sta sh_sr,x
@decided:
.endif
.if SLIDES
    lda s_on,x
    beq @arrived
    clc
    lda s_part,x
    adc s_0,x
    sta s_part,x
    lda s_fine,x
    adc s_1,x
    sta s_fine,x
    lda pitch,x
    adc s_2,x
    sta pitch,x
    ldy s_2,x
    bmi @falls
    cmp s_to,x                  ; up: there or past it
    bcc @on_the_way
    bcs @arrive
@falls:
    tay
    bmi @arrive                 ; below C-0
    cmp s_to,x
    bcc @arrive
    bne @on_the_way
    lda s_part,x
    ora s_fine,x
    bne @on_the_way
@arrive:
    lda s_to,x
    sta pitch,x
    lda #0
    sta s_part,x
    sta s_fine,x
    sta s_on,x
@on_the_way:
    lda #1
    sta moved,x
@arrived:
.endif
    lda p_left,x
    beq @vibrato
.if pt_banks
    lda p_bank,x
    jsr pt_bank
.endif
    dec p_left,x
    bne @same_row
    inc p_pos,x
    ldy p_pos,x
    load pt, ticks
    cmp #JUMP
    bne :+
    load pt, lo
    sta p_pos,x
    tay
    load pt, ticks
:   and #STEP
    bne @climb
    jsr pitch_row
    jmp @moved
@climb:
    load pt, ticks
    and #JUMP
    sta p_left,x
    bpl @ramp                   ; always
@same_row:
    ldy p_pos,x
    load pt, ticks
    and #STEP
    beq @vibrato
@ramp:
    clc
    lda pv_lo,x
    add pt, lo
    sta pv_lo,x
    lda pv_hi,x
    add pt, hi
    sta pv_hi,x
@moved:
    lda #1
    sta moved,x
@vibrato:
    lda moved,x
.if GLIDES
    ora g_lo,x
    ora g_hi,x
.endif
    beq :+
    jsr frequency
:   lda c_left,x
    ora p_left,x
.if ENVELOPES
    ora e_left,x
.endif
.if GLIDES
    ora g_lo,x
    ora g_hi,x
.endif
.if SLIDES
    ora s_on,x
.endif
    sta todo,x
@steady:
    ldy ins,x
    lda i_period,y
    beq @to_width
    lda delay,x
    beq @grow
    dec delay,x
@to_width:
    jmp @width
@grow:
.if SKIPS
    lda i_skip,y
    and row_tick
    beq :+
    jmp @grown
:
.endif
    inc phase,x
    lda phase,x
    cmp i_period,y
    bne :+
    lda #0
    sta phase,x
:
.if VIB_STEPS
    lda i_vib_hi,y
    ora i_vib_lo,y
    beq @triangle
    lda phase,x                 ; a quarter up, a half down, a quarter up
    cmp i_top,y
    bcc @rise
    cmp i_bottom,y
    bcs @rise
    sec
    lda b_lo,x
    sbc i_vib_lo,y
    sta b_lo,x
    lda b_hi,x
    sbc i_vib_hi,y
    sta b_hi,x
    jmp @grown
@rise:
    clc
    lda b_lo,x
    adc i_vib_lo,y
    sta b_lo,x
    lda b_hi,x
    adc i_vib_hi,y
    sta b_hi,x
    jmp @grown
@triangle:
.endif
    lda grow_hi,x
    cmp i_full,y
    beq @grown
    clc
    lda grow_lo,x
    adc i_grow_lo,y
    sta grow_lo,x
    lda grow_hi,x
    adc i_grow_hi,y
    bcs @full
    cmp i_full,y
    bcc @more
@full:
    lda i_full,y
@more:
    cmp grow_hi,x
    beq @grown
    sta grow_hi,x
    lda #1
    sta dirty,x
@grown:
.if VIB_STEPS
    lda i_vib_hi,y
    ora i_vib_lo,y
    beq @scaled
    lda fixed,x
    beq :+
    jmp @width
:   clc
    lda base_lo,x
    adc b_lo,x
    sta sh_flo,x
    lda base_hi,x
    adc b_hi,x
    sta sh_fhi,x
    jmp @width
@scaled:
.endif
    lda dirty,x
    beq @swing
    cpx turn
    bne @swing
    inc busy
    lda #0
    sta dirty,x
    lda step_lo,x
    sta ptr
    lda step_hi,x
    sta ptr+1
    lda grow_hi,x
    jsr scale
    ldy ins,x
    pha
    lda i_shift,y
    beq @wide
    tay
    pla
@shift:
    asl mlo
    rol
    dey
    bne @shift
    pha
@wide:
    pla
    sta wide_hi,x
    lda mlo
    sta wide_lo,x
@swing:
    lda fixed,x
    beq :+
    jmp @width
:   lda wide_lo,x
    sta ptr
    lda wide_hi,x
    sta ptr+1
    ldy ins,x
    lda i_shape,y
    clc
    adc phase,x
    tay
    lda shapes,y
    jsr scale
    sta mhi
    ldy ins,x
    lda phase,x
    cmp i_half,y
    bcs @below
    lda base_lo,x               ; carry is clear
    adc mlo
    sta sh_flo,x
    lda base_hi,x
    adc mhi
    sta sh_fhi,x
    jmp @width
@below:
    lda base_lo,x               ; carry is set
    sbc mlo
    sta sh_flo,x
    lda base_hi,x
    sbc mhi
    sta sh_fhi,x

@width:
.if SKIPS
    ldy ins,x
    lda i_skip,y
    and row_tick
    beq :+
    lda w_pos,x
    bne @held
    jmp @swept
:
.endif
    lda w_pos,x
    beq @sweep
    lda w_left,x
    beq @held
.if wt_banks
    lda w_bank,x
    jsr wt_bank
.endif
    dec w_left,x
    bne @same_width
    inc w_pos,x
    ldy w_pos,x
    load wt, ticks
    cmp #JUMP
    bne :+
    load wt, lo
    sta w_pos,x
    tay
    load wt, ticks
:   and #JUMP
    sta w_left,x
    load wt, ticks
    and #STEP
    bne @wider
    load wt, lo
    sta sh_plo,x
    load wt, hi
    sta sh_phi,x
    jmp @restart
@same_width:
    ldy w_pos,x
    load wt, ticks
    and #STEP
    beq @held
@wider:
    clc
    lda sh_plo,x
    add wt, lo
    sta sh_plo,x
    lda sh_phi,x
    add wt, hi
    and #$0f
    sta sh_phi,x
@held:
    jmp @restart
@sweep:
    ldy ins,x
    lda w_wait,x
    beq @step
    dec w_wait,x
    jmp @swept
@step:
    lda i_every,y
    sta w_wait,x                ; ticks between two steps, less one
.if RESETS
    lda i_reset,y
    bne @own                    ; its width is not shared
.endif
    lda pw_lo,y
    sta sh_plo,x
    lda pw_hi,y
    sta sh_phi,x
@own:
    lda w_down,x
    bne @down
    clc
    lda sh_plo,x
    adc i_step_lo,y
    sta sh_plo,x
    sta pw_lo,y
    lda sh_phi,x
    adc i_step_hi,y
    and #$0f
    sta sh_phi,x
    sta pw_hi,y
    lda sh_plo,x
    cmp i_high_lo,y
    lda sh_phi,x
    sbc i_high_hi,y
    bcc @restart
    inc w_down,x
    bne @restart
@down:
    sec
    lda sh_plo,x
    sbc i_step_lo,y
    sta sh_plo,x
    sta pw_lo,y
    lda sh_phi,x
    sbc i_step_hi,y
    and #$0f
    sta sh_phi,x
    sta pw_hi,y
    lda i_low_lo,y
    cmp sh_plo,x
    lda i_low_hi,y
    sbc sh_phi,x
    bcc @restart
    dec w_down,x
    jmp @restart
@away:
    jmp count
@swept:                         ; another voice can have moved it
.if RESETS
    lda i_reset,y
    bne @restart
.endif
    lda pw_lo,y
    sta sh_plo,x
    lda pw_hi,y
    sta sh_phi,x

@restart:                       ; the end of the note, if it is near
    lda left_hi,x
    bne @away
    ldy ins,x
    lda i_end,y
    cmp left_lo,x
    bcs @near
    lda left_lo,x
    cmp #1
    bne @away
@near:
    lda pending,x
    beq :+
    jsr read_all
    ldy ins,x
:   lda n_kind,x
    cmp #K_TIE
    beq @away
.if FADE
    cmp #K_END
    bne :+
    lda left_lo,x               ; no note follows: this one keeps its release
    cmp #1
    bne @away
    lda sh_ctl,x
    and #$fe
    sta sh_ctl,x
    jmp count
:
.endif
    lda i_ctl_end,y
    cmp left_lo,x
    bcc @open
    lda i_ctl_at,y
    clc
    adc left_lo,x
    tay
    lda end_ctl,y
    sta sh_ctl,x
    ldy ins,x
    jmp @envelope
@open:
    lda left_lo,x               ; the last tick has the gate off in any case
    cmp #1
    bne @envelope
    lda sh_ctl,x
    and #$fe
    sta sh_ctl,x
@envelope:
    lda i_env_end,y
    cmp left_lo,x
    bcc count
    lda i_env_at,y
    clc
    adc left_lo,x
    tay
    lda end_ad,y
    sta sh_ad,x
    lda end_sr,y
    sta sh_sr,x

count:
    lda left_lo,x
    bne :+
    dec left_hi,x
:   dec left_lo,x
    rts

.if pt_banks
pt_bank:
    bank pt
    rts
.endif
.if wt_banks
wt_bank:
    bank wt
    rts
.endif
.if ft_banks
ft_bank:
    bank ft
    rts
.endif

; Voice X starts with the row of the pitch table that its event has. Returns the ticks.
.if CHORDS
chord_row:
    lda n_row,x
    sta p_pos,x
.if pt_banks
    lda n_bank,x
    sta p_bank,x
    jsr pt_bank
.endif
.endif
; Voice X gets the value of row p_pos of the pitch table.
pitch_row:
    ldy p_pos,x
    load pt, lo
    sta pv_lo,x
    load pt, hi
    sta pv_hi,x
    load pt, ticks
    and #JUMP
    sta p_left,x
    rts

; ============================================================================
; Frequency of voice X from note and pitch table, without vibrato
; ============================================================================
frequency:
    lda #1
    sta dirty,x
    lda #0
    sta moved,x
    lda pitch,x
    sta tmp
.if pt_banks
    lda p_bank,x
    jsr pt_bank
.endif
    ldy p_pos,x
    load pt, ticks
    bmi @register
    clc
    lda pv_lo,x
.if SLIDES
    adc s_fine,x
.endif
    sta frac
    lda pv_hi,x
    jsr note_and_bend
    jmp @done
@register:
    lda pv_lo,x
    sta fq
    lda pv_hi,x
    jsr register
@done:
    sta fixed,x
    lda ptr
    sta step_lo,x
    lda ptr+1
    sta step_hi,x
.if GLIDES
    lda g_new,x
    beq :+
    lda #0
    sta g_new,x
    lda base_lo,x
    ora base_hi,x
    beq :+
    lda fq
    sta n_flo,x                 ; the event of a tie does not use it
    lda fq+1
    sta n_fhi,x
    jsr glide_left
:   lda g_lo,x
    ora g_hi,x
    beq @arrived
    jsr glide_step
    sec
    lda fq
    sbc g_lo,x
    sta fq
    lda fq+1
    sbc g_hi,x
    sta fq+1
@arrived:
.endif
    lda fq
    sta base_lo,x
    sta sh_flo,x
    lda fq+1
    sta base_hi,x
    sta sh_fhi,x
    rts

.if GLIDES
; One tick of the glide of voice X.
glide_step:
    lda g_lo,x
    sta mlo
    ldy g_by,x
    lda g_hi,x
@shift:
    cmp #$80                    ; keeps the sign
    ror
    ror mlo
    dey
    bne @shift
    sta mhi
    ora mlo
    bne :+
    inc mlo                     ; so that a rising glide arrives
:   sec
    lda g_lo,x
    sbc mlo
    sta g_lo,x
    lda g_hi,x
    sbc mhi
    sta g_hi,x
    rts

; The way of voice X from its frequency to n_flo and n_fhi, -$8000 to $7fff. Keeps Y.
glide_left:
    sec
    lda n_flo,x
    sbc base_lo,x
    sta g_lo,x
    lda n_fhi,x
    sbc base_hi,x
    sta g_hi,x
    bcc @down
    bpl @fits
    lda #$ff
    sta g_lo,x
    lda #$7f
    bne @clip
@down:
    bmi @fits
    lda #0
    sta g_lo,x
    lda #$80
@clip:
    sta g_hi,x
@fits:
    rts
.endif

; Note tmp with row Y of the pitch table: frequency in fq, step to the next
; semitone in ptr. A is not 0 if the row is a fixed frequency.
note_frequency:
    load pt, ticks
    bmi fixed_row
    load pt, lo
    sta frac
    clc
    load pt, hi
note_and_bend:                  ; semitones in A, their fraction in frac
    adc tmp
    tay
    sec
    lda fq_lo+1,y
    sbc fq_lo,y
    sta ptr
    lda fq_hi+1,y
    sbc fq_hi,y
    sta ptr+1
    lda fq_lo,y
    sta fq
    lda fq_hi,y
    sta fq+1
    lda frac
    beq no_fraction
    jsr scale
    sta mhi
    clc
    lda fq
    adc mlo
    sta fq
    lda fq+1
    adc mhi
    sta fq+1
    lda #0
no_fraction:
    rts
fixed_row:
    load pt, lo
    sta fq
    load pt, hi
register:
    sta fq+1
    lda #0
    sta ptr
    sta ptr+1
    lda #1
    rts

; (ptr * A + 128) / 256: high byte in A, low byte in mlo. Keeps X.
; a * b = f(a + b) - f(a - b), and the pointers hold one factor.
scale:
    sta m_sl
    sta m_sh
    eor #$ff
    sta m_dl
    sta m_dh
    ldy ptr
    sec
    lda (m_sl),y
    sbc (m_dl),y
    sta mlo
    lda (m_sh),y
    sbc (m_dh),y
    asl mlo                     ; round
    adc #0
    sta mlo
    ldy ptr+1
    beq @small
    sec
    lda (m_sl),y
    sbc (m_dl),y
    sta tmp
    lda (m_sh),y
    sbc (m_dh),y
    sta mhi
    clc
    lda tmp
    adc mlo
    sta mlo
    lda mhi
    adc #0
    rts
@small:
    tya
    rts

; ============================================================================
; Read the next event of voice X, then calculate its length in ticks. The parts
; can run in different ticks; `read_all` does what is left. Keeps X.
; ============================================================================
read_all:
    lda pending,x
    beq :++
    cmp #2
    beq :+
    jsr read_event
    jmp read_all
:   jmp read_time
:   rts

read_event:
    lda #2
    sta pending,x
.if CHORDS
    lda #0
    sta n_has,x
.endif
    lda #K_NOTE
    sta n_kind,x
    lda ev_lo,x
    sta ptr
    lda ev_hi,x
    sta ptr+1
    ldy #0
@byte:
    lda (ptr),y
    iny
    cmp #E_REST
    bcs :+
    jmp @note
:   bne :+
    jmp @rest
:   cmp #$c0
    bcc :+
    jmp @instrument
:
    cmp #$80
    bcc :+
    jmp @length
:
    cmp #E_TIE
    bne :+
    jmp @tie
:
    cmp #E_LONG
    bne :+
    jmp @long
:
    cmp #E_INS
    bne :+
    jmp @other
:
.if SLIDES
    cmp #E_SLIDE
    bne :+
    jmp @slide
:
.endif
.if TEMPOS > 1
    cmp #E_TEMPO
    bne :+
    jmp @tempo
:
.endif
.if CHORDS
    cmp #E_CHORD
    bne :+
    lda (ptr),y
    iny
    sta n_row,x
.if pt_banks
    lda (ptr),y
    iny
    sta n_bank,x
.endif
    lda #1
    sta n_has,x
    jmp @byte
:
.endif
    lda ord_lo,x                ; the end of this bar: go on with the next
    sta ptr
    lda ord_hi,x
    sta ptr+1
    ldy #1
    lda (ptr),y
    beq @finished
    pha
    dey
    lda (ptr),y
    pha
    clc
    lda ptr
    adc #2
    sta ord_lo,x
    lda ptr+1
    adc #0
    sta ord_hi,x
    pla
    sta ev_lo,x
    pla
    sta ev_hi,x
    lda #1                      ; its first event is another part
    sta pending,x
    rts
@finished:                      ; silent from here: rests without an end
    lda #K_END
    sta n_kind,x
    lda #$ff
    sta n_lo,x
    sta n_hi,x
    lda #0
    sta pending,x
    rts
@instrument:
    and #$3f
    sta n_ins,x
    jmp @byte
@length:
    and #$3f
    adc #0                      ; carry is set: 1 to 64
    sta length,x
    jmp @byte
@long:
    lda (ptr),y
    iny
    sta length,x
    jmp @byte
@other:
    lda (ptr),y
    iny
    sta n_ins,x
    jmp @byte
.if TEMPOS > 1
@tempo:
    lda (ptr),y
    iny
    sta s_tempo,x
    jmp @byte
.endif
@rest:
    lda #K_REST
    sta n_kind,x
    bne @timing
.if SLIDES
@slide:
    lda (ptr),y
    iny
    sta n_s0,x
    lda (ptr),y
    iny
    sta n_s1,x
    lda (ptr),y
    iny
    sta n_s2,x
    lda #1
    bne @tied
.endif
@tie:
.if SLIDES
    lda #0
@tied:
    sta n_slide,x
.endif
    lda #K_TIE
    sta n_kind,x
    lda (ptr),y
    iny
@note:
    sta n_pitch,x
@timing:
    tya
    clc
    adc ptr
    sta ev_lo,x
    lda ptr+1
    adc #0
    sta ev_hi,x
    lda n_kind,x
    bne @read
.if FILTER_COLUMN
    cpx #3
    beq @read
.endif
    lda n_pitch,x
    sta tmp
    ldy n_ins,x
.if CHORDS
    lda n_has,x
    bne :+
    lda i_pitch,y
    sta n_row,x
.if pt_banks
    lda i_pitch_bank,y
    sta n_bank,x
.endif
:
.if pt_banks
    lda n_bank,x
    jsr pt_bank
.endif
    ldy n_row,x
.else
.if pt_banks
    lda i_pitch_bank,y
    jsr pt_bank
.endif
    lda i_pitch,y
    tay
.endif
    jsr note_frequency
    sta n_fixed,x
    lda fq
    sta n_flo,x
    lda fq+1
    sta n_fhi,x
    lda ptr
    sta n_slo,x
    lda ptr+1
    sta n_shi,x
@read:
    rts

read_time:                      ; time += length * ticks per row
    lda #0
    sta pending,x
    lda length,x
    sta m_sl
    sta m_sh
    eor #$ff
    sta m_dl
    sta m_dh
.if TEMPOS > 1
    ldy s_tempo,x
    lda row_0,y
.else
    lda #<ROW_FRACTION
.endif
    beq @middle
    tay
    sec
    lda (m_sl),y
    sbc (m_dl),y
    sta mlo
    lda (m_sh),y
    sbc (m_dh),y
    sta tmp
    clc
    lda time0,x
    adc mlo
    sta time0,x
    lda time1,x
    adc tmp
    sta time1,x
    bcc @middle
    inc time2,x
    bne @middle
    inc time3,x
@middle:
.if TEMPOS > 1
    ldy s_tempo,x
    lda row_1,y
.else
    lda #>ROW_FRACTION
.endif
    beq @whole
    tay
    sec
    lda (m_sl),y
    sbc (m_dl),y
    sta mlo
    lda (m_sh),y
    sbc (m_dh),y
    sta tmp
    clc
    lda time1,x
    adc mlo
    sta time1,x
    lda time2,x
    adc tmp
    sta time2,x
    bcc @whole
    inc time3,x
@whole:
.if TEMPOS > 1
    ldy s_tempo,x
    lda row_2,y
.else
    lda #ROW_TICKS
.endif
    tay
    sec
    lda (m_sl),y
    sbc (m_dl),y
    sta mlo
    lda (m_sh),y
    sbc (m_dh),y
    sta tmp
    clc
    lda time2,x
    adc mlo
    sta time2,x
    lda time3,x
    adc tmp
    sta time3,x
    ; round to a tick, a half to even
.if SWING                       ; time has even rows: add what this row is late
    clc
    lda s_row,x
    adc length,x
    sta s_row,x
    and #3
.if TEMPOS > 1
    sta tmp
    lda s_tempo,x
    asl
    asl
    ora tmp
.endif
    tay
    clc
    lda time0,x
    adc swing_0,y
    sta tmp
    lda time1,x
    adc swing_1,y
    pha
    lda time2,x
    adc swing_2,y
    sta mlo
    lda time3,x
    adc swing_3,y
    sta mhi
    pla
.else
    lda time0,x
    sta tmp
    lda time2,x
    sta mlo
    lda time3,x
    sta mhi
    lda time1,x
.endif
    bpl @rounded                ; less than a half
    asl
    ora tmp
    bne @up
    lda mlo
    and #1
    beq @rounded
@up:
    inc mlo
    bne @rounded
    inc mhi
@rounded:
    sec
    lda mlo
    tay
    sbc last_lo,x
    sta n_lo,x
    lda mhi
    sbc last_hi,x
    sta n_hi,x
    tya
    sta last_lo,x
    lda mhi
    sta last_hi,x
    rts

.if FILTERS
; ============================================================================
; The filter. Its cutoff table works like those of the voices
; ============================================================================
filter:
.if FILTER_COLUMN
    ldx #3
    lda left_lo+3
    ora left_hi+3
    bne @count
    lda pending+3
    beq :+
    jsr read_all
:   lda n_lo+3
    sta left_lo+3
    lda n_hi+3
    sta left_hi+3
    lda #1
    sta pending+3
    ldy n_kind+3
    beq @begin
    dey
    beq @count                  ; a long one goes on
    lda #0
    sta f_alone
    beq @count
@begin:
    lda #1
    sta f_alone
    lda #0
    sta f_new
    ldy n_pitch+3
    jsr filter_start
    ldy n_pitch+3
    lda fi_voices,y
    sta f_route
    ldx #3
    jmp count
@count:
    jsr count
    lda f_alone
    beq @notes
    lda #0                      ; notes do not move it
    sta f_new
    beq step_filter             ; always
@notes:
.endif
    lda f_bits
    sta f_route
    ldy f_new
    beq step_filter
    lda #0
    sta f_new
    dey
filter_start:                   ; filter Y
.if FM
    lda fi_fm,y
    sta f_fm
    lda fi_limit,y
    sta f_limit
.endif
.if TYPES
    ldx fi_type,y
    stx f_type
    lda ty_ticks,x
    sta f_wait
    lda ty_value,x
    asl
    asl
    asl
    asl
    sta f_res
    lda ty_value,x
    and #$f0
    sta f_mode
.else
    lda fi_mode,y
    sta f_mode
    lda fi_res,y
    sta f_res
.endif
    lda fi_cutoff,y
    sta f_pos
.if ft_banks
    lda fi_bank,y
    sta f_bank
    jsr ft_bank
    lda f_pos
.endif
    tay
    load ft, ticks
    sta f_left
    load ft, lo
    sta f_lo
    load ft, hi
    sta f_hi
    jmp cutoff
step_filter:
.if TYPES
    lda f_wait
    beq @typed
    dec f_wait
    bne @typed
    ldy f_type
    iny
    lda ty_ticks,y
    cmp #JUMP
    bne :+
    lda ty_value,y
    tay
    lda ty_ticks,y
:   sta f_wait
    sty f_type
    lda ty_value,y
    asl
    asl
    asl
    asl
    sta f_res
    lda ty_value,y
    and #$f0
    sta f_mode
@typed:
.endif
    lda f_left
    beq filter_done
.if ft_banks
    lda f_bank
    jsr ft_bank
.endif
    ldy f_pos
    dec f_left
    bne @same
    iny
    load ft, ticks
    cmp #JUMP
    bne :+
    load ft, lo
    tay
    load ft, ticks
:   sty f_pos
    and #JUMP
    sta f_left
    load ft, ticks
    and #STEP
    bne @add
    load ft, lo
    sta f_lo
    load ft, hi
    sta f_hi
    jmp cutoff
@same:
    load ft, ticks
    and #STEP
    beq filter_done
@add:
    clc
    lda f_lo
    add ft, lo
    sta f_lo
    lda f_hi
    add ft, hi
    sta f_hi
cutoff:
    lda f_lo
    lsr
    lsr
    lsr
    lsr
    lsr
    sta sh_cut
filter_done:
    rts

voice_bit:
    .byte 1, 2, 4
.endif

; ============================================================================
; Master volume, by bars
; ============================================================================
volume:
    lda v_lo
    bne @count
    lda v_hi
    bne @borrow
    lda v_bars
    beq @done                   ; the last value stays
    dec v_bars
    bne @bar
    inc v_pos
    ldy v_pos
    lda vol_value,y
    sta sh_vol
    lda vol_bars,y
    sta v_bars
    beq @done
@bar:
    jsr volume_time
    lda v_lo
    bne @count
@borrow:
    dec v_hi
@count:
    dec v_lo
@done:
    rts

volume_time:                    ; ticks of this bar; it starts on its first whole tick
.if TEMPOS > 1
    ldy v_pos
    lda vol_tempo,y
    tay
.endif
    clc
    lda v_time
.if TEMPOS > 1
    adc bar_time_0,y
.else
    adc #<BAR_TIME
.endif
    sta v_time
    lda v_time+1
.if TEMPOS > 1
    adc bar_time_1,y
.else
    adc #>BAR_TIME
.endif
    sta v_time+1
    lda v_time+2
.if TEMPOS > 1
    adc bar_time_2,y
.else
    adc #^BAR_TIME
.endif
    sta v_time+2
    lda v_time+3
.if TEMPOS > 1
    adc bar_time_3,y
.else
    adc #>(BAR_TIME >> 16)
.endif
    sta v_time+3
    lda v_time
    ora v_time+1
    cmp #1                      ; carry: there is a fraction
    lda v_time+2
    adc #0
    tay
    lda v_time+3
    adc #0
    sta tmp
    tya
    sec
    sbc v_last
    sta v_lo
    lda tmp
    sbc v_last+1
    sta v_hi
    sty v_last
    lda tmp
    sta v_last+1
    rts

.segment "RODATA"
; PAL frequencies of all notes from C-0 (16 Hz), and one more to calculate between them
fq_lo:  .lobytes FREQUENCIES
fq_hi:  .hibytes FREQUENCIES
