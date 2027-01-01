"""A SID that speaks and sings any English text.

    from peek6510 import voice

    v = voice.Voice("Title")
    v.say("hello there")
    v.save("new.tune", "new.mp3", "new.sid", "new.prg")
    voice.listen("new.tune")    # what speech recognisers understand

Guide: references/voice.md.
"""

from __future__ import annotations

from .hearing import listen
from .singer import Voice

__all__ = ["Voice", "listen"]
