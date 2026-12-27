; Sideborder code for raster lines 20..283: one unrolled block per line. Every block
; starts at CYC=50 with the next background color in A, opens the side borders and sets
; $D021. It shows BAR_BUF and uses its free cycles for sprite_lookup and scroll_step.

TEXT_FREE   = 25                ; free cycles on a letter line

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

; Line without sprites: `used` cycles of work follow, then end_free_line
.macro free_line line
    open_border
    set_d011 line
.endmacro

.macro end_free_line line, used
    pad 63 - 14 - 6 - 4 - (used)
    next_color line
.endmacro

; Line with all 8 letters: DMA holds the CPU from CYC=56 to CYC=10, so a color write lands
; inside the left border. Even letter rows use $D025 and odd rows $D026: A = color of the
; next row, written while this row shows the other register.
.macro text_line row
    dec VIC_CTRL2
    .if (row) & 1
        sta VIC_SPR_MC0
    .else
        sta VIC_SPR_MC1
    .endif
    stx VIC_CTRL2
.endmacro

.macro end_text_line row, used
    pad TEXT_FREE - (used)
    ldy TX_GRAD
    lda gradient + (row) + 2,y
.endmacro

lookup .set 0
sideborder:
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
    lda #SHADOW
    .repeat 4, i
        sta $d027 + i
    .endrepeat
    end_free_line 257, 37
    free_line 258
    lda #SHADOW
    .repeat 4, i
        sta $d02b + i
    .endrepeat
    pad 63 - 14 - 6 - 18 - 15
    ldy TX_GRAD
    lda gradient,y
    sta VIC_SPR_MC0         ; row 0
    lda gradient + 1,y

    ; Lines 259..279: letters. The spare time computes the next scroll step.
    .repeat 21, row
        text_line row
        .if row < 20
            scroll_step row
            end_text_line row, scroll_cycles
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
