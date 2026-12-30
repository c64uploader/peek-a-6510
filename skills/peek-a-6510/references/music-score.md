# The SID Score Language

A **SID score** is a tune written as short text in a `.tune` file: instruments, chords and bars. No VICE needed. To compose one, also with reference songs: [music.md](./music.md).

```
score --play--> registers per tick --> sound, or a SID dump
  +--compile--> .prg, .sid, or .inc for your program
```

| Module | For |
|---|---|
| [score.py](../scripts/peek6510/music/score.py) | reads the score, with a list of all mistakes |
| [tune.py](../scripts/peek6510/music/tune.py), [instrument.py](../scripts/peek6510/music/instrument.py) | tune to registers, SID dump and sound |
| [check.py](../scripts/peek6510/music/check.py) | loudness, attacks, clicks, late and lost notes as numbers |
| [player.py](../scripts/peek6510/music/player.py), [player.s](../scripts/peek6510/music/player.s) | tune to C64 data, and the player for it |

Complete tunes: [northern-water.tune](../examples/tunes/northern-water.tune), [slow-waltz.tune](../examples/tunes/slow-waltz.tune). For wild sounds: [clockwork.tune](../examples/tunes/clockwork.tune), with moving filters, ring-modulated bells, drums, table arpeggios, long falls and eight tempos.

## 1. Use

If you have a session from [music.md](./music.md), go on in it with `pysess exec`. Otherwise:

```bash
pysess new -n tune -t 90 <<'EOF'
pysess.import_file("<skill-dir>/scripts/peek6510")
from peek6510 import music
t = music.load("/tmp/my.tune")                 # a mistake stops here, with a list of all mistakes
r = t.check(); r                               # 10 s for 2 minutes of music
EOF
```

Write the score to a file once. After that, keep `t` in the session, change only what is wrong, and print only what the change did:

```bash
pysess exec tune -t 30 <<'EOF'
t2 = t.edit("adsr 2d 58", "adsr 4d 58", "D5:6 E5:2", "D5:4 E5:4")     # old, new, old, new
r2 = t2.check(); r2.diff(r)
EOF
pysess exec tune -c 't, r = t2, r2; t.export("/tmp/my.tune", "/tmp/my.mp3")'
```

| Call | For |
|---|---|
| `t` | length, tempo, sections with their first bar, instruments, and the size on a C64, or why it does not build |
| `t.size` | only the size: bytes of instruments, tables and notes, and the rows of each table |
| `t.show("Hymn", "horn")` | the lines of these sections, instruments, filters, chords or arps, instead of the whole file |
| `t.edit(old, new, ...)` | a new tune. Each `old` must be in the score exactly once. Several changes count as one: use it when each alone is a mistake |
| `t.export(path, ...)` | the score (`.tune`), `.wav` or `.mp3` sound (`.mp3` needs `ffmpeg`), or `.dump`. `t.export("/tmp/part.wav", first=5, last=12)`: only these bars, 1 s. For the C64: `.prg`, `.sid`, `.inc`, see section 4 |
| `t.check(5, 12)` | measure only these bars, 1 to 2 s. Compare it with a check of the same bars |
| `r2.diff(r)` | only the lines that changed |
| `t.registers()`, `t.dump()`, `t.render()` | an array with 25 registers per tick; writes for `peek6510.sound`; samples. End the step with an assignment: they are long |
| `t.notes`, `t.bars` | data for your own checks: `[n for n in t.notes if n.voice == 0 and n.pitch > 84]` |

- **Time limit:** a step waits 10 s by default. Give a check of the whole tune `-t 30`, or run it beside other work: `f = pysess.bg(t.check)`, then `f.result()`.
- **Memory:** a check renders the mix and each voice in its own process, and keeps the last eight results. Voices that did not change are not rendered again.
- **Scores in Python:** `music.parse(text)` takes any string, so a loop or an f-string can write bars, or try variants: `{ad: t.edit("adsr 2d", f"adsr {ad}").check(5, 8) for ad in ("2d", "4d", "6d")}`.
- Use absolute paths, and a quoted heredoc for text that has quotes or `|`.

## 2. Terms

Use these words, in the score, the code and when you talk to the user:

| Term | Meaning |
|---|---|
| **Score** | The text of a tune, in a `.tune` file. The **tune** is the music itself |
| **Transcript** | Text made from existing music, only for reading |
| **Frame** | One pass of the raster beam over the screen, always. PAL: 312 lines x 63 cycles = 19656 cycles, about 50 per second. NTSC: 263 x 65 = 17095 cycles, about 60 per second |
| **Tick** | One call of the player. The registers are recorded once per tick. Normally one tick = one frame, started by the raster IRQ |
| **Multispeed** | Several ticks per frame, usually started by a CIA timer: 2x, 4x. `tick 9828`, the cycles between two ticks, is 2x |
| **Row** | One line of a tracker pattern: the smallest time step on which a note can start. Between two rows the player still runs on every tick and moves vibrato, pulse width, arpeggio and drum waveforms |
| **Tempo** (or speed) | Ticks per row. `tempo 5` at one tick per frame on PAL: 1/10 s per row. The same music at 2x needs `tempo 10`. With a fraction, rows differ by one tick: `tempo 3.25` has rows of 3 and of 4 ticks |
| **Instrument** | The sound of a note: waveform, ADSR, pulse width and pitch, tick by tick |
| **Tied note** | A new pitch without a new attack (legato) |
| **Bend** | A tied note that moves to its pitch quickly, in about 0.08 s, and then stays there |
| **Slide** | A tied note that moves to its pitch over some rows (portamento) |
| **Section** | Some bars of all three voices. Not a tracker pattern, which belongs to one voice |
| **Arpeggio pattern** (`arp`) | The notes of a chord by number, played one after another with a rhythm. Each is a note of its own, with an attack |
| **Table arpeggio** | The classic SID chord effect: one note whose pitch jumps between the notes of a chord every tick or few. Part of an instrument (`pitch +0 +4 +7 +0 +4 +7`). With `loop` it goes on until the note ends: `pitch loop +0 +4 +7` |
| **Bar** | One line of the score, `bar` rows long |
| **Beat** | A musical count, not a setting. BPM = 3007 / (tempo x rows per beat) on PAL at one tick per frame: tempo 5 with 4 rows per beat is 150 BPM |
| **Voice** | One of the three SID channels, 1 to 3 in the score, 0 to 2 in Python |
| **Gate** | Bit 0 of the control register. On starts the attack, off starts the release |
| **Hard restart** | Gate off and `ADSR` 0, or another fixed value, for the last ticks before a note, so that its attack starts on time. `hr` sets the number of ticks |

Trackers use the same words (GoatTracker, SID-Wizard). GoatTracker also counts tempo and hard restart in ticks: multiply both in a multispeed tune. SID-Wizard keeps them per frame.

## 3. The score

```
tempo 5                       # ticks per row, fractions allowed
bar 32                        # rows in a bar
hr 2                          # an option on a line of its own holds for all instruments

filter wah  low 600 /180:20  res a
ins lead  pulse 380-c80 step 40 start 800  adsr 2a c9  vib 8 .1 after 20
ins echo  = lead adsr 4a c9 gateoff 12
ins soft  tri  adsr 80 0b  gateoff 4
ins bass  saw  adsr 09 96  filter wah
ins kick  wave 81 11  adsr 09 09  pitch =1b60 +12 +5 +0
chord Dm D3 F3 A3
chord Gm D3 G3 Bb3
arp up @soft .:8 1:8 2:8 3:8

A:
v10 | @lead D5:24 E5:8 | up Dm | @bass D2:8 @kick C2:4 @bass D2:20
| :8 F5 E5 D5 . | up Gm | G2:32
B = A v+2
B.2 | G5:16 ~A5:16 | = | =
End:
v8 | @echo D5:16 ~A4:16 | up Dm | D2:32
| . | . | >
```

**One line is one bar:** `[v VOLUME] | voice 1 | voice 2 | voice 3 [| filter]`. Volume 0 to 15 and the instrument of a voice stay until changed. Text after ` # ` is a comment.

| Write | For |
|---|---|
| `Eb4:2` | pitch and length in rows. C4 is middle C, A4 is 440 Hz |
| `~F4:2` | tied note: new pitch without a new attack. It keeps the instrument of the note before |
| `/G4:8` | quick bend: from the note before to G4 without a new attack, in about 0.08 s. G4 is then held for the rest of the 8 rows |
| `//G4:8` | long slide: evenly over all 8 rows, so it reaches G4 only at the end. An effect, such as a fall or a siren. Not for a melody |
| `.:2`, `>:2` | rest; hold the note before |
| `:2 C4 D4 . E4` | one length for all that follow in this voice and bar |
| `.` or `>` alone | a silent bar; hold through the bar |
| `@NAME` | choose an instrument |
| `chord Dm D3 F3 A3`, `arp up @soft .:8 1:8 2:8 3:8`, `up Dm` | an arpeggio pattern counts the notes of a chord; a bar can hold several of them, and notes. A pattern has one instrument: for a second one, write another `arp`, or the notes |
| `A:` | start a section |
| `B = A`, `B = A 3-6 v-2` | copy a section, or some of its bars, louder or softer. Bars that follow are added to it |
| `B.2 \| ... \| = \| =` | replace a bar of a section; `=` keeps that voice |
| `tempo 4` | on a line between two bars: the tempo from the next bar on. A copy keeps the changes inside it, and what follows goes on in the last tempo |
| `end fade` | a line at the top: notes that last to the end of the tune fade with their release. Without it, or with `end cut`, they stop there at once |
| `tick 9828` | cycles between two ticks, for multispeed tunes. Default: 19656, one tick per PAL frame |

**Numbers:** what goes into a SID register as it is, is hex, in small letters: `adsr`, `wave`, widths, cutoffs, `res`, `step`, and all after `=`. What you count is decimal: ticks, rows, semitones, cents, volume.

**Tables:** `pulse`, `pitch`, `wave` and the cutoff of a filter can change tick by tick, with the signs of a bar:

| Write | For |
|---|---|
| `81 41:3 40` | a value for one tick, or for 3 ticks. The last one stays |
| `600 /180:20` | a ramp: 600, then down to 180 in 20 ticks. Not in `wave` |
| `+12 loop +0 +4 +7` | at the end go back to `loop`, until the note ends |
| `200 loop /a00:100 /200:100` | a slow wobble, 200 ticks long |

A tied note, a bend or a slide does not start the tables again.

### Instruments

`ins NAME WAVE adsr AD SR [options]`, or `ins NAME = OTHER` and what differs. An option on a line of its own, before the first `ins`, holds for all instruments that do not name it. `wave`, `pitch`, `start`, `reset` and `filter` cannot stand alone like this.

| Option | For |
|---|---|
| `tri`, `saw`, `noise`, `pulse 800` | the waveform; for `pulse` also a width, or a table such as `pulse 700 600 500` |
| `pulse 380-c80 step 12 every 2 start 800` | a sweep. One step must fit between the limits and `000` or `fff`: `050-fb0 step 40`. The width goes up and down between the limits, by `$12` every second tick, and on from note to note; with `reset` it starts again at `$800` with each note |
| `adsr 2d 58` | attack-decay and sustain-release. A note always rises to full level first, however low its sustain is |
| `wave 81 41` | control register tick by tick: noise click, then pulse. For a drum it can stand in place of the waveform. With a pulse width, write that first: `pulse 800 wave 81 41`. Sync (`43`) and ring modulation (`15`) take the pitch of another voice: voice 1 that of 3, 2 of 1, 3 of 2. Do not use them where that voice plays drums: each hit changes the tone |
| `gateoff 4` | gate off after 4 ticks, counted from the start of the note. The `wave` table stops there too: if the waveform changes after that, leave `gateoff` out and write even values, `wave 81 11 81 41 80`. Use: with a slow attack the note stays soft, then fades with its release. Hold it with `>`: before a rest, as before a note, the hard restart cuts the release off |
| `pitch +12 +7 +0`, `pitch =4400 /=0800:12` | semitones from the note, or fixed frequency registers, such as for a drum that falls to `$0800`. `+0.07` detunes |
| `vib 11 .1 after 40 rise 30` | a swing of 11 ticks and 0.1 semitones, starts 40 ticks after the note, full 30 ticks later. Without them: `after 20 rise 20` |
| `hr 3` | ticks of hard restart (gate off, `ADSR` 0) before the next note; 3 is the default. With `hr 0` this note rings on into the next one: use it before a slow attack, which else starts from silence |
| `filter wah` | its notes go through this filter and start it |

To switch off what an instrument takes from another one or from a default: `gateoff 0`, `vib 0`, `glide 0`, `filter none`, `skip none`.

**To copy how a real player works** there are five more. Of these, only `hr` with values is useful in your own tunes:

| Write | For |
|---|---|
| `tuning +35` | a line at the top: all notes 35 cents higher |
| `hr 2 0f 00` | in the hard restart, attack-decay is `0f` and sustain-release `00`, not 0. `hr 1 0f 00` leaves almost no gap between the notes of a melody |
| `vib 8 =c after 20` | each tick adds or takes `$c` in the frequency register, the same at every pitch: 2 ticks up, 4 down, 2 up. Without `rise` |
| `skip row` | pulse width and vibrato stand still on the first tick of each row |
| `glide 3` | each new note, also a tied one, slides in from the pitch the voice had: fast at first, then slower. 95% of the way takes about 10 ticks with `glide 2`, 22 with 3, 46 with 4; from 1 to 7. A new note stays on the old pitch for its first tick; with `glide 1 now` it moves on that tick too |

### Filter

```
filter wah   low 480 380 280 200  res 8
filter choir band 180 /240:60  res f  voices 1 2
ins bass saw adsr 0a a8 filter wah

| @bass C2:8 E2:8 | . | . |                  # each note of the bass starts `wah`
| @lead C4:16 | @low C2:16 | . | choir:16    # `choir` plays on its own
```

The SID has one filter for all voices. Its type is `low`, `band`, `high` or a sum such as `low+high`. Another type between the cutoffs holds from there on: `low+high 1f8 low 040 /010:6` starts with one bright tick, a click that makes a kick or a bass clear. The cutoff goes from `000` to `7ff`, with loops and ramps; `res` from `0` to `f`. `mute3` silences voice 3.

- **In an instrument:** its notes are filtered and start the cutoff again. The newest note of all voices moves it, voice 1 if two start together. A tied note, a bend or a slide does not.
- **In the fourth column,** which can be left out: `NAME:8`, `.:8`, `>:8`, as in a voice. It alone decides the cutoff, and which `voices` are filtered (default: all).
- **Grain:** with `fm 70` at the end of a filter, the output of voice 3 moves the cutoff up by as much as `70` (hex, in steps of 8), about 6,160 times per second: a rough, metallic sound. Hold a low note with `tri` on voice 3, such as C3, and silence it with `mute3`. On a C64 this takes about 40% of the CPU while it plays.
- **Clicks:** on a 6581 a voice jumps when it goes into the filter or out of it. If its first note has a filter, that happens before the music. In the middle of a tune do it while something loud plays.
- The default 6581 lets nothing through below about `020`, an 8580 still does: check both.

## 4. Play on a C64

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
- **Memory:** the player has 2.5 KB, 0.3 KB more if the tune uses the filter, and 0.2 KB more each for bends and slides, `glide` and `fm`. Northern Water, 2 minutes, has 1.4 KB of data; Clockwork SID, with all its filters and glides, has 4.3 KB. The player also needs 17 bytes of zero page from `TUNE_ZP` (`$02`), 25 if all `pitch`, all `pulse` or all cutoff tables together have more than 256 rows, and 2 KB of RAM from `TUNE_SQUARES` (`$c000`, the start of a page). Leave both alone. To move them, define the names before the `.include` lines.
- **`fm` in a filter** also needs timer A of CIA 2 and its NMI (the player sets `$0318`; without the KERNAL put `tune_nmi` into `$fffa`), and 256 bytes after the 2 KB for each different depth, at most 4. Switch the screen off while it plays: bad lines delay the interrupt. A `.prg` from `export` does. `run_sid` refuses such a tune, because it needs a real voice 3: listen with `render` or in VICE.
- **Time:** the longest call takes about 24 raster lines in Northern Water, 15 on average, and 52 in Clockwork SID, 22 on average. With ramps, vibrato and short tables in all three voices at once it can reach 70, and three slides at once take about 50.
- **Limits:** notes C0 to B7, also after `pitch` is added, 256 rows in all `wave` tables together, 256 in each single `pitch`, `pulse` or cutoff table, 96 filters, 256 ticks in all different `vib` lengths with a depth in semitones together, a tempo below 256, and 254 bars that change the volume or the tempo. `t.size` and `export` say which one a tune breaks.
- **End:** the last notes stop, or fade with `end fade`. Then it stays silent. `tune_init` starts it again.
