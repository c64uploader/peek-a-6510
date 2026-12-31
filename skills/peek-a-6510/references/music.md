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

Then read all the files, in the same turn. Each has 3,000 to 15,000 characters, a few have up to 30,000. Do not print a transcript in the session: pysess cuts long output.

A `.sid` takes about 3 s, one after another. A program recorded in VICE takes about 30 s: record several at the same time, also in this one call:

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
| `a.sounds(1)` | only the sounds of voice 1 |
| `a.notes(512, 1024)` | every note between these ticks, without patterns. `voice=1`: only of this voice |
| `a.export("a.txt", "a.dump", "a.mp3")` | the transcript, the register writes, the sound |
| `music.transcribe(t)` | your own tune, seen the same way |

`transcribe` needs `tick=`, the cycles between two calls of the player, if it asks for that.

### How to read a transcript

All times are in **ticks**, the calls of the player: about 50 in a second, the overview has the exact number. A transcript has only what is in the register writes. Tempo, rows and bars are not there, so it does not guess them. Estimate them yourself from the usual lengths, and remember that this is your guess. If most notes last 6, 12 and 24 ticks, write `tempo 6` with notes of 1, 2 and 4 rows, or `tempo 3` with 2, 4 and 8. Lengths such as 20, 21, 42 and 125 are a tempo that is not a whole number: a row of 5.2 ticks.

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
| `>E3`, `/E3` | a new pitch without an attack: at once, or as a slide that ends there. In a score: `~E3`, `//E3` |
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

- `81 41* 40*2`: one tick `81`, two ticks `40` at the end, and `41` in all ticks between them. The value with only a star lasts until the rest fits the length of the note. A note that is too short for all of it has the whole end, and only the first ticks of the start. `(+0 +4 +7)*` goes round until then, `(a b)x3` comes three times. `...` leaves out the middle.
- `wave`: `1x` triangle, `2x` saw, `4x` pulse, `8x` noise, `3x`, `5x` and more are mixtures. With an odd second digit the gate is on; with an even one the sound fades with its release. `x2`, `x3` are sync and `x4`, `x5` ring modulation with the voice before (voice 1 uses voice 3). `08` and `09` are silent.
- `adsr`: `09/80` is `adsr 09 80` in a score. `00/00*2` at the end is a hard restart: `hr 2`.
- `pitch`: semitones from the note. `=1f04` is the frequency register: in noise, and where notes of different pitch have the same, as in a kick. `=48--`: only its high byte is always the same. `.` is silent, or another pitch in each note. `from any place`: the loop does not start again with each note. No `pitch` line: the note, and nothing else.
- `bend`: how far a vibrato or a small slide goes.
- A note starts when the gate opens. Some players leave it open and restart the voice with the test bit, `09`. The note then starts at the first `09`, and is heard when the `09` ends.
- `width`, `cutoff`: tick by tick if it is the same in all notes, with `+20` for a step. If not, the lowest and highest value and the usual step in a tick: it often runs on from note to note. The first tick can have the value of the note before. Width `w` and `1000 - w` sound the same.
- `late`: in so many of the notes, the first value of the end lasts a tick longer.
- Several sounds with the same waveform and envelope, but another number of ticks with the gate on, are often one instrument.
- `S5 ...; as S2, but`: all lines of S2, except the ones shown.

### Common sounds

| Seen | Is | Write |
|---|---|---|
| `+0 +4 +7` again and again | table arpeggio: a chord on one voice | `pitch loop +0:2 +4:2 +7:2` |
| a small swing up and down after a while | late vibrato | `vib 10 .3 after 20` |
| one or two ticks of `81`, then a tone | a noise click for a hard attack | `wave 81 41 pitch =2000 +0` |
| the same after which the gate closes at once, on notes with different sustain | plucks with echoes: the sustain sets the level | `ins pl pulse 800 wave 81 41:5 40 adsr 00 d9`, `ins echo = pl adsr 00 69` |
| `=1f04 =0752 =049c +0` at the start | a kick, with the bass note after it in the same voice | `ins kick pulse 800 wave 81 41:3 21 adsr 09 a8 pitch =1f04 =0752 =049c +0` |
| noise and tones in turn | snare or another drum | `wave` and `pitch` tables |
| a cutoff that starts high and falls | filter pluck | a `filter` in the instrument |
| another pitch after the gate is off | a quiet second note in the release, often from the chord | `pitch +0:6 -9`, with `gateoff 6` |
| pitch that moves at the end of a note | a fall, or a slide into the next note | `//C3:4` |

### What to look for

- **Sounds:** what makes each one work?
- **Voices:** what does each voice do, and when does it change its job? How do the voices leave room for each other, in time and in pitch?
- **Main idea:** how is it built, how does it come back, and what is changed then?
- **Form:** which patterns come back, and when? How long are the parts, in ticks and then in bars? What announces a new part?
- **Harmony:** how do bass and chords move together? Where is tension, and how is it resolved?

The songs belong to their authors: learn from them, but do not publish them or use their melodies.

## 2. Compose

1. **Plan** in a few lines: answer the same questions for your own tune, the sections with their mood, the quietest and the fullest place.
2. **Write** the whole score to a file, then load and check it in the same turn. Fix all listed mistakes in one go.

- All melodies, bass lines, drum patterns and chord sequences are new. Make your own instruments, with the tricks that fit this tune.
- If you take over a rhythm, take over what makes it work. A short bass note before the bar line that repeats the old note is a push; the same place with the note of the next chord sounds like a mistake.
- A melody mostly goes from note to note. Give every bend and slide a reason, and leave rests to breathe.
- A table arpeggio needs an instrument for each chord shape, and the note is its lowest tone: `+0 +4 +7` on C is C major, `+0 +3 +8` on E is C major too, `+0 +5 +9` on G as well. Work out the tones of each chord before you write it.
- Keep `hr 3`, the default. `hr 2` leaves a shorter gap between fast notes, and with the default `tick` it is as safe. For a melody that should flow without gaps use `hr 1 0f 00` in that instrument.

## 3. Check

In the same session (without references, start it as in step 1):

```bash
pysess exec tune -t 90 -c 't = music.load("/out/new.tune"); r = t.check(); r'
```

Then change only what is wrong and look at what the change did:

```bash
pysess exec tune -t 30 -c 't2 = t.edit("adsr 2d 58", "adsr 4d 58"); r2 = t2.check(); r2.diff(r)'
```

`t.check(5, 12)` measures only these bars, `every=1` bar by bar instead of in groups of 4. `t.check(chip=8580).diff(r)` prints what is different on the other chip. Compare the results with your plan. Change only what is wrong, one kind of thing at a time, and see in `r2.diff(r)`, for checks of the same bars and `every`, that it did what you wanted. The numbers find faults. They do not say if the music is good. If two changes do not remove a fault, leave it and report it: do not try out settings in a loop, as each check of a whole tune takes about 10 seconds.

| Call | For |
|---|---|
| `t.edit(old, new, ...)` | a new tune. Each `old` must be in the score exactly once |
| `t.show("A", "lead")` | the lines of these sections, instruments, filters or chords, instead of the whole file |
| `t.size` | the size on a C64 |
| `t.export("/tmp/part.wav", first=5, last=12)` | only these bars |
| `music.parse(text)` | a tune from a string, so that Python can write bars or try variants |
| `[n for n in t.notes if n.voice == 0 and n.pitch > 84]` | data for your own checks; `t.bars` too |

| Look at | Ask |
|---|---|
| `dB` of each voice | Is the voice that leads in front? Does the background stay there? Is the fullest place the one in the plan? |
| `hard to hear` | A voice more than 12 dB below the mix while it plays. Often a filter removes it: a band-pass or high-pass on a bass, a low cutoff on a high voice. Change the filter, the waveform or the sustain |
| `late` | Notes that stay silent for more than 12 ms at their start, because the envelope of the SID waits. The fault is in the note before: give its instrument `hr 2` or `hr 3` |
| `semitone clashes` | The longest first, with the notes of table arpeggios; `r.clashes` has all. Wanted, such as B over a C chord, a passing note, or a mistake? |
| `click` | Is this instrument meant to have a hard attack? If not, look at its first ticks: another waveform or a pitch jump there is heard on every note |
| `attack` | How loud the start of a note gets, and how fast, compared with the instruments of voice 1: `+6 dB in 10 ms` is louder than those. Average loudness hides short, hard attacks. Many quiet notes with strong starts ruin a soft piece: use a slow attack with `gateoff` |
| `almost silent` | Is the note too short for its attack? |
| `C64` | Does it build? Is one part much larger than you expect? Many table rows come from effects written out tick by tick: use `loop`, a ramp, `vib` or a sweep |

Then read the tune again as a listener, bar by bar. What does every phrase do: state the idea, answer it, change it, contrast, close? Rewrite the ones that do nothing. Where a voice has two jobs, does one cut off a note of the other that should ring?

A bright waveform sounds louder than a soft one at the same dB. The default chip is the 6581: check the 8580 as well.

For your own C64 program, export a `.inc`: [music-details.md](./music-details.md#play-a-tune-in-your-own-c64-program).

A tune stops at once at the end of its last bar. To let the last notes fade with their release, write `end fade` at the top.

## 4. Export

```bash
pysess exec tune -t 30 -c 't2.export("/out/new.tune", "/out/new.sid", "/out/new.prg", "/out/new.mp3")'
```

The first comment line of the tune is the title in the `.sid`, at most 31 characters. `.sid` is for SID players, `.prg` runs on a C64 or in VICE; both need `cl65` (cc65). `.mp3` needs `ffmpeg`; `.wav` needs nothing. Ask the user to listen.

**With [BotDepot](https://github.com/tsaarni/botdepot),** show a BotDepot review page instead: it plays the tune and lets the user comment on single notes. Read `contrib/botdepot/README.md` in a checkout of [this project](https://github.com/c64uploader/peek-a-6510). Then:

1. Create the page and link it.
2. The user marks notes and writes what is wrong. Times and voices are in the comments.
3. Find the notes in the score, change them, and check the changed bars.
4. Show a page with both versions, before and after, under a new id.
