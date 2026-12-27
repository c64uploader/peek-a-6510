; PAL C64 all-borders demo: flying sprites, raster bars that follow the music, and giant
; text in the bottom border (ca65). All 4 borders are open on lines 20..283.
;   - Double-IRQ 0-jitter stabilizer on lines 14 -> 16 (no badlines)
;   - Bottom + top border: $D011 RSEL 1->0 on line 249, restored on line 255
;   - Left + right borders: DEC/STX $D016 at CYC=50 on every line
;   - Badline suppression across 48..247 via YSCROLL toggling ($1F / $1A)
;   - The display kernel is unrolled: one block of code per raster line
;       20..251   8 flying sprites over 5 raster bars. Sprite DMA varies per line, so
;                 CIA1 Timer A (period 63) resyncs each line. Free slots look up the
;                 next sprite positions
;       252..258  no sprites; all 8 are set up again as letters
;       259..279  8 X-expanded letters scroll through the open bottom border. DMA is the
;                 same on every line, so no sync. Free time computes the next scroll step
;   - 3-voice SID player; each bar glows with one instrument
;
; Build: cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln open_borders.lbl -o open_borders.prg open_borders.s

.segment "CODE"
.export start, irq1, irq2, kernel, after_open, play, draw_bars, vblank_done, frame_cnt

VIC_SPR_MSB = $d010
VIC_CTRL1   = $d011
VIC_RASTER  = $d012
VIC_SPR_EN  = $d015
VIC_CTRL2   = $d016
VIC_SPR_MC  = $d01c
VIC_SPR_XX  = $d01d
VIC_IRR     = $d019
VIC_IMR     = $d01a
VIC_BORDER  = $d020
VIC_BG0     = $d021
VIC_SPR_MC0 = $d025
VIC_SPR_MC1 = $d026
SPR_PTRS    = $07f8
SPR_DATA    = $2000     ; 8 characters (pointers 128..135), sine table, letters
IDLE_BYTE   = $3fff
IRQ_VEC     = $0314

; Zero page (BASIC is never returned to)
TX_X        = $40       ; 8 letter X positions, low bytes
TX_MSB      = $48       ; and bit 8 of each
TX_PTR      = $49       ; 8 letter sprite pointers
TX_FINE     = $51       ; scroll position within one letter (0..53)
TX_POS      = $52       ; first visible letter in the text
TX_GRAD     = $53       ; gradient phase (0..31)
TX_OLD      = $54
WAVE_X      = $58       ; per character: main wave and wobble, summed in update_sprites
WAVE_W      = $60
char_x_lo   = $68
char_x_hi   = $70
char_y      = $78
P_TICK      = $80       ; music: frames left in this row
P_ROW       = $81
P_BAR       = $82
P_DRUM      = $83       ; index into the drum tables, $ff = none
P_LEAD_CNT  = $84
P_LEAD_POS  = $85
P_LEAD_LO   = $86
P_LEAD_HI   = $87
P_VIB       = $88
GLOW        = $90       ; per bar: 0 (dim) .. 15 (instrument just triggered)
ZP_LO       = $fb
ZP_MSB      = $fc
ZP_MIN1     = $fd
ZP_MIN2     = $fe

; RAM tables, built at startup
BAR_BUF     = $3000     ; $D021 per raster line, from line 20
BAR_Y       = $3200     ; bar position in BAR_BUF per phase (0..209)
SPR_Y       = $3300     ; sprite Y per phase (51..228)
SPR_WOB     = $3400     ; horizontal wobble added to sprite X per phase (4..98)
ROT_X       = $8000     ; one page per character, rotated to its place in the ribbon,
ROT_Y       = $8800     ; so the kernel reads them with one index and no page crossing
ROT_W       = $9000

KERNEL      = $4000
FIRST_LINE  = 20
SETUP_LINE  = 252       ; flying sprites and bars end above this line
TEXT_LINE   = 259       ; sprite Y of the letters: shown on lines 260..280
LAST_LINE   = 283

BASE        = $00       ; backdrop behind the bars (black)
PANEL       = $00       ; backdrop behind the text
SHADOW      = $06
PITCH       = 54        ; 8 letters x 54 = visible width (384) + one letter (48)
TEXT_LEN    = 16        ; must be a power of 2
SPEED       = 2         ; pixels per frame

RASTER_IRQ1 = 14
RASTER_IRQ2 = 16

; Tuned live in x64sc
SYNC_PHASE  = 65        ; Timer A reads 31 at the sync point of a line without sprites
DELAY       = 36        ; first DEC $D016 at line 20, CYC=50
DELAY_FINE  = 2
TEXT_FREE   = 25        ; free cycles on a letter line

; Continue at a fixed address (CODE is linked at $080D)
.macro at address
    .res (address) - $080d - (* - start), 0
.endmacro

.macro next_page
    .res (- (* - start) - $0d) & $ff, 0
.endmacro

; Spend exactly n cycles (0 or 2+)
.macro pad n
    .if (n) & 1
        bit $ea
        .repeat ((n) - 3) / 2
            nop
        .endrepeat
    .else
        .repeat (n) / 2
            nop
        .endrepeat
    .endif
.endmacro

start:
    sei
    ldx #$ff            ; BASIC is never returned to
    txs
    lda #$7f
    sta $dc0d
    sta $dd0d
    lda $dc0d
    lda $dd0d

    lda #$00
    sta VIC_SPR_EN      ; irq2 turns them on; their DMA would upset the first frame
    sta IDLE_BYTE
    lda #BASE           ; Border matches BG0 so lines outside 20..283 blend seamlessly
    sta VIC_BORDER
    sta VIC_BG0

    ; Clear screen ($0400-$07e7) and set light-blue color RAM ($d800-$dbe7)
    ldx #$00
@clr:
    lda #$20
    sta $0400,x
    sta $0500,x
    sta $0600,x
    sta $06e8,x
    lda #$0e
    sta $d800,x
    sta $d900,x
    sta $da00,x
    sta $dae8,x
    inx
    bne @clr

    ; Build the lookup tables
    ldx #$00
tables:
    lda sin_tbl,x
    lsr
    lsr
    sta SPR_WOB,x       ; sin/4 ...
    lsr
    sta ZP_LO           ; sin/8
    lsr
    sta ZP_MSB          ; sin/16
    lda sin_tbl,x
    sec
    sbc ZP_LO
    sec
    sbc ZP_MSB
    sta BAR_Y,x         ; sin * 13/16
    lda sin_tbl,x
    sec
    sbc SPR_WOB,x
    sec
    sbc ZP_MSB
    clc
    adc #51
    sta SPR_Y,x         ; sin * 11/16 + 51
    lda SPR_WOB,x
    clc
    adc ZP_LO
    adc #4
    sta SPR_WOB,x       ; ... + sin/8 + 4
    lda #BASE
    sta BAR_BUF,x
    inx
    bne tables

    ; Rotated copies: page c of ROT_X and ROT_Y starts at phase c * 32, ROT_W at c * 64
    lda #$00
    sta ZP_LO
    ldx #0
rot_page:
    stx ZP_MIN1
    ldy #0
rot_byte:
    tya
    clc
    adc mul32_tbl,x
    tax
    lda sin_tbl,x
rot_x_dst = * + 2
    sta ROT_X,y
    lda SPR_Y,x
rot_y_dst = * + 2
    sta ROT_Y,y
    ldx ZP_MIN1
    tya
    clc
    adc mul64_tbl,x
    tax
    lda SPR_WOB,x
rot_w_dst = * + 2
    sta ROT_W,y
    ldx ZP_MIN1
    iny
    bne rot_byte
    inc rot_x_dst
    inc rot_y_dst
    inc rot_w_dst
    inx
    cpx #8
    bne rot_page

    ldx #7                  ; first positions; the kernel looks up all later ones
@first:
    lda mul32_tbl,x
    clc
    adc phase_y
    tay
    lda SPR_Y,y
    sta char_y,x
    ldy mul32_tbl,x         ; phase_x and phase_w start at 0
    lda sin_tbl,y
    sta WAVE_X,x
    ldy mul64_tbl,x
    lda SPR_WOB,y
    sta WAVE_W,x
    dex
    bpl @first
    jsr music_init

    ; Panel behind the text
    ldx #LAST_LINE + 1 - SETUP_LINE
panel_loop:
    lda panel_tbl,x
    sta BAR_BUF + SETUP_LINE - FIRST_LINE,x
    dex
    bpl panel_loop

    lda #$00
    sta TX_FINE
    sta TX_POS
    sta TX_GRAD
    ldx #7
@letters:
    lda #<BLANK
    sta TX_PTR,x
    lda #$00
    sta TX_X,x
    dex
    bpl @letters
    sta TX_MSB

    lda #$ff
    sta VIC_SPR_MC      ; all sprites multicolor

    ; Initialize sprite positions cleanly
    jsr update_sprites
    jsr draw_bars

    lda #<irq1
    sta IRQ_VEC
    lda #>irq1
    sta IRQ_VEC+1
    lda #$1f            ; RSEL=1, DEN=1, YSCROLL=7
    sta VIC_CTRL1
    lda #RASTER_IRQ1
    sta VIC_RASTER
    lda #$01
    sta VIC_IRR         ; drop a raster interrupt latched earlier: it would start irq1 late
    sta VIC_IMR
    cli

main:
    jmp main

irq1:
    lda #$01
    sta VIC_IRR
    lda #<irq2
    sta IRQ_VEC
    lda #>irq2
    sta IRQ_VEC+1
    lda #RASTER_IRQ2
    sta VIC_RASTER
    tsx
    cli
    .repeat 36
        nop
    .endrepeat
    jmp $ea81

    next_page               ; no branch in irq2 may cross a page
irq2:
    txs
    pad 12
    bit $ea             ; 15 cyc -> cmp VIC_RASTER reads at cyc 62 (16) or 0 (17)
    lda VIC_RASTER
    cmp VIC_RASTER
    beq @stable
@stable:
    lda #$1f            ; RSEL=1, DEN=1, YSCROLL=7 (no badlines in 20..47)
    sta VIC_CTRL1
    lda #$c8            ; 40-col mode
    sta VIC_CTRL2

    ; Start CIA1 Timer A free-running at exact period 63 cycles ($003E).
    ; The first countdown starts from SYNC_PHASE, which sets the phase for the kernel.
    lda #$00
    sta $dc0e
    sta $dc05
    lda #SYNC_PHASE
    sta $dc04
    lda #$11            ; force load + start continuous
    sta $dc0e
    lda #62             ; reload value from the first underflow on
    sta $dc04

    lda #$ff            ; Re-enable all 8 sprites for the active frame (after vblank)
    sta VIC_SPR_EN

    ; Delay from line 17 to line 20 so that the first DEC $D016 starts at CYC=50
    ldx #DELAY
@delay:
    dex
    bne @delay
    pad DELAY_FINE
    ldx #$c8            ; 40-col $D016 value, kept in X through the kernel
    lda #BASE
    jmp kernel

after_open:
    lda #$00            ; Disable sprites during vblank (prevents Y=35..55 ghost-wrapping
    sta VIC_SPR_EN      ; through LIN=291..311 -> 0..19 and stalling irq2!)
    sta VIC_SPR_XX
    sta VIC_SPR_MC0     ; characters: black outlines ...
    lda #$01
    sta VIC_SPR_MC1     ; ... and white highlights

    ; Advance evolving sine-wave phases
    inc phase_x
    inc phase_x         ; +2/frame
    lda frame_cnt
    and #$01
    bne @skip_slow
    inc phase_y         ; +1 every 2 frames
    inc phase_w         ; slow wave shape evolution
@skip_slow:
    inc phase_y         ; +1.5/frame average
    jsr update_sprites
    inc bar_phase
    jsr play
    jsr draw_bars
    inc frame_cnt
vblank_done:            ; must be reached before RASTER_IRQ1 (line 14)

    lda #$01
    sta VIC_IRR
    lda #RASTER_IRQ1
    sta VIC_RASTER
    lda #<irq1
    sta IRQ_VEC
    lda #>irq1
    sta IRQ_VEC+1
    jmp $ea81

; Copy character Y to hardware sprite `slot`. Its X bit 8 is shifted into ZP_MSB, so
; after slots 0..7 in order every bit is in place.
.macro set_slot slot
    lda spr_ptrs,y
    sta SPR_PTRS+(slot)
    lda spr_colors,y
    sta $d027+(slot)
    lda char_x_lo,y
    sta $d000+2*(slot)
    lda char_y,y
    sta $d001+2*(slot)
    lda char_x_hi,y
    lsr
    ror ZP_MSB
.endmacro

; Advance Y to the next character that is not already in slot 0 or 1
.macro next_char
    .local next
next:
    iny
    cpy ZP_MIN1
    beq next
    cpy ZP_MIN2
    beq next
.endmacro

; Update all 8 characters along an evolving 2D sine-wave ribbon spanning
; X = 4..353 (left border -> screen -> deep right border, right to screen edge!)
; Y = 51..228 (they must end above SETUP_LINE)
; Uses lookup tables and unrolled register writes to leave vblank time for the bars.
; Places the 2 leftmost characters in spr0/spr1 (avoiding spr0 X=331 / spr1 X=347
; own-DMA smear) and the 6 rightmost in spr2..spr7 (clean through X=355).
update_sprites:
    ; 1. The kernel has looked up both X waves and Y; add up X = 4..353
    .repeat 8, c
        lda WAVE_X + c
        clc
        adc WAVE_W + c
        sta char_x_lo + c
        lda #$00
        rol
        sta char_x_hi + c
    .endrepeat

    ; 2. Fast single-pass 2-min scan in zero page (no char_order buffer!)
    lda #0
    sta ZP_MIN1
    lda #1
    sta ZP_MIN2
    ldx #1
@find_mins:
    ldy ZP_MIN1
    lda char_x_hi,x
    cmp char_x_hi,y
    bcc @is_min1
    bne @chk_min2
    lda char_x_lo,x
    cmp char_x_lo,y
    bcs @chk_min2
@is_min1:
    lda ZP_MIN1
    sta ZP_MIN2
    stx ZP_MIN1
    jmp @fm_next
@chk_min2:
    cpx #1
    beq @fm_next
    ldy ZP_MIN2
    lda char_x_hi,x
    cmp char_x_hi,y
    bcc @is_min2
    bne @fm_next
    lda char_x_lo,x
    cmp char_x_lo,y
    bcs @fm_next
@is_min2:
    stx ZP_MIN2
@fm_next:
    inx
    cpx #8
    bne @find_mins

    ; 3. Assign min1->spr0, min2->spr1, remaining 6->spr2..spr7 directly!
    ldy ZP_MIN1
    set_slot 0
    ldy ZP_MIN2
    set_slot 1
    ldy #$ff
    .repeat 6, n
        next_char
        set_slot n+2
    .endrepeat
    lda ZP_MSB
    sta VIC_SPR_MSB
    rts

; Draw the 5 bars into BAR_BUF. They follow each other around a cylinder, so the front
; one must be drawn last: the leader passes behind the others at the top of the
; screen and in front of them at the bottom. The order flips when the middle bar is
; halfway between, where neighbours are too far apart to overlap.
; Each bar carries 3 BASE lines on both sides. They erase its previous position (it
; moves at most 3 lines per frame) and outline it against the bar behind it.
; Its GLOW selects one of 4 ramps: the lit core widens when its instrument plays.
BAR_GAP  = 22           ; phase distance between bars

.macro bar_sub bar
    .local ramps
    lda bar_phase
    clc
    adc #bar*BAR_GAP
    tay
    ldx BAR_Y,y
    lda #BASE
    .repeat 3, k
        sta BAR_BUF+k,x
        sta BAR_BUF+22-k,x
    .endrepeat
    lda GLOW + bar
    lsr
    lsr
    tay                 ; ramp 0..3
    .repeat 8, k
        lda ramps + 4*k,y
        sta BAR_BUF+3+k,x
        sta BAR_BUF+19-k,x
    .endrepeat
    lda ramps + 32,y
    sta BAR_BUF+11,x
    rts
ramps:
.endmacro

draw_bars:
    lda bar_phase
    clc
    adc #2*BAR_GAP
    tay
    lda BAR_Y,y         ; middle bar
    cmp #105
    bcs @lower
    jsr bar4
    jsr bar3
    jsr bar2
    jsr bar1
    jmp bar0
@lower:
    jsr bar0
    jsr bar1
    jsr bar2
    jsr bar3
    jmp bar4

; Ramps ordered by luminance: 9 rows from edge to center, one column per glow level
bar0: bar_sub 0  ; ice blue: chords
    .byte $06, $06, $06, $04
    .byte $06, $06, $06, $0e
    .byte $06, $04, $04, $0e
    .byte $04, $04, $0e, $03
    .byte $04, $0e, $0e, $03
    .byte $04, $0e, $03, $0d
    .byte $0e, $0e, $03, $0d
    .byte $0e, $03, $0d, $01
    .byte $0e, $03, $01, $01
bar1: bar_sub 1  ; violet: lead
    .byte $06, $06, $06, $0b
    .byte $06, $0b, $0b, $0b
    .byte $06, $0b, $04, $04
    .byte $0b, $04, $04, $0e
    .byte $0b, $04, $0e, $0a
    .byte $04, $04, $0a, $0a
    .byte $04, $0e, $0f, $0f
    .byte $04, $0e, $0f, $01
    .byte $04, $0a, $01, $01
bar2: bar_sub 2  ; ember: kick
    .byte $09, $09, $09, $02
    .byte $09, $09, $02, $02
    .byte $09, $02, $02, $08
    .byte $02, $02, $08, $08
    .byte $02, $02, $08, $0a
    .byte $02, $08, $0a, $0a
    .byte $02, $08, $0a, $07
    .byte $08, $0a, $07, $07
    .byte $08, $0a, $01, $01
bar3: bar_sub 3  ; gold: snare
    .byte $09, $09, $09, $08
    .byte $09, $09, $09, $08
    .byte $09, $09, $08, $0a
    .byte $09, $08, $08, $0a
    .byte $08, $08, $0a, $0f
    .byte $08, $08, $0f, $07
    .byte $08, $0a, $07, $07
    .byte $08, $0a, $07, $01
    .byte $08, $0f, $01, $01
bar4: bar_sub 4  ; emerald: bass
    .byte $09, $09, $09, $0b
    .byte $0b, $0b, $0b, $0b
    .byte $0b, $0b, $0b, $05
    .byte $0b, $05, $05, $05
    .byte $05, $05, $05, $03
    .byte $05, $05, $03, $03
    .byte $05, $05, $0d, $0d
    .byte $05, $03, $0d, $01
    .byte $05, $03, $01, $01

; ---------------------------------------------------------------------------------------
; Music: 16 bars of 16 rows. Voice 1 plays drums and bass, voice 2 broken chords, voice 3
; the lead. Each voice starts its notes in a different frame to spread the work.
SPEED_ROW = 7               ; frames per row

KICK  = 1                   ; codes in the rhythm table
SNARE = 2
BASS  = 3
OCT   = BASS + 12

.macro trigger voice, wave
    lda #wave
    sta $d404 + 7*voice
    lda #wave | 1
    sta $d404 + 7*voice
.endmacro

music_init:
    ldx #$18
@regs:
    lda sid_init,x
    sta $d400,x
    dex
    bpl @regs
    lda #0
    ldx #4
@glow:
    sta GLOW,x
    dex
    bpl @glow
    sta P_TICK
    sta P_LEAD_POS
    sta P_VIB
    sta P_LEAD_LO
    sta P_LEAD_HI
    lda #15
    sta P_ROW
    sta P_BAR
    lda #1
    sta P_LEAD_CNT
    lda #$ff
    sta P_DRUM
    rts

play:
    ldy P_TICK
    dey
    bpl :+
    ldy #SPEED_ROW - 1
:   sty P_TICK
    cpy #SPEED_ROW - 1
    beq new_row
    cpy #SPEED_ROW - 2
    bne :+
    jmp lead
:   cpy #SPEED_ROW - 3
    bne :+
    jmp chords
:   jmp effects

new_row:                    ; voice 1: drums and bass
    ldx P_ROW
    inx
    txa
    and #15
    sta P_ROW
    bne :+
    ldx P_BAR
    inx
    txa
    and #15
    sta P_BAR
:   ldy P_BAR
    lda bar_rhythm,y
    clc
    adc P_ROW
    tax
    lda rhythm,x
    bne :+
    jmp effects
:   cmp #KICK
    beq @kick
    cmp #SNARE
    beq @snare
    clc                     ; bass: BASS or BASS + 12
    adc bar_root,y
    tax
    lda freq_lo - BASS,x
    sta $d400
    lda freq_hi - BASS,x
    sta $d401
    lda #$ff
    sta P_DRUM
    lda #$0a
    sta $d405
    lda #$00
    sta $d406
    trigger 0, $40
    lda #13
    sta GLOW + 4
    jmp effects
@kick:
    lda #15
    sta GLOW + 2
    lda #drum_kick - drum_wave
    beq @drum
@snare:
    lda #15
    sta GLOW + 3
    lda #drum_snare - drum_wave
@drum:
    sta P_DRUM
    lda #$00
    sta $d405
    lda #$f8
    sta $d406
    jmp effects

lead:                       ; voice 3: note, length in rows
    dec P_LEAD_CNT
    beq :+
    jmp effects
:   ldy P_LEAD_POS
    lda lead_notes + 1,y
    sta P_LEAD_CNT
    lda lead_notes,y
    iny
    iny
    cpy #lead_end - lead_notes
    bcc :+
    ldy #0
:   sty P_LEAD_POS
    tax
    bne @note
    lda #$40
    sta $d412
    jmp effects
@note:
    lda freq_lo,x
    sta P_LEAD_LO
    lda freq_hi,x
    sta P_LEAD_HI
    trigger 2, $40
    lda #0
    sta P_VIB
    lda #15
    sta GLOW + 1
    jmp effects

chords:                     ; voice 2: one chord note per row
    lda P_ROW
    and #7
    tax
    ldy P_BAR
    lda bar_chord,y
    clc
    adc chord_steps,x
    tax
    ldy chord_notes,x
    lda freq_lo,y
    sta $d407
    lda freq_hi,y
    sta $d408
    trigger 1, $40
    lda #10
    sta GLOW + 0

effects:
    ldy P_DRUM
    bmi @no_drum
    lda drum_pitch,y
    sta $d401
    lda drum_wave,y
    sta $d404
    beq @drum_end
    iny
    .byte $2c               ; bit abs: skip the next instruction
@drum_end:
    ldy #$ff
    sty P_DRUM
@no_drum:
    ldy P_VIB               ; lead vibrato, starting after 16 frames
    lda vib_next,y
    sta P_VIB
    lda P_LEAD_LO
    clc
    adc vib_lo,y
    sta $d40e
    lda P_LEAD_HI
    adc vib_hi,y
    sta $d40f
    ldy phase_w             ; slow filter sweep over the chords
    lda SPR_WOB,y
    clc
    adc #$18
    sta $d416
    lda phase_x             ; pulse width movement
    sta $d409
    rts

sid_init:
    .byte 0, 0, 0, $08, $00, $0a, $00       ; voice 1
    .byte 0, 0, 0, $04, $00, $09, $00       ; voice 2: plucked
    .byte 0, 0, 0, $06, $00, $3a, $79       ; voice 3: soft attack, long release
    .byte 0, $30, $42, $1f                  ; low-pass on voice 2, volume 15

; Notes: 0 = C-1
C_ = 0
D_ = 2
E_ = 4
F_ = 5
G_ = 7
A_ = 9
B_ = 11
O4 = 36
O5 = 48

rhythm:
    .byte KICK, 0, BASS, 0, SNARE, 0, BASS, 0, KICK, 0, OCT, BASS, SNARE, 0, BASS, 0
    .byte KICK, 0, BASS, 0, SNARE, 0, BASS, KICK, 0, BASS, KICK, 0, SNARE, 0, SNARE, SNARE
    .byte KICK, 0, 0, 0, BASS, 0, 0, OCT, KICK, 0, 0, 0, BASS, 0, OCT, 0
bar_rhythm:
    .byte 0, 0, 0, 16, 0, 0, 0, 16, 32, 32, 32, 32, 0, 0, 0, 16
bar_root:                   ; Am F C G  Am Em F G
    .repeat 2
        .byte 12+A_, 12+F_, 24+C_, 12+G_, 12+A_, 12+E_, 12+F_, 12+G_
    .endrepeat
bar_chord:
    .repeat 2
        .byte 0, 4, 8, 12, 0, 16, 4, 12
    .endrepeat
chord_steps:
    .byte 0, 1, 2, 3, 2, 3, 1, 2
chord_notes:
    .byte 24+A_, O4+C_, O4+E_, O4+A_        ; Am
    .byte 24+A_, O4+C_, O4+F_, O4+A_        ; F
    .byte 24+G_, O4+C_, O4+E_, O4+G_        ; C
    .byte 24+G_, 24+B_, O4+D_, O4+G_        ; G
    .byte 24+G_, 24+B_, O4+E_, O4+G_        ; Em
lead_notes:                 ; 256 rows
    .byte O5+E_, 6, O5+D_, 2, O5+C_, 4, O4+A_, 4
    .byte O5+C_, 6, O5+D_, 2, O4+A_, 8
    .byte O4+G_, 4, O5+C_, 4, O5+E_, 6, O5+D_, 2
    .byte O5+D_, 10, 0, 6
    .byte O5+E_, 6, O5+G_, 2, O5+A_, 4, O5+G_, 4
    .byte O5+E_, 8, O5+D_, 4, O4+B_, 4
    .byte O5+C_, 6, O5+D_, 2, O5+C_, 4, O4+A_, 4
    .byte O4+B_, 10, 0, 6
    .byte O4+A_, 8, O5+C_, 8
    .byte O4+A_, 12, 0, 4
    .byte O4+G_, 8, O5+E_, 8
    .byte O5+D_, 12, 0, 4
    .byte O5+C_, 8, O5+E_, 8
    .byte O4+B_, 12, 0, 4
    .byte O4+A_, 6, O5+C_, 6, O5+F_, 4
    .byte O5+D_, 8, O4+B_, 8
lead_end:

drum_wave:                  ; one byte per frame, 0 = end
drum_kick:
    .byte $81, $41, $41, $11, $11, $11, $10, 0
drum_snare:
    .byte $81, $41, $81, $81, $80, $80, 0
drum_pitch:
    .byte $38, $1a, $10, $0b, $08, $06, $05, 0
    .byte $40, $16, $38, $34, $30, $2c, 0

vib_next:                   ; 16 frames of rest, then loop over 8
    .repeat 23, n
        .byte n + 1
    .endrepeat
    .byte 16
vib_lo:
    .res 16, 0
    .byte 24, 48, 48, 24, <-24, <-48, <-48, <-24
vib_hi:
    .res 16, 0
    .byte 0, 0, 0, 0, $ff, $ff, $ff, $ff

.include "notes.inc"

mul32_tbl:
    .byte 0, 32, 64, 96, 128, 160, 192, 224

mul64_tbl:
    .byte 0, 64, 128, 192, 0, 64, 128, 192

spr_ptrs:
    .byte 128, 129, 130, 131, 132, 133, 134, 135    ; SPR_DATA / 64 + c

spr_colors:
    .byte $07, $08, $03, $0d, $0a, $04, $07, $0e

phase_x:   .byte 0
phase_y:   .byte 40
phase_w:   .byte 0
frame_cnt: .byte 0
bar_phase: .byte 0

; ---------------------------------------------------------------------------------------
; Sprites: 8 characters, sine table (its label is in the include), letters
    at SPR_DATA
sprite_gfx:
.include "sprites_data.inc"
    next_page
glyphs:
.include "glyphs.inc"
glyph_blank:
    .res 64, 0

GLYPH_PTR = (SPR_DATA + (glyphs - sprite_gfx)) / 64
BLANK     = GLYPH_PTR + 9

; Kernel tables: indexed reads there must not cross a page
    next_page
letter_x:                   ; X of letters 0..3 and 4..7 for each fine position
    .repeat 4, n
        .repeat PITCH, f
            .byte <(n*PITCH + f - 56 + 504*(n*PITCH + f < 56))
        .endrepeat
    .endrepeat
    next_page
letter_x4:
    .repeat 4, n
        .repeat PITCH, f
            .byte <((n+4)*PITCH + f - 56)
        .endrepeat
    .endrepeat
    next_page
letter_msb:
    .repeat PITCH, f
        .byte (f - 56 + 504 > 255) | ((4*PITCH + f - 56 > 255) << 4) | ((5*PITCH + f - 56 > 255) << 5) | ((6*PITCH + f - 56 > 255) << 6) | ((7*PITCH + f - 56 > 255) << 7) | ((PITCH + f < 56) << 1)
    .endrepeat
fine_next:                  ; f - SPEED, wrapping to the next letter
    .repeat PITCH, f
        .byte (f + PITCH - SPEED) .mod PITCH
    .endrepeat
fine_wrap:
    .repeat PITCH, f
        .byte f < SPEED
    .endrepeat
text:                       ; P E K - A 6 5 1 0 = glyphs 0..8, blank = 9
    .repeat 2
        .byte GLYPH_PTR+0, GLYPH_PTR+1, GLYPH_PTR+1, GLYPH_PTR+2, GLYPH_PTR+3, GLYPH_PTR+4
        .byte GLYPH_PTR+3, GLYPH_PTR+5, GLYPH_PTR+6, GLYPH_PTR+7, GLYPH_PTR+8
        .byte BLANK, BLANK, BLANK, BLANK, BLANK
    .endrepeat
fade_next:
    .byte 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14
    next_page
gradient:                   ; 32 colors, repeated so that phase + row stays inside
    .repeat 2
        .byte $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e, $0e
        .byte $0e, $03, $03, $03, $03, $03, $0f, $0f, $01, $0f, $0f, $03, $03, $03, $03, $03
    .endrepeat
    next_page
grad_step:
    .repeat 256, f
        .byte (f / 4) & 31
    .endrepeat
panel_tbl:                  ; background of lines 252..285
    .byte BASE, BASE, BASE, BASE, $06, PANEL, PANEL, PANEL
    .res 22, PANEL
    .byte $06, BASE, BASE, BASE
    .assert * - start + $080d <= BAR_BUF, error, "tables overlap BAR_BUF"

; ---------------------------------------------------------------------------------------
; Display kernel. Every line block starts at CYC=50 with the next background color in A.

; $D011 value written at the end of line L, for line L+1: no badlines, borders open
.define D011_AFTER(L) $1f - 5*((L) >= 47 && (L) < 248 && (((L)+1) & 7) >= 4) - $0c*((L) >= 248 && (L) < 254) - 4*((L) >= 254)

.macro set_d011 line        ; 6 cyc, in the slot before the timer is read
    .if D011_AFTER {line} <> D011_AFTER {line-1}
        lda #D011_AFTER {line}
        sta VIC_CTRL1
    .else
        pad 6
    .endif
.endmacro

.macro open_border          ; 14 cyc
    dec VIC_CTRL2           ; $C8 -> $C7 at CYC=55 opens the right border
    stx VIC_CTRL2
    sta VIC_BG0             ; in horizontal blank
.endmacro

.macro next_color line      ; 4 cyc: color of line L+2, written at the end of line L+1
    lda BAR_BUF + (line) + 2 - FIRST_LINE
.endmacro

; Line with 0..13 cycles of sprite DMA. Timer A reads 31 without DMA, 1 less per stolen
; cycle. 9 cycles are free after the sync (3 of them hop to the next page when needed:
; the branches must not cross one). Otherwise sprite_lookup uses them.
.macro bar_line line
    .local even, jump, slide, next
    open_border
    set_d011 line
    lda $dc04
    eor #$1f
    lsr
    bcc even
even:
    sta jump+1
jump:
    bpl slide
slide:
    .repeat 6
        nop
    .endrepeat
    .if ((* - start) + $0d) & $ff > 256 - 54
        pad 6
        jmp next
        next_page
next:
    .else
        sprite_lookup lookup
        lookup .set lookup + 1
    .endif
    next_color line
.endmacro

; 27 pieces of work, exactly 9 cycles each: look up Y and both X waves of 8 characters.
; Y holds the phase between them.
.macro sprite_lookup n
    .if (n) = 0
        ldy phase_y
        pad 5
    .elseif (n) <= 8
        copy {ROT_Y + 256*((n)-1),y}, {char_y + (n)-1}
        pad 2
    .elseif (n) = 9
        ldy phase_w
        pad 5
    .elseif (n) <= 17
        copy {ROT_W + 256*((n)-10),y}, {WAVE_W + (n)-10}
        pad 2
    .elseif (n) = 18
        ldy phase_x
        pad 5
    .elseif (n) <= 26
        copy {ROT_X + 256*((n)-19),y}, {WAVE_X + (n)-19}
        pad 2
    .else
        pad 9
    .endif
.endmacro

; Line without sprites: `used` cycles of work follow, then close_line
.macro free_line line
    open_border
    set_d011 line
.endmacro

.macro end_free_line line, used
    pad 63 - 14 - 6 - 4 - (used)
    next_color line
.endmacro

; Line with all 8 letters: DMA holds the CPU from CYC=56 to CYC=10. A = letter color.
.macro text_line
    dec VIC_CTRL2
    sta VIC_SPR_MC0
    stx VIC_CTRL2
.endmacro

.macro end_text_line row, used
    pad TEXT_FREE - (used)
    ldy TX_GRAD
    lda gradient + (row) + 1,y
.endmacro

.macro fade glow            ; 10 cyc
    ldy glow
    lda fade_next,y
    sta glow
.endmacro

.macro copy from, to        ; 7 cyc
    lda from
    sta to
.endmacro

lookup .set 0
    at KERNEL
kernel:
    .repeat SETUP_LINE - FIRST_LINE, i
        bar_line FIRST_LINE + i
    .endrepeat

    ; Lines 252..258: turn the 8 sprites into letters
    .repeat 4, i
        free_line SETUP_LINE + i
        copy {TX_X + 2*i}, {$d000 + 4*i}
        copy {TX_X + 2*i + 1}, {$d002 + 4*i}
        copy {TX_PTR + 2*i}, {SPR_PTRS + 2*i}
        copy {TX_PTR + 2*i + 1}, {SPR_PTRS + 2*i + 1}
        end_free_line SETUP_LINE + i, 28
    .endrepeat
    free_line 256
    lda #<TEXT_LINE         ; 34 cyc
    .repeat 8, i
        sta $d001 + 2*i
    .endrepeat
    end_free_line 256, 34
    free_line 257
    copy TX_MSB, VIC_SPR_MSB
    lda #$ff
    sta VIC_SPR_XX
    lda #PANEL              ; hides the garbage row that sprites at X >= 356 show early
    sta VIC_SPR_MC1
    end_free_line 257, 19
    free_line 258
    pad 63 - 14 - 6 - 7
    ldy TX_GRAD
    lda gradient,y

    ; Lines 259..279: letters. The spare time computes the next scroll step.
    .repeat 21, row
        text_line
        .if row = 0
            lda #SHADOW
            sta VIC_SPR_MC1
            end_text_line row, 6
        .elseif row = 1
            ldy TX_FINE     ; fine position, and wrap to the next letter
            sty TX_OLD
            lda fine_next,y
            sta TX_FINE
            end_text_line row, 13
        .elseif row = 2
            ldy TX_OLD
            lda TX_POS
            clc
            adc fine_wrap,y
            and #TEXT_LEN - 1
            sta TX_POS
            end_text_line row, 17
        .elseif row >= 3 && row < 7
            ldy TX_FINE
            copy {letter_x + PITCH*(row-3),y}, {TX_X + row - 3}
            copy {letter_x4 + PITCH*(row-3),y}, {TX_X + row + 1}
            end_text_line row, 17
        .elseif row = 7
            ldy TX_FINE
            copy {letter_msb,y}, TX_MSB
            end_text_line row, 10
        .elseif row >= 8 && row < 12
            ldy TX_POS
            copy {text + 2*(row-8),y}, {TX_PTR + 2*(row-8)}
            copy {text + 2*(row-8) + 1,y}, {TX_PTR + 2*(row-8) + 1}
            end_text_line row, 17
        .elseif row = 12
            ldy frame_cnt
            lda grad_step,y
            sta TX_GRAD
            end_text_line row, 11
        .elseif row >= 13 && row < 15
            fade GLOW + 2*(row-13)
            fade GLOW + 2*(row-13) + 1
            end_text_line row, 20
        .elseif row = 15
            fade GLOW + 4
            end_text_line row, 10
        .elseif row < 20
            end_text_line row, 0
        .else
            pad TEXT_FREE + 3
            next_color 279
        .endif
    .endrepeat

    .repeat LAST_LINE - 279, i
        free_line 280 + i
        end_free_line 280 + i, 0
    .endrepeat
    jmp after_open
