"""A SID that speaks and sings any English text.

    from peek6510 import speech

    s = speech.Song("Title")
    s.say("hello there")
    s.save("new.tune", "new.mp3", "new.sid", "new.prg")
    speech.listen("new.tune")    # what speech recognisers understand

Guide: references/speech.md.
"""

from __future__ import annotations

from .hearing import listen
from .song import Song

__all__ = ["Song", "listen"]
