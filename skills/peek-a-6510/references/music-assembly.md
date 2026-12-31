# Play a Tune in Your Own C64 Program

For a finished `.prg` or `.sid`, see [music-playback.md](./music-playback.md). For your own program, copy [player.s](../scripts/peek6510/music/player.s) next to it and export the data with `t.export("tune.inc")`. Then assemble it with `cl65` (cc65):

```asm
; cl65 -t c64 -C c64-asm.cfg -u __EXEHDR__ -o main.prg main.s
.segment "CODE"
    sei
    lda #$7f
    sta $dc0d           ; no timer interrupts
    lda $dc0d
    jsr tune_init
    lda #<irq
    sta $0314
    lda #>irq
    sta $0315
    lda #$1b
    sta $d011
    lda #250            ; raster line
    sta $d012
    lda #1
    sta $d01a
    asl $d019           ; forget an earlier raster event
    cli
    jmp *
irq:
    asl $d019
    jsr tune_play       ; once per tick
    jmp $ea81
.include "tune.inc"
.include "player.s"
```

The player writes the same registers as `t.registers()` in every tick.

- **Speed:** call `tune_play` every `TICK` cycles (`TICK` is in the data). 19656 is one PAL frame, as here. For other values use a CIA timer.
- **Memory:** the player has 2.5 KB, 0.3 KB more if the tune uses the filter, and 0.1 to 0.3 KB more each for slides, chords, `glide` and `fm`. Northern Water, 2 minutes, has 1.5 KB of data; Clockwork SID, with all its filters and glides, has 4.7 KB. The player also needs 17 bytes of zero page from `TUNE_ZP` (`$02`), 23 if all `pitch`, all `width` or all cutoff tables together have more than 256 rows, and 2 KB of RAM from `TUNE_SQUARES` (`$c000`, the start of a page). Leave both alone. To move them, define the names before the `.include` lines.
- **`fm` in a filter** also needs timer A of CIA 2 and its NMI (the player sets `$0318`; without the KERNAL put `tune_nmi` into `$fffa`), and 256 bytes after the 2 KB for each different depth, at most 4. Switch the screen off while it plays: bad lines delay the interrupt. A `.prg` from `export` does. `run_sid` refuses such a tune, because it needs a real voice 3: listen with `render` or in VICE.
- **Time:** the longest call takes about 26 raster lines in Northern Water, 16 on average, and 54 in Clockwork SID, 23 on average. With steps, vibrato and short lists in all three voices at once it can reach 70, and three slides at once take about 50.
- **Limits:** notes C0 to B7, also after `pitch` is added, 256 rows in all `wave` tables together, 256 in all ends of `wave` and of `adsr` together, 256 in each single `pitch`, `width` or cutoff table, 96 filters, 256 ticks in all different `vib` lengths with a depth in semitones together, a tempo below 256, and 254 bars that change the volume or the tempo, 256 different tempos, or 64 if one has several numbers. `t.size` and `export` say which one a tune breaks.
- **End:** the last notes stop, or fade with `end fade`. Then it stays silent. `tune_init` starts it again.
