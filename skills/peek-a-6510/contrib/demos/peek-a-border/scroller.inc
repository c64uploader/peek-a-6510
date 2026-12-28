; Giant text scrolling through the bottom border (raster lines 260..280)
;   text_init        start position, background behind the text
;   scroll_step row  sideborder macro: part `row` of the next scroll step, sets scroll_cycles
; Letters are X-expanded sprites. The sideborder code copies TX_X, TX_MSB and TX_PTR to the VIC.

PITCH       = 54                ; 8 letters x 54 = visible width (384) + one letter (48)
TEXT_LEN    = 16                ; must be a power of 2
SPEED       = 2                 ; pixels per frame
SHADOW      = $06

TX_X        = ZP_TEXT           ; 8 letter X positions, low bytes
TX_MSB      = ZP_TEXT + 8       ; and bit 8 of each
TX_PTR      = ZP_TEXT + 9       ; 8 letter sprite pointers
TX_FINE     = ZP_TEXT + 17      ; scroll position within one letter (0..53)
TX_POS      = ZP_TEXT + 18      ; first visible letter in the text
TX_GRAD     = ZP_TEXT + 19      ; gradient phase (0..31)
TX_OLD      = ZP_TEXT + 20

    next_page
glyphs:
.include "font.inc"
glyph_blank:
    .res 64, 0

GLYPH_PTR = (SPR_DATA + (glyphs - sprite_gfx)) / 64
BLANK     = GLYPH_PTR + 9

text_init:
    ; Panel behind the text
    ldx #LAST_LINE + 1 - SETUP_LINE
@panel:
    lda panel_tbl,x
    sta BAR_BUF + SETUP_LINE - FIRST_LINE,x
    dex
    bpl @panel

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
    rts

.macro scroll_step row
    .if row = 1
        ldy TX_FINE     ; fine position, and wrap to the next letter
        sty TX_OLD
        lda fine_next,y
        sta TX_FINE
        scroll_cycles .set 13
    .elseif row = 2
        ldy TX_OLD
        lda TX_POS
        clc
        adc fine_wrap,y
        and #TEXT_LEN - 1
        sta TX_POS
        scroll_cycles .set 17
    .elseif row >= 3 && row < 7
        ldy TX_FINE
        copy {letter_x + PITCH*(row-3),y}, {TX_X + row - 3}
        copy {letter_x4 + PITCH*(row-3),y}, {TX_X + row + 1}
        scroll_cycles .set 17
    .elseif row = 7
        ldy TX_FINE
        copy {letter_msb,y}, TX_MSB
        scroll_cycles .set 10
    .elseif row >= 8 && row < 12
        ldy TX_POS
        copy {text + 2*(row-8),y}, {TX_PTR + 2*(row-8)}
        copy {text + 2*(row-8) + 1,y}, {TX_PTR + 2*(row-8) + 1}
        scroll_cycles .set 17
    .elseif row = 12
        ldy frame_cnt
        lda grad_step,y
        sta TX_GRAD
        scroll_cycles .set 11
    .else
        scroll_cycles .set 0
    .endif
.endmacro

; Sideborder tables: indexed reads there must not cross a page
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
