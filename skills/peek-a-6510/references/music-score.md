# SID Score Syntax

Copy the forms below and change the values. The parser reports every syntax mistake with its line.

## A complete tune

```tune
# Harbor Lights
bar 16                                   # rows in each bar

filter wah low 600 /180:20 res a         # cutoff starts at $600, falls to $180 in 20 ticks

ins lead pulse 380-c80 step 20 start 800 adsr 2a c9 vib 8 .1 after 20
ins echo = lead adsr 4a 69               # like lead, with another adsr
ins pad tri adsr 80 0b gateoff 4
ins bass saw adsr 09 96 filter wah
ins kick pulse 800 wave 81 41 adsr 09 a8 pitch =1f04 =0a00 =0500 +0
ins snare pulse 800 wave 81 41 80 adsr 09 a8 pitch =3000 +0 =2800
ins chip pulse 400 adsr 09 86 pitch loop +0:2 +3:2 +7:2    # minor chord on one voice

chord Am A3 C4 E4
chord F A3 C4 F4
chord G G3 B3 D4
arp up @pad :2 1 2 3 2 1 2 3 2           # plays the notes of a chord by number

Intro:
tempo 6                                  # ticks per row, 50 ticks are 1 second: 125 BPM with 4 rows per beat
v10 | .                    | up Am | @bass A2:16
|     .                    | up F  | F2:16
A:
v12 | @lead A4:6 C5:2 E5:8 | up Am | :4 @kick A2 @bass A2 @snare A2 @bass A2
|     D5:4 C5:4 ~A4:8      | up F  | :4 @kick F2 @bass F2 @snare F2 @bass C3
|     :4 B4 . D5 /E5       | up G  | :4 @kick G2 @bass G2 @snare G2 @bass D3
|     >:8 .:8              | up G  | :4 @kick G2 @bass G2 @snare G2 @bass G2
B = A v-2
B.3 | @echo G5:16          | =     | =
End:
tempo 7
v9 | @echo A4:16           | @chip A3:16 | @bass A2:16
|    >                     | .           | >
```

## Bars

One line is one bar: `v VOLUME | voice 1 | voice 2 | voice 3`. The lengths in a voice add up to the bar.

| Write | Plays |
|---|---|
| `C4:4 E4:4 G4:8` | three notes, 4, 4 and 8 rows |
| `:4 C4 E4 G4 C5` | four notes of 4 rows |
| `:4 C4 E4 G4:8` | 4, 4 and 8 rows |
| `C4:4 .:12` | a note, then a rest |
| `>:8 E4:8` | the last note of the bar before goes on for 8 rows, then E4 |
| `.` | a silent bar |
| `>` | the note before goes on for the whole bar |
| `@bass C2:8 @kick C2:8` | two instruments in one voice; each stays until the next `@`, also in later bars |
| `C4:8 ~D4:8` | D4 without a new attack |
| `C4:8 /D4:8` | a quick bend up to D4, then D4 is held |
| `C4:8 //D4:8` | a slow slide that reaches D4 at the end of the 8 rows |

## Sections

| Write | Means |
|---|---|
| `A:` | the bars below are section A |
| `B = A` | section B is a copy of A |
| `B = A 1-2 v-3` | only bars 1 and 2, and 3 steps softer |
| `tempo 7` | on a line before a bar: the tempo from this bar on |
| `B.3 \| C4:16 \| = \| =` | another bar 3 in B; `=` keeps that voice |

## Instruments

| Sound | Write |
|---|---|
| lead | `ins lead pulse 380-c80 step 20 start 800 adsr 2a c9 vib 8 .1 after 20` |
| soft melody | `ins flute tri adsr 3a d7 vib 10 .16 after 20 rise 16` |
| pluck | `ins pluck pulse 800 adsr 09 00` |
| pad | `ins strings pulse 4ff-900 step 18 start 600 adsr 88 67` |
| bass | `ins bass saw adsr 09 96` |
| filtered bass | `filter wah low 600 /180:20 res a` and `ins wahbass saw adsr 09 96 filter wah` |
| kick | `ins kick pulse 800 wave 81 41 adsr 09 a8 pitch =1f04 =0a00 =0500 +0` |
| snare | `ins snare pulse 800 wave 81 41 80 adsr 09 a8 pitch =3000 +0 =2800` |
| hi-hat | `ins hat noise adsr 02 00 pitch =f000` |
| major chord on one voice | `ins major pulse 400 adsr 09 86 pitch loop +0:2 +4:2 +7:2` |
| minor chord on one voice | `ins minor pulse 400 adsr 09 86 pitch loop +0:2 +3:2 +7:2` |

In `wave`, `pitch`, `pulse` and filter cutoffs, each value lasts one tick, `41:3` lasts 3 ticks, `/180:20` moves to `180` in 20 ticks, `loop` repeats what follows, and the last value stays.

## Mistakes that give no error

| Mistake | Correct |
|---|---|
| reading `:4` in a bar as ticks | rows in a bar, ticks in an instrument or filter |
| `step 20`, `adsr 10 90`, `600` as decimal | hex: everything that goes into a register, so also `wave`, widths, cutoffs, `res`, and values after `=` |
| `//D4` for a normal melody | `/D4`, or `~D4` |
| one chord instrument for all chords | the note is the lowest tone: `+0 +4 +7` is major, `+0 +3 +7` minor |

For more, such as sync, ring modulation, a filter without an instrument, `glide` or multispeed: [music-details.md](./music-details.md). Longer tunes: [northern-water.tune](../examples/tunes/northern-water.tune), [clockwork.tune](../examples/tunes/clockwork.tune).
