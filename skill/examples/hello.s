; Minimal C64 example for verifying the cl65 -> x64sc -> pysess debug loop.
; Build: cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln hello.lbl -o hello.prg hello.s

.segment "CODE"
.export main, loop, counter

SCREEN  = $0400
counter = $c080

main:
    ldx #$00
    stx counter
@copy:
    lda message,x
    beq loop
    sta SCREEN,x
    inx
    bne @copy

loop:
    inc counter
    jmp loop

message:
    ; Screen codes for "HELLO C64!"
    .byte $08,$05,$0c,$0c,$0f,$20,$03,$36,$34,$21,$00
