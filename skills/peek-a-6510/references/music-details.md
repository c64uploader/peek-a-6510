# SID Score: Rare Options and the C64 Player

Open this file only when [music-score.md](./music-score.md) is not enough.

- [Parts of a sound in detail](#parts-of-a-sound-in-detail)
- [Chords on one voice](#chords-on-one-voice)
- [Filter](#filter)
- [Options for the whole tune](#options-for-the-whole-tune)
- [Options that copy a real player](#options-that-copy-a-real-player)
- [Play a tune in your own C64 program](#play-a-tune-in-your-own-c64-program)

## Parts of a sound in detail

| Part | For |
|---|---|
| `width 380..c80 +12 from 800 every 2` | a sweep: up and down between the limits, by `$12` in each second tick, and on from note to note. One step must fit between the limits and `000` or `fff`: `050..fb0 +40`. With `reset` it starts again at `$800` with each note; `-12 ... reset` then goes down first |
| `wave 81 41*` | tick by tick: noise click, then pulse. Sync (`43`) and ring modulation (`15`) take the pitch of another voice: voice 1 that of 3, 2 of 1, 3 of 2. Do not use them where that voice plays drums: each hit changes the tone |
| `wave 11*4 10*` | gate off after 4 ticks. With a slow attack the note stays soft, then fades with its release. Hold it with `>`: before a rest, as before a note, the hard restart cuts the release off |
| `pitch +12 +7 +0*`, `pitch =4400 /=0800:12` | semitones from the note, or frequency registers, such as for a drum that falls to `$0800`. `+0.07*` detunes |
| `vib 11 0.1 after 40 rise 30` | a swing of 11 ticks and 0.1 semitones, starts 40 ticks after the note, full 30 ticks later. Without them: `after 20 rise 20` |
| `hr 2` | ticks of hard restart (gate off, `adsr 00/00`) before the next note; 3 is the default. With `hr 0` this note rings on into the next one: use it before a slow attack, which else starts from silence |

**The end of a note** can also be written, in `wave`, in `adsr` or in both: `wave 41* 40*3` with `adsr 0a/a8* 00/00*3` is the same as `hr 3`. This is how a transcript shows it. An end takes the place of `hr`, so a sound has only one of them. A note that is too short has less of the start, but always its first tick, and after that the last ticks of the end. In the last tick the gate is off.

To switch off what a sound takes from another one or from a default: `vib 0`, `glide 0`, `filter none`, `skip none`, `wait 0`.

`default hr 2` before the first sound holds for all sounds that do not say it themselves. It also takes `adsr`, `vib`, `glide`, `skip`, `arp` and `wait`.

A tied note or a slide does not start the lists of a sound again. A long slope in a list, such as `/180:20`, goes in whole steps of two sizes and ends exactly at its value. Counted steps must stay inside the limits: `width 800 +20*200` is an error. Steps that are held, `+20*`, go on from `000` after `fff`, like the sound chip does.

## Chords on one voice

`[A3 C4 E4]:16` or, with the name of a chord, `[Am]:16` plays the tones in turn, so fast that they sound together. The ticks of each tone are in the sound: `arp 2`, or `arp 1 2 2`, one number for each tone from the first on. The loop starts with the first tone. `~[F]:8` changes the tones without a new attack. A chord cannot slide.

A sound with `arp` also plays single notes. `pitch` in it goes on top of the tones: `pitch +12 +0*` starts with a tick one octave above. `+0` is the tone that is due; other values count from the first tone.

## Filter

```
filter wah   low res 8 cutoff 480 380 280 200
filter choir band res f voices 1 2 cutoff 180 /240:60
sound bass wave 21* adsr 0a/a8 filter wah

| @bass C2:8 E2:8 | . | . |                  # each note of the bass starts `wah`
| @lead C4:16 | @low C2:16 | . | choir:16    # `choir` plays on its own
```

The SID has one filter for all voices. Its type is `low`, `band`, `high` or a sum such as `low+high`. Another type between the cutoffs holds from there on: `cutoff low+high 1f8 low 040 /010:6` starts with one bright tick, a click that makes a kick or a bass clear. The cutoff goes from `000` to `7ff`, as a list like the others; `res` from `0` to `f`. `mute3` silences voice 3.

- **In a sound:** its notes are filtered and start the cutoff again. The newest note of all voices moves it, voice 1 if two start together. A tied note or a slide does not.
- **In the fourth column,** which can be left out: `NAME:8`, `.:8`, `>:8`, as in a voice. It alone decides the cutoff, and which `voices` are filtered (default: all).
- **Grain:** with `fm 70` before `cutoff`, the output of voice 3 moves the cutoff up by as much as `70` (hex, in steps of 8), about 6,160 times per second: a rough, metallic sound. Hold a low note with `wave 11*` on voice 3, such as C3, and silence it with `mute3`. On a C64 this takes about 40% of the CPU while it plays.
- **Clicks:** on a 6581 a voice jumps when it goes into the filter or out of it. If its first note has a filter, that happens before the music. In the middle of a tune do it while something loud plays.
- The default 6581 lets nothing through below about `020`, an 8580 still does: check both.

## Options for the whole tune

| Write | For |
|---|---|
| `end fade` | a line at the top: notes that last to the end of the tune fade with their release. Without it, or with `end cut`, they stop there at once |
| `tick 9828` | cycles between two ticks, for multispeed tunes. Default: 19656, one tick per PAL frame |

| Term | Meaning |
|---|---|
| **Frame** | One pass of the raster beam over the screen, always. PAL: 312 lines x 63 cycles = 19656 cycles, about 50 per second. NTSC: 263 x 65 = 17095 cycles, about 60 per second |
| **Tick** | One call of the player. The registers are recorded once per tick. Normally one tick = one frame, started by the raster IRQ |
| **Multispeed** | Several ticks per frame, usually started by a CIA timer: 2x, 4x. `tick 9828`, the cycles between two ticks, is 2x |
| **Tempo** (or speed) | Ticks per row. `tempo 5` at one tick per frame on PAL: 1/10 s per row. The same music at 2x needs `tempo 10`. With a fraction, rows differ by one tick: `tempo 3.25` has rows of 3 and of 4 ticks. With 2 or 4 numbers, `tempo 8 6`, the rows take turns: swing |

## Options that copy a real player

These have little use in your own tunes, except the first:

| Write | For |
|---|---|
| `wave 41* 40` with `adsr 2a/c9* 0f/00` | another hard restart: only 1 tick, with attack-decay `0f`. It leaves almost no gap between the notes of a melody |
| `tuning +35` | a line at the top: all notes 35 cents higher |
| `vib 8 =c after 20` | each tick adds or takes `$c` in the frequency register, the same at every pitch: 2 ticks up, 4 down, 2 up. Without `rise` |
| `wait sid` | the gate is written after `adsr`. If the note before ends with release 0, as after a hard restart, and this one has another release and attack 0, its envelope starts 33 ms late: the ADSR delay of the SID, which many players have at each note |
| `filter thump low res 0*4 f* cutoff ...` | `res` is a list too: here no resonance in the first 4 ticks, then the most |
| `skip row` | pulse width and vibrato stand still on the first tick of each row |
| `glide 3` | each new note, also a tied one, slides in from the pitch the voice had: fast at first, then slower. 95% of the way takes about 10 ticks with `glide 2`, 22 with 3, 46 with 4; from 1 to 7. A new note stays on the old pitch for its first tick; with `glide 1 now` it moves on that tick too |

## Play a tune in your own C64 program

`t.export("x.prg")` writes a program that plays the tune, `t.export("x.sid")` a file for SID players. A SID player puts its own code into `$cc00-$cfff`, which the file names as free. Both need `cl65` (cc65). The player writes the same registers as `t.registers()` in every tick.

For your own program, copy [player.s](../scripts/peek6510/music/player.s) next to it and export the data with `t.export("tune.inc")`:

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

- **Speed:** call `tune_play` every `TICK` cycles (`TICK` is in the data). 19656 is one PAL frame, as here. For other values use a CIA timer.
- **Memory:** the player has 2.5 KB, 0.3 KB more if the tune uses the filter, and 0.1 to 0.3 KB more each for slides, chords, `glide` and `fm`. Northern Water, 2 minutes, has 1.5 KB of data; Clockwork SID, with all its filters and glides, has 4.7 KB. The player also needs 17 bytes of zero page from `TUNE_ZP` (`$02`), 23 if all `pitch`, all `width` or all cutoff tables together have more than 256 rows, and 2 KB of RAM from `TUNE_SQUARES` (`$c000`, the start of a page). Leave both alone. To move them, define the names before the `.include` lines.
- **`fm` in a filter** also needs timer A of CIA 2 and its NMI (the player sets `$0318`; without the KERNAL put `tune_nmi` into `$fffa`), and 256 bytes after the 2 KB for each different depth, at most 4. Switch the screen off while it plays: bad lines delay the interrupt. A `.prg` from `export` does. `run_sid` refuses such a tune, because it needs a real voice 3: listen with `render` or in VICE.
- **Time:** the longest call takes about 26 raster lines in Northern Water, 16 on average, and 54 in Clockwork SID, 23 on average. With steps, vibrato and short lists in all three voices at once it can reach 70, and three slides at once take about 50.
- **Limits:** notes C0 to B7, also after `pitch` is added, 256 rows in all `wave` tables together, 256 in all ends of `wave` and of `adsr` together, 256 in each single `pitch`, `width` or cutoff table, 96 filters, 256 ticks in all different `vib` lengths with a depth in semitones together, a tempo below 256, and 254 bars that change the volume or the tempo, 256 different tempos, or 64 if one has several numbers. `t.size` and `export` say which one a tune breaks.
- **End:** the last notes stop, or fade with `end fade`. Then it stays silent. `tune_init` starts it again.
