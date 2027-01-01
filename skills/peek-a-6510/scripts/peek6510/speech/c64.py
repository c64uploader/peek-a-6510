"""A .prg or .sid of a tune with any number of sounds: PAL, 8580.

Words need more sounds than the player of `peek6510.music` has numbers for. This one stores the
register changes of each voice, and passages that come again only once."""

from __future__ import annotations

import subprocess
import tempfile
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from ..music import Tune
from ..music.registers import FRAME
from ..sound import Dump

PLAYER = Path(__file__).with_name("stream.s")
STREAMS = ((0, 7), (7, 7), (14, 7), (21, 4))  # first register, and how many
STATE = ("plo", "phi", "rlo", "rhi", "wait", "left")
TOP = 0xD000  # the program ends below the I/O area

PROGRAM = """
.word $0801
.org $0801
    .word basicend, 10
    .byte $9e, "2064", 0
basicend:
    .word 0
    .res $0810 - *, 0
    sei
    lda #$36            ; RAM in place of BASIC
    sta $01
    lda #0
    sta $d020
    sta $d021
    ldx #0
:   lda text,x
    beq :+
    jsr $ffd2
    inx
    bne :-
:   jsr init
loop:
    lda #$f8            ; once in a frame
:   cmp $d012
    bne :-
    jsr play
    lda #$f8
:   cmp $d012
    beq :-
    bne loop
"""
SID = """
.word $1000
.org $1000
    jmp init
    jmp play
"""
LAYOUT = """
MEMORY { ALL: start = 0, size = $10000, file = %O; }
SEGMENTS { CODE: load = ALL, type = rw; }
"""

Entry = bytes  # as in stream.s
Repeat = tuple[int, int]  # the entry where it starts, and how many


def build(tune: Tune, path: Path) -> str:
    """Write the file. Returns its size as a line to read. Needs cl65 (cc65)."""
    sid = path.suffix == ".sid"
    if tune.tick != FRAME:
        raise ValueError(f"{path}: this player has one tick in a frame, no multispeed")
    dump = tune.dump()
    changes = defaultdict(set)
    for cycle, register, _ in dump:
        changes[cycle // FRAME].add((register, cycle))
    if any(len({r for r, _ in at}) < len(at) for at in changes.values()):
        raise ValueError(f"{path}: this player writes a register once in a frame, no `fm`")
    title = tune.title.upper().encode("ascii", "replace")
    text = bytes([147, 5, 13, 13, 32, 32, *title, 0])  # clear the screen, white
    parts = [SID if sid else PROGRAM + f"text: .byte {_numbers(text)}", PLAYER.read_text()]
    parts += [_data(number, _pack(_entries(dump, *s))) for number, s in enumerate(STREAMS)]
    parts += [f"{name}: .res 4" for name in STATE]
    code = _assemble("\n".join(parts) + "\n")
    end = (0x1000 if sid else 0x0801) + len(code) - 2
    if end > TOP:
        raise ValueError(f"{path}: {end - TOP} bytes too long for the memory of a C64")
    path.write_bytes((_header(tune.title) if sid else b"") + code)
    return f"{path.name}: {len(code):,} bytes, up to ${end - 1:04x}"


def _entries(dump: Dump, first: int, count: int) -> list[Entry]:
    at: dict[int, dict[int, int]] = defaultdict(dict)
    for cycle, register, value in dump:
        if first <= register < first + count:
            at[cycle // FRAME][register - first] = value
    out, last = [], -1
    for frame, values in sorted(at.items()):
        wait = frame - last - 1
        out += [bytes([128 + min(126, wait - n)]) for n in range(0, wait, 126)]
        mask = sum(1 << register for register in values)
        out.append(bytes([mask, *(values[register] for register in sorted(values))]))
        last = frame
    return [*out, b"\x80"]


def _pack(entries: Sequence[Entry]) -> list[Entry | Repeat]:
    """The longest passage that was there before becomes a repeat, if that is shorter."""
    out: list[Entry | Repeat] = []
    seen: dict[Entry, list[int]] = defaultdict(list)
    *music, end = entries
    i = 0
    while i < len(music):
        best = start = 0
        for place in seen[music[i]]:
            n = 0
            while n < 255 and i + n < len(music) and place + n < len(out):
                if out[place + n] != music[i + n]:
                    break
                n += 1
            if n > best:
                best, start = n, place
        if sum(map(len, music[i : i + best])) > 5:
            out.append((start, best))
            i += best
        else:
            seen[music[i]].append(len(out))
            out.append(music[i])
            i += 1
    return [*out, end]


def _data(number: int, items: Sequence[Entry | Repeat]) -> str:
    places = [0]
    for item in items:
        places.append(places[-1] + (4 if isinstance(item, tuple) else len(item)))
    lines = [f"s{number}:"]
    for item in items:
        if isinstance(item, tuple):
            lines.append(f" .byte $ff\n .word s{number}+{places[item[0]]}\n .byte {item[1]}")
        else:
            lines.append(f" .byte {_numbers(item)}")
    return "\n".join(lines)


def _numbers(data: bytes) -> str:
    return ",".join(map(str, data))


def _assemble(source: str) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "all.s").write_text(source)
        Path(folder, "all.cfg").write_text(LAYOUT)
        command = ["cl65", "-t", "none", "-C", "all.cfg", "-o", "all.bin", "all.s"]
        try:
            done = subprocess.run(command, cwd=folder, capture_output=True, text=True)
        except FileNotFoundError:
            raise RuntimeError("cl65 is missing: install cc65") from None
        if done.returncode:
            raise RuntimeError(f"cl65: {done.stderr[-800:]}")
        return Path(folder, "all.bin").read_bytes()


def _header(title: str) -> bytes:
    """PSID version 2: init $1000, play $1003, PAL, 8580."""
    head = b"PSID" + b"".join(n.to_bytes(2, "big") for n in (2, 0x7C, 0, 0x1000, 0x1003, 1, 1))
    name = title.encode("latin-1", "replace")[:31].ljust(32, b"\0")
    flags = (0b10_01_00).to_bytes(2, "big")
    return head + bytes(4) + name + bytes(64) + flags + bytes(4)
