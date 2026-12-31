# Compose a Tune

Read [music-score.md](./music-score.md), the language that you write, in the same turn. The references are transcripts from [music-transcribe.md](./music-transcribe.md). Without references, start at [Check](#check) for the session and leave out the parts about them.

## Compose

1. **Read all references, whole.** Say in a few lines for each one what repeats, what changes when it returns, and what the voices do against each other. Do not ask the user to choose a passage: a wish for a style, a mood or a length is enough.
2. **Write a new song of the same kind,** from its start to its end, with all voices of a passage together, as they will sound. A rhythm is made by the voices against each other: a melody that is written first, with drums and chords put under it later, loses it.
3. **Read it back** in the language of the references: `music.transcribe(t).export("/tmp/new.txt")`. Read this text next to theirs. How do the voices start their patterns together in `FORM`, what comes again in `SONG`, and how long are the parts, there and in yours? Where yours does something that none of them would do, decide if you want it.
4. **[Check](#check)** it. Write the whole score to a file, then load and check it in the same turn. Fix all listed mistakes in one go.

- **Notes are new:** all melodies, bass lines, drum patterns and chord sequences. **Sounds come from the references:** choose the ones that fit your song and adapt them. Use nothing from the examples in these guides. Without references, design each sound for its job and for the lengths of its notes: what is heard in the first ticks, what moves while it lasts, and how it ends.
- If you take over a rhythm, take over what makes it work. A short bass note before the bar line that repeats the old note is a push; the same place with the note of the next chord sounds like a mistake.

## Read a transcript

All times are in **ticks**, the calls of the player: about 50 in a second, the overview has the exact number. The examples here only show how to read one. A transcript has only what is in the register writes. Tempo, rows and bars are not there, so it does not guess them. Estimate them yourself from the usual lengths, and remember that this is your guess. If most notes last 6, 12 and 24 ticks, write `tempo 6` with notes of 1, 2 and 4 rows, or `tempo 3` with 2, 4 and 8. Lengths such as 20, 21, 42 and 125 are a tempo that is not a whole number: a row of 5.2 ticks. Lengths that take turns, such as 8 and 6 with 14 for two rows, are swing: `tempo 8 6`.

```
SOUNDS

S1 voice 3: 96 notes, C2 to G2
  wave   41* 40*2
  adsr   09/80* 00/00*2
  width  2a0

PATTERNS

P1 [64] = P2 P2+5
P2 [32] = :8 @S1 C2x2 C3x2

SONG

voice 1: :128 0: @S2 G4:256 D5 E5 512:P3
voice 3: 0:P1x8 512:P1+3x4 768:P1~

FORM

512: P3 | - | P1+3
```

| Written | Means |
|---|---|
| `C5:24` | a note: C5, and 24 ticks until the next element of the voice. How long it sounds is in its sound: `wave` shows when the gate goes off |
| `:8 C2 C3 G2:16` | notes of 8, 8 and 16 ticks: `:8` is for all in this line that have no length |
| `@S1` | the sound of the notes that follow in this line, also after a pattern. A pattern has its own sounds and its own `:8`, and does not change those of the line |
| `~E3`, `/E3` | a new pitch without an attack: at once, or as a slide that ends there. |
| `[A3 C4 E4]:24` | a chord: the voice goes round these tones for 24 ticks, so fast that they sound together. One attack. The first tone is the lowest, and not always the root. How long each tone lasts is in the sound: `arp 2`. A note can start at any tone |
| `~[A3 C4 F4]` | other tones without a new attack, or the same ones, if their loop starts again |
| `.` | silence: the gate stays off much longer than usual in this sound |
| `hit` | a sound that always has the same pitch, such as a drum: see its `pitch` line |
| `P2 [32] =` | a pattern: notes that come again. It lasts 32 ticks |
| `P2+5` | the pattern, 5 semitones higher |
| `P2~` | the pattern, but some lengths are a tick longer or shorter, so its total can differ too. The next tick number is exact |
| `C2x2`, `P1x8` | 2 times, 8 times in a row |
| `512:P3`, `499: @S4 E5` | P3, or this note, starts at tick 512, or 499. Before the first one, the voice is silent |
| `FORM` | ticks at which several voices start a pattern: voice 1, 2 and 3, `-` for a voice that starts no pattern there. A new part can also start at other ticks: look at the numbers in `SONG` too |

A pattern is only something that comes again. It can start in the middle of a phrase, and it can have less or more than a bar.

### Look closer

In the session where `a` is the transcript of a song:

| Call | For |
|---|---|
| `a` | the overview: length, waveforms of each voice, volume, filter and cutoff |
| `a.sounds(52)` | all lines of S52, which has only one line in the transcript. `a.sounds(voice=1)`: the sounds of voice 1 |
| `p = a.part(512, 1024)` | a part of the song, from tick to tick. Times: `a.part("0:07.6", "0:07.8")`. Without an end, only that moment. Also `voice=1` and `sound="S5"`, alone or with them. `p` alone prints where it is in all units |
| `a.part(has="glide")` | only the notes that glide, or `"vibrato"`. `look()` then also shows the notes beside each one |
| `p.notes()` | to read a melody or bass line note by note, without patterns |
| `p.look()` | to see why notes sound alive, flat or wrong: what each one does with vibrato, glides, loudness, colour, pulse width and filter, and the gap before it |
| `p.ticks()` | when `look()` does not explain it, such as a noise at the start of a note: registers and sound, tick by tick |
| `p.summary()` | to learn how a sound is used: what its notes have in common, such as how often they glide, and where in the note: `a.part(sound="S5").summary()` |
| `p.compare(q)` | to find what your sound lacks beside a reference, or what a change did: two summaries side by side, also of two songs |
| `p.spectrum()` | when a voice is hard to hear or the mix is muddy: how loud each voice is in each octave, and the overtones of its longest note |

In `look()`, `loud` is in dB below the loudest tick of the song. `colour 1.1k > 650 Hz` is where the middle of the sound lies: higher is brighter, and this note gets darker until its gate goes off. `rings 3`: it is heard for 3 more ticks. `turns 5x`: the value goes back and forth, and changes its direction 5 times. `as 3600`: the same as the note at tick 3600.

Your own tune has the same, with the names of the score and with bars: `t.part(bars=(5, 8), sound="lead")`. `a.part(sound="S5").compare(t.part(sound="lead"))` puts a reference beside it. A part of your own tune is measured on an 8580, but `t.check()` uses a 6581 without `chip=8580`.

### Sounds

The lines have the form of a sound in [music-score.md](./music-score.md#sounds). Here is only what is different or not in a score:

- `...` leaves out the middle of a list.
- `hr 0`: nothing ends the note before the next one: no gate off, no hard restart.
- `noise 81 =49b8, one tick in 14, from tick 1`: a hi-hat or another drum that goes through the notes. The other lines are as if it was not there, and only the gate goes on as in `wave`.
- `pitch`: `=48--`: only its high byte is always the same. `.` is silent, or another pitch in each note. `from any place`: the loop does not start again with each note. No `pitch` line: the note, and nothing else.
- `vib`: `=c` in place of the depth: steps of the frequency register.
- `bend`: how far another vibrato or a small slide goes.
- A note starts when the gate opens. Some players leave it open and restart the voice with the test bit, `09`. The note then starts at the first `09`, and is heard when the `09` ends.
- `width`, `cutoff`: tick by tick if it is the same in all notes, with `+20` for a step. The limits of a sweep are the lowest and highest width that were played, so short notes may not show the real ones. The first tick can have the value of the note before. `180..b70` without a step: only the lowest and the highest width in all notes. No `filter` and no `cutoff` line: it differs from note to note, or the sound is not filtered. The SID has one filter for all voices: the overview says which sounds make the cutoff jump. Width `w` and `1000 - w` sound the same.
- `filter`: what the filter does while the note plays, tick by tick, if it is the same in nearly all notes. Without this line, another voice or a slow sweep moves it.
- `late`: in so many of the notes, the first value of the end lasts a tick longer.
- Several sounds with the same waveform and envelope, but another number of ticks with the gate on, are often one instrument of the composer.
- `S5 ...; as S2, but`: all lines of S2, except the ones shown.
- `S52 ...; as S4, other pitch width`: one of the sounds that together have only a tenth of the notes. It is most like S4, and these lines are not the same. `a.sounds(52)` shows them.
- `loud 7 4 | b 8 6 5*3 0`: what is **heard** of the voice alone, one digit for each tick, in steps of 3 dB. `f` is the loudest tick of the song, so the digits of all voices compare; `0` is silence. `|`: here the gate goes off, and the rest is what still rings. Digits up to the next attack mean that the notes flow into each other, although the gate closes; `0` before it is a pause that you hear. The first one or two ticks can still be the note before. The line is the middle of all notes; a shorter note has less of each part, and the next attack cuts it. `notes differ by 5`: one in ten ticks is that far off, mostly because the filter or a neighbour in the same filter moves.
- `bright 8 7 8*3 | 5*2`: the colour in the same ticks. `0` is 125 Hz, two steps are an octave. Falling digits are a filter that closes.
- A sound is also what the ones around it are not: two sounds with the same notes and `loud` three steps apart are a note and its echo; one step apart is hardly heard.

What some of these lines are:

| Seen | Is |
|---|---|
| a gate that closes at once, on notes with different sustain | plucks with echoes: the sustain sets the level |
| `pitch` with two or three falling `=` values, then `+0*` | a kick, with the bass note after it in the same voice |
| a cutoff that starts high and falls | filter pluck |
| another pitch after the gate is off | a quiet second note in the release, often from the chord |
| pitch that moves at the end of a note | a fall, or a slide into the next note: `C3:10 /D3:2` |

## What to look for

Keep all references in view, whole. Do not reduce them to averages such as "25% of the notes are joined": what matters is where in a phrase something happens, and what changes when the phrase comes back.

- **Sounds:** what makes each one work?
- **Voices:** what does each voice do, and when does it change its job? How do the voices leave room for each other, in time and in pitch?
- **Phrases:** how does the voice that leads go from note to note: does it ring on, stop, join or slide, and on which notes? Where does it rest, and what fills the rest?
- **Main idea:** how is it built, how does it come back, and what is changed then?
- **Form:** which patterns come back, and when? How long are the parts, in ticks and then in bars? What announces a new part?
- **Harmony:** read the chords in `[...]` with the bass: how do they move together? Where is tension, and how is it resolved?

## Take a sound over

Write `sound NAME`, and put the lines of the transcript below, indented.

- `wave`, `adsr`, `wait`, `hr`, `pitch`, `arp`, `width` and `vib` can be copied. Without its `wait sid`, the envelope of a drum has already fallen when the hit comes, and the hit is weak.
- `filter low res 8 cutoff 1c0 low+band 012 -4 +0*`: give it a name, `filter <FILTER> low res 8 cutoff ...`, and write `filter <FILTER>` in the sound. The type can change between the cutoffs. In drums and basses these few ticks are a large part of the sound. A `cutoff` line without it is a sweep that goes on from note to note.
- `loud` and `bright` are results, not parts of a score, but the transcript of your tune shows them.
- `bend`, `late`, `noise`, a `width` without its step, and lists with `...` or `.` only describe: leave them out, and write a `vib` or a `pitch` of your own.
- An end such as `41* 40*3` with `00/00*3` is what each sound has without it: leave it out.

## From a transcript to a score

| Transcript | Score |
|---|---|
| `C5:12`, in ticks | in rows: with `tempo 6` it is `C5:2`. The same `:6` is a short note in one text and a long one in the other |
| lengths of 7 and 8 ticks that take turns, 15 for two | `tempo 8 7` |
| `~D4` a tick beside a row | on the row |
| a pattern that starts or ends inside a bar | cut at the bar line. The end of a note that goes on is `>:1` at the start of the next bar |
| `P4` again and again | a `fig`, or a section that is copied |
| `P4+5` | the same figure with other notes, or a section: `B = A +5` |
| `hit` | a note all the same: take the pitch in the first line of its sound. A figure can have such fixed notes: `@snare Bb3:2` |
| `.` after a note that still rings: digits after `\|` in `loud` | the note with its rest as one length, in a sound that closes the gate early: `wave <WAVE>*<TICKS> <GATE_OFF>*`. A `.` in a score cuts the note off, unless the sound has `hr 0` |

## Check

In the session of the references:

```bash
pysess exec tune -t 90 -c 't = music.load("/out/new.tune"); r = t.check(); r'
```

Without references, start it with `pysess new -n tune` and the lines `pysess.import_file("<skill-dir>/scripts/peek6510")` and `from peek6510 import music`. Then change only what is wrong and look at what the change did:

```bash
pysess exec tune -t 30 -c 't2 = t.edit("<OLD>", "<NEW>"); r2 = t2.check(); r2.diff(r)'
```

`t.check(5, 12)` measures only these bars, `every=1` bar by bar instead of in groups of 4. `t.check(chip=8580).diff(r)` prints what is different on the other chip. `diff` needs checks of the same bars and `every`. Change one kind of thing at a time. The numbers find faults. They do not say if the music is good. If two changes do not remove a fault, leave it and report it: do not try out settings in a loop, as each check of a whole tune takes about 10 seconds.

| Call | For |
|---|---|
| `t.edit(old, new, ...)` | a new tune. Each `old` must be in the score exactly once |
| `t.show("A", "lead")` | the lines of these sections, sounds, filters, chords or figures, instead of the whole file |
| `t.size` | the size on a C64 |
| `t.export("/tmp/part.wav", first=5, last=12)` | only these bars |
| `music.parse(text)` | a tune from a string, so that Python can write bars or try variants |
| `[n for n in t.notes if n.voice == 0 and n.pitch > 84]` | data for your own checks; `t.bars` too |

| Look at | Ask |
|---|---|
| `dB` of each voice | Is the voice that leads in front? Does the background stay there? Is the fullest place the one in the plan? |
| `hard to hear` | A voice more than 12 dB below the mix while it plays. Often a filter removes it: a band-pass or high-pass on a bass, a low cutoff on a high voice. Change the filter, the waveform or the sustain |
| `late` | Notes that stay silent for more than 12 ms at their start, because the envelope of the SID waits. The fault is in the note before: give its sound `hr 2` or `hr 3` |
| `semitone clashes` | The longest first, with the notes of table arpeggios; `r.clashes` has all. Wanted, such as B over a C chord, a passing note, or a mistake? |
| `attack` | How loud the start of a note gets, and how fast, compared with the sounds of voice 1: `+6 dB in 10 ms` is louder than those. Average loudness hides short, hard attacks. Many quiet notes with strong starts ruin a soft piece: use a slow attack and close the gate early |
| `cut` | Notes too short for all waveforms of their sound, such as a snare without its noise. Give them a shorter sound |
| `almost silent` | Is the note too short for its attack? |
| `C64` | Does it build? Is one part much larger than you expect? Many table rows come from effects written out tick by tick: use a group, `(+0*2 +7*2)*`, steps, `vib` or a sweep |

The check says that something is wrong, and `t.part(...)` why: its calls are in [Look closer](#look-closer), also for a tune without references.

After larger changes, read the transcript of your tune again. Put a phrase of yours under a phrase of a reference with the same job. What do they do with a note that yours do not? Is a change that you planned, such as an echo or a note that rings, there in `loud`? This is not about the same numbers: it shows what you have not thought of.

Then read the tune again as a listener, bar by bar. What does every phrase do: state the idea, answer it, change it, contrast, close? Rewrite the ones that do nothing. Where a voice has two jobs, does one cut off a note of the other that should ring?

A bright waveform sounds louder than a soft one at the same dB. The default chip is the 6581: check the 8580 as well.

Then let the user hear it: [music-playback.md](./music-playback.md).
