"""What a transcript says about the sound itself. Needs numpy and pyresidfp."""

import re

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyresidfp")

from peek6510 import music  # noqa: E402

HEAD = "tempo 6\nbar 8\n"


def lines(score: str, name: str) -> list[list[str]]:
    """The line `name` of each sound: one list of digits until the gate goes off, one after it."""
    text = str(music.transcribe(music.parse(HEAD + score)).sounds())
    out = []
    for line in re.findall(rf"^  {name} +(.*)$", text, re.M):
        parts = re.sub(r";.*", "", line).split("|")
        out.append([spread(x) for x in (*parts, "")[:2]])
    return out


def spread(text: str) -> str:
    return "".join(x[0] * int(x[2:] or 1) for x in text.split())


def one(adsr: str, more: str = "", wave: str = "41*4 40*") -> str:
    return f"sound a wave {wave} {adsr and 'adsr ' + adsr} width 800 {more}\n" + (
        "| @a C4:4 E4:4 | . | .\n" * 2
    )


def test_a_note_that_rings_and_one_that_stops() -> None:
    (rings,), (stops,) = (lines(one(x), "loud") for x in ("00/fa", "00/f0"))
    assert len(rings[1]) > 12 and rings[1][:12] == "".join(sorted(rings[1][:12], reverse=True))
    assert int(rings[1][8], 16) > 3
    assert stops[1].rstrip("0123")[1:] == ""  # the gate is off just as long: nothing is heard


def test_a_softer_sound_has_lower_digits() -> None:
    score = (
        "sound a wave 41* adsr 00/f0 width 800\nsound b wave 41* adsr 00/40 width 800\n"
        + "| @a C4:4 @b C4:4 | . | .\n" * 2
    )
    loud, soft = lines(score, "loud")
    # 4 of 15 is 11.5 dB less: 4 steps of 3 dB
    assert int(loud[0][8], 16) - int(soft[0][8], 16) == 4


def test_a_filter_that_closes_is_heard() -> None:
    score = "filter f low res 0 cutoff 700 -58*20 +0*\n" + one("00/f0", "filter f", "21*")
    score = score.replace("C4", "C2").replace("E4", "E2")
    ((bright, _),) = lines(score, "bright")
    assert int(bright[2], 16) >= int(bright[-1], 16) + 2
    ((loud, _),) = lines(score.replace("C2", "C6").replace("E2", "E6"), "loud")
    assert (
        int(loud[4], 16) > int(loud[-1], 16) + 1
    )  # although the gate and the envelope stay as they are


def test_low_notes_do_not_waver() -> None:
    ((loud, _),) = lines(one("00/f0", wave="41*").replace("C4", "C1").replace("E4", "C1"), "loud")
    assert len(set(loud[3:-1])) == 1


def test_the_loudest_voice_is_the_measure() -> None:
    """So the digits of all voices can be compared."""
    score = (
        "sound a wave 41* adsr 00/f0 width 800\nsound b wave 11* adsr 00/40\n"
        + "| @a C4:4 E4:4 | @b C5:4 E5:4 | .\n" * 2
    )
    one, two = lines(score, "loud")
    front, back = sorted((one, two), reverse=True)
    assert front[0][6] in "ef" and int(back[0][6], 16) < 11
