# SID Score Syntax

Copy the forms below and change the values. The parser reports every syntax mistake with its line. Sounds are written as in a transcript: you can copy a sound from there.

## A complete tune

```tune
title Harbor Lights
bar 16                                   # rows in each bar

filter wah low res a cutoff 600 -39*20   # starts at $600, falls by $39 in each of 20 ticks, stays there

sound lead
  wave  41*                              # pulse, gate on, for the whole note
  adsr  2a/c9
  width 380..c80 +20 from 800            # goes up and down between $380 and $c80
  vib   8 0.1 after 20
sound echo = lead adsr 4a/69             # like lead, with another adsr
sound pad wave 11*4 10* adsr 80/0b       # gate off after 4 ticks: a soft start, then it fades
sound bass wave 21* adsr 09/96 filter wah
sound kick wave 81 41* adsr 09/a8 width 800 pitch =1f04 =0a00 =0500 +0*
sound snare wave 81 41 80* adsr 09/a8 width 800 pitch =3000 +0 =2800*
sound chip wave 41* adsr 09/86 width 400 arp 2      # plays chords, 2 ticks for each tone

chord Am A3 C4 E4
chord F A3 C4 F4
chord G G3 B3 D4
fig up = @pad :2 1 2 3 2 1 2 3 2         # plays the notes of a chord by number
fig beat = :4 @kick 1 @bass 1 @snare 1 @bass 2

Intro:
tempo 6                                  # ticks per row, 50 ticks are 1 second: 125 BPM with 4 rows per beat
v10 | .                    | up(Am) | @bass A2:16
|     .                    | up(F)  | F2:16
A:
v12 | @lead A4:6 C5:2 E5:8 | up(Am) | beat(A2 A2)
|     D5:4 C5:4 ~A4:8      | up(F)  | beat(F2 C3)
|     :4 B4 . D5 ~E5       | up(G)  | beat(G2 D3)
|     >:8 .:8              | up(G)  | beat(G2 G2)
B = A v-2
B.3 | @echo G5:16          | =      | =
End:
tempo 7
v9 | @echo A4:16           | @chip [Am]:16 | @bass A2:16
|    >                     | .             | >
```

## Bars

One line is one bar: `v VOLUME | voice 1 | voice 2 | voice 3`. The lengths in a voice add up to the bar. They are in rows.

| Write | Plays |
|---|---|
| `C4:4 E4:4 G4:8` | three notes, 4, 4 and 8 rows |
| `:4 C4 E4 G4 C5` | four notes of 4 rows |
| `:4 C4 E4 G4:8` | 4, 4 and 8 rows |
| `C4:4 .:12` | a note, then a rest |
| `>:8 E4:8` | the last note of the bar before goes on for 8 rows, then E4 |
| `.` | a silent bar |
| `>` | the note before goes on for the whole bar |
| `@bass C2:8 @kick C2:8` | two sounds in one voice; each stays until the next `@`, also in later bars |
| `C4:8 ~D4:8` | D4 without a new attack |
| `C4:8 /D4:1 ~D4:7` | a quick slide: it reaches D4 at the end of 1 row |
| `C4:8 /D4:8` | a slow slide that reaches D4 at the end of the 8 rows |
| `@bass [A3 C4 E4]:16` | a chord on one voice, its tones in turn. The sound needs `arp 2` |

## Sections, chords and figures

| Write | Means |
|---|---|
| `A:` | the bars below are section A |
| `B = A` | section B is a copy of A |
| `B = A 1-2 v-3` | only bars 1 and 2, and 3 steps softer |
| `B = A +5` | all notes 5 semitones higher, `-2`: lower. A bar that you replace, `B.3`, is as you write it |
| `tempo 7` | on a line before a bar: the tempo from this bar on |
| `tempo 8 6` | swing: rows of 8 and of 6 ticks in turn, from the start of each bar. With 2 rows per eighth note the offbeat sixteenths come late. `tempo 8 8 6 6` swings the eighths. 2 or 4 numbers, and `bar` is a multiple of that |
| `B.3 \| C4:16 \| = \| =` | another bar 3 in B; `=` keeps that voice |
| `chord Am A3 C4 E4` | a name for some notes, for `up(Am)` and `[Am]` |
| `fig beat = :4 @kick 1 @bass 1 @snare 1 @bass 2` | a figure: a shape that comes again with other notes. `1` is the first note in the brackets |
| `fig stab = @chip .:2 [1 2 3]:2 .:4 [1 2 3]:8` | a rhythm for a chord on one voice: `stab(Am)` |
| `B = A` with another sound | a copy keeps the sounds of A, also after a bar that you replace: write the `@sound` in each replaced bar, or write the section again |
| `beat(F2 C3)` | the figure with these notes, or with one chord name alone: `up(Am)`, not `up(Am B4)`. The lengths and sounds in it do not change those of the voice |

## Sounds

A sound says tick by tick what a note does. Its parts stand in one line, or indented below it, in any order. `wave` and `adsr` are always needed.

| Sound | Write |
|---|---|
| lead | `sound lead wave 41* adsr 2a/c9 width 380..c80 +20 from 800 vib 8 0.1 after 20` |
| soft melody | `sound flute wave 11* adsr 3a/d7 vib 10 0.16 after 20 rise 16` |
| pluck | `sound pluck wave 41* adsr 09/00 width 800` |
| plucks with echoes | `sound pl wave 41*5 40* adsr 00/d9 width 800`: write the same note again with `adsr 00/69`. Decay must be 0, else a short echo is as loud as the note |
| pad | `sound strings wave 41* adsr 88/67 width 4ff..900 +18 from 600` |
| bass | `sound bass wave 21* adsr 09/96` |
| filtered bass | `filter wah low res a cutoff 600 -39*20` and `sound wahbass wave 21* adsr 09/96 filter wah` |
| kick | `sound kick wave 81 41* adsr 09/a8 width 800 pitch =1f04 =0a00 =0500 +0*` |
| snare | `sound snare wave 81 41 80* adsr 09/a8 width 800 pitch =3000 +0 =2800*` |
| hi-hat | `sound hat wave 81* adsr 02/00 pitch =f000*` |
| chords on one voice | `sound chip wave 41* adsr 09/86 width 400 arp 2` |

`wave`, `adsr`, `pitch`, `width` and the `cutoff` of a filter are lists:

| Write | Means |
|---|---|
| `81` | this value for one tick |
| `41*3` | for 3 ticks |
| `41*` | for the rest of the note. The last value of a list also stays without the star |
| `+20*30`, `-39*20` | in `width` and `cutoff`: 30 steps of `$20` up, 20 steps of `$39` down |
| `/180:20` | in `width`, `cutoff` and `pitch`: moves to `180` in 20 ticks |
| `(+0*2 +12*2)*` | the group again and again; `(a b)x3` three times |
| `41* 40*2` | in `wave` and `adsr`: the values after the star are the last ticks before the next note |

| Part | Values |
|---|---|
| `wave` | control register: `1x` triangle, `2x` saw, `4x` pulse, `8x` noise. `x1`: the gate is on. `x0`: it is off, and the note fades with its release |
| `adsr` | attack, decay `/` sustain, release |
| `pitch` | semitones from the note, or `=1f04`, a frequency register |
| `width` | pulse width; `380..c80 +20 from 800`: up and down between two limits, on from note to note |
| `vib` | `vib 8 0.1 after 20`: a swing of 8 ticks and 0.1 semitones, 20 ticks after the start |
| `filter` | the name of a filter, which starts again with each note |
| `wait` | `wait sid`: the envelope starts 33 ms after the note, and the other lists run on. It is in sounds that you take over from a transcript |
| `hr` | the ticks before the next note in which the gate is off and `adsr` is `00/00`, so that it starts clean. Without it 3, which is right for nearly all sounds |

## Mistakes that give no error

| Mistake | Correct |
|---|---|
| `width 800 +20*30` read as 20 decimal | what goes into a register is hex: `wave`, `adsr`, `width`, `cutoff`, `res`, and values after `=`. Counts after `*` and `:`, semitones and all other numbers are decimal |
| `/D4` for a normal melody | `D4`, or `~D4` |
| an end only in `wave`: `wave 41* 40*4` | the end takes the place of `hr`, also for the envelope. Write both: `adsr 2a/c9* 00/00*3` |
| `:4` read as ticks | `:` counts rows, in bars. `*` counts ticks, in sounds. Only `/180:20` in a sound is in ticks too |

For more, such as sync, ring modulation, a filter without a sound, `glide` or multispeed: [music-details.md](./music-details.md). Longer tunes: [northern-water.tune](../examples/tunes/northern-water.tune), [clockwork.tune](../examples/tunes/clockwork.tune).
