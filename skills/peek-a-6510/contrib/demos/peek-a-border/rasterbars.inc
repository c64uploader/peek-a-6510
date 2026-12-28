; 5 raster bars rolling behind the sprites
;   bars_init      clear the line buffer and draw the first frame
;   animate_bars   once per frame: move the bars, let one swell when M_NEW_BAR is set
; Output: BAR_BUF, one background color per raster line, shown by the sideborder code

BAR_GAP     = 22                ; phase distance between bars

SWELL       = ZP_BARS           ; per raster bar: 0 .. 4
SWELL_AGE   = ZP_BARS + 5       ; frames since the swell started
SWELL_BAR   = ZP_BARS + 6       ; the bar that swells, $ff = none yet

bars_init:
    ldx #$00
    lda #BASE
@clear:
    sta BAR_BUF,x
    inx
    bne @clear
    ldx #6
    lda #$00
@state:
    sta SWELL,x
    dex
    bpl @state
    stx SWELL_BAR
    jmp draw_bars

animate_bars:
    inc bar_phase
    ldx SWELL_BAR           ; up and down again within one bar of music
    bmi @check
    lda SWELL_AGE
    lsr
    lsr
    tay
    lda swell_tbl,y
    sta SWELL,x
    inc SWELL_AGE
@check:
    lda M_NEW_BAR
    beq draw_bars
    lda #$00
    sta M_NEW_BAR
    sta SWELL_AGE
    inx                     ; the next raster bar swells with the new chord
    cpx #5
    bcc @next
    ldx #0
@next:
    stx SWELL_BAR

; Draw the 5 bars into BAR_BUF. They follow each other around a cylinder, so the front
; one must be drawn last: the leader passes behind the others at the top of the
; screen and in front of them at the bottom. The order flips when the middle bar is
; halfway between, where neighbours are too far apart to overlap.
; Each bar carries 3 BASE lines on both sides. They erase its previous position (it
; moves at most 3 lines per frame) and outline it against the bar behind it.
; SWELL moves the ramp outwards by 0..4 rows, so the lit core widens one row at a time.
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
    ldy SWELL + bar
    .repeat 8, k
        lda ramps + k,y
        sta BAR_BUF+3+k,x
        sta BAR_BUF+19-k,x
    .endrepeat
    lda ramps + 8,y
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

; Ramps ordered by luminance, edge to center. A bar at rest shows the first 9 entries.
bar0: bar_sub 0  ; ice blue
    .byte $06, $06, $06, $04, $04, $0e, $0e, $03, $03, $03, $0d, $0d, $01
bar1: bar_sub 1  ; violet
    .byte $06, $06, $0b, $0b, $04, $04, $04, $0a, $0a, $0f, $0f, $0f, $01
bar2: bar_sub 2  ; ember
    .byte $09, $09, $09, $02, $02, $08, $08, $0a, $0a, $0a, $07, $07, $01
bar3: bar_sub 3  ; gold
    .byte $09, $09, $09, $08, $08, $08, $0a, $0f, $0f, $07, $07, $07, $01
bar4: bar_sub 4  ; emerald
    .byte $09, $09, $0b, $0b, $05, $05, $05, $03, $03, $03, $0d, $0d, $01

bar_phase:
    .byte 0

swell_tbl:                  ; one step per 4 frames, 28 steps per bar of music
    .byte 0, 1, 1, 2, 2, 3, 3, 4, 4, 4, 4, 4, 3, 3, 3, 3, 2, 2, 2, 2, 1, 1, 1, 1, 0, 0, 0, 0
    .byte 0
