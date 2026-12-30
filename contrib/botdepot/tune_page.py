"""Make a page to look at, hear and comment on a tune, or to compare two. For BotDepot.

uv run --all-extras contrib/botdepot/tune_page.py page.html new.tune
uv run --all-extras contrib/botdepot/tune_page.py page.html original.sid read.tune --seconds 60
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import tempfile
from base64 import b64encode
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from peek6510 import sound, transcribe, tune

TEMPLATE = Path(__file__).with_name("timeline.html")
MAX_BYTES = 10_000_000  # the most that BotDepot shows


class Source:
    """A .tune or .sid file: its registers at each call of the player, and its sound."""

    def __init__(self, path: Path, seconds: float | None) -> None:
        self.bars: list[float] = []
        self.labels: list[tuple[float, float, str]] = []
        if path.suffix == ".sid":
            run = sound.run_sid(path, seconds=seconds or 60)
            self.title, self.log, self.tick, self.clock = run.title, run.log, run.tick, run.clock
            self.seconds = seconds or 60.0
        else:
            t = tune.load(path)
            self.title, self.log, self.tick, self.clock = path.stem, t.log(), t.tick, sound.PAL
            self.seconds = min(t.seconds, seconds or t.seconds)
            starts = (t.at(i * t.rows_per_bar) * t.tick / self.clock for i in range(len(t.bars)))
            self.bars = [round(s, 3) for s in starts if s < self.seconds]
            starts = (
                t.at((bar - 1) * t.rows_per_bar) * t.tick / self.clock
                for bar in t.sections.values()
            )
            begins = [*starts, self.seconds]
            pairs = zip(begins, begins[1:], strict=False)
            for name, (a, b) in zip(t.sections, pairs, strict=True):
                if a < self.seconds:
                    self.labels.append((a, min(b, self.seconds) - a, name))

    def states(self) -> np.ndarray:
        return transcribe._ticks(self.log, self.tick, 0)[0]

    def skip(self, ticks: int) -> None:
        """Leave out silence at the start; what was written in it still counts."""
        cycles = ticks * self.tick
        self.log = [(max(0, c - cycles), reg, value) for c, reg, value in self.log]
        gone = cycles / self.clock
        self.seconds -= gone
        self.bars = [round(s - gone, 3) for s in self.bars if 0 <= s - gone < self.seconds]
        cut = ((max(0, a - gone), a + n - gone, name) for a, n, name in self.labels)
        self.labels = [(a, b - a, name) for a, b, name in cut if b > a]

    def events(self, voice: int) -> list[list[float | None]]:
        """[start, length, pitch in semitones], with None for noise."""
        end = int(self.seconds * self.clock / self.tick)
        states = self.states()[:end]
        step = max(1, round(self.clock / self.tick / 50))  # 50 looks a second are enough
        control, count = states[:, 7 * voice + 4], np.arange(len(states))
        # From every tick, so that a gate open only between two looks counts too
        opened = np.maximum.accumulate(np.where(control & 1, count, -(10**6)))
        release = np.array(transcribe.RELEASE)[states[:, 7 * voice + 6] & 15]
        release = release / 50 * self.clock / self.tick
        heard = count - opened <= release * 0.6 + step
        heard &= (control & 0xF0 > 0) & (control & 8 == 0)
        states, control, heard = states[::step], control[::step], heard[::step]
        dt = step * self.tick / self.clock
        pitch = np.round(transcribe._pitch(states, voice) * 2) / 2
        out: list[list[Any]] = []
        for i in np.flatnonzero(heard):
            value = None if control[i] & 0x80 else float(pitch[i])
            if out and out[-1][0] + out[-1][1] == i and out[-1][2] == value:
                out[-1][1] += 1
            else:
                out.append([int(i), 1, value])
        return [[round(a * dt, 4), round(n * dt, 4), value] for a, n, value in out]

    def sounds(self) -> list[np.ndarray]:
        """All voices together, then each alone; equally loud in all sources, to compare fairly."""
        logs = [self.log, *(sound.solo(self.log, [voice]) for voice in range(3))]
        with ProcessPoolExecutor(4) as pool:
            end = int(self.seconds * self.clock)
            jobs = [pool.submit(sound.render, log, clock=self.clock, end=end) for log in logs]
            tracks = [job.result() for job in jobs]
        loud = float(np.sqrt(np.mean(tracks[0] ** 2)))
        peak = max(float(np.abs(x).max()) for x in tracks)  # one voice can be higher than all
        return [x * min(0.13 / loud, 0.95 / peak) for x in tracks] if loud > 0 else tracks


def levels(versions: list[list[np.ndarray]]) -> list[list[str]]:
    """How loud each voice is, 20 times a second: from 0, silent, to z, in steps of 1.2 dB."""
    size = sound.RATE // 20
    power = [
        [[float(np.std(x[i : i + size])) for i in range(0, len(x), size)] for x in voices]
        for voices in versions
    ]
    top = max(1e-4, *(p for voices in power for voice in voices for p in voice))  # less is silence
    steps = [
        [np.clip(np.round(35 + 20 * np.log10(np.array(p) / top + 1e-9) / 1.2), 0, 35) for p in v]
        for v in power
    ]
    return [["".join(np.base_repr(int(n), 36).lower() for n in p) for p in v] for v in steps]


def mp3(x: np.ndarray, rate: int) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        wav, out = Path(d, "x.wav"), Path(d, "x.mp3")
        sound.write_wav(wav, x)
        command = ["ffmpeg", "-v", "error", "-i", wav, "-ac", "1", "-b:a", f"{rate}k", out]
        subprocess.run(command, check=True)
        return out.read_bytes()


def align(a: Source, b: Source) -> None:
    """Make two versions of one tune start together: one may begin some calls later."""
    if a.tick != b.tick:
        return
    x, y = a.states(), b.states()
    keep = [0, 1, 4, 7, 8, 11, 14, 15, 18]  # pitch and waveform

    def alike(k: int) -> float:
        p, q = x[max(0, k) :][:1500], y[max(0, -k) :][:1500]
        n = min(len(p), len(q))
        return float((p[:n, keep] == q[:n, keep]).mean()) if n > 50 else 0.0

    late = max(range(-400, 401), key=lambda k: (alike(k), -abs(k)))
    (a if late > 0 else b).skip(abs(late))


def fill(data: dict[str, Any], sounds: dict[str, bytes]) -> str:
    """The template with its three places filled in."""
    page = TEMPLATE.read_text()
    audio = (
        f'<script id="{name}" type="text/plain">{b64encode(mp3).decode()}</script>'
        for name, mp3 in sounds.items()
    )
    text = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    places = {
        "<title>": f"<title>{html.escape(data['name'])}</title>",
        '<script id="data"': f'<script id="data" type="application/json">{text}</script>',
        '<script id="audio"': "\n".join(audio),
    }
    for start, new in places.items():
        whole = rf"(?ms)^{re.escape(start)}.*?</\w+>$"
        page, n = re.subn(whole, lambda _, new=new: new, page)
        if n != 1:
            raise ValueError(f"the template has {n} places that begin with {start}")
    return page


def make(
    paths: list[Path],
    seconds: float | None = None,
    name: str | None = None,
    labels: tuple[str, str] = ("Original", "New"),
) -> str:
    """The page for one tune, or for two versions of it with the reference first."""
    if len(paths) not in (1, 2):
        raise ValueError("give one tune, or two to compare")
    sources = [Source(path, seconds) for path in paths]
    if len(sources) == 2:
        align(*sources)
    title = name or sources[0].title
    names = labels if len(sources) == 2 else (title,)
    tracks = [s.sounds() for s in sources]
    meters = levels([voices for _, *voices in tracks])
    versions: list[dict[str, Any]] = [
        {
            "name": label,
            "seconds": round(s.seconds, 2),
            "audio": f"audio{i}",
            "parts": [f"audio{i}-{voice}" for voice in range(3)],
            "levels": meters[i],
            "events": [s.events(voice) for voice in range(3)],
        }
        for i, (label, s) in enumerate(zip(names, sources, strict=True))
    ]
    sections = sources[-1].labels or sources[0].labels
    data = {
        "name": title,
        "lanes": ["Voice 1", "Voice 2", "Voice 3"],
        "versions": versions,
        "bars": sources[-1].bars or sources[0].bars,
        "labels": [
            [round(a, 3), round(n, 3), text] for a, n, text in sections if len(sections) > 1
        ],
    }
    rate = 72 if max(s.seconds for s in sources) > 80 else 128
    alone = 56 if sum(s.seconds for s in sources) < 160 else 40  # two minutes twice must fit
    sounds = {}
    for version, (whole, *voices) in zip(versions, tracks, strict=True):
        sounds[version["audio"]] = mp3(whole, rate)
        sounds |= {part: mp3(x, alone) for part, x in zip(version["parts"], voices, strict=True)}
    page = fill(data, sounds)
    if len(page) > MAX_BYTES:
        raise ValueError(f"the page has {len(page) / 1e6:.1f} MB, more than 10: use --seconds")
    return page


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("page", type=Path, help="the .html file to write")
    parser.add_argument("tunes", type=Path, nargs="+", help=".tune or .sid; two to compare")
    parser.add_argument("--seconds", type=float, help="only the start (a .sid: 60 by default)")
    parser.add_argument("--name", help="shown above the notes, and in every comment")
    parser.add_argument("--labels", nargs=2, default=("Original", "New"), help="for two versions")
    args = parser.parse_args()
    if args.page.suffix != ".html":
        parser.error("the first name is the page to write, and ends in .html")
    if len(args.tunes) > 2:
        parser.error("give one tune, or two to compare")
    page = make(args.tunes, args.seconds, args.name, tuple(args.labels))
    args.page.write_text(page)
    print(f"{args.page}: {len(page) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
