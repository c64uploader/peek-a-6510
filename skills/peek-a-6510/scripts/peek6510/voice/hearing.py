"""Blind test: two speech recognisers write down the words of a tune without knowing them."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from .. import music, sound
from .._text import Text
from ..music import Tune
from ..sound import np
from .singer import CHIP

RATE = 16000  # Hz, for the recognisers
TIMES = 2  # each line, with more silence before it each time: what is right only once is luck
WHISPER = "mlx-whisper==0.4.3"

NUMBERS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
TENS = (
    "",
    "",
    *(f"{n}ty " for n in ("twen", "thir", "for", "fif", "six", "seven", "eigh", "nine")),
)
# Two ways to write the same
SAME = {str(n): word for n, word in enumerate(NUMBERS)} | {
    "too": "to",
    "two": "to",
    "2": "to",
    "its": "it is",
    "im": "i am",
    "dont": "do not",
    "ok": "okay",
    "gonna": "going to",
    "youre": "you are",
    "well": "we will",
    "goodbye": "good bye",
    "see": "sea",
    "wont": "will not",
    "cant": "can not",
    "cannot": "can not",
    "wheres": "where is",
    "thats": "that is",
}


def listen(path: str | Path, *names: str) -> Text:
    """How much of each line is understood, what was heard, and the words that were missed.

    `names`: only these lines, such as `SING2`. Needs a Mac with Apple silicon and uv. The first
    time it downloads the recognisers, about 2 GB."""
    tune = music.load(path)
    lines = dict(re.findall(r"^(\w+):\n# words: (.*)$", tune.text, re.M))
    if lost := [name for name in names if name not in lines]:
        raise ValueError(f"no line {', '.join(lost)}; lines: {' '.join(lines) or 'none'}")
    wanted = {name: text for name, text in lines.items() if not names or name in names}
    if not wanted:
        raise ValueError(f"{path} has no words")
    if (platform.system(), platform.machine()) != ("Darwin", "arm64") or not shutil.which("uv"):
        raise RuntimeError("needs a Mac with Apple silicon, and uv. Ask the user to listen")
    heard = _recognise({name: _render(tune, name) for name in wanted})
    return _report(wanted, heard)


def _render(tune: Tune, name: str) -> np.ndarray:
    """The bars of a line at 16 kHz, without what the recognisers do not use."""
    bars = [n for n, bar in enumerate(tune.bars, 1) if bar.label.rsplit(".", 1)[0] == name]
    x = tune.render(bars[0], bars[-1], chip=CHIP)
    spectrum = np.fft.rfft(x - np.median(x))
    hz = np.fft.rfftfreq(len(x), 1 / sound.RATE)
    spectrum[(hz < 40) | (hz > 7800)] = 0
    x = np.fft.irfft(spectrum, len(x))[:: sound.RATE // RATE]
    return (x / max(float(abs(x).max()), 1e-9) * 0.9).astype("f4")


def _recognise(lines: dict[str, np.ndarray]) -> dict[str, list[str]]:
    """What each recogniser heard each time. It runs in an environment of its own."""
    with tempfile.TemporaryDirectory() as folder:
        for name, x in lines.items():
            for time in range(TIMES):
                silence = np.zeros(4800 + 3100 * time, "f4")
                np.save(Path(folder, f"{name}-{time}.npy"), np.r_[silence, x])
        script = str(Path(__file__).with_name("whisper_mlx.py"))
        command = ["uv", "run", "--quiet", "--no-project", "--python", "3.12", "--with", WHISPER]
        done = subprocess.run(
            [*command, "python", script, folder],
            capture_output=True,
            text=True,
            env=os.environ | {"HF_HUB_DISABLE_TELEMETRY": "1"},
        )
        answer = Path(folder, "heard.json")
        if done.returncode or not answer.exists():
            raise RuntimeError(f"the recognisers failed: {done.stderr[-800:]}")
        return json.loads(answer.read_text())


def _report(lines: dict[str, str], heard: dict[str, list[str]]) -> Text:
    out, clear = [], []
    right_of_all = count_of_all = 0
    for name, text in lines.items():
        words, right = _plain(text), Counter()
        for answer in heard[name]:
            matcher = SequenceMatcher(None, words, _plain(answer), autojunk=False)
            for block in matcher.get_matching_blocks():
                right.update(range(block.a, block.a + block.size))
        times = len(heard[name])
        right_of_all += right.total()
        count_of_all += len(words) * times
        if right.total() == len(words) * times:
            clear.append(name)
            continue
        missed = [
            f"{w} {times - right[i]}/{times}" for i, w in enumerate(words) if right[i] < times
        ]
        out.append(f"{name} {100 * right.total() // (len(words) * times)} %: {text}")
        out += [f"  heard: {answer[:200]}" for answer in dict.fromkeys(heard[name])]
        out.append(f"  missed: {', '.join(missed)}")
    if clear:
        out.append(f"all words understood: {' '.join(clear)}")
    out.append(f"{100 * right_of_all // max(1, count_of_all)} % of the words")
    return Text("\n".join(out))


def _plain(text: str) -> list[str]:
    words = re.sub(r"[^a-z0-9 ]", "", text.lower().replace("-", " ")).split()
    words = [
        TENS[int(w[0])] + w[1:].strip("0") if re.fullmatch("[2-9][0-9]", w) else w for w in words
    ]
    words = re.sub(r"(y )([1-9])\b", lambda m: m[1] + NUMBERS[int(m[2])], " ".join(words)).split()
    return " ".join(SAME.get(word, word) for word in words).split()
