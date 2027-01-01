# SID Offline: Record Once, Render Many Variants

A SID only sees register writes. [peek6510.sound](../scripts/peek6510/sound.py) works on that list of `(cycle, register, value)`, a **SID dump**. In a file, `.dump`, it is the text that the `dump` sound driver of VICE writes: cycles since the last write, register, value. The tool siddump prints another format, with a line for each frame.

1. **Get** it: `run_sid` runs a `.sid` file directly, 50x real time or more. For any other program, record it in VICE, about 6x real time in warp.
2. **Edit** it: solo a voice, scale the filter, or leave it.
3. **Render** it with a software SID in seconds, without running the program again.

**Confirm your own music in VICE**, then ask the user how it sounds.

## 1. Use

### Analyze a `.sid` file: no VICE

```python
from peek6510 import sound
run = sound.run_sid("/path/tune.sid", seconds=30)        # song=2 for another; they count from 1
run                                               # title, song 1 of 19, tick, PAL, chip
print(sound.note_table(run.dump, 2 * run.tick, clock=run.clock))   # here: 2 play calls per step
x = sound.render(run.dump, chip=run.chip or 8580, clock=run.clock)
max(run.play_cycles), run.memory[0x8000:0x8010]   # CPU load; song data after the run
```

30 s is enough for tempo, instruments and the first theme. `c64ctl run --song` counts from 0.

`UnsupportedSid` says why a tune needs VICE: RSID, own interrupts, two SIDs, undocumented opcodes, ROM calls, or reads of the raster line, timers or `$D41B`. There are no ROMs: a player that reads ROM *data* gets zeros without an error. `play_cycles` leaves out the cycles that the VIC-II steals.

To learn from a song, or to export any music as `.dump`, `.wav` or `.mp3`: `music.transcribe` in [music-transcribe.md](./music-transcribe.md).

### Record any program in VICE

```bash
pysess new -n snd -t 90 <<'EOF'
pysess.import_file("<skill-dir>/scripts/peek6510")
from peek6510 import sound, vice
import numpy as np                             # after sound, which installs it
v = vice.Vice.launch(sound="/tmp/p.dump")        # .dump = the list, .wav = real-time sound
v.load_symbols("/tmp/p.lbl"); v.autostart("/tmp/p.prg")
v.until("start", timeout=30); a = v.cycle()
v.run(2); b = v.cycle()                        # 2 s in warp = 10 s or more of music
v.quit()                                       # completes the file
dump = sound.read_dump("/tmp/p.dump", a, b)
x = sound.render(dump, chip=8580)                 # samples -1..1 at 48 kHz
sound.write_wav("/tmp/p.wav", x)
sound.level(x), sound.bands(x), sound.level(sound.render(sound.solo(dump, {2})))
EOF
```

| Call | For |
|---|---|
| `run_sid(path, song, seconds)` | a `.sid` file: `.dump`, `.tick`, `.clock`, `.chip`, `.memory`, `.play_cycles` |
| `read_dump(path, start, end)` | a part between two `v.cycle()` values |
| `solo(dump, {0, 2})` | only these voices, with sync, ring modulation and filter intact |
| `scale_cutoff(dump, 0.75)` | the same music with another filter tuning |
| `render(dump, chip, engine, clock)` | sound, until the last notes have faded, or to the cycle `end`; `clock=sound.NTSC` for NTSC |
| `filter_peak(cutoff, chip)` | what a cutoff value means in Hz |
| `attack_delays(restart, sr, restart_ad)` | attack delay of 500 notes with random lengths |
| `note_table(dump, step)` | the notes as a text table; `notes()` gives them as data |
| `read_wav(path)` | a VICE recording, to compare `bands()` with |

A dump is a plain list: write your own to test one sound without a program. `$D41B`/`$D41C` reads and NMIs happened in VICE, so filter FM is in the dump. `solo` cannot undo what the program computed from them.

`pyresidfp` (GPL) is optional: it is installed when the default engine is first used, and any other `engine` works without it. It has ready packages up to Python 3.14. Newer versions need a C++ compiler.

## 2. Analysis

- **Calibrate first.** Send a known signal (noise through the filter, `filter_peak`) before you believe a cutoff in Hz.
- **FFT length = the question.** One bin is `48000 / n` Hz: 8192 gives 6 Hz, enough for formants, too coarse for detune (use 65536 or more on a held note). Average many windows for noise.
- **Random faults need many trials:** a fault in 5% of the notes passes a test of 20 notes 36% of the time (`0.95^20`), of 100 notes 0.6%.
- **Prove that a test can fail** before trusting a perfect result. Release `0`, for example, never triggers the late-note bug.

### From a WAV to a fix

```python
# a = v.cycle() at "start", b = v.cycle() before v.quit(); the time before `start` is mostly missing
# in a VICE WAV, so count from its end. For a rendered dump: x = sound.render(dump)
x = sound.read_wav("/tmp/p.wav"); x = x[len(x) - round((b - a) / sound.PAL * sound.RATE):]
n = round(16 * 20 * 4914 / sound.PAL * sound.RATE)     # one bar: steps * ticks per step * cycles per tick
print("bar level  peak", *sound.OCTAVES[:-1])       # each column: from this Hz up to the next
for i in range(len(x) // n):
    y = x[i * n:(i + 1) * n]
    print(i + 1, sound.level(y), round(float(abs(y).max()), 2), sound.bands(y))
```

Compare bars with each other, with a version you like, or with the other chip: there is no correct absolute value. `bands` is relative to the total, as chips and emulators differ in loudness. Numbers are from `peek-a-sid`:

| You see | Meaning | Try |
|---|---|---|
| 60 and 125 Hz bands 7 to 10 dB lower than in similar bars | bass missing | gate, pitch and envelope of the bass: `note_table`, `solo` |
| One voice alone (`solo`) 10 dB or more below another in the same bands | probably hidden (rule of thumb) | move it an octave, brighter waveform, lower sustain of the louder voice |
| Level jumps between bars, not in the score | a voice too loud, or a note that died early; the registers can look correct | `solo` each voice, print levels per bar |
| Bands from 1000 Hz up a few dB low: dark. Bands below 250 Hz low: thin | cutoff or register choice | `scale_cutoff(dump, 1.4)`; only moves the filtered voices, so expect 2 to 3 dB in a full mix |
| 8580 and 6581 differ by 5 dB in some bands | normal for filtered sound | a separate cutoff table per chip, or leave it |
| High peak only in the first bar (0.59 against 0.15, 6581) | click from a change of `$D417`/`$D418` (filter routing, volume), also with silent voices | set both once, well before the first note, and keep them |
| Level of a detuned pair constant over a held note | no beating: detune missing or note too short | one beat lasts `1 / (f2 - f1)` s: 5 cents at 440 Hz is 0.8 s, at 65 Hz 5 s. More cents beat faster, not deeper |

Single notes (filter sweep, drum shape, hard restart dip, clipping, spectrogram): the `ffmpeg` commands and table in [sid.md](./sid.md) section 5.

### Read the notes

`note_table(dump, step)` shows what any program plays, to check a player against its song data or to study a tune. `step` is the length of one step in cycles, and the dump must start on a step.

```python
tick = 4914                          # cycles between two player calls: 200 Hz here, 19656 for one per frame
print(sound.note_table(dump, 36 * tick))      # this song: 36 ticks per step
```

```
bar   7 step  0 | Ab3            | C4             | F2            
bar   8 step  0 | G4 0-4-7-10-12 | ~D4            | ~G2           
```

`~` is a new pitch without a new attack, `0-4-7` a fast arpeggio in semitones. Hard restarts are hidden, vibrato is rounded away, and a slide shows the note it reaches.

Fast drum rolls can read a semitone high: the next stroke comes before the pitch has fallen all the way. A wrong `step` gives a wrong table without a warning.

## 3. Other software SIDs

An engine is any class with `__init__(chip, clock)`, `run(dump, end)` and `read(reg)`: see `Engine` and `ReSidFp` in the script. Pass it as `engine=`. There is no automatic fallback, because engines sound different.

**Example: [cRSID](https://github.com/mdodkins/cRSID)** by Hermit (WTFPL, both chips, needs a C compiler), faster but less exact (section 4).

```bash
git clone https://github.com/mdodkins/cRSID /tmp/cRSID
git -C /tmp/cRSID checkout -q fdcfcac2aec0cf827565ed08d7db82c4e01699a7   # the tested version
cat > /tmp/crsid_engine.c <<'EOF'
#include "libcRSID.c"
#define SID1 cRSID_C64.SID[1]
void sid_new(int chip, int rate) {
    cRSID.HighQualitySID = cRSID_C64.HighQualitySID = 1;     /* filter at 246 kHz */
    cRSID.HighQualityResampler = cRSID_C64.HighQualityResampler = 1;
    cRSID.RealSIDmode = cRSID_C64.RealSIDmode = 1;
    cRSID_createC64(rate);
    for (int reg = 0; reg < 25; reg++) SID1.BasePtr[reg] = 0;
    SID1.ChipModel = chip;
}
int sid_read(int reg) { return SID1.BasePtrRD[reg]; }
static int run(int cycles, short *out) {
    int k = 0;
    while (cycles > 0) {
        int n = cycles < 7 ? cycles : 7;
        cycles -= n;
        cRSID_emulateADSRs(&SID1, n);
        cRSID_C64.SampleCycleCnt += n << CRSID_CLOCK_FRACTIONAL_BITS;
        if (cRSID_C64.SampleCycleCnt > cRSID_C64.SampleClockRatio) {
            cRSID_C64.SampleCycleCnt -= cRSID_C64.SampleClockRatio;
            cRSID_emulateHQresampledSIDs();
            int s = cRSID_emulateHQresampledSIDoutputs()->L;
            out[k++] = s > 32767 ? 32767 : s < -32768 ? -32768 : s;
        }
    }
    return k;
}
int sid_run(const int *dump, int n, int now, int end, short *out) {
    int k = 0;
    for (; n--; dump += 3) {
        if (dump[0] > now) { k += run(dump[0] - now, out + k); now = dump[0]; }
        SID1.BasePtr[dump[1]] = dump[2];
    }
    return k + run(end - now, out + k);
}
EOF
cc -std=gnu99 -O2 -w -shared -fPIC -I/tmp/cRSID/libcRSID -o /tmp/crsid_engine.so /tmp/crsid_engine.c
```

```python
import ctypes
class CRsid:
    lib = ctypes.CDLL("/tmp/crsid_engine.so")  # global state: only one CRsid at a time
    def __init__(self, chip, clock):
        if clock != sound.PAL: raise ValueError("this example is PAL only")
        self.lib.sid_new(chip, sound.RATE); self.now = 0
    def run(self, dump, end):
        rows = np.array(dump, dtype=np.int32).reshape(-1, 3)
        out = np.zeros((end - self.now) // 20 + 64, np.int16)  # a sample is 20.5 cycles
        n = self.lib.sid_run(ctypes.c_void_p(rows.ctypes.data), len(rows), self.now, end, ctypes.c_void_p(out.ctypes.data))
        self.now = end
        return out[:n] / 32768
    def read(self, reg): return self.lib.sid_read(reg)
x = sound.render(dump, engine=CRsid)
```

cRSID rounds the clock and returns 48060 samples per second: 0.1% slow and 2 cents flat when played at 48000 Hz. Make the buffer fit the engine's real rate: too small, and C code writes past its end.

## 4. How far to trust it

Average band error in dB (60 to 4000 Hz) against real-time VICE 3.10 recordings of [peek-a-sid](../examples/demos/peek-a-sid/song_clockwork.inc), movements I / II / III / IV:

| Engine | 8580 | 6581 | 97 s of music |
|---|---|---|---|
| `ReSidFp` (default) | 3.1 / 1.3 / 0.4 / 0.9 | 0.6 / 0.8 / 0.5 / 0.6 | 4 to 6 s |
| cRSID | 3.7 / 1.9 / 0.8 / 1.3 | 7.6 / 4.6 / 2.7 / 1.4 | 0.7 s |

Notes, balance and unfiltered sound agree. The error is in filtered sound: the worst movement is dark brass through a low 8580 cutoff. Band-pass peak in Hz by 11-bit cutoff, 8580, resonance `F`:

| Cutoff | 16 | 64 | 128 | 256 | 512 |
|---|---|---|---|---|---|
| VICE | 125 | 578 | 1165 | 2268 | 4566 |
| `ReSidFp` | 111 | 445 | 820 | 1758 | 3562 |
| cRSID | 82 | 393 | 779 | 1447 | 2807 |

No engine is confirmed against a real 8580; a C64 Ultimate is also lower than VICE ([sid.md](./sid.md) section 4). For sounds that need an exact cutoff, such as vowels, also listen to `scale_cutoff(dump, 0.7)` and prefer settings that survive.

**Hard restart:** `ReSidFp` ranks the recipes of [sid.md](./sid.md) section 2 like VICE. Only gate first with `AD = $00` never starts late.
