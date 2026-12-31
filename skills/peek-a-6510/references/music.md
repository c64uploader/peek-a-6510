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
| `.txt` | the transcript as text: overview, sounds and notes |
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

Then read all the files, in the same turn. Each has an overview, the sounds and the music, 5,000 to 20,000 characters. Do not print a transcript in the session: pysess cuts long output.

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
| `a` | the overview: length, tempo, waveforms of each voice, volume and cutoff bar by bar |
| `a.sounds(1)`, `a.music(1)` | only voice 1. Notes that start alike are one sound: `S1`, `S2` |
| `a.notes(9, 10)` | every note of bars 9 and 10: length, ticks with the gate on, waveforms, pitch |
| `a.export("a.txt", "a.dump", "a.mp3")` | the transcript, the register writes, the sound |
| `music.transcribe(t)` | your own tune, seen the same way |

`transcribe` needs `bar=24` for a waltz, and `tick=`, the cycles between two calls of the player, if it asks for that or a recording shows an odd tempo. Bars count from the first note, so a pickup moves the bar lines. The bars after a change of tempo are an estimate: rows can count double or half.

The music is written as in a [score](./music-score.md), with the sounds as instruments: `:4 @S1 C2 G2 @S2 C3:8` is a C2 and a G2 of 4 rows with sound S1, then a C3 of 8 rows with S2. `>` holds the note before, `.` is a rest. The length lasts until the next note or until the gate is off. `tempo 5` stands before the first bar that has this tempo: 5 ticks per row. `17-24: = bars 9-16` is a part that comes again, `x3` three times, `+2` two semitones higher.

### Notation

- `41*77` is the same value for 77 ticks. `(+0*4 +7*4)x10` is a part that comes 10 times. `...` leaves out the middle.
- `wave`: `1x` triangle, `2x` saw, `4x` pulse, `8x` noise, `3x`, `5x` and more are mixtures. With an odd second digit the gate is on; with an even one the sound fades with its release. `x2`, `x3` are sync and `x4`, `x5` ring modulation with the voice before (voice 1 uses voice 3). `08` and `09` are silent.
- `pitch`: semitones from the note. `=1f04` is a frequency register: in noise, and where notes of different pitch have the same frequency, as in a kick. `.` is a silent tick.
- `width` shows steps: `(+30*4 +0)x9` is a steady sweep. Width `w` and `1000 - w` sound the same, so a width that runs over the top and starts again is a sweep that turns back.
- The first tick of `width`, `cutoff` and sometimes `pitch` still has the value of the note before.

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
- **Form:** what happens every 1, 2, 4 and 8 bars? What announces a new part?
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
