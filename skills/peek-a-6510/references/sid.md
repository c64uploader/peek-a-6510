# SID: Sound Design, Composing, Checking

You cannot hear the result. Build from the recipes below, verify with numbers (section 5), then ask the user how it sounds. Working player: [player.inc](../assets/examples/peek-a-border/player.inc), song data in [tune.inc](../assets/examples/peek-a-border/tune.inc). Analog-style synth at 200 Hz (4 ticks per PAL frame): [synth.inc](../assets/examples/peek-a-sid/synth.inc), sounds and scenes in [song_clockwork.inc](../assets/examples/peek-a-sid/song_clockwork.inc). Sources: [sources.md](./sources.md).

## 1. Facts

- Pitch: `reg = Hz * 2^24 / 985248` (PAL; NTSC `1022727`). `$D401` alone = 15 Hz per step. Generate note tables, never type them.
- Registers are write-only for the program: keep shadows (waveform, chord, filter position) in zero page.
- Control: `$11` triangle, `$21` saw, `$41` pulse, `$81` noise, each with gate; bit 0 clear = release. `$08` = test bit. Pulse needs a width: 12 bits, `$800` = square, `$000` = silent.
- ADSR times in ms, value `0..F`. Attack: `2 8 16 24 38 56 68 80 100 250 500 800 1000 3000 5000 8000`. Decay and release are 3x longer. One PAL frame is 20 ms.
- Tempo: `BPM = 752 / frames_per_row` (4 rows per beat): 5 = 150, 6 = 125, 7 = 107. Length: `rows * frames_per_row * 19656 / 985248` s.
- `$D417` = resonance << 4 | voice bits; `$D418` = `$10` low-pass | volume. There is **one** filter for all voices: give it to one instrument.

## 2. Start every note with a hard restart

The envelope counter can otherwise start a note late, at random: weak, uneven drums.

| Frame | Write |
|---|---|
| -2 | waveform **without gate**, `AD = $00`, `SR = $00` |
| 0 | control `$09` (gate + test) **first**, then the final `AD`/`SR`, frequency |
| 1 | waveform with gate |

- Both details matter. Notes that started a frame or more late, of 121 (attack 0, two frames of restart, VICE 8580 / 6581):

  | | `AD/SR`, then gate | gate, then `AD/SR` |
  |---|---|---|
  | `AD = $0F` at frame -2 (the common recipe) | 89 / 76 | 10 / 6 |
  | `AD = $00` at frame -2 | 76 / 88 | **0 / 0** |

  Registers look perfect in all four cases; only the envelope shows it (section 5).
- Keep the old waveform at frame -2. Changing it (saw to pulse) makes an audible blip.
- Look one row ahead to know if a note follows. Run per-frame effects *before* the note code, or they overwrite `$09`.
- Spread the voices over the frames of a row (start 1, 2, 3, then restart 1, 2) to keep the worst frame short.

## 3. Instruments (one table step per frame)

| Sound | Recipe |
|---|---|
| Kick | `ADSR 00F7`, unfiltered. Control `81 41 41 11 11 11 11 11 10 10`, `$D401` `48 20 15 0F 0C 09 07 05 04 04` |
| Snare | `ADSR 00F8`. Control `81 41 41 81 81 81 80 80 80 80 80`, pitch `60 1A 13 48 54 60 60 68 68 70 70`. Stay on `$80` until the next note: another waveform turns the tail into a tone |
| Hi-hat | Borrow the chord voice for 2 frames: control `81 81`, pitch `D0 F0`, ADSR untouched. The chord rings on |
| Chord | Arpeggio: a new chord note **every frame**, `$41`, `ADSR 0A69`, slow pulse width sweep `$200..$820`. Keep the notes above middle C, below it they turn to mud |
| Bass | Saw `$21`, `ADSR 09C5`, `$D417 = $F1`, cutoff falls on every note (section 4) plus a slow sweep |
| Lead | Pulse `$41`, `ADSR 3A79`, vibrato (6 Hz, about 7 cents each way) only after 16 frames |

More tricks:

- **Swell:** raising sustain on a held note does not make it louder. Use a slow attack with release `F`: gate off holds the level, gate on without a restart climbs on from there. Measured envelope: 61, held 60, 116, held 113, 169.
- **Unison:** a fixed detune is wide in the bass and vanishes higher up. Add `k * frequency / 1024` instead: 1.7 cents per `k` at every pitch; `k` = 8..12 is a wide analog unison.
- **Glides** that add `distance >> n` at `f` Hz are exponential, with a time constant of about `2^n / f` seconds. Shift 7 at 200 Hz: 0.64 s, 95% done after 1.9 s. For a slower sweep give it several targets.
- **Player cost:** the peak is the frame that starts the notes. Read and prepare events in the frames before; a voice in its gate + test frame is silent, so skip its pitch and pulse width until the waveform starts.

## 4. Filter: chips differ

Half-power frequency (Hz) of noise through the low-pass, by `$D416`:

| `$D416` | 00 | 10 | 20 | 30 | 40 | 50 | 60 | 78 |
|---|---|---|---|---|---|---|---|---|
| VICE 6581 (default) | 234 | 234 | 281 | 562 | 796 | 1265 | 1828 | 2625 |
| VICE 8580 | 257 | 632 | 1031 | 1289 | 1476 | 1804 | 2039 | 2531 |
| C64 Ultimate, "8580 Lo" | 46 | 445 | 843 | 1031 | 1289 | 1500 | 1593 | 1851 |

- A 6581 does nothing below `$20`; an 8580 is still open there. One envelope that sweeps on all three: `70 70 60 52 45 39 2F 26 1F 19 14 10 0D 0A 08 06`.
- The envelope must fit the note: at 7 frames per row a 2-row note has 12 audible frames.
- Do not detect the chip to choose a filter table: the known trick reads oscillator 3, and an emulated SID can combine 6581 waveforms with an 8580 filter.
- On the C64 Ultimate check `c64ctl config get "UltiSID Configuration"`: filter curve and resonance change the sound. Ask before changing them.

**All 11 bits.** Cutoff = `$D416 << 3 | $D415 & 7`. A slow sweep through `$D416` alone moves in audible steps: keep a 16-bit value and write both. Measured band-pass peak at full resonance (VICE 8580): about 9 Hz per 11-bit step. The VICE 6581 stays at 340 to 460 Hz below about 130. Other emulators measure 20 to 40% lower: see [sid-offline.md](./sid-offline.md) section 4 before relying on exact cutoffs, such as the vowels below.

**Vowel choir** (three voices, one singer; `synth.inc`, `INST_FORMANT` in the song). A vowel is two resonances:

- Voice 3 is the sung pitch: a quiet triangle, or a pulse + triangle shimmer. It is also the sync source of voice 1.
- Voice 1, `$13` triangle + sync: its own frequency is the *second* formant, so it stays put while the melody moves.
- Voice 2, a saw through the band-pass with full resonance: the cutoff is the *first* formant.
- First / second formant in Hz for the 8580: A 600/1050, E 400/1660, I 250/1760, O 400/740, U 350/590. Glide between vowels. On a 6581 I and U move up to its 340 Hz floor.

**Filter FM** (`enable_filter_fm`): a CIA2 timer NMI every 160 cycles (6.2 kHz) writes `table[$D41B] + base` to `$D416`, with voice 3 as a muted triangle (`$D418` bit 7). The result is bell-like and metallic.

- It takes about a third of the CPU, and the music player runs slower under it. Blank the screen (`$D011 = $0B`), or bad lines make the timing jitter.
- Use held notes, a still filter and high resonance. A plucked filter envelope hides the effect.
- To stop: `$7F` to `$DD0D`, stop the timer, read `$DD0D`, and only then restore the screen and the vector. Leave the NMI vector on an `RTI`: RESTORE uses it too.

## 5. Check without hearing

Many variants, statistics, a whole song as a note table, or balance per bar: [sid-offline.md](./sid-offline.md).

**Notes, waveforms, envelopes** (warp, headless). One line per frame; compare with the score and tables (note names mean nothing for noise):

```python
import math
def note(f):
    k = round(12 * math.log2(f * 985248 / 2**24 / 440)) + 69 if f > 200 else 0
    return "C C# D D# E F F# G G# A A# B".split()[k % 12] + str(k // 12 - 1)
def sid_row(v, s):
    r = v.mem(0xD400, 25, bank="io")
    return " | ".join(f"{note(r[i] | r[i+1] << 8)} {r[i+4]:02x} {r[i+5]:02x}{r[i+6]:02x}" for i in (0, 7, 14)) + f" | cut {r[22]:02x} {r[23]:02x}"
print(*v.collect("vblank_done", sid_row, count=60, timeout=20), sep="\n")
```

**Envelope:** late notes show only in `ENV3` (`$D41C`, voice 3). Let the *program* copy it to a zero-page byte each frame: a monitor read returned 0. Launch with `warp=False, sound="/tmp/x.wav"`: with the default `launch()` it stayed constant. Compare many notes: the fault is random.

**Sound:** record both chips, and solo a voice to see its filter or drum envelope:

```python
def record(prg, lbl, wav, chip=0, mute=(), seconds=8):  # chip 0 = 6581, 1 = 8580; mute voices 0..2
    v = vd.Vice.launch(warp=False, sound=wav, extra_args=("-sidmodel", str(chip)))
    try:
        v.load_symbols(lbl); v.autostart(prg); v.until("start", timeout=30)
        for n in mute:  # sta $D404+7n -> $E404+7n (RAM under ROM): same cycles and flags
            for a in v.find([0x8D, 0x04 + 7 * n, 0xD4], 0x0801, 0xCFFF): v.poke(a + 2, 0xE4)
        v.run(seconds)
    finally:
        v.quit()  # completes the WAV
record("/tmp/p.prg", "/tmp/p.lbl", "/tmp/bass.wav", mute=(1, 2))
```

```bash
# "dB:Hz" (level : spectral centroid) for every frame; -ss = seconds into the music (the WAV has no boot)
ffmpeg -v error -ss 4 -t 1.2 -i /tmp/bass.wav -af "asetnsamples=960,aspectralstats=measure=centroid,astats=metadata=1:reset=1:measure_perchannel=RMS_level:measure_overall=none,ametadata=print:file=-" -f null - |
  awk -F= '/centroid/{c=$2} /RMS/{printf "%d:%d ",$2,c}'
ffmpeg -hide_banner -i /tmp/bass.wav -af volumedetect -f null - 2>&1 | grep _volume:   # max near 0 dB = clipping
ffmpeg -v error -y -ss 4 -i /tmp/bass.wav -lavfi "showspectrumpic=s=900x300:legend=0:scale=log:fscale=log:start=30:stop=12000" /tmp/bass.png
```

| Look for | Meaning |
|---|---|
| Hz falls within each bass note | the filter sweep is audible; flat = cutoff too high or too low for this chip |
| Level jump at the end of a note | waveform changed in the hard restart |
| Kick falls from about 5000 to 600, snare tail stays at several kHz | drums have the right shape (the centroid includes harmonics: the kick tone itself reaches 70 Hz) |
| Short level dip before each note | hard restart works |

## 6. Composing for 3 voices

- Voice 1 kick + bass (the bass plays between kicks), voice 2 chords + snare + hat, voice 3 lead. The snare then never cuts the bass.
- Patterns are bytes per row; bars pick pattern, bass root and chord. 16 bars with 3 patterns (groove, fill, calm part) and an 8-bar chord loop already sound like a song: `Am F C G Am Em F G`.
- Use chord inversions that move each arpeggio note as little as possible: `A C E`, `A C F`, `G C E`, `G B D`, `G B E`.
- Lead: chord notes on strong beats, steps between them, long notes and rests at phrase ends.
- Swap one instrument at a time, so the user can say which one is wrong.
- **Visuals:** follow the chords with slow fades, one color step at a time. Color jumps on every drum hit look like glitches.
