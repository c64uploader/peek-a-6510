; 8 characters flying on a sine ribbon (raster lines 51..249)
;   sprites_init      build the rotated tables, place the characters
;   animate_sprites   once per frame: advance the waves and set up the VIC
;   sprite_lookup n   sideborder macro: 27 pieces of 9 cycles that look up the next positions

WAVE_X      = ZP_SPRITES        ; per character: main wave and wobble, summed in update_sprites
WAVE_W      = ZP_SPRITES + 8
char_x_lo   = ZP_SPRITES + 16
char_x_hi   = ZP_SPRITES + 24
char_y      = ZP_SPRITES + 32

sprites_init:
    lda #$ff
    sta VIC_SPR_MC          ; all sprites multicolor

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
    lda WOBBLE,x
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

    ldx #7                  ; first positions; the sideborder code looks up all later ones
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
    lda WOBBLE,y
    sta WAVE_W,x
    dex
    bpl @first
    jmp update_sprites

animate_sprites:
    lda #$00
    sta VIC_SPR_XX
    sta VIC_SPR_MC0         ; characters: black outlines ...
    lda #$01
    sta VIC_SPR_MC1         ; ... and white highlights

    inc phase_x         ; +2/frame
    inc phase_x
    lda frame_cnt
    and #$01
    bne @skip_slow
    inc phase_y         ; +1 every 2 frames
    inc phase_w         ; slow wave shape evolution
@skip_slow:
    inc phase_y         ; +1.5/frame average, continue in update_sprites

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
    ; 1. The sideborder code has looked up both X waves and Y; add up X = 4..353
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
