"""English words as phonemes, from the CMU dictionary: https://github.com/cmusphinx/cmudict

It is downloaded once, on first use, in one fixed version: a song sounds the same later."""

from __future__ import annotations

import hashlib
import os
import re
import urllib.request
from collections.abc import Mapping
from functools import cache
from pathlib import Path

VERSION = "74790861f652b15e4ac49015a90074ad62a27690"
URL = f"https://raw.githubusercontent.com/cmusphinx/cmudict/{VERSION}/cmudict.dict"
SHA256 = "81917843c7f44ce2b094ac63873c2c7a4cf802040792c455ba3ca406891c3d22"
# Clearer on the SID, or with the usual number of syllables
BETTER = {"every": "EH1 V R IY0", "our": "AW1 R", "ours": "AW1 R Z"}


def path() -> Path:
    folder = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(folder, "peek-a-6510", f"cmudict-{VERSION[:8]}.dict")


@cache
def dictionary() -> dict[str, str]:
    """{word: its phonemes}. Of several pronunciations the first."""
    file = path()
    if not file.exists():
        _download(file)
    words = {}
    for line in file.read_text(encoding="utf-8").splitlines():
        word, _, phonemes = line.split("#")[0].strip().partition(" ")
        words[word] = phonemes  # others are called `word(2)`
    return words | BETTER


def _download(file: Path) -> None:
    try:
        with urllib.request.urlopen(URL, timeout=30) as answer:
            data = answer.read()
    except OSError as error:
        raise RuntimeError(f"no dictionary ({error}): save {URL} as {file}") from None
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise RuntimeError(f"{URL} is not the file that was expected")
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_suffix(f".{os.getpid()}")
    part.write_bytes(data)
    part.replace(file)


def spell(text: str, own: Mapping[str, str]) -> list[tuple[str, str | None]]:
    """`my robot.`: [("my", "M AY1"), ("robot", "R OW1 B AA2 T"), (".", None)].

    `own`: words that are not in the dictionary, or are said in another way here."""
    text = text.replace("’", "'")
    if bad := re.findall(r"[^\sA-Za-z'.,!?;:\"()-]+", text):
        raise ValueError(f"cannot read `{'`, `'.join(bad)}`: write numbers and signs as words")
    out: list[tuple[str, str | None]] = []
    lost = []
    for word, stop in re.findall(r"([A-Za-z']+)|([.,!?;:])", text):
        word = word.lower()
        if stop:
            out.append((stop, None))
        elif phonemes := _find(word, own) or _find(word.strip("'"), own):
            out.append((word, phonemes))
        else:
            lost.append(word)
    if lost:
        raise ValueError(
            f"not in the dictionary: {', '.join(lost)}. "
            f'Write the phonemes: Song(..., words={{"{lost[0]}": "..."}})'
        )
    return out


def _find(word: str, own: Mapping[str, str]) -> str | None:
    return own.get(word) or dictionary().get(word)
