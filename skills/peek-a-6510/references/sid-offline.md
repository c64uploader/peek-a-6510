# SID Offline: Record Once, Render Many Variants

A SID only sees register writes. [sid_offline.py](../scripts/sid_offline.py) works on that list of `(cycle, register, value)`:

1. **Record** it in VICE, for any program. Works in warp: 97 s of music took 16 s.
2. **Edit** it: solo a voice, scale the filter, or leave it.
3. **Render** it with a software SID: 97 s of music in 4 to 6 s, without running the program again.

Use it to compare many variants and to collect statistics. **Confirm the result in VICE**, then ask the user how it sounds.

## 1. Use

```bash
pysess new -n snd -t 90 <<'EOF'
import sys; sys.path.insert(0, "<skill-dir>/scripts")
pysess.venv.use("sid"); pysess.venv.install("numpy", "pyresidfp")
import numpy as np, sid_offline as so, vice_driver as vd
v = vd.Vice.launch(sound="/tmp/p.sidlog")      # .sidlog = the list, .wav = real-time sound
v.load_symbols("/tmp/p.lbl"); v.autostart("/tmp/p.prg")
v.until("start", timeout=30); a = v.cycle()
v.run(2); b = v.cycle()                        # 2 s in warp = 10 s or more of music
v.quit()                                       # completes the file
log = so.read_log("/tmp/p.sidlog", a, b)
x = so.render(log, chip=8580)                  # samples -1..1 at 48 kHz
so.write_wav("/tmp/p.wav", x)
so.level(x), so.bands(x), so.level(so.render(so.solo(log, {2})))
EOF
```

| Call | For |
|---|---|
| `read_log(path, start, end)` | a part between two `v.cycle()` values |
| `solo(log, {0, 2})` | only these voices, with sync, ring modulation and filter intact |
| `scale_cutoff(log, 0.75)` | the same music with another filter tuning |
| `render(log, chip, engine, clock)` | sound; `clock=so.NTSC` for NTSC |
| `filter_peak(cutoff, chip)` | what a cutoff value means in Hz |
| `attack_delays(restart, sr, restart_ad)` | attack delay of 500 notes with random lengths |
| `score(log, step)` | the notes as a text table; `notes()` gives them as data |
| `read_wav(path)` | a VICE recording, to compare `bands()` with |

A log is a plain list: write your own to test one sound without a program. `$D41B`/`$D41C` reads and NMIs happened in VICE, so filter FM is in the log. `solo` cannot undo what the program computed from them.

`pyresidfp` (GPL) has ready packages up to Python 3.14. On newer versions the install compiles it: needs a C++ compiler, took 10 s.

## 2. Analysis that worked

- **Calibrate first.** Send a known signal (noise through the filter) and measure, before you believe a cutoff in Hz.
- **Levels per bar**, not of the whole song: `level(x[i*n:(i+1)*n])`. It showed a pad 6 dB too loud, a bar without bass, and a last chord that went silent 4 s early. All registers were correct.
- **Bands relative to the total** (`bands`): emulators and chips differ in loudness; band shares still compare. Raw spectra differ too much.
- **Solo by envelope, not waveform.** Another voice may use the oscillator for sync or ring modulation.
- **FFT length = the question.** One bin is `48000 / n` Hz: 8192 gives 6 Hz, enough for formants, too coarse for detune (5 cents at 440 Hz is 1.3 Hz: use 65536 or more on a held note). Average many windows for noise.
- **Glides are exponential:** shift `n`, run at `f` Hz, has a time constant of about `2^n / f` seconds. Shift 7 at 200 Hz: 0.64 s, 95% done after 1.9 s. For a slower sweep give it several targets.
- **Random faults need many trials:** a fault in 5% of the notes passes a test of 20 notes 36% of the time (`0.95^20`), of 100 notes 0.6%.
- **Suspect a perfect result.** Prove that the test can fail: a hard restart test showed 0% late notes for every recipe, because release `0` cannot trigger the bug.
- **pysess:** keep recordings and logs in variables and change only the cheap step; keep helpers in a file and import it again after an edit. Do the final check in a fresh process.

### Read the notes

`score(log, step)` shows what is played, from any program: to check a player against its song data, or to study voice leading and arpeggios while composing. `step` is the length of one step in cycles, and the log must start on a step.

```python
tick = 4914                          # cycles between two player calls: 200 Hz here, 19656 for one per frame
print(so.score(log, 36 * tick))      # this song: 36 ticks per step
```

```
bar   7 step  0 | Ab3            | C4             | F2            
bar   8 step  0 | G4 0-4-7-10-12 | ~D4            | ~G2           
```

`~` is a new pitch without a new attack, `0-4-7` a fast arpeggio in semitones. Hard restarts are hidden, vibrato is rounded away, and a slide shows the note it reaches.

Checked against the song data of `peek-a-sid` (383 notes and gate-offs): all but 64 agree. Those 64 are drum roll strokes, read a semitone high because the next stroke comes before the pitch has fallen all the way. A wrong `step` gives a wrong table without a warning. It shows pitches, not chord names or intentions.

## 3. Other software SIDs

An engine is any class with `__init__(chip, clock)`, `run(log, end)` and `read(reg)`: see `Engine` and `ReSidFp` in the script. Pass it as `engine=`. There is no automatic fallback, because engines sound different.

**Example: [cRSID](https://github.com/mdodkins/cRSID)** by Hermit (WTFPL, both chips, needs a C compiler). About 7 times faster, less exact.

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
int sid_run(const int *log, int n, int now, int end, short *out) {
    int k = 0;
    for (; n--; log += 3) {
        if (log[0] > now) { k += run(log[0] - now, out + k); now = log[0]; }
        SID1.BasePtr[log[1]] = log[2];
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
        if clock != so.PAL: raise ValueError("this example is PAL only")
        self.lib.sid_new(chip, so.RATE); self.now = 0
    def run(self, log, end):
        rows = np.array(log, dtype=np.int32).reshape(-1, 3)
        out = np.zeros((end - self.now) // 20 + 64, np.int16)  # a sample is 20.5 cycles
        n = self.lib.sid_run(ctypes.c_void_p(rows.ctypes.data), len(rows), self.now, end, ctypes.c_void_p(out.ctypes.data))
        self.now = end
        return out[:n] / 32768
    def read(self, reg): return self.lib.sid_read(reg)
x = so.render(log, engine=CRsid)
```

cRSID rounds the clock and returns 48060 samples per second: 0.1% slow and 2 cents flat when played at 48000 Hz. Make the buffer fit the engine's real rate: too small, and C code writes past its end.

## 4. How far to trust it

Average band error in dB (60 to 4000 Hz) against real-time VICE 3.10 recordings of [peek-a-sid](../assets/examples/peek-a-sid/song_clockwork.inc), movements I / II / III / IV:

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

Which one is closest to a real 8580 is not tested here; a C64 Ultimate also measured lower than VICE ([sid.md](./sid.md) section 4). Sounds that need an exact cutoff, such as vowels, may differ on hardware: also listen to `scale_cutoff(log, 0.7)` and prefer settings that survive.

**Hard restart** (300 notes, both chips, release 8): `ReSidFp` agrees with VICE. AD/SR before the gate: 100% late. Gate first: 12% late with `AD = $0F`, 0% with `AD = $00`.

Budgets (cycles per frame) and visuals still need `v.perf()` and VICE.
