; Hardware registers, memory map, screen layout and macros shared by all modules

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
IDLE_BYTE   = $3fff
IRQ_VEC     = $0314

; Zero page blocks. Each module names the bytes of its own block.
ZP_TEXT     = $40       ; $40..$54
ZP_SPRITES  = $58       ; $58..$7f
ZP_MUSIC    = $80       ; $80..$93
ZP_BARS     = $94       ; $94..$9a
ZP_LO       = $fb       ; scratch, free for every routine outside the sideborder code
ZP_MSB      = $fc
ZP_MIN1     = $fd
ZP_MIN2     = $fe

; Fixed addresses in the program
SPR_DATA    = $2000     ; sprite images, sine table, letters
SIDEBORDER  = $4000

; RAM tables, built at startup
BAR_BUF     = $3000     ; $D021 per raster line, from line 20
BAR_Y       = $3200     ; bar position in BAR_BUF per phase (0..209)
SPR_Y       = $3300     ; sprite Y per phase (51..228)
WOBBLE      = $3400     ; slow wave per phase (4..98): sprite X, pulse width, bass filter
ROT_X       = $8000     ; one page per character, rotated to its place in the ribbon,
ROT_Y       = $8800     ; so the sideborder code reads them with one index and no page crossing
ROT_W       = $9000

; Raster lines
FIRST_LINE  = 20
SETUP_LINE  = 252       ; flying sprites and bars end above this line
TEXT_LINE   = 259       ; sprite Y of the letters: shown on lines 260..280
LAST_LINE   = 283

; Colors
BASE        = $00       ; backdrop behind the bars (black)
PANEL       = $00       ; backdrop behind the text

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

.macro copy from, to        ; 7 cyc
    lda from
    sta to
.endmacro
