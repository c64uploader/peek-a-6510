"""Turn a list of SID register writes into sound, faster than real time, and measure it.

Record the list in VICE with `Vice.launch(sound="x.sidlog")`, edit it here, render it with a
software SID. Guide, limits and other engines: references/sound.md.
"""

from __future__ import annotations

import wave
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ._deps import require

require("sound")
import numpy as np  # noqa: E402

PAL = 985248
NTSC = 1022727
RATE = 48000

Log = list[tuple[int, int, int]]  # (cycle, register 0..24, value)


class Engine(Protocol):
    """A software SID that keeps its state between calls. `render` and the measurements take
    any callable that returns one, such as the class itself."""

    def run(self, log: Sequence[tuple[int, int, int]], end: int) -> np.ndarray:
        """Apply the writes and return the samples (-1..1, 48 kHz) up to cycle `end`."""
        ...

    def read(self, reg: int) -> int:
        """Value of register 0x1B (OSC3) or 0x1C (ENV3) now."""
        ...


EngineFactory = Callable[[int, int], Engine]  # (chip 6581 or 8580, clock in Hz)


class ReSidFp:
    """reSIDfp from the pyresidfp package, which is loaded when you create the first engine."""

    def __init__(self, chip: int = 8580, clock: int = PAL) -> None:
        require("residfp")
        from pyresidfp import ReadableRegister, SoundInterfaceDevice
        from pyresidfp._pyresidfp import ChipModel, SamplingMethod

        model = {6581: ChipModel.MOS6581, 8580: ChipModel.MOS8580}[chip]
        device = SoundInterfaceDevice(model, SamplingMethod.RESAMPLE, float(clock), float(RATE))
        self._sid: Any = device._sid  # the plain write/clock calls are much faster
        self._sid.clock(5000)  # the first 0.5 ms can hold a random click
        self._readable = ReadableRegister
        self._device = device
        self._cycle = 0

    def run(self, log: Sequence[tuple[int, int, int]], end: int) -> np.ndarray:
        """As in `Engine`. Later calls go on from cycle `end`."""
        out: list[int] = []
        write, clock, now = self._sid.write, self._sid.clock, self._cycle
        for cycle, reg, value in log:
            if cycle > now:
                out += clock(cycle - now)
                now = cycle
            write(reg, value)
        if end > now:
            out += clock(end - now)
        self._cycle = max(now, end)
        return np.array(out, dtype=np.float64) / 32768

    def read(self, reg: int) -> int:
        return self._device.read_register(self._readable(reg))


# 1. Record ------------------------------------------------------------------------------------


def read_log(path: str | Path, start: int | None = None, end: int | None = None) -> Log:
    """Writes of a `.sidlog` between two `Vice.cycle()` values; cycle 0 is `start`.

    The registers as they were at `start` come first. Default: from the first write that is
    not 0, which skips the boot, to the last write.
    """
    rows = np.loadtxt(path, dtype=np.int64, ndmin=2)
    if rows.shape[1] != 3:
        raise ValueError(f"{path}: not a .sidlog")
    rows[:, 0] = np.cumsum(rows[:, 0])
    if start is None:
        start = int(rows[np.argmax(rows[:, 2] > 0), 0])
    before = rows[rows[:, 0] < start]
    part = rows[(rows[:, 0] >= start) & (rows[:, 0] <= (end or rows[-1, 0]))]
    state = {int(reg): int(value) for _, reg, value in before}
    order = sorted(state, key=lambda reg: (reg in (4, 11, 18), reg))  # gates last
    return [(0, reg, state[reg]) for reg in order] + [
        (int(cycle) - start, int(reg), int(value)) for cycle, reg, value in part
    ]


# 2. Edit --------------------------------------------------------------------------------------


def solo(log: Log, voices: Collection[int]) -> Log:
    """Keep only these voices (0..2) audible.

    The others lose gate, attack, decay, sustain and release, not their waveform or pitch.
    Their oscillators go on, so sync, ring modulation and the filter do not change.
    """
    out = []
    for cycle, reg, value in log:
        voice, field = divmod(reg, 7)
        if voice < 3 and voice not in voices and field >= 4:
            value = value & 0xFE if field == 4 else 0
        out.append((cycle, reg, value))
    return out


def scale_cutoff(log: Log, factor: float) -> Log:
    """Multiply all 11-bit cutoffs, to hear another filter tuning."""
    lo = hi = 0
    out = []
    for cycle, reg, value in log:
        if reg not in (0x15, 0x16):
            out.append((cycle, reg, value))
            continue
        lo, hi = (value & 7, hi) if reg == 0x15 else (lo, value)
        cutoff = min(2047, round((hi << 3 | lo) * factor))
        out += [(cycle, 0x15, cutoff & 7), (cycle, 0x16, cutoff >> 3)]
    return out


# 3. Render ------------------------------------------------------------------------------------


def render(
    log: Log,
    chip: int = 8580,
    engine: EngineFactory = ReSidFp,
    clock: int = PAL,
    end: int | None = None,
) -> np.ndarray:
    """Samples (-1..1, 48 kHz) of the log up to cycle `end`, by default its last write."""
    if chip not in (6581, 8580):
        raise ValueError("chip must be 6581 or 8580")
    if end is None:
        end = log[-1][0]
    return engine(chip, clock).run([row for row in log if row[0] <= end], end)


def read_wav(path: str | Path) -> np.ndarray:
    """A 16-bit, 48 kHz recording (as VICE writes them) as mono samples."""
    with wave.open(str(path)) as w:
        if (w.getframerate(), w.getsampwidth()) != (RATE, 2):
            raise ValueError(f"{path}: need 16 bit at {RATE} Hz")
        data = np.frombuffer(w.readframes(w.getnframes()), "<i2")
        return data.reshape(-1, w.getnchannels()).mean(1) / 32768


def write_wav(path: str | Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


# 4. Measure -----------------------------------------------------------------------------------

OCTAVES = (60, 125, 250, 500, 1000, 2000, 4000, 8000, 12000)


def level(x: np.ndarray) -> float:
    """RMS in dB, without DC."""
    return round(float(20 * np.log10(np.std(x) + 1e-9)), 1)


def spectrum(x: np.ndarray, n: int = 8192) -> tuple[np.ndarray, np.ndarray]:
    """Frequencies and mean power of overlapping windows of n samples; one bin = 48000 / n Hz."""
    if len(x) < n:
        raise ValueError(f"need at least {n} samples, got {len(x)}")
    window = np.hanning(n)
    power = [
        np.abs(np.fft.rfft((part - part.mean()) * window)) ** 2
        for part in (x[i : i + n] for i in range(0, len(x) - n + 1, n // 2))
    ]
    return np.fft.rfftfreq(n, 1 / RATE), np.mean(power, axis=0)


def bands(x: np.ndarray, edges: tuple[int, ...] = OCTAVES) -> np.ndarray:
    """dB of every band relative to the total, so that recordings of any loudness compare."""
    f, p = spectrum(x)
    parts = [p[(f >= lo) & (f < hi)].sum() for lo, hi in zip(edges, edges[1:], strict=False)]
    return np.round(10 * np.log10(np.array(parts) / p[f >= edges[0]].sum() + 1e-9), 1)


def filter_peak(
    cutoff: int, chip: int = 8580, resonance: int = 15, engine: EngineFactory = ReSidFp
) -> int:
    """Peak in Hz of noise through the band-pass at an 11-bit cutoff."""
    setup = [(0x18, 0x2F), (0x17, resonance << 4 | 1), (0x15, cutoff & 7), (0x16, cutoff >> 3),
             (0, 0xFF), (1, 0xFF), (6, 0xF0), (4, 0x81)]  # fmt: skip
    x = render([(0, reg, value) for reg, value in setup], chip, engine, end=6 * PAL)
    f, p = spectrum(x[RATE // 10 :])
    p = np.convolve(p, np.ones(5) / 5, "same") * (f > 30)
    return round(float(f[np.argmax(p)]))


def attack_delays(
    restart: Iterable[tuple[int, int]],
    sustain_release: int,
    restart_ad: int = 0,
    frames: int = 2,
    notes: int = 500,
    chip: int = 8580,
    engine: EngineFactory = ReSidFp,
    seed: int = 0,
) -> np.ndarray:
    """Delay in ms of the attack of many notes with random lengths, AD = $09, on voice 3.

    The gate-off sets AD = `restart_ad`, SR = 0. The (register 4..6, value) writes of `restart`
    follow `frames` later, 8 cycles apart. Late notes (about 33 ms) = ADSR delay bug.
    """
    rng, sid, now, delays = np.random.default_rng(seed), engine(chip, PAL), 0, []
    frame, writes = 19656, list(restart)

    def wait(cycles: int, *regs: tuple[int, int]) -> None:
        nonlocal now
        sid.run([(now, 14 + reg, value) for reg, value in regs], now + cycles)
        now += cycles

    wait(1, (1, 0x20))
    for _ in range(notes):
        wait(2 * frame, (5, 0x09), (6, sustain_release), (4, 0x21))
        wait(int(rng.integers(frame, 10 * frame)))
        wait(frames * frame, (4, 0x20), (5, restart_ad), (6, 0))
        for write in writes:
            wait(8, write)
        waited = 0
        while sid.read(0x1C) < 20 and waited < 60000:
            wait(200)
            waited += 200
        delays.append(waited * 1000 / PAL)
    return np.array(delays)


# 5. Read the notes ----------------------------------------------------------------------------

NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


@dataclass(frozen=True)
class Note:
    """What a voice does from this step on."""

    step: int
    voice: int  # 0..2
    pitch: int | None  # semitones above C0, 57 = A4; None: gate off, or noise
    attack: bool  # the gate went on; False: the pitch moved while the note was held
    arp: tuple[int, ...] = ()  # semitones above `pitch` of a fast arpeggio
    noise: bool = False

    def __str__(self) -> str:
        if self.noise:
            return "noise"
        if self.pitch is None:
            return "off"
        name = f"{NAMES[self.pitch % 12]}{self.pitch // 12}"
        arp = " " + "-".join(map(str, self.arp)) if self.arp else ""
        return ("" if self.attack else "~") + name + arp


def notes(log: Log, step: int, clock: int = PAL) -> list[Note]:
    """Notes of all voices on a grid of `step` cycles from cycle 0, which must be on a step.

    Slides count as the note where they settle. Vibrato and detune are rounded away.
    """
    found: list[Note] = []
    points = 48  # looks per step
    looks = np.arange(0, log[-1][0] + step, step / points)
    looks = looks[: len(looks) // points * points]
    for voice in range(3):
        rows = np.array(
            [(-1, field, 0) for field in (0, 1, 4)]
            + [(c, reg - 7 * voice, v) for c, reg, v in log if reg - 7 * voice in (0, 1, 4)]
        )
        lo, hi, control = (
            part[np.searchsorted(part[:, 0], looks, "right") - 1, 2]
            for part in (rows[rows[:, 1] == field] for field in (0, 1, 4))
        )
        hz = np.maximum((lo + 256 * hi) * clock / 2**24, 1)
        tone = 57 + 12 * np.log2(hz / 440)
        gates = rows[rows[:, 1] == 4]
        on = np.nonzero(np.diff(gates[:, 2] & 1) == 1)[0] + 1
        attacks = {int(cycle + step // 4) // step for cycle in gates[on, 0]}
        sounding = (control & 1 == 1) & (control & 8 == 0) & (control & 0xF0 > 0)
        found += _voice_notes(
            voice,
            attacks,
            tone.reshape(-1, points),
            sounding.reshape(-1, points),
            (control & 0x80 > 0).reshape(-1, points),
        )
    return sorted(found, key=lambda note: (note.step, note.voice))


def _voice_notes(
    voice: int, attacks: set[int], tone: np.ndarray, sounding: np.ndarray, noisy: np.ndarray
) -> list[Note]:
    """Notes of one voice. The arrays have a row for each step, with several samples in it.

    A pitch that still slides counts when it arrives, but at the step where the slide began.
    Pitches that keep jumping are one note with an arpeggio."""
    found: list[Note] = []
    sliding: tuple[int, bool] | None = None  # step and attack of a pitch still on its way
    chord: set[int] = set()  # all pitches of the running arpeggio
    for step in range(len(tone)):
        attack = step in attacks
        last = found[-1] if found else None
        heard = sounding[step]
        early = heard[: len(heard) // 2].mean()  # a gate-off late in a step is a hard restart
        if early == 0 or (early < 0.5 and not attack):
            if not attack:
                sliding, chord = None, set()
                if last and str(last) != "off":
                    found.append(Note(step, voice, None, False))
            continue
        if attack:
            sliding, chord = None, set()
        began, sliding = sliding or (step, attack), None
        line = tone[step][heard]
        if noisy[step][heard][len(line) // 2 :].mean() > 0.5:
            if attack or not (last and last.noise):
                found.append(Note(step, voice, None, attack, noise=True))
            continue
        late = line[len(line) // 4 :]
        pitches = np.round(late).astype(int)
        jumps = np.diff(late)[np.abs(np.diff(late)) > 1.5]
        rising = len(jumps) > 1 and jumps.max() > 0  # a drum only falls
        if rising or (len(jumps) and set(pitches) <= chord):
            chord |= {int(p) for p in set(pitches) if np.mean(pitches == p) > 0.04}
            low = min(chord)
            if last and last.arp and not began[1]:  # it goes on: complete its first entry
                began = last.step, last.attack
                found.pop()
            arp = tuple(sorted(p - low for p in chord))
            found.append(Note(began[0], voice, low, began[1], arp))
            continue
        chord = set()
        end = line[-max(2, len(line) // 4) :]
        pitch = round(float(np.median(end)))
        if step + 1 < len(tone) and step + 1 not in attacks and sounding[step + 1].all():
            move = end[-1] - end[0]
            ahead = round(float(tone[step + 1][-1])) - pitch  # does the slide go on?
            new = began[1] or not last or last.pitch != pitch
            if abs(move) > 0.3 or (new and abs(move) > 0.03 and move * ahead > 0):
                sliding = began
                continue
        if began[1] or not last or last.pitch != pitch or last.arp:
            found.append(Note(began[0], voice, pitch, began[1]))
    return found


def score(log: Log, step: int, bar: int = 16, clock: int = PAL) -> str:
    """The notes as a table, one line per step in which something happens."""
    lines: dict[int, list[str]] = {}
    for note in notes(log, step, clock):
        lines.setdefault(note.step, ["", "", ""])[note.voice] = str(note)
    return "\n".join(
        f"bar {n // bar + 1:3} step {n % bar:2} | " + " | ".join(f"{cell:14}" for cell in cells)
        for n, cells in sorted(lines.items())
    )
