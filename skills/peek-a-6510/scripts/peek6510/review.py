"""Technical check of a tune: loudness, attacks, clicks and lost notes, as numbers to read.

It hears faults, not music. How to use the numbers: references/tune.md.
"""

from __future__ import annotations

import math
import pickle
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import sound
from ._text import Text
from .sound import RATE, Log, np
from .tune import Note, Tune

BURIED = 12  # dB below the mix: in 17 real songs less than 1% of the parts are


@dataclass(frozen=True, repr=False)
class Review:
    """Prints as a table. `diff` prints only what a change did."""

    tune: Tune
    first: int  # the measured bars
    last: int
    mix: np.ndarray  # -1..1 at 48 kHz
    loudness: dict[tuple[int, int], tuple[float, ...]]  # (first bar, last bar): dB of all, 1, 2, 3
    attacks: dict[tuple[str, int], tuple[float, float]]  # (instrument, voice): dB to voice 1, ms
    clicks: dict[tuple[str, int], tuple[float, int]]  # (instrument, voice): dB, notes
    quiet: list[Note]  # 12 dB or more below the other notes of their voice
    buried: list[tuple[int, int, int, float]]  # voice, first bar, last bar, dB below the mix

    def rows(self) -> dict[str, str]:
        """The table: what is measured, and the result."""
        out = {}
        for (a, b), values in self.loudness.items():
            mix, *voices = (f"{x:.0f}" if x > -90 else "-" for x in values)
            out[f"dB bars {a}-{b}"] = f"{mix} | {' '.join(voices)}"
        for (name, voice), (db, ms) in sorted(self.attacks.items(), key=lambda x: x[0][1]):
            out[f"attack {name} (voice {voice + 1})"] = f"{db:+.0f} dB in {ms:.0f} ms"
        for (name, voice), (db, n) in self.clicks.items():
            out[f"click {name} (voice {voice + 1})"] = f"{db:.0f} dB on {n} notes"
        if self.quiet:
            places = [
                f"voice {x.voice + 1} bar {x.row // self.tune.rows_per_bar + 1}" for x in self.quiet
            ]
            more = " ..." if len(places) > 5 else ""
            out["almost silent"] = f"{len(places)}: {', '.join(places[:5])}{more}"
        for voice, a, b, db in self.buried:
            out[f"hard to hear: voice {voice + 1} bars {a}-{b}"] = f"{db:.0f} dB below the mix"
        out["C64 (whole tune)"] = self.tune.size
        return out

    def __repr__(self) -> str:
        head = f"bars {self.first}-{self.last}; dB: all | voice 1 2 3; attack: next to voice 1"
        return "\n".join([head] + [f"{key}: {value}" for key, value in self.rows().items()])

    def diff(self, before: Review) -> Text:
        """The lines that changed since another review."""
        new, old = self.rows(), before.rows()
        lines = [
            f"{key}: {old.get(key, 'none')} -> {new.get(key, 'none')}"
            for key in [*new, *(key for key in old if key not in new)]
            if new.get(key) != old.get(key)
        ]
        return Text("\n".join(lines) or "nothing changed")


def review(
    tune: Tune, first: int = 1, last: int | None = None, chip: int = 6581, every: int = 4
) -> Review:
    """Render bars `first` to `last` and each voice alone, and measure groups of `every` bars.

    What did not change since the last reviews comes from memory."""
    last = last or len(tune.bars)
    log = tune.log(first, last)
    end = (log[-1][0] // tune.tick + 1) * tune.tick
    mix, *voices = _render([(_alone(log, voice), chip, end) for voice in (None, 0, 1, 2)])
    zero = (first - 1) * tune.rows_per_bar
    notes = [n for n in tune.notes if zero <= n.row < last * tune.rows_per_bar]
    loudness, buried = {}, []
    for n in range(first, last + 1, every):
        stop = min(last, n + every - 1)
        a, b = (_sample(tune, k * tune.rows_per_bar, zero) for k in (n - 1, stop))
        loudness[n, stop] = tuple(sound.level(x[a:b]) for x in (mix, *voices))
        for voice, x in enumerate(voices):
            low = _below(
                tune, mix, x, [k for k in tune.notes if k.voice == voice], (n - 1, stop), zero
            )
            if low > BURIED:
                buried.append((voice, n, stop, low))
    clicks, quiet = {}, []
    for voice, x in enumerate(voices):
        mine = [note for note in notes if note.voice == voice]
        clicks |= _clicks(tune, x, mine, sound.level(mix), zero)
        quiet += _quiet(tune, x, mine, zero)
    attacks = _attacks(tune, voices, notes, zero)
    return Review(tune, first, last, mix, loudness, attacks, clicks, quiet, buried)


Job = tuple[Log, int, int]  # log, chip, end
_cache: dict[int, np.ndarray] = {}  # the newest renders; a voice of 2 minutes takes 25 MB
CACHED = 8


def _alone(log: Log, voice: int | None) -> Log:
    if voice is None:
        return log
    log = sound.solo(log, {voice})
    if not any(reg in (4, 11, 18) and value & 6 for _, reg, value in log):
        # no sync or ring modulation: the other oscillators can be left out
        log = [row for row in log if row[1] // 7 == voice or row[1] > 20]
    return log


def _render(jobs: list[Job]) -> list[np.ndarray]:
    """One process for each render: the engine holds the interpreter lock, so threads do not help.

    Plain processes, because `multiprocessing` would load the main program again."""
    keys = [hash((tuple(log), chip, end)) for log, chip, end in jobs]
    missing = {key: job for key, job in zip(keys, jobs, strict=True) if key not in _cache}
    if missing:
        sound.require("residfp")
        path = [str(Path(__file__).parent.parent), *sys.path]  # pysess loads the package by itself
        code = f"import sys; sys.path[:] = {path!r}; from {__name__} import _worker; _worker()"
        pipe = subprocess.PIPE
        running = {
            key: subprocess.Popen(
                [sys.executable, "-c", code], stdin=pipe, stdout=pipe, stderr=pipe
            )
            for key in missing
        }
        with ThreadPoolExecutor(len(running)) as pool:  # only waits for the processes
            sent = {
                key: pool.submit(process.communicate, pickle.dumps(missing[key]))
                for key, process in running.items()
            }
            try:
                for key, process in running.items():
                    data, message = sent[key].result()
                    if process.returncode:
                        raise RuntimeError(f"rendering failed: {message.decode()[-300:]}")
                    _cache[key] = np.frombuffer(data, np.float32)
            finally:  # also when the step is cancelled: they would go on alone
                for process in running.values():
                    process.kill()
    out = [_cache[key] for key in keys]
    for key in keys:  # newest last
        _cache[key] = _cache.pop(key)
    for key in list(_cache)[:-CACHED]:
        del _cache[key]
    return out


def _worker() -> None:
    log, chip, end = pickle.load(sys.stdin.buffer)
    x = sound.render(log, chip=chip, end=end)
    sys.stdout.buffer.write(x.astype(np.float32).tobytes())


def _sample(tune: Tune, row: int, zero: int) -> int:
    """Position of a row in the samples, which start at row `zero`."""
    return round((tune.at(row) - tune.at(zero)) * tune.tick / sound.PAL * RATE)


def _db(x: np.ndarray) -> float:
    return 10 * math.log10(float(np.mean(np.square(x))) + 1e-14)


def _weigh(x: np.ndarray, curve: np.ndarray) -> np.ndarray:
    """`curve`: 513 factors from 0 to 24 kHz."""
    n = 1 << (len(x) - 1).bit_length()
    f = np.fft.rfftfreq(n, 1 / RATE)
    factors = np.interp(f, np.linspace(0, RATE / 2, len(curve)), curve)
    return np.fft.irfft(np.fft.rfft(x - x.mean(), n) * factors, n)[: len(x)]


def _ear() -> np.ndarray:
    """A-weighting."""
    f2 = np.linspace(0, RATE / 2, 4097) ** 2
    bottom = (f2 + 20.6**2) * np.sqrt((f2 + 107.7**2) * (f2 + 737.9**2)) * (f2 + 12194**2)
    return 1.26 * 12194**2 * f2**2 / bottom


def _attacks(
    tune: Tune, voices: list[np.ndarray], notes: list[Note], zero: int
) -> dict[tuple[str, int], tuple[float, float]]:
    """How loud the first 150 ms of the notes get, in 10 ms windows, and after how long."""
    found = defaultdict(list)
    for voice, x in enumerate(voices):
        total = np.cumsum(np.square(_weigh(x, _ear())))
        power = 10 * np.log10((total[480:] - total[:-480]) / 480 + 1e-10)
        for note in notes:
            a = _sample(tune, note.row, zero)
            part = power[a : a + RATE * 150 // 1000]
            if note.voice == voice and len(part):
                rise = int(np.argmax(part > part.max() - 3)) / RATE * 1000
                found[note.instrument.name, voice].append((float(part.max()), rise))
    lead = [db for (_, voice), v in found.items() if voice == 0 for db, _ in v]
    base = float(np.median(lead)) if lead else 0.0
    return {
        key: (float(np.median([x[0] for x in v])) - base, float(np.median([x[1] for x in v])))
        for key, v in found.items()
    }


def _clicks(
    tune: Tune, x: np.ndarray, notes: list[Note], whole: float, zero: int
) -> dict[tuple[str, int], tuple[float, int]]:
    """Instruments whose treble is far louder in the first 40 ms than in the rest of the note."""
    treble = _weigh(x, (np.linspace(0, RATE / 2, 4097) > 2500).astype(float))
    found = defaultdict(list)
    for note in notes:
        a, b = (_sample(tune, row, zero) for row in (note.row, note.row + note.rows))
        if note.instrument.is_drum or b - a < RATE // 5:
            continue
        start = max(_db(treble[a + k : a + k + 480]) for k in range(0, 1920, 240))
        body = _db(treble[a + 4800 : min(b, a + 9600) - 1500])
        found[note.instrument.name, note.voice].append((start - body, start))
    out = {}
    for key, values in found.items():
        jump, loud = (float(np.median([v[k] for v in values])) for k in (0, 1))
        if jump > 12 and loud - whole > -25:
            out[key] = jump, len(values)
    return out


def _below(
    tune: Tune,
    mix: np.ndarray,
    x: np.ndarray,
    notes: list[Note],
    bars: tuple[int, int],
    zero: int,
) -> float:
    """How far a voice is below the mix in these bars, in dB, while its notes sound. Drums do not
    count, nor less than a second of notes. At least one note must start in these bars: one held
    from before can have faded, as players leave a note on in place of a rest."""
    first, stop = (bar * tune.rows_per_bar for bar in bars)
    sounds, starts = np.zeros(len(mix), bool), False
    for note in notes:
        a, b = max(first, note.row), min(stop, note.end)
        if a < b and not note.instrument.is_drum:
            sounds[_sample(tune, a, zero) : _sample(tune, b, zero)] = True
            starts |= note.row >= first
    if not starts or sounds.sum() < RATE:
        return 0.0
    whole, alone = mix[sounds], x[sounds]
    return _db(whole - whole.mean()) - _db(alone - alone.mean())


def _quiet(tune: Tune, x: np.ndarray, notes: list[Note], zero: int) -> list[Note]:
    notes = [note for note in notes if not note.instrument.is_drum]
    levels = []
    for note in notes:
        a, b = (_sample(tune, row, zero) for row in (note.row, note.row + note.rows))
        part = x[a : max(b, a + RATE // 8)]
        levels.append(_db(part - part.mean()))
    middle = float(np.median(levels)) if levels else 0.0
    return [note for note, db in zip(notes, levels, strict=True) if db < middle - 12]
