"""Turn a SID dump, a list of register writes, into sound, faster than real time, and measure it.

Get the list from a .sid file with `run_sid`, or record it in VICE with
`Vice.launch(sound="x.dump")`. Edit it here, render it with a software SID.
Guide, limits and other engines: references/sound.md.
"""

from __future__ import annotations

import subprocess
import tempfile
import wave
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ._deps import require
from ._text import Text

require("sound")
import numpy as np  # noqa: E402

PAL = 985248
NTSC = 1022727
NTSC_FRAME = 17095
RATE = 48000

Dump = list[tuple[int, int, int]]  # (cycle, register 0..24, value)


class Engine(Protocol):
    """A software SID that keeps its state between calls. `render` and the measurements take
    any callable that returns one, such as the class itself."""

    def run(self, dump: Sequence[tuple[int, int, int]], end: int) -> np.ndarray:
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

    def run(self, dump: Sequence[tuple[int, int, int]], end: int) -> np.ndarray:
        """As in `Engine`. Later calls go on from cycle `end`."""
        out: list[int] = []
        write, clock, now = self._sid.write, self._sid.clock, self._cycle
        for cycle, reg, value in dump:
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


def read_dump(path: str | Path, start: int | None = None, end: int | None = None) -> Dump:
    """Writes of a `.dump` between two `Vice.cycle()` values; cycle 0 is `start`.

    The registers as they were at `start` come first. Default: from the first write that is
    not 0, which skips the boot, to the last write.
    """
    rows = np.loadtxt(path, dtype=np.int64, ndmin=2, encoding="utf-8")
    if rows.shape[1] != 3:
        raise ValueError(f"{path}: not a .dump")
    rows[:, 0] = np.cumsum(rows[:, 0])
    rows = rows[rows[:, 1] < 25]  # some programs also write to the addresses after them
    if start is None:
        start = int(rows[np.argmax(rows[:, 2] > 0), 0])
    before = rows[rows[:, 0] < start]
    part = rows[(rows[:, 0] >= start) & (rows[:, 0] <= (end or rows[-1, 0]))]
    state = {int(reg): int(value) for _, reg, value in before}
    order = sorted(state, key=lambda reg: (reg in (4, 11, 18), reg))  # gates last
    return [(0, reg, state[reg]) for reg in order] + [
        (int(cycle) - start, int(reg), int(value)) for cycle, reg, value in part
    ]


def save_dump(path: str | Path, dump: Dump, tick: float, clock: int = PAL, title: str = "") -> None:
    """Write a `.dump` as VICE does, after lines with what VICE does not know."""
    title = "".join(c for c in title if c.isprintable())
    lines = [f"# title {title}", f"# tick {tick:.12g}", f"# clock {clock}"]
    before = 0
    for cycle, reg, value in dump:
        lines.append(f"{cycle - before} {reg} {value}")
        before = cycle
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def dump_header(path: str | Path) -> dict[str, str]:
    """`title`, `tick` and `clock` from `save_dump`; nothing for a recording from VICE."""
    out = {}
    with Path(path).open(encoding="utf-8") as file:
        for line in file:
            if not line.startswith("# "):
                break
            key, _, value = line[2:].strip().partition(" ")
            out[key] = value
    return out


class UnsupportedSid(ValueError):
    """The tune needs more of a C64 than `run_sid` has. Play it in VICE instead."""


@dataclass(frozen=True, repr=False)
class SidRun:
    """What a tune did in `run_sid`. `dump` works with all functions here, as from `read_dump`."""

    title: str
    author: str
    released: str
    song: int  # from 1
    songs: int
    chip: int | None  # 6581 or 8580; None: the file does not say, or both
    clock: int  # PAL or NTSC, for `render` and `note_table`
    tick: int  # cycles between two play calls
    dump: Dump = field(compare=False)  # cycle 0 is the first play call; has the writes of init too
    play_cycles: list[int] = field(compare=False)  # per play call, without cycles the VIC steals
    memory: bytes = field(compare=False)  # all 64 KB after the last call

    def __repr__(self) -> str:
        seconds = len(self.play_cycles) * self.tick / self.clock
        return (
            f"<SidRun {self.title!r} by {self.author!r}, song {self.song} of {self.songs}, "
            f"{seconds:.1f} s, {len(self.dump)} writes, tick {self.tick}, "
            f"{'PAL' if self.clock == PAL else 'NTSC'}, chip {self.chip or 'unknown'}>"
        )


CALL_LIMIT = 10_000_000  # cycles; init may unpack data, but a longer call waits for hardware
# Reads that need a running chip: raster line, OSC3 and ENV3, CIA timers.
LIVE = {0xD012, 0xD41B, 0xD41C, *range(0xDC04, 0xDC08), *range(0xDD04, 0xDD08)}


class _Memory(list[int]):
    """64 KB of RAM that collects SID writes. No ROMs, and I/O registers are plain memory."""

    def __init__(self) -> None:
        super().__init__([0] * 0x10000)
        self.writes: list[tuple[int, int]] = []  # (register, value), emptied by the caller

    def __getitem__(self, addr: Any) -> Any:
        if addr in LIVE and self.io():
            raise UnsupportedSid(f"the player reads ${addr:04X}, which needs real hardware timing")
        return super().__getitem__(addr)

    def __setitem__(self, addr: Any, value: Any) -> None:
        if 0xD400 <= addr < 0xD800 and addr & 31 < 25 and self.io():
            self.writes.append((addr & 31, value))
        super().__setitem__(addr, value)

    def io(self) -> bool:
        """Does the CPU see I/O at $D000, by the bank bits in $01?"""
        port = super().__getitem__(1)
        return port & 4 > 0 and port & 3 > 0

    def timer(self) -> int:
        """Cycles between interrupts of CIA 1 timer A."""
        return (super().__getitem__(0xDC04) | super().__getitem__(0xDC05) << 8) + 1


def sid_about(path: str | Path) -> tuple[str, str, str, int | None]:
    """Title, author and release of a .sid file, and the chip that it names: 6581, 8580 or None."""
    raw = Path(path).read_bytes()
    if raw[:4] not in (b"PSID", b"RSID") or len(raw) < 0x76:
        raise ValueError(f"{path}: not a .sid file")
    title, author, released = (
        raw[at : at + 32].split(b"\0")[0].decode("latin-1") for at in (0x16, 0x36, 0x56)
    )
    flags = int.from_bytes(raw[0x76:0x78], "big") if raw[5] >= 2 else 0
    return title, author, released, {1: 6581, 2: 8580}.get(flags >> 4 & 3)


def run_sid(path: str | Path, song: int | None = None, seconds: float = 30) -> SidRun:
    """Run the player in a .sid file for `seconds` of music, on an emulated CPU without VICE.

    Songs count from 1; default: the start song of the file. Raises `UnsupportedSid` for tunes
    that need interrupts, ROMs, chip timing, undocumented opcodes or more than one SID.
    """
    title, author, released, chip = sid_about(path)
    raw = Path(path).read_bytes()

    def word(at: int) -> int:
        return int.from_bytes(raw[at : at + 2], "big")

    version, offset, load, init, play, songs, first = (word(at) for at in range(4, 18, 2))
    speed = int.from_bytes(raw[0x12:0x16], "big")
    flags = word(0x76) if version >= 2 else 0
    song = first if song is None else song
    if not 1 <= song <= songs:
        raise ValueError(f"song must be 1..{songs}")
    if seconds <= 0:
        raise ValueError("seconds must be more than 0")
    if raw[:4] == b"RSID":
        raise UnsupportedSid("an RSID file needs a whole C64")
    if play == 0:
        raise UnsupportedSid("the tune installs its own interrupt (play address 0)")
    if flags & 1:
        raise UnsupportedSid("the file holds Compute! MUS data without a player")
    if version >= 3 and raw[0x7A:0x7C] != b"\0\0":
        raise UnsupportedSid("the tune uses more than one SID")
    data = raw[offset:]
    if load == 0:
        load, data = int.from_bytes(data[:2], "little"), data[2:]
    end = load + len(data)
    if end > 0x10000:
        raise ValueError(f"{path}: data does not fit in memory")
    if load < 0xE000 and end > 0xD000:
        raise UnsupportedSid("the tune has data in RAM under the I/O registers")

    ntsc = flags >> 2 & 3 == 2
    memory = _Memory()
    for addr, value in enumerate(data, load):
        memory[addr] = value
    memory[0x02A6] = 0 if ntsc else 1  # the KERNAL's PAL flag
    memory[0xDC04], memory[0xDC05] = (0x95, 0x42) if ntsc else (0x25, 0x40)  # its 60 Hz timer
    dump: Dump = []
    play_cycles: list[int] = []
    _call(memory, init or load, song - 1, dump, 0)
    dump = [(0, reg, value) for _, reg, value in dump]
    clock = NTSC if ntsc else PAL
    by_timer = speed >> min(song - 1, 31) & 1
    tick = memory.timer() if by_timer else (NTSC_FRAME if ntsc else 19656)
    now = 0
    for n in range(max(1, round(seconds * clock / tick))):
        now = max(now, n * tick)  # a call that takes too long delays the next one
        play_cycles.append(_call(memory, play, 0, dump, now))
        now += play_cycles[-1]
        if by_timer and memory.timer() != tick:
            raise UnsupportedSid("the player changes its own speed (CIA timer) while it plays")
    return SidRun(
        title=title,
        author=author,
        released=released,
        song=song,
        songs=songs,
        chip=chip,
        clock=clock,
        tick=tick,
        dump=dump,
        play_cycles=play_cycles,
        memory=bytes(memory),
    )


def _call(memory: _Memory, addr: int, a: int, dump: Dump, start: int) -> int:
    """JSR to `addr`, add its SID writes to `dump` from cycle `start`, and return its cycles."""
    require("psid")
    from py65.devices.mpu6502 import MPU

    # Bank out the ROMs that lie over the code, as PSID players do.
    memory[1] = 0x37 if addr < 0xA000 else 0x36 if addr < 0xD000 else 0x35
    memory[0x1FE] = memory[0x1FF] = 0  # RTS goes to $0001, which is never code
    cpu: Any = MPU(memory=memory, pc=addr)
    cpu.a, cpu.sp = a, 0xFD
    while cpu.pc != 1:
        at = cpu.pc
        opcode = memory[at]
        if opcode == 0:
            raise UnsupportedSid(f"BRK at ${at:04X}: a crash, or a call to a ROM routine")
        if cpu.instruct[opcode] is MPU.inst_not_implemented:  # py65 would skip it silently
            raise UnsupportedSid(f"undocumented opcode ${opcode:02X} at ${at:04X}")
        cpu.step()
        if memory.writes:
            when = start + cpu.processorCycles - 1  # a write is the last cycle of its instruction
            dump += [(when, reg, value) for reg, value in memory.writes]
            memory.writes.clear()
        if cpu.processorCycles > CALL_LIMIT:
            raise UnsupportedSid(f"the call to ${addr:04X} does not return")
    return cpu.processorCycles


# 2. Edit --------------------------------------------------------------------------------------


def solo(dump: Dump, voices: Collection[int]) -> Dump:
    """Keep only these voices (0..2) audible.

    The others lose gate, attack, decay, sustain and release, not their waveform or pitch.
    Their oscillators go on, so sync, ring modulation and the filter do not change.
    """
    out = []
    for cycle, reg, value in dump:
        voice, field = divmod(reg, 7)
        if voice < 3 and voice not in voices and field >= 4:
            value = value & 0xFE if field == 4 else 0
        out.append((cycle, reg, value))
    return out


def scale_cutoff(dump: Dump, factor: float) -> Dump:
    """Multiply all 11-bit cutoffs, to hear another filter tuning."""
    lo = hi = 0
    out = []
    for cycle, reg, value in dump:
        if reg not in (0x15, 0x16):
            out.append((cycle, reg, value))
            continue
        lo, hi = (value & 7, hi) if reg == 0x15 else (lo, value)
        cutoff = min(2047, round((hi << 3 | lo) * factor))
        out += [(cycle, 0x15, cutoff & 7), (cycle, 0x16, cutoff >> 3)]
    return out


# 3. Render ------------------------------------------------------------------------------------


# Frames of 19656 cycles until a voice is silent after its gate, by the last digit of `adsr`
RELEASE = (1, 2, 3, 4, 6, 9, 11, 12, 15, 38, 75, 120, 150, 450, 750, 1200)


def fade_end(dump: Dump) -> int:
    """The cycle at which the last notes of a dump are silent, if their gates are off."""
    end = dump[-1][0]
    if next((value for _, reg, value in reversed(dump) if reg == 24), 15) & 15 == 0:
        return end
    for voice in range(3):
        control = ad = sr = opened = closed = silent = 0
        for cycle, reg, value in dump:
            if reg == 7 * voice + 4:
                if value & 1 > control & 1:
                    opened = cycle
                elif value & 1 < control & 1:
                    closed = cycle
                    # an attack takes a third of a decay with the same digit
                    decayed = opened + (RELEASE[ad >> 4] // 3 + 1 + RELEASE[ad & 15]) * 19656
                    faded = sr < 0x10 and cycle >= decayed
                    silent = cycle if faded else cycle + RELEASE[sr & 15] * 19656
                control = value
            elif reg == 7 * voice + 5:
                ad = value
            elif reg == 7 * voice + 6:
                sr = value
                if not control & 1 and cycle < silent:  # else it is silent and stays so
                    silent = max(cycle, closed + RELEASE[sr & 15] * 19656)
        if not control & 1 and control & 0xF0 and not control & 8:
            end = max(end, silent)
    return end


def render(
    dump: Dump,
    chip: int = 8580,
    engine: EngineFactory = ReSidFp,
    clock: int = PAL,
    end: int | None = None,
) -> np.ndarray:
    """Samples (-1..1, 48 kHz) of the dump up to cycle `end`, by default until the last notes
    have faded."""
    if chip not in (6581, 8580):
        raise ValueError("chip must be 6581 or 8580")
    if end is None:
        end = fade_end(dump)
    return engine(chip, clock).run([row for row in dump if row[0] <= end], end)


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


def write_mp3(path: str | Path, x: np.ndarray, rate: int = 192) -> None:
    """Needs `ffmpeg`. `rate`: kbit/s."""
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder, "x.wav")
        write_wav(wav, x)
        command = ["ffmpeg", "-v", "error", "-y", "-i", wav, "-ac", "1", "-b:a", f"{rate}k", path]
        subprocess.run(command, check=True)


def save(path: str | Path, x: np.ndarray) -> None:
    """A .wav or .mp3, as loud as it can be."""
    write = write_wav if Path(path).suffix == ".wav" else write_mp3
    write(path, x / max(float(abs(x).max()), 1e-9) * 0.9)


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


def notes(dump: Dump, step: int, clock: int = PAL) -> list[Note]:
    """Notes of all voices on a grid of `step` cycles from cycle 0, which must be on a step.

    Slides count as the note where they settle. Vibrato and detune are rounded away.
    """
    found: list[Note] = []
    points = 48  # looks per step
    looks = np.arange(0, dump[-1][0] + step, step / points)
    looks = looks[: len(looks) // points * points]
    for voice in range(3):
        rows = np.array(
            [(-1, field, 0) for field in (0, 1, 4)]
            + [(c, reg - 7 * voice, v) for c, reg, v in dump if reg - 7 * voice in (0, 1, 4)]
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


def note_table(dump: Dump, step: int, bar: int = 16, clock: int = PAL) -> Text:
    """The notes as a table, one line per step in which something happens."""
    lines: dict[int, list[str]] = {}
    for note in notes(dump, step, clock):
        lines.setdefault(note.step, ["", "", ""])[note.voice] = str(note)
    return Text(
        "\n".join(
            f"bar {n // bar + 1:3} step {n % bar:2} | " + " | ".join(f"{cell:14}" for cell in cells)
            for n, cells in sorted(lines.items())
        )
    )
