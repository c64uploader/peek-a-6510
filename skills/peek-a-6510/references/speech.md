# Make the SID Speak and Sing

Any English text, spoken or sung. Speech alone needs only this guide. For a song, read [music-compose.md](./music-compose.md) too.

```bash
pysess new -n speech -t 90 <<'EOT'
pysess.import_file("<skill-dir>/scripts/peek6510")
from peek6510 import speech
s = speech.Song("<TITLE>", bar=<BAR>)
s.say("<SENTENCE>. <SENTENCE>?")                       # . , ! ? make a pause
s.sounds("sound <BASS> wave <WAVE>* adsr <AD>/<SR>")   # sounds of the band, in the score language
s.sing("<WORDS OF ONE LINE>", "<NOTE>:<ROWS> <NOTE>:<ROWS> .:<ROWS>", third=["<BAR 1>", "<BAR 2>"])
s.play(v1=["<BAR 1>", "<BAR 2>"], v2=[], v3=[])        # the band without words: all voices and filters
s.save("new.tune", "new.mp3", "new.sid", "new.prg")    # those that you need; prints the length
EOT
```

Write a longer song as a Python file, and run it again after each change: `pysess exec speech -t 90 song.py`.

- **Notes:** one for each syllable. `~<NOTE>:<ROWS>` goes on with the same vowel, `.` is a rest. Words are clear from G3 to G4, and blur above. If the numbers differ, the error lists the syllables.
- **Voices:** words take voices 1 and 2 and the filter. The band has only voice 3, and S T K P F H interrupt it: `third` has its bars for the whole line, and a line fills up its last bar with a rest. Speech has no band. Put lead and chords between the lines.
- **Options:** `say(note="A2", slow=1.0, pause=12)`, `sing(tempo=8, up=0, vibrato=.2)`, with `up` in semitones, `play(tempo=8, loud=15)`.
- **A word that is not in the dictionary,** or sounds wrong: `Song(words={"<word>": "<PHONEMES>"})`, with the phonemes of the CMU dictionary (ARPAbet). The stress matters more than a single phoneme: 1 is stressed, 0 is not.
- Only `s.save` can write the `.sid` and `.prg`: songs with words are too large for the export of `peek6510.music`. They are for PAL and the 8580. The first use downloads the dictionary.

## Keep the singing in time

- **Words first, for the rhythm:** give the lines of a verse the same number of syllables, with the stress in the same places. Then one rhythm of notes fits all of them, and the tune can repeat.
- **Stressed syllables on the beats,** weak ones between, with the longer notes on the stressed ones. The library sings the consonants before a vowel at the end of the note before, so the vowel is on its row.
- **The band goes on** in the same pattern with and without words. Drums on the beats are safe there. A bass note can start as a kick, so that both share voice 3 without a hole. A note that a consonant cuts off is not struck again.
- **Start a line with a rest** or an upbeat if its first word begins with S T K P F H: otherwise the first drum is lost. Sing verse and chorus as one line if nothing is between them. The first lead note after words needs an attack of 2 or more (`adsr 2x/..`), or the SID can start it 33 ms late.
- **Look at it,** since you cannot hear it:

```bash
pysess exec speech -c 's.timing("SING1")'
```

Each bar has its syllables with their rows, `0 MY, 2 robot, ...`, stressed ones in capitals, and the band notes that are lost. Move stressed syllables that are off the beat, if you did not mean it, and consonants or drums that collide.

## Tune the words

You cannot hear the words, and you know the text. Let speech recognisers listen that do not know it:

```bash
pysess exec speech -t 600 -c 'speech.listen("new.tune")'           # what was heard, and the words that were missed
pysess exec speech -t 60 -c 'speech.listen("new.tune", "SING2")'   # only this line
```

This needs a Mac with Apple silicon and `uv`; the first time it downloads 2 GB. Without it, ask the user which words are not clear. Leave out the check of music-compose.md: it lists the SID sounds of each word.

If a line is not understood, try in this order, and listen only to that line again:

1. Another word with the same meaning. Weak are P and K at the end, H, TH, and names.
2. More time: a longer note for the word or a rest before it; `slow=1.2` for speech.
3. Rests in the band under it: there voice 3 helps the word.
4. Other phonemes for the word, with `words=`.

Look first at the words that carry the meaning or the joke. Stop when they are understood: the score moves a little with the words around a line, so the last percent is luck. Then ask the user to listen. The recognisers do not judge beauty.
