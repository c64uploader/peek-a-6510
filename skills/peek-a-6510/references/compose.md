# Compose a SID Tune, with Songs as References

The user names one or more songs and asks for a new tune. You read what these songs write to the SID chip, find out how they make their sounds and why the music works, and write a new tune as text. The language is in [tune.md](./tune.md): read it before step 3.

```
.sid ---- run_sid --+
program - VICE -----+--> .sidlog --> views --> notes.md --> new.tune --> .sid .prg .mp3
.tune --- save -----+                (read)    (write)      (write)       page to comment on
```

Without references, start at step 3.

## 1. Songs to files

```bash
pysess new -n tune -t 90 <<'EOP'
pysess.import_file("<skill-dir>/scripts/peek6510")
from peek6510 import review, sound, tune, views
sound.run_sid("/music/a.sid", seconds=180).save("/tmp/refs/a.sidlog")      # song=2 for another one
sound.run_sid("/music/b.sid", seconds=180).save("/tmp/refs/b.sidlog")
views.write(["/tmp/refs/a.sidlog", "/tmp/refs/b.sidlog"], "/tmp/refs")
EOP
```

If the user names a folder, put `refs` there. The folder of the logs must exist. If `run_sid` raises `UnsupportedSid`, or the music is part of a program, demo or game, record it with `Vice.launch(sound="x.sidlog")`: [sound.md](./sound.md). In a game, record a part without sound effects.

`write` prints the overviews and makes a folder for each song:

| File | Shows | Read |
|---|---|---|
| `overview.txt` | length, tempo, waveforms of each voice, volume and cutoff bar by bar | all |
| `sounds.txt` | notes that start alike are one sound, `S1`, `S2` and so on. A long note of each sound, tick by tick, and how other notes differ | all |
| `music.txt` | the notes of each voice by bar, as `row:note/sound`. `= bar 5 +2` is bar 5, two semitones higher | all |
| `notes.txt` | one line for each note: length, ticks with the gate on, waveforms, pitch | only some bars. It is long: `grep -E '^(9\|10)\.' notes.txt` gives bars 9 and 10 |

In Python, `s = views.load("a.sidlog")` has the same: `s.sounds(1)` for voice 1, `s.notes(9, 10)`. For a waltz use `views.load(path, bar=24)`, then `s.save("/tmp/refs/a")` writes the files again. Pass `tick=`, the cycles between two calls of the player, if `load` asks for it, or if a VICE recording shows an odd tempo. Bars count from the first note, so a pickup moves the bar lines. The numbers of the sounds belong to one log only.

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
| `=1f04 =0752 =049c +0` at the start | a kick, with the bass note after it in the same voice | `pitch =1f04 =0752 =049c +0` |
| noise and tones in turn | snare or another drum | `wave` and `pitch` tables |
| a cutoff that starts high and falls | filter pluck | a `filter` in the instrument |
| another pitch after the gate is off | a quiet second note in the release, often from the chord | `pitch +0:6 -9`, with `gateoff 6` |
| pitch that moves at the end of a note | a fall, or a slide into the next note | `//C3:4` |

## 2. Study

Write `notes.md` next to the views, at most about 80 lines for all songs, with bar numbers. Next time, read this file first.

- **Sounds:** for each important sound one line that says what makes it work.
- **Voices:** what does each voice do, and when does it change its job? How do the voices leave room for each other, in time and in pitch?
- **Main idea:** how is it built, how does it come back, and what is changed then?
- **Form:** what happens every 1, 2, 4 and 8 bars? What announces a new part?
- **Harmony:** how do bass and chords move together? Where is tension, and how is it resolved?
- What would be lost if you took it away?

The songs belong to their authors: learn from them, but do not publish them or use their melodies.

## 3. Write

1. **Plan** in a few lines: answer the questions of step 2 for your own tune, the sections with their mood, the quietest and the fullest place.
2. **Write** the whole tune, then `load` it. Fix all listed mistakes in one go.

- All melodies, bass lines, drum patterns and chord sequences are new. Make your own instruments, with the tricks that fit this tune.
- If you take over a rhythm, take over what makes it work. A short bass note before the bar line that repeats the old note is a push; the same place with the note of the next chord sounds like a mistake.
- A melody mostly goes from note to note. Give every bend and slide a reason, and leave rests to breathe.
- A table arpeggio needs an instrument for each chord shape, and the note is its lowest tone: `+0 +4 +7` on C is C major, `+0 +3 +8` on E is C major too, `+0 +5 +9` on G as well. Work out the tones of each chord before you write it.
- Keep `hr 3`, the default. For a melody that should flow without gaps use `hr 1 0f 00` in that instrument.

## 4. Check and improve

```bash
pysess exec tune -t 30 -c 't = tune.load("/tmp/new.tune"); r = review.review(t); r'
```

`review.review(t, 5, 12)` measures only these bars, `every=1` bar by bar instead of in groups of 4, and `chip=8580` with the other chip. Compare the review with your plan. Change only what is wrong, one kind of thing at a time, and see in `r2.diff(r)`, for reviews with the same bars and `every`, that it did what you wanted. The numbers find faults. They do not say if the music is good.

| Look at | Ask |
|---|---|
| `dB` of each voice | Is the voice that leads in front? Does the background stay there? Is the fullest place the one in the plan? |
| `hard to hear` | A voice more than 12 dB below the mix while it plays. Often a filter removes it: a band-pass or high-pass on a bass, a low cutoff on a high voice. Change the filter, the waveform or the sustain |
| `late` | Notes heard later than others of the instrument. A few ms after a rest are normal with a slow attack. In a phrase, use `hr 3`: the envelope of the SID can start up to 33 ms late after a shorter hard restart |
| `semitone clashes` | The longest first, with the notes of table arpeggios; `r.clashes` has all. Wanted, such as B over a C chord, a passing note, or a mistake? |
| `click` | Is this instrument meant to have a hard attack? If not, look at its first ticks: another waveform or a pitch jump there is heard on every note |
| `attack` | Average loudness hides short, hard attacks. Many quiet notes with strong starts ruin a soft piece: use a slow attack with `gateoff` |
| `almost silent` | Is the note too short for its attack? |
| `C64` | Does it build? Is one part much larger than you expect? Many table rows come from effects written out tick by tick: use `loop`, a ramp, `vib` or a sweep |

Then read the tune again as a listener, bar by bar. What does every phrase do: state the idea, answer it, change it, contrast, close? Rewrite the ones that do nothing. Where a voice has two jobs, does one cut off a note of the other that should ring?

A bright waveform sounds louder than a soft one at the same dB. The default chip is the 6581: check the 8580 as well.

## 5. Give it to the user

```python
t.save("/out/new.sid"); t.save("/out/new.prg"); t.save("/out/new.mp3")
```

The first comment line of the tune is the title in the `.sid`, at most 31 characters. `.sid` is for SID players, `.prg` runs on a C64 or in VICE; both need `cl65` (cc65). `.mp3` needs `ffmpeg`; `.wav` needs nothing. Ask the user to listen.

**With [BotDepot](https://github.com/tsaarni/botdepot),** show a page instead that plays the tune and lets the user comment on single notes. Read `contrib/botdepot/README.md` in a checkout of [this project](https://github.com/c64uploader/peek-a-6510). Then:

1. Create the page and link it.
2. The user marks notes and writes what is wrong. Times and voices are in the comments.
3. Find the notes in the text, change them, and review the changed bars.
4. Show a page with both versions, before and after, under a new id.
