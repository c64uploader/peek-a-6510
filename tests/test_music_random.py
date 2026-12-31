"""Random tunes that mix all features: the C64 player against the registers from Python."""

import random
from pathlib import Path

import pytest
from peek6510 import music
from test_music_player import compare, needs_cl65

TEMPOS = ["1", "2", "2.5", "3.3", "7", "8 6", "3 4", "2.7 1.4", "4 3 3 2", "1.3 1 1 1"]


def values(r: random.Random, name: str) -> str:
    """A list: a start, sometimes a group, and a held part."""

    now, limit = 0, 0xFFF if name == "width" else 0x7FF  # of steps

    def one() -> str:
        nonlocal now
        if name == "wave":
            return r.choice(["11", "21", "41", "81", "40", "13", "51", "80", "09"])
        if name == "adsr":
            return f"{r.randrange(256):02x}/{r.randrange(256):02x}"
        if name == "pitch":
            return r.choice([f"{r.randint(-12, 12):+d}", f"{r.uniform(-9, 9):+.2f}"])
        now = r.randint(0, limit)
        return f"{now:x}"

    def item() -> str:
        nonlocal now
        kind = r.random()
        if name in ("width", "cutoff") and kind < 0.35:
            step, way = r.randint(1, 90), r.choice([1, -1])
            room = (limit - now if way > 0 else now) // step
            if room:
                times = r.randint(1, min(room, 20))
                now += way * step * times
                return f"{'+' if way > 0 else '-'}{step:x}*{times}"
        if name in ("width", "cutoff", "pitch") and kind < 0.5:
            return f"/{one()}:{r.randint(1, 90)}"
        return f"{one()}*{r.randint(1, 9)}"

    out = [one(), *(item() for _ in range(r.randint(0, 3)))]
    if r.random() < 0.2:
        out.append(f"({one()} {item()})x{r.randint(2, 4)}")
    out.append(f"({one()} {item()})*" if r.random() < 0.4 else f"{one()}*")
    if name == "wave" and r.random() < 0.5:
        out.append(f"{one()} {r.choice(['40', '20', '08'])}*{r.randint(1, 4)}")
    if name == "adsr" and r.random() < 0.5:
        out.append(f"{one()}*{r.randint(1, 5)}")
    return " ".join(out)


def sound(r: random.Random, number: int) -> str:
    parts = [f"{name} {values(r, name)}" for name in ("wave", "adsr")]
    kind = r.random()
    if kind < 0.4:
        low, way = r.randrange(0x200, 0x700), r.choice(["+", "+", "-"])
        width = f"width {low:03x}..{low + r.randrange(0x40, 0x800):03x} {way}{r.randint(1, 127):x}"
        parts.append(f"{width} from {low:x} every {r.randint(1, 4)}{' reset' * (way == '-')}")
    elif kind < 0.8:
        parts.append(f"width {values(r, 'width')}")
    if r.random() < 0.4:
        depth = r.choice([f"={r.randint(1, 60):x}", f"{r.uniform(0.05, 2):.2f} rise 9"])
        parts.append(f"vib {2 * r.randint(1, 8)} {depth} after {r.randint(0, 9)}")
    if r.random() < 0.5:
        parts.append(f"filter f{r.randrange(2)}")
    if r.random() < 0.3:
        parts.append(f"glide {r.randint(1, 5)}{r.choice(['', ' now'])}")
    # the first two play chords
    parts.append(f"arp {r.randint(1, 3)}" if number < 2 else f"pitch {values(r, 'pitch')}")
    if r.random() < 0.3:
        parts.append("wait sid")
    return f"sound s{number} {' '.join(parts)}"


def voice(r: random.Random) -> str:
    def note() -> str:
        return f"{r.choice('CDEFGAB')}{r.randint(2, 5)}"

    out, left, before = [], 16, "."  # what the voice plays: nothing, a note, or a chord
    while left:
        rows = min(left, r.randint(1, 9))
        kind = r.choice(["@", "@", "@", "."] if before == "." else ["@", "@", ".", "~", "/", ">"])
        if kind == "@":
            before = r.choice(["note", "chord"])
            tones = " ".join(note() for _ in range(r.randint(2, 5)))
            chord = f"@s{r.randrange(2)} [{tones}]"
            out.append(f"{chord if before == 'chord' else f'@s{r.randrange(5)} {note()}'}:{rows}")
        elif kind == "." or kind in "~/" and before == "chord":
            before = "."
            out.append(f".:{rows}")
        else:
            out.append(f"{kind}{'' if kind == '>' else note()}:{rows}")
        left -= rows
    return " ".join(out)


@needs_cl65
@pytest.mark.parametrize("seed", range(40))
def test_random_tunes(seed: int, tmp_path: Path) -> None:
    r = random.Random(seed)
    lines = [f"tempo {r.choice(TEMPOS)}", "bar 16"]
    lines += ["tick 4914"] * (seed % 4 == 0) + ["end fade"] * (seed % 3 == 0)
    for n in range(2):
        res = r.choice(["8", "0*4 f*"])
        kind = r.choice(["low", "band"])
        lines.append(f"filter f{n} {kind} res {res} cutoff {values(r, 'cutoff')}")
    lines += [sound(r, n) for n in range(5)]
    for n in range(4):
        if n and r.random() < 0.3:
            lines.append(f"tempo {r.choice(TEMPOS)}")
        lines.append(f"v{r.randint(3, 15)} | {' | '.join(voice(r) for _ in range(3))}")
    text = "\n".join(lines)
    assert compare(music.parse(text), tmp_path / "x.sid") == [], text
