# Music: Compose a SID Tune, with Reference Songs

The user names one or more songs and asks for a new tune. Transcribe these references, compose a new tune as a SID score, check it, and export it for a C64, for SID players or as sound.

```python
from peek6510 import music

music.transcribe("reference.sid").export("reference.txt")
t = music.load("new.tune")
t.check()
t.export("new.sid", "new.prg", "new.mp3")
```

```
.sid .prg .d64 .dump .tune --transcribe--> Transcript --export--> text to read
                                                   +--export---> .txt .dump .wav .mp3
new score, .tune --load--> Tune --export--> .tune .sid .prg .mp3 .wav .dump
```

`export` writes files. The ending of each file name decides what is written, and one call can name several files. It returns its object, so `a = music.transcribe("a.sid").export("a.txt")` keeps the transcript in `a`.

A transcript (`a`, from `music.transcribe`) writes:

| File | Contains |
|---|---|
| `.txt` | the transcript as text: overview, sounds, patterns and song |
| `.dump` | the SID dump: each register write with its time |
| `.wav` `.mp3` | the sound |

A tune (`t`, from `music.load`) writes:

| File | Contains |
|---|---|
| `.tune` | the SID score |
| `.sid` | the tune for SID players |
| `.prg` | a C64 program that plays the tune |
| `.inc` | the tune data for your own C64 program |
| `.dump` | the SID dump |
| `.wav` `.mp3` | the sound |

`.mp3` needs `ffmpeg`; `.sid` and `.prg` need `cl65` (cc65).

Without references, start at step 2.

## 1. Transcribe the references

Use one session for the whole work: the references, the new tune, its checks and the export. In the same turn, read [music-score.md](./music-score.md), the language of the score that you will write.

Transcribe several songs in one call, with one line for each. Do not start a session or make a call for each song.

```bash
pysess new -n tune -t 90 <<'EOF'
pysess.import_file("<skill-dir>/scripts/peek6510")
from peek6510 import music
a = music.transcribe("/music/a.sid").export("/tmp/a.txt")
b = music.transcribe("/music/b.sid").export("/tmp/b.txt")
EOF
```

Then read all the files, in the same turn. Each has 4,000 to 20,000 characters, a few have up to 30,000. Do not print a transcript in the session: pysess cuts long output.

A `.sid` takes about 12 s for 180 s of music, most of it to hear its voices: start several with `pysess.bg`, at most three at a time. A program recorded in VICE takes about 30 s: record several at the same time, also in this one call:

```python
f, g = (pysess.bg(music.transcribe, p) for p in ("/music/a.prg", "/music/b.prg"))
a = f.result().export("/tmp/a.txt")
b = g.result().export("/tmp/b.txt")
```

| Call | For |
|---|---|
| `music.transcribe("a.sid")` | the first 180 s. `music.transcribe("a.sid", 60)`: 60 s. `subtune=2`: another tune of the file |
| `music.transcribe("demo.prg")` | also `.d64` and `.crt`: recorded in VICE |
| `music.transcribe("a.sid", emulator="vsid")` | the SID player of VICE, a whole C64: about 15 s instead of 3 s. Use it if the default, `py65`, says that it cannot play the file |
| `music.transcribe("x.dump")` | your own recording, such as a part of a game without sound effects: [sound.md](./sound.md) |
| `a` | the overview: length, waveforms of each voice, volume, filter and cutoff |
| `a.sounds(52)` | all lines of S52, which has only one line in the transcript. `a.sounds(voice=1)`: the sounds of voice 1 |
| `a.notes(512, 1024)` | every note between these ticks, without patterns. `voice=1`: only of this voice |
| `a.export("a.txt", "a.dump", "a.mp3")` | the transcript, the register writes, the sound |
| `music.transcribe(t)` | your own tune, seen the same way |

`transcribe` needs `tick=`, the cycles between two calls of the player, if it asks for that.

### How to read a transcript

All times are in **ticks**, the calls of the player: about 50 in a second, the overview has the exact number. A transcript has only what is in the register writes. Tempo, rows and bars are not there, so it does not guess them. Estimate them yourself from the usual lengths, and remember that this is your guess. If most notes last 6, 12 and 24 ticks, write `tempo 6` with notes of 1, 2 and 4 rows, or `tempo 3` with 2, 4 and 8. Lengths such as 20, 21, 42 and 125 are a tempo that is not a whole number: a row of 5.2 ticks. Lengths that take turns, such as 8 and 6 with 14 for two rows, are swing: `tempo 8 6`.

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

### Sounds

The lines go tick by tick from the start of a note.

- `81 41* 40*2`: one tick `81`, two ticks `40` at the end, and `41` in all ticks between them. The value with only a star lasts until the rest fits the length of the note. A note that is too short has less of the start. It always has its first tick, and after that the last ticks of the end. `(+0 +4 +7)*` goes round until then, `(a b)x3` comes three times. `...` leaves out the middle.
- `wave`: `1x` triangle, `2x` saw, `4x` pulse, `8x` noise, `3x`, `5x` and more are mixtures. With an odd second digit the gate is on; with an even one the sound fades with its release. `x2`, `x3` are sync and `x4`, `x5` ring modulation with the voice before (voice 1 uses voice 3). `08` and `09` are silent.
- `adsr`: attack, decay `/` sustain, release. `00/00*2` at the end is a hard restart: it lets the next note start clean.
- `wait sid`: the player writes `adsr` and then the gate. The envelope of the SID then starts late, by 33 ms: of a noise click in the first ticks, only a faint rest is heard, and the hit after it has its full strength.
- `hr 0`: nothing ends the note before the next one: no gate off, no hard restart.
- `arp 2`: the notes of this sound are chords, and each tone lasts 2 ticks. `arp 1 2 2`: the ticks of each tone, from the first.
- `noise 81 =49b8, one tick in 14, from tick 1`: a hi-hat or another drum that goes through the notes. The other lines are as if it was not there, and only the gate goes on as in `wave`.
- `pitch`: semitones from the note. In a chord, `+0` is the tone that is due, and other values count from its first tone. `=1f04` is the frequency register: in noise, and where notes of different pitch have the same, as in a kick. `=48--`: only its high byte is always the same. `.` is silent, or another pitch in each note. `from any place`: the loop does not start again with each note. No `pitch` line: the note, and nothing else.
- `vib 10 0.2 after 24 rise 24`: a regular vibrato: 10 ticks up and down, 0.2 semitones, from tick 24 on, at its full depth 24 ticks later. `=c` in place of the depth: steps of the frequency register.
- `bend`: how far another vibrato or a small slide goes.
- A note starts when the gate opens. Some players leave it open and restart the voice with the test bit, `09`. The note then starts at the first `09`, and is heard when the `09` ends.
- `width`, `cutoff`: tick by tick if it is the same in all notes, with `+20` for a step. `380..c80 +20`: a sweep between these limits, 20 in each tick, which goes on from note to note; `every 2`: in each second tick; `from 800`: where the first note starts; `from 800 reset`: each note starts there again. The limits are the lowest and highest width that were played, so short notes may not show the real ones. The first tick can have the value of the note before. `180..b70` without a step: only the lowest and the highest width in all notes. No `filter` and no `cutoff` line: it differs from note to note, or the sound is not filtered. The SID has one filter for all voices: the overview says which sounds make the cutoff jump. Width `w` and `1000 - w` sound the same.
- `filter`: what the filter does while the note plays, tick by tick, if it is the same in nearly all notes. Without this line, another voice or a slow sweep moves it.
- `late`: in so many of the notes, the first value of the end lasts a tick longer.
- Several sounds with the same waveform and envelope, but another number of ticks with the gate on, are often one instrument of the composer.
- `S5 ...; as S2, but`: all lines of S2, except the ones shown.
- `S52 ...; as S4, other pitch width`: one of the sounds that together have only a tenth of the notes. It is most like S4, and these lines are not the same. `a.sounds(52)` shows them.

- `loud 7 4 | b 8 6 5*3 0`: what is **heard** of the voice alone, one digit for each tick, in steps of 3 dB. `f` is the loudest tick of the song, so the digits of all voices compare; `0` is silence. `|`: here the gate goes off, and the rest is what still rings. Digits up to the next attack mean that the notes flow into each other, although the gate closes; `0` before it is a pause that you hear. The first one or two ticks can still be the note before. The line is the middle of all notes; a shorter note has less of each part, and the next attack cuts it. `notes differ by 5`: one in ten ticks is that far off, mostly because the filter or a neighbour in the same filter moves.
- `bright 8 7 8*3 | 5*2`: the colour in the same ticks. `0` is 125 Hz, two steps are an octave. Falling digits are a filter that closes.
- A sound is also what the ones around it are not: two sounds with the same notes and `loud` three steps apart are a note and its echo; one step apart is hardly heard.

### Take a sound over

The lines of a sound are the language of a score: write `sound NAME`, and put them below, indented. Then change them: these are examples to learn from.

- `wave`, `adsr`, `wait`, `hr`, `pitch`, `arp`, `width` and `vib` can be copied. Without its `wait sid`, the envelope of a drum has already fallen when the hit comes, and the hit is weak. A gate that closes early, `41*5 40*`, goes into the score as it is.
- `filter low res 8 cutoff 1c0 low+band 012 -4 +0*`: give it a name, `filter thump low res 8 cutoff ...`, and write `filter thump` in the sound. The type can change between the cutoffs. In drums and basses these few ticks are a large part of the sound. A `cutoff` line without it is a sweep that goes on from note to note.
- `loud` and `bright` are results: they are not in a score, but you can see yours in `music.transcribe(t)`.
- `bend`, `late`, `noise`, a `width` without its step, and lists with `...` or `.` only describe: leave them out, and write a `vib` or a `pitch` of your own.
- An end such as `41* 40*3` with `00/00*3` is what each sound has without it: `wave 41*` and `adsr 09/a8` are enough.

| Seen | Is |
|---|---|
| `[A3 C4 E4]` in a sound with `arp 2` | table arpeggio: a chord on one voice |
| one or two ticks of `81`, then a tone | a noise click for a hard attack |
| the same after which the gate closes at once, on notes with different sustain | plucks with echoes: the sustain sets the level |
| `pitch =1f04 =0752 =049c +0*` | a kick, with the bass note after it in the same voice |
| noise and tones in turn | snare or another drum |
| a cutoff that starts high and falls | filter pluck |
| another pitch after the gate is off | a quiet second note in the release, often from the chord |
| pitch that moves at the end of a note | a fall, or a slide into the next note: `C3:10 /D3:2` |

### From a transcript to a score

| Transcript | Score |
|---|---|
| `C5:12`, in ticks | in rows: with `tempo 6` it is `C5:2`. The same `:6` is a short note in one text and a long one in the other |
| lengths of 7 and 8 ticks that take turns, 15 for two | `tempo 8 7` |
| `~D4` a tick beside a row | on the row |
| a pattern that starts or ends inside a bar | cut at the bar line. The end of a note that goes on is `>:1` at the start of the next bar |
| `P4` again and again | a `fig`, or a section that is copied |
| `P4+5` | the same figure with other notes, or a section: `B = A +5` |
| `hit` | a note all the same: take the pitch in the first line of its sound. A figure can have such fixed notes: `@snare Bb3:2` |
| `.` after a note that still rings: digits after `\|` in `loud` | the note with its rest as one length, in a sound that closes the gate early: `wave 41*5 40*`. A `.` in a score cuts the note off, unless the sound has `hr 0` |

### What to look for

Keep all references in view, whole. Do not reduce them to averages such as "25% of the notes are joined": what matters is where in a phrase something happens, and what changes when the phrase comes back.

- **Sounds:** what makes each one work?
- **Voices:** what does each voice do, and when does it change its job? How do the voices leave room for each other, in time and in pitch?
- **Phrases:** how does the voice that leads go from note to note: does it ring on, stop, join or slide, and on which notes? Where does it rest, and what fills the rest?
- **Main idea:** how is it built, how does it come back, and what is changed then?
- **Form:** which patterns come back, and when? How long are the parts, in ticks and then in bars? What announces a new part?
- **Harmony:** read the chords in `[...]` with the bass: how do they move together? Where is tension, and how is it resolved?

The songs belong to their authors: learn from them, but do not publish them or use their melodies.

## 2. Compose

1. **Read all references, whole.** Say in a few lines for each one what repeats, what changes when it returns, and what the voices do against each other. Do not ask the user to choose a passage: a wish for a style, a mood or a length is enough.
2. **Write a new song of the same kind,** from its start to its end, with all voices of a passage together, as they will sound. A rhythm is made by the voices against each other: a melody that is written first, with drums and chords put under it later, loses it.
3. **Read it back** in the language of the references: `music.transcribe(t).export("/tmp/new.txt")`. Read this text next to theirs. How do the voices start their patterns together in `FORM`, what comes again in `SONG`, and how long are the parts, there and in yours? Where yours does something that none of them would do, decide if you want it.
4. **Check** it as described in the next part.

Write the whole score to a file, then load and check it in the same turn. Fix all listed mistakes in one go.

- All melodies, bass lines, drum patterns and chord sequences are new. Make your own sounds, with the tricks that fit this tune.
- If you take over a rhythm, take over what makes it work. A short bass note before the bar line that repeats the old note is a push; the same place with the note of the next chord sounds like a mistake.
- A bar of bass or drums that comes again on other notes is a figure: `fig beat = ...`, then `beat(F2 C3)`. For a chord on one voice, write its tones, `[E4 G4 C5]:8`, and `arp 2` in the sound.
- Keep the hard restart of 3 ticks, the default. `hr 2` leaves a shorter gap between fast notes, and with the default `tick` it is as safe. For a melody that should flow without gaps write the end in that sound: `wave 41* 40` with `adsr 2a/c9* 0f/00`.

## 3. Check

In the same session (without references, start it as in step 1):

```bash
pysess exec tune -t 90 -c 't = music.load("/out/new.tune"); r = t.check(); r'
```

Then change only what is wrong and look at what the change did:

```bash
pysess exec tune -t 30 -c 't2 = t.edit("adsr 2d/58", "adsr 4d/58"); r2 = t2.check(); r2.diff(r)'
```

`t.check(5, 12)` measures only these bars, `every=1` bar by bar instead of in groups of 4. `t.check(chip=8580).diff(r)` prints what is different on the other chip. Compare the results with your plan. Change only what is wrong, one kind of thing at a time, and see in `r2.diff(r)`, for checks of the same bars and `every`, that it did what you wanted. The numbers find faults. They do not say if the music is good. If two changes do not remove a fault, leave it and report it: do not try out settings in a loop, as each check of a whole tune takes about 10 seconds.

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
| `click` | Is this sound meant to have a hard attack? If not, look at its first ticks: another waveform or a pitch jump there is heard on every note |
| `attack` | How loud the start of a note gets, and how fast, compared with the sounds of voice 1: `+6 dB in 10 ms` is louder than those. Average loudness hides short, hard attacks. Many quiet notes with strong starts ruin a soft piece: use a slow attack and close the gate early, `wave 11*4 10*` |
| `almost silent` | Is the note too short for its attack? |
| `C64` | Does it build? Is one part much larger than you expect? Many table rows come from effects written out tick by tick: use a group, `(+0*2 +7*2)*`, steps, `vib` or a sweep |

If you changed more than a few notes, read the transcript of your tune next to the references again. Put a phrase of yours under a phrase of a reference with the same job. What do they do with a note that yours do not? Is a change that you planned, such as an echo or a note that rings, there in `loud`? This is not about the same numbers: it shows what you have not thought of.

Then read the tune again as a listener, bar by bar. What does every phrase do: state the idea, answer it, change it, contrast, close? Rewrite the ones that do nothing. Where a voice has two jobs, does one cut off a note of the other that should ring?

A bright waveform sounds louder than a soft one at the same dB. The default chip is the 6581: check the 8580 as well.

For your own C64 program, export a `.inc`: [music-details.md](./music-details.md#play-a-tune-in-your-own-c64-program).

A tune stops at once at the end of its last bar. To let the last notes fade with their release, write `end fade` at the top.

## 4. Export

```bash
pysess exec tune -t 30 -c 't2.export("/out/new.tune", "/out/new.sid", "/out/new.prg", "/out/new.mp3")'
```

`title My Song` at the top of the tune is the title in the `.sid`, at most 31 characters. `.sid` is for SID players, `.prg` runs on a C64 or in VICE; both need `cl65` (cc65). `.mp3` needs `ffmpeg`; `.wav` needs nothing. Ask the user to listen. `pysess kill tune` ends the session.

**With [BotDepot](https://github.com/tsaarni/botdepot),** show a BotDepot review page instead: it plays the tune and lets the user comment on single notes. Read `contrib/botdepot/README.md` in a checkout of [this project](https://github.com/c64uploader/peek-a-6510). Then:

1. Create the page and link it.
2. The user marks notes and writes what is wrong. Times and voices are in the comments.
3. Find the notes in the score, change them, and check the changed bars.
4. Show a page with both versions, before and after, under a new id.
