"""Technical check of a tune: loudness, attacks and lost notes, as numbers to read.

It hears faults, not music. How to use the numbers: references/music-compose.md.
"""

from __future__ import annotations

import math
import pickle
import re
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .. import sound
from .._text import Text
from ..sound import RATE, RELEASE, Dump, np
from .instrument import FIXED
from .registers import FRAME, note_name, pitch
from .tune import Note, Tune

BURIED = 12  # dB below the mix: in 17 real songs less than 1% of the parts are
# the envelope: cycles for a step at each rate, and how many of them a fall takes, by level
PERIODS = (9, 32, 63, 95, 149, 220, 267, 313, 392, 977, 1954, 3126, 3907, 11720, 19532, 31251)
SLOWER = ((93, 1), (54, 2), (26, 4), (14, 8), (6, 16), (-1, 30))


@dataclass(frozen=True, repr=False)
class Report:
    """Prints as a table. `diff` prints only what a change did."""

    tune: Tune
    first: int  # the measured bars
    last: int
    mix: np.ndarray  # -1..1 at 48 kHz
    loudness: dict[tuple[int, int], tuple[float, ...]]  # (first bar, last bar): dB of all, 1, 2, 3
    attacks: dict[tuple[str, int], tuple[float, float]]  # (instrument, voice): dB to voice 1, ms
    quiet: list[Note]  # 12 dB or more below the other notes of their voice
    buried: list[tuple[int, int, int, float]]  # voice, first bar, last bar, dB below the mix
    late: list[tuple[Note, float]]  # silent for this many ms at the start
    # (instrument, voice): notes that end before its last waveform, all notes, and this waveform
    # with its tick
    cut: dict[tuple[str, int], tuple[int, int, int, int]]
    clashes: dict[tuple[int, int, int], int]  # bar and two pitches a semitone apart: rows

    def rows(self) -> dict[str, str]:
        """The table: what is measured, and the result."""
        out = {}
        for (a, b), values in self.loudness.items():
            mix, *voices = (f"{x:.0f}" if x > -90 else "-" for x in values)
            out[f"dB bars {a}-{b}"] = f"{mix} | {' '.join(voices)}"
        for (name, voice), (db, ms) in sorted(self.attacks.items(), key=lambda x: x[0][1]):
            out[f"attack {name} (voice {voice + 1})"] = f"{db:+.0f} dB in {ms:.0f} ms"
        for (name, voice), (short, n, control, tick) in self.cut.items():
            out[f"cut {name} (voice {voice + 1})"] = (
                f"{short} of {n} notes end before the `{control:02x}` in tick {tick + 1}"
            )
        if self.quiet:
            places = [
                f"voice {x.voice + 1} bar {x.row // self.tune.rows_per_bar + 1}" for x in self.quiet
            ]
            more = " ..." if len(places) > 5 else ""
            out["almost silent"] = f"{len(places)}: {', '.join(places[:5])}{more}"
        for voice, a, b, db in self.buried:
            out[f"hard to hear: voice {voice + 1} bars {a}-{b}"] = f"{db:.0f} dB below the mix"
        found = defaultdict(list)
        for note, ms in self.late:
            found[note.instrument.name, note.voice].append((note, ms))
        for (name, voice), notes in found.items():
            delay = max(ms for _, ms in notes)
            places = [self._place(note) for note, _ in notes[:5]] + ["..."] * (len(notes) > 5)
            out[f"late {name} (voice {voice + 1})"] = (
                f"{len(notes)} of its notes, up to {delay:.0f} ms: {', '.join(places)}"
            )
        if self.clashes:
            places = [
                f"bar {bar} {self._name(a)}-{self._name(b)} {n} rows"
                for (bar, a, b), n in self.clashes.items()
            ]
            more = [f"and {len(places) - 8} more in `clashes`"] if len(places) > 8 else []
            out["semitone clashes"] = ", ".join(places[:8] + more)
        out["C64 (whole tune)"] = self.tune.size
        return out

    def _name(self, number: int) -> str:
        """Eb4 or D#4, as in the score."""
        name = note_name(number)
        for one, other in (("C#", "Db"), ("Eb", "D#"), ("F#", "Gb"), ("G#", "Ab"), ("Bb", "A#")):
            text = self.tune.text
            if name.startswith(one) and len(re.findall(rf"{other}\d", text)) > len(
                re.findall(rf"{one}\d", text)
            ):
                return name.replace(one, other)
        return name

    def _place(self, note: Note) -> str:
        bar, row = divmod(note.row, self.tune.rows_per_bar)
        rest = not any(x.voice == note.voice and x.end == note.row for x in self.tune.notes)
        return f"bar {bar + 1} row {row}" + (" after a rest" if rest else "")

    def __repr__(self) -> str:
        head = f"bars {self.first}-{self.last}; dB: all | voice 1 2 3; attack: next to voice 1"
        return "\n".join([head] + [f"{key}: {value}" for key, value in self.rows().items()])

    def diff(self, before: Report) -> Text:
        """The lines that changed since another check."""
        new, old = self.rows(), before.rows()
        lines = [
            f"{key}: {old.get(key, 'none')} -> {new.get(key, 'none')}"
            for key in [*new, *(key for key in old if key not in new)]
            if new.get(key) != old.get(key)
        ]
        return Text("\n".join(lines) or "nothing changed")


def check(
    tune: Tune, first: int = 1, last: int | None = None, chip: int = 6581, every: int = 4
) -> Report:
    """Render bars `first` to `last` and each voice alone, and measure groups of `every` bars.

    What did not change since the last checks comes from memory."""
    last = last or len(tune.bars)
    dump = tune.dump(first, last)
    end = (dump[-1][0] // tune.tick + 1) * tune.tick
    mix, *voices = _render([(_alone(dump, voice), chip, end) for voice in (None, 0, 1, 2)])
    zero = (first - 1) * tune.rows_per_bar
    notes = [n for n in tune.notes if zero <= n.row < last * tune.rows_per_bar]
    loudness, buried = {}, []
    steady = [_steady(x) for x in (mix, *voices)]
    for n in range(first, last + 1, every):
        stop = min(last, n + every - 1)
        a, b = (_sample(tune, k * tune.rows_per_bar, zero) for k in (n - 1, stop))
        loudness[n, stop] = tuple(sound.level(x[a:b]) for x in steady)
        for voice, x in enumerate(voices):
            low = _below(
                tune, mix, x, [k for k in tune.notes if k.voice == voice], (n - 1, stop), zero
            )
            if low > BURIED:
                buried.append((voice, n, stop, low))
    cut, quiet, late = {}, [], []
    for voice, x in enumerate(voices):
        mine = [note for note in notes if note.voice == voice]
        cut |= _cut(tune, mine)
        quiet += _quiet(tune, x, mine, zero)
        late += _late(tune, dump, mine, zero)
    attacks = _attacks(tune, voices, notes, zero)
    clashes = _clashes(tune, zero, last * tune.rows_per_bar)
    return Report(tune, first, last, mix, loudness, attacks, quiet, buried, late, cut, clashes)


Job = tuple[Dump, int, int]  # dump, chip, end
_cache: dict[int, np.ndarray] = {}  # the newest renders; a voice of 2 minutes takes 25 MB
CACHED = 8


def _alone(dump: Dump, voice: int | None) -> Dump:
    if voice is None:
        return dump
    dump = sound.solo(dump, {voice})
    if not any(reg in (4, 11, 18) and value & 6 for _, reg, value in dump):
        # no sync or ring modulation: the other oscillators can be left out
        dump = [row for row in dump if row[1] // 7 == voice or row[1] > 20]
    return dump


def _render(jobs: list[Job]) -> list[np.ndarray]:
    """One process for each render: the engine holds the interpreter lock, so threads do not help.

    Plain processes, because `multiprocessing` would load the main program again."""
    keys = [hash((tuple(dump), chip, end)) for dump, chip, end in jobs]
    missing = {key: job for key, job in zip(keys, jobs, strict=True) if key not in _cache}
    if missing:
        sound.require("residfp")
        path = [str(Path(__file__).parents[2]), *sys.path]  # pysess loads the package by itself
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
    dump, chip, end = pickle.load(sys.stdin.buffer)
    x = sound.render(dump, chip=chip, end=end)
    sys.stdout.buffer.write(x.astype(np.float32).tobytes())


def _sample(tune: Tune, row: int, zero: int) -> int:
    """Position of a row in the samples, which start at row `zero`."""
    return round((tune.at(row) - tune.at(zero)) * tune.tick / sound.PAL * RATE)


def _db(x: np.ndarray) -> float:
    return 10 * math.log10(float(np.mean(np.square(x))) + 1e-14)


def _steady(x: np.ndarray) -> np.ndarray:
    """Without the slow drift below about 10 Hz, such as the settling at the start of a tune."""
    size = RATE // 20
    n = len(x) // size
    if n < 2:
        return x
    means = x[: n * size].reshape(n, size).mean(axis=1)
    return x - np.interp(np.arange(len(x)), (np.arange(n) + 0.5) * size, means)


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


def _cut(tune: Tune, notes: list[Note]) -> dict[tuple[str, int], tuple[int, int, int, int]]:
    """Sounds with notes too short for all of their waveforms, such as a snare without its noise."""
    found = defaultdict(list)
    for note in notes:
        ins = note.instrument
        length = tune.at(note.end) - tune.at(note.row)
        found[ins, note.voice].append(max(1, length - max(1, ins.end)))
    out = {}
    for (ins, voice), lengths in found.items():
        values = ins.control.values
        changes = [j for j in range(1, len(values)) if (values[j] ^ values[j - 1]) & 0xF0]
        if changes and (short := sum(length <= changes[-1] for length in lengths)):
            out[ins.name, voice] = short, len(lengths), values[changes[-1]], changes[-1]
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


def _late(tune: Tune, dump: Dump, notes: list[Note], zero: int) -> list[tuple[Note, float]]:
    """Notes of one voice that stay silent for more than 12 ms, because their envelope waits.

    From the registers, not from the sound: the first wave of a low note can take longer."""
    if not notes:
        return []
    found = {
        int(at // tune.tick): ms for at, ms, level in waits(dump, notes[0].voice) if level < 64
    }
    starts = (
        (note, round(tune.at(note.row) - tune.at(zero)))
        for note in notes
        if not note.instrument.wait
    )
    return [(note, found[tick]) for note, tick in starts if found.get(tick, 0) > 12]


def waits(dump: Dump, voice: int) -> list[tuple[float, float, int]]:
    """Each attack of a voice: its cycle, the ms until the envelope rises, and its level before.

    A counter goes up in every cycle, and the envelope moves when it is equal to the period of the
    present rate. If it is above a new, shorter period, it first has to go round, at 32768."""
    out = []
    count = part = level = attack = decay = sustain = release = 0
    now, state, since = 0.0, "release", None
    rows = [(at, reg - 7 * voice, value) for at, reg, value in dump if reg // 7 == voice]
    for at, reg, value in [*rows, (dump[-1][0], -1, 0)]:
        while True:
            period = PERIODS[{"attack": attack, "decay": decay, "release": release}[state]]
            need = (period - count) % 32768 or 32768
            if now + need > at:
                count, now = int(count + at - now) % 32768, at
                break
            now, count = now + need, 0
            if state == "attack":
                if since is not None:
                    out.append((since, (now - since - period) / sound.PAL * 1000, level))
                    since = None
                level, part = min(255, level + 1), 0
                state = "decay" if level == 255 else state
            elif level == 0 or state == "decay" and level == 17 * sustain:
                # Nothing changes until the next write. A sustain that is raised above the level
                # does not lift it: it falls to 0
                now += (at - now) // period * period
            else:
                part += 1
                if part >= next(n for above, n in SLOWER if level > above):
                    level, part = level - 1, 0
        if reg == 5:
            attack, decay = value >> 4, value & 15
        elif reg == 6:
            sustain, release = value >> 4, value & 15
        elif reg == 4 and value & 1 and state == "release":
            state, since = "attack", at
        elif reg == 4 and not value & 1:
            if since is not None:  # over before the envelope rises
                out.append((since, (at - since) / sound.PAL * 1000, level))
            state, since = "release", None
    return out


def _clashes(tune: Tune, first: int, last: int) -> dict[tuple[int, int, int], int]:
    """Rows in which two voices hold notes a semitone apart, also in different octaves.

    It takes the pitches from the registers, so a table arpeggio counts with all its notes."""
    states = tune.registers()
    lines = [np.round(pitch(states, voice)).astype(int) for voice in range(3)]
    held: dict[int, list[set[int]]] = defaultdict(list)
    for note in tune.notes:
        ins = note.instrument
        if ins.is_drum or min(ins.pitch[j] for j in (8, 9, 10)) >= FIXED:
            continue
        start, stop = tune.at(note.row), min(tune.at(note.end), len(states))
        if ins.envelope.values[-1] & 0xFF < 0x10:  # it fades to nothing with its decay
            stop = min(stop, start + RELEASE[ins.decay] * FRAME // tune.tick)
        control = states[start:stop, 7 * note.voice + 4]
        heard = (control & 1 > 0) & (control & 0x70 > 0) & (control & 0x88 == 0)
        heard[:3] = False  # an attack can have other pitches
        line = lines[note.voice][start:stop]
        values, ticks = np.unique(line[heard], return_counts=True)
        # not what a slide passes on its way
        steady = values[ticks >= max(2, 0.15 * heard.sum())]
        for row in range(max(note.row, first), min(note.end, last)):
            part = slice(max(0, tune.at(row) - start), max(0, tune.at(row + 1) - start))
            if now := set(line[part][heard[part]].tolist()) & set(steady.tolist()):
                held[row].append(now)
    out: dict[tuple[int, int, int], int] = defaultdict(int)
    for row, voices in held.items():
        pairs = {
            (min(a, b), max(a, b))
            for i, one in enumerate(voices)
            for other in voices[i + 1 :]
            for a in one
            for b in other
            if (a - b) % 12 in (1, 11)
        }
        for a, b in pairs:
            out[row // tune.rows_per_bar + 1, a, b] += 1
    return dict(sorted(out.items(), key=lambda item: (-item[1], item[0])))
