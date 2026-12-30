"""Create a BotDepot page from a JSON file. README.md documents the format.

uv run --all-extras contrib/botdepot/make_page.py page.json page.html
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
            return balance([job.result() for job in jobs])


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


def check(what: str, given: dict[str, Any], known: set[str], needed: set[str]) -> None:
    if unknown := sorted(given.keys() - known):
        raise ValueError(f"{what}: unknown {', '.join(unknown)}; known: {', '.join(sorted(known))}")
    if missing := sorted(needed - given.keys()):
        raise ValueError(f"{what}: {', '.join(missing)} missing")


def decode(path: Path) -> np.ndarray:
    """Any sound file that ffmpeg reads, as mono samples."""
    if not path.exists():
        raise ValueError(f"{path}: no such file")
    with tempfile.TemporaryDirectory() as d:
        wav = Path(d, "x.wav")
        command = ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sound.RATE), wav]
        subprocess.run(command, check=True)
        return sound.read_wav(wav)


def balance(tracks: list[np.ndarray]) -> list[np.ndarray]:
    """The same gain for all tracks, so that the first is equally loud in every version."""
    loud = float(np.sqrt(np.mean(tracks[0] ** 2)))
    peak = max(float(np.abs(x).max()) for x in tracks)  # one voice can be higher than the mix
    return [x * min(0.13 / loud, 0.95 / peak) for x in tracks] if loud > 0 else tracks


def is_event(event: Any) -> bool:
    if not isinstance(event, list) or len(event) not in (3, 4):
        return False
    start, length, value, *name = event
    numbers = [start, length] if value is None else [start, length, value]
    return (
        all(isinstance(n, int | float) for n in numbers)
        and length >= 0
        and all(isinstance(n, str) for n in name)
    )


def events_of(given: Any, folder: Path, lanes: int) -> list[list[list[Any]]]:
    if isinstance(given, str):
        given = json.loads((folder / given).read_text())
    if not isinstance(given, list) or len(given) != lanes:
        raise ValueError(f"events: must have one list for each of the {lanes} lanes")
    for lane in given:
        for event in lane if isinstance(lane, list) else [lane]:
            if not is_event(event):
                raise ValueError(f'events: {event} is not [start, length, value] or [..., "name"]')
    return [sorted(lane, key=lambda event: event[0]) for lane in given]


FIELDS = {"name", "versions", "lanes", "labels", "bars", "seconds"}
LOOK = {"unit", "oneScale", "clockFrom", "same", "scale", "skip"}  # used by the page as they are


def named(labels: Any, sections: list[tuple[float, float, str]]) -> list[Any]:
    """The labels of a tune: its sections, some of them renamed, or a list from the JSON file."""
    if labels is None:
        return sections if len(sections) > 1 else []
    if isinstance(labels, dict):
        check("labels", labels, {name for _, _, name in sections}, set())
        return [(start, length, labels.get(name, name)) for start, length, name in sections]
    return labels


def from_tunes(spec: dict[str, Any], folder: Path) -> tuple[dict[str, Any], list[Any]]:
    """The data of the page, and for each version its sounds: the mix, then each voice."""
    sources = [Source(folder / v["tune"], spec.get("seconds")) for v in spec["versions"]]
    if len(sources) == 2:
        align(*sources)
    data = {
        "lanes": spec.get("lanes", ["Voice 1", "Voice 2", "Voice 3"]),
        "bars": spec.get("bars", sources[-1].bars or sources[0].bars),
        "labels": named(spec.get("labels"), sources[-1].labels or sources[0].labels),
        "versions": [
            {"seconds": s.seconds, "events": [s.events(voice) for voice in range(3)]}
            for s in sources
        ],
    }
    if len(data["lanes"]) != 3:
        raise ValueError("lanes: a tune has 3")
    return data, [s.sounds() for s in sources]


def from_files(spec: dict[str, Any], folder: Path) -> tuple[dict[str, Any], list[Any]]:
    """The same for data that is not a tune."""
    lanes, versions, tracks = spec["lanes"], [], []
    if not 1 <= len(lanes) <= 6:
        raise ValueError("lanes: give 1 to 6")
    if isinstance(spec.get("labels"), dict):
        raise ValueError("labels: only a tune has sections; give a list of [start, length, text]")
    for i, version in enumerate(spec["versions"]):
        events, parts = events_of(version["events"], folder, len(lanes)), version.get("parts", [])
        if parts and ("audio" not in version or len(parts) != len(lanes)):
            raise ValueError(f"version {i + 1}: parts needs audio, and one file for each lane")
        paths = [version["audio"], *parts] if "audio" in version else []
        track = balance([decode(folder / path) for path in paths]) if paths else []
        end = max((e[0] + e[1] for lane in events for e in lane), default=0)
        seconds = spec.get("seconds", max(end, len(track[0]) / sound.RATE if track else 0))
        if seconds <= 0:
            raise ValueError(f"version {i + 1}: no events, no sound and no seconds")
        versions.append({"seconds": seconds, "events": events})
        tracks.append([x[: int(seconds * sound.RATE)] for x in track])
    if len({len(track) for track in tracks}) > 1:
        raise ValueError("versions: both need the same kinds of sound files, or none")
    rest = {"bars": spec.get("bars", []), "labels": spec.get("labels", [])}
    return {"lanes": lanes, "versions": versions, **rest}, tracks


def make(spec: dict[str, Any], folder: Path) -> str:
    """The page that `spec` describes; paths in it are relative to `folder`."""
    check("page", spec, FIELDS | LOOK, {"name", "versions"})
    given = spec["versions"]
    if len(given) not in (1, 2):
        raise ValueError("versions: give one or two")
    tunes = any("tune" in version for version in given)
    for i, version in enumerate(given):
        needed = {"tune" if tunes else "events"} | ({"name"} if len(given) == 2 else set())
        known = {"name", "tune"} if tunes else {"name", "events", "audio", "parts"}
        check(f"version {i + 1}", version, known, needed)
    if not tunes:
        check("page", spec, FIELDS | LOOK, {"lanes"})
    data, tracks = (from_tunes if tunes else from_files)(spec, folder)
    data |= {"name": spec["name"], **{key: spec[key] for key in LOOK & spec.keys()}}
    data["labels"] = [[round(a, 3), round(n, 3), text] for a, n, text in data["labels"]]
    lengths = [version["seconds"] for version in data["versions"]]
    whole = 72 if max(lengths) > 80 else 128
    alone = 56 if sum(lengths) < 160 else 40  # two minutes twice must fit
    sounds: dict[str, bytes] = {}
    for i, (version, track) in enumerate(zip(data["versions"], tracks, strict=True)):
        version["name"] = given[i].get("name", spec["name"])
        version["seconds"] = round(version["seconds"], 2)
        ids = [f"audio{i}", *(f"audio{i}-{n}" for n in range(len(track) - 1))]
        if track:
            version["audio"] = ids[0]
        if len(track) > 1:
            version["parts"] = ids[1:]
        rates = [whole] + [alone] * len(track)
        sounds |= {id: mp3(x, rate) for id, x, rate in zip(ids, track, rates, strict=False)}
    if len(tracks[0]) > 1:
        for version, meters in zip(data["versions"], levels([t[1:] for t in tracks]), strict=True):
            version["levels"] = meters
    page = fill(data, sounds)
    if len(page) > MAX_BYTES:
        raise ValueError(f"the page has {len(page) / 1e6:.1f} MB, more than 10: set seconds")
    return page


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("spec", type=Path, help="the .json file to read")
    parser.add_argument("page", type=Path, help="the .html file to write")
    args = parser.parse_args()
    if args.page.suffix != ".html":
        parser.error("the second file must be .html")
    try:
        page = make(json.loads(args.spec.read_text()), args.spec.parent)
    except (ValueError, OSError) as error:  # also mistakes in the JSON or in a tune
        parser.exit(1, f"{args.spec}: {error}\n")
    args.page.write_text(page)
    print(f"{args.page}: {len(page) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
