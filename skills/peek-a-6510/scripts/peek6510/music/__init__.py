"""Compose SID music as text, also with other music as a reference.

    from peek6510 import music

    print(music.transcribe("reference.sid"))  # any SID music as text, to learn from
    t = music.load("new.tune")                # a SID score
    t.check()
    t.export("new.sid", "new.prg", "new.mp3")

Guide: references/music.md. The SID score language: references/music-score.md.
"""

from __future__ import annotations

from .score import TuneError, load, parse
from .transcript import Transcript, transcribe
from .tune import Tune

__all__ = ["Transcript", "Tune", "TuneError", "load", "parse", "transcribe"]
