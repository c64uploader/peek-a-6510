; Plays register changes, for c64.py. Four streams: voices 1, 2, 3, and the filter with the volume.
; An entry is
;   0-127, values           a bit for each register that changes, then the new values
;   $81-$fe                 nothing changes for 1-126 frames
;   $ff, address, count     play that many entries from there, then go on here
;   $80                     the end
p = $fb
mask = $fd
n = $fe
init:   ldx #3
:       lda startlo,x
        sta plo,x
        lda starthi,x
        sta phi,x
        lda #0
        sta wait,x
        sta left,x
        dex
        bpl :-
        ldx #24
:       sta $d400,x
        dex
        bpl :-
        rts
play:   ldx #0                  ; the stream
next:   lda wait,x
        beq go
        dec wait,x
        jmp skip
go:     lda plo,x
        sta p
        lda phi,x
        sta p+1
token:  ldy #0
        lda (p),y
        bmi other
        iny                     ; registers
        sta mask
        stx n
        lda base,x
        tax
bits:   lsr mask
        bcc :+
        lda (p),y
        iny
        sta $d400,x
:       inx
        lda mask
        bne bits
        ldx n
        tya
move:   clc
        adc p
        sta plo,x
        lda p+1
        adc #0
        sta phi,x
done:   lda left,x              ; in a repeated passage
        beq skip
        dec left,x
        bne skip
        lda rlo,x
        sta plo,x
        lda rhi,x
        sta phi,x
skip:   inx
        cpx #4
        bne next
        rts
other:  and #$7f
        beq skip                ; the end
        cmp #$7f
        beq again
        sbc #0                  ; wait
        sta wait,x
        lda #1
        bne move
again:  lda p                   ; repeat
        clc
        adc #4
        sta rlo,x
        lda p+1
        adc #0
        sta rhi,x
        iny
        lda (p),y
        pha
        iny
        lda (p),y
        pha
        iny
        lda (p),y
        sta left,x
        pla
        sta p+1
        pla
        sta p
        jmp token
base:   .byte 0, 7, 14, 21
startlo: .byte <s0, <s1, <s2, <s3
starthi: .byte >s0, >s1, >s2, >s3
