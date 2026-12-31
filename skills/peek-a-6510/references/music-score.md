# SID Score Syntax

The notes, names and numbers here only show the syntax. `<...>` is a placeholder: put your own value there, without the brackets. `<SOUND_1>`, with a number, is the same name everywhere. The parser reports every syntax mistake with its line.

## The parts of a tune

```tune
title <TITLE>
bar <BAR>                                 # rows in each bar

filter <FILTER_1> <TYPE> res <RES> cutoff <CUTOFF> -<STEP>*<TICKS> +0*

sound <SOUND_1>                           # the parts of a sound can stand in lines
  wave   <WAVE>*                          # stays at its level until the next note cuts it off
  adsr   <AD>/<SR>
  width  <LOW>..<HIGH> +<STEP> from <LOW> # goes up and down between the two
  vib    <TICKS> <DEPTH> after <TICKS>
  filter <FILTER_1>
sound <SOUND_2> = <SOUND_1> adsr <AD>/<SR>             # like the first, with another adsr
sound <SOUND_3> wave <WAVE> <WAVE>* adsr <AD>/<SR> pitch =<FREQUENCY> =<FREQUENCY> +0*
sound <SOUND_4> wave <WAVE>*<TICKS> <GATE_OFF>* adsr <AD>/<SR> arp <TICKS>  # plays chords; fades after <TICKS>

chord <CHORD_1> <NOTE> <NOTE> <NOTE>
fig <FIG_1> = @<SOUND_3> 1:<ROWS> 2:<ROWS>             # 1 and 2: notes that it gets

<PART_1>:                                 # as many parts and bars as the song needs
tempo <TEMPO>                             # ticks per row, 50 ticks are 1 second
v<VOLUME> | @<SOUND_1> <NOTE>:<ROWS> <NOTE>:<ROWS> | @<SOUND_4> [<CHORD_1>]:<BAR> | <FIG_1>(<NOTE> <NOTE>)
          | >:<ROWS> .:<ROWS>             | .                | <FIG_1>(<NOTE> <NOTE>)
<PART_2> = <PART_1>                       # a copy, in which bar 2 is another one
<PART_2>.2 | @<SOUND_2> <NOTE>:<BAR>      | =                | =
```

The title is a name for this one song. Think of it last, from what the song sounds like.

## Bars

One line is one bar: `v<VOLUME> | voice 1 | voice 2 | voice 3`, from `v0` to `v15`. The lengths in a voice add up to the bar. They are in rows. Two sounds on one voice cannot start on the same row: a chord after a hi-hat on the beat is heard late.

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
| `@bass [A3 C4 E4]:16` | a chord on one voice: its tones in turn, so fast that they sound together. The sound needs `arp 2`. `~[F3 A3 C4]:8`: other tones without a new attack, and the arpeggio goes on from where it is. A chord cannot slide |

## Sections, chords and figures

| Write | Means |
|---|---|
| `A:` | the bars below are section A |
| `B = A` | section B is a copy of A |
| `B = A 1-2 v-3` | only bars 1 and 2, and 3 steps softer |
| `B = A +5` | all notes 5 semitones higher, `-2`: lower. A bar that you replace, `B.3`, is as you write it |
| `tempo <TEMPO>` | on a line before a bar: the tempo from this bar on |
| `tempo <LONG> <SHORT>` | swing: long and short rows in turn, from the start of each bar. With 2 rows per eighth note the offbeat sixteenths come late. `tempo <LONG> <LONG> <SHORT> <SHORT>` swings the eighths. 2 or 4 numbers, and `bar` is a multiple of that |
| `B.3 \| C4:16 \| = \| =` | another bar 3 in B; `=` keeps that voice |
| `chord <CHORD> <NOTE> <NOTE> <NOTE>` | a name for some notes, for `<FIG>(<CHORD>)` and `[<CHORD>]` |
| `fig <FIG> = @<SOUND> 1:<ROWS> @<SOUND> 2:<ROWS>` | a figure: a shape that comes again with other notes. `1` is the first note in the brackets |
| `fig <FIG> = @<SOUND> [1 2 3]:<ROWS> .:<ROWS>` | a rhythm for a chord on one voice: `<FIG>(<CHORD>)` |
| `B = A` with another sound | a copy keeps the sounds of A, also after a bar that you replace: write the `@sound` in each replaced bar, or write the section again |
| `<FIG>(<NOTE> <NOTE>)` | the figure with these notes, or with one chord name alone: `<FIG>(<CHORD>)`, not `<FIG>(<CHORD> <NOTE>)`. The lengths and sounds in it do not change those of the voice. A figure without `1`, such as a drum rhythm, is only `<FIG>` |

## Sounds

A sound says tick by tick what a note does. Its parts stand in one line, or indented below it, in any order. `wave` and `adsr` are always needed.

| Write | For |
|---|---|
| `sound <SOUND> = <OTHER> adsr <AD>/<SR>` | like another sound, with other values for these parts |
| `wave <WAVE>*` | control register: `1x` triangle, `2x` saw, `4x` pulse, `8x` noise. `x1`: the gate is on. `x0`: it is off, and the note fades with its release. `x3` is sync and `x5` ring modulation with the pitch of another voice: voice 1 takes that of 3, 2 of 1, 3 of 2. If that voice plays drums, each hit changes the tone |
| `wave <WAVE> <WAVE>*` | another waveform in the first tick. Noise there is a hit, for drums. It is heard on every note, so chords and melodies normally start without it |
| `wave <WAVE>*<TICKS> <GATE_OFF>*` | the gate closes early and the rest of the note fades. Hold such a note with `>`: a rest cuts it off. Write it again with less sustain for an echo; its decay must be 0, or it starts as loud as the note |
| `adsr <AD>/<SR>` | attack, decay `/` sustain, release. The sustain is a level, not a time: the note falls to it with its decay and stays there until the gate closes. At `8` or more it hardly falls. A note fades if its sustain is low, or if the gate closes early and leaves ticks for the release. The hard restart and a rest cut the release off |
| `pitch =<FREQUENCY> =<FREQUENCY> +0*` | semitones from the note, or `=` and a frequency register, for the jumps in drums. `+0.07*` detunes. In a chord, `+0` is the tone that is due, and other values count from the first tone |
| `width <LOW>..<HIGH> +<STEP> from <START>` | a pulse width that goes up and down between two limits, on from note to note. `every 2`: a step in each second tick. `reset`: each note starts it again. One step must fit between the limits and `000` or `fff`. Without `width`, a pulse has `800`, the hollow middle |
| `vib <TICKS> <DEPTH> after <TICKS> rise <TICKS>` | vibrato: the ticks of one swing up and down, its depth in semitones, when it starts, and how long it grows. In real songs the depth is about 0.2 to 0.5, and it starts early enough that notes of normal length have it. Without them: `after 10 rise 10` |
| `arp <TICKS>` | plays chords: the ticks of each tone. `arp 1 2 2`: one number for each tone. Single notes play as usual |
| `filter <FILTER>` | each note starts this filter |
| `wait sid` | the gate is written after `adsr`. If the note before ends with release 0, as after a hard restart, and this one has another release and attack 0, its envelope starts 33 ms late: the ADSR delay of the SID, which many players have at each note. The other lists run on |
| `hr 2` | ticks of hard restart before the next note: the gate is off and `adsr` is `00/00`, so that it starts clean. The default 3 is right for nearly all sounds; 2 leaves a shorter gap between fast notes. With `hr 0` this note rings on into the next one: use it before a slow attack, which else starts from silence |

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

**The end of a note** can also be written, in `wave`, in `adsr` or in both: `wave 41* 40*3` with `adsr <AD>/<SR>* 00/00*3` is the same as `hr 3`. An end takes the place of `hr`, so a sound has only one of them. A note that is too short has less of the start, but always its first tick, and after that the last ticks of the end. In the last tick the gate is off.

To switch off what a sound takes from another one or from a default: `vib 0`, `glide 0`, `filter none`, `skip none`, `wait 0`.

`default hr 2` before the first sound holds for all sounds that do not say it themselves. It also takes `adsr`, `vib`, `glide`, `skip`, `arp` and `wait`.

A tied note or a slide does not start the lists of a sound again. A long slope in a list, such as `/180:20`, goes in whole steps of two sizes and ends exactly at its value. Counted steps must stay inside the limits: `width 800 +20*200` is an error. Steps that are held, `+20*`, go on from `000` after `fff`, like the sound chip does.

## Mistakes that give no error

| Mistake | Correct |
|---|---|
| `width 800 +20*30` read as 20 decimal | what goes into a register is hex: `wave`, `adsr`, `width`, `cutoff`, `res`, and values after `=`. Counts after `*` and `:`, semitones and all other numbers are decimal |
| an end only in `wave`: `wave 41* 40*4` | the end takes the place of `hr`, also for the envelope. Write both: `adsr <AD>/<SR>* 00/00*3` |
| `:4` read as ticks | `:` counts rows, in bars. `*` counts ticks, in sounds. Only `/180:20` in a sound is in ticks too |

## Filter

```
filter <FILTER_1> <TYPE> res <RES> cutoff <CUTOFF> <CUTOFF> <CUTOFF>
filter <FILTER_2> <TYPE> res <RES> voices 1 2 cutoff <CUTOFF> /<CUTOFF>:<TICKS>
sound <SOUND_1> wave <WAVE>* adsr <AD>/<SR> filter <FILTER_1>

| @<SOUND_1> <NOTE>:<ROWS> <NOTE>:<ROWS> | . | . |                      # each note starts the first filter
| @<SOUND_2> <NOTE>:<BAR> | @<SOUND_3> <NOTE>:<BAR> | . | <FILTER_2>:<BAR>   # the second plays on its own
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
| `end fade` | at the top: the last notes fade with their release. Without it they stop at once at the end |
| `tick 9828` | cycles between two ticks, for multispeed tunes. Default: 19656, one PAL frame. With half of it, the same music needs twice the `tempo` |
| `tempo 3.25` | a fraction: rows of 3 and of 4 ticks |

## Options that copy a real player

Only the first has much use in sounds of your own:

| Write | For |
|---|---|
| `wave <WAVE>* <GATE_OFF>` with `adsr <AD>/<SR>* 0f/00` | another hard restart: only 1 tick, with attack-decay `0f`. It leaves almost no gap: for a melody that should flow |
| `tuning +35` | a line at the top: all notes 35 cents higher |
| `vib 8 =c after 20` | each tick adds or takes `$c` in the frequency register, the same at every pitch: 2 ticks up, 4 down, 2 up. Without `rise` |
| `filter <FILTER> <TYPE> res 0*4 f* cutoff ...` | `res` is a list too: here no resonance in the first 4 ticks, then the most |
| `skip row` | pulse width and vibrato stand still on the first tick of each row |
| `glide 3` | each new note, also a tied one, slides in from the pitch the voice had: fast at first, then slower. 95% of the way takes about 10 ticks with `glide 2`, 22 with 3, 46 with 4; from 1 to 7. A new note stays on the old pitch for its first tick; with `glide 1 now` it moves on that tick too |
