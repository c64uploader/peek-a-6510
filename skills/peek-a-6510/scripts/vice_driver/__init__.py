"""Stdlib-only VICE Binary Monitor v2 client for Commodore 64 debugging.

Usage (in pysess):
    sys.path.insert(0, "<skill-dir>/scripts")
    import vice_driver as vd
    v = vd.Vice("127.0.0.1:6502")
"""

from __future__ import annotations

from .client import JOY_DOWN, JOY_FIRE, JOY_LEFT, JOY_RIGHT, JOY_UP, Snapshot, Stop, Vice, _Text
from .disasm import disasm_bytes, disasm_one
from .hardware import format_cia, format_sid, format_vic
from .perf import Perf
from .protocol import ViceError
from .screen import (
    Frame,
    crop_display,
    decode_screen_ram,
    diff_frames,
    encode_indexed_png,
    format_raster_map,
)
from .symbols import SymbolTable

__all__ = [
    "Frame",
    "JOY_DOWN",
    "JOY_FIRE",
    "JOY_LEFT",
    "JOY_RIGHT",
    "JOY_UP",
    "Perf",
    "Snapshot",
    "Stop",
    "SymbolTable",
    "Vice",
    "ViceError",
    "_Text",
    "crop_display",
    "decode_screen_ram",
    "diff_frames",
    "disasm_bytes",
    "disasm_one",
    "encode_indexed_png",
    "format_cia",
    "format_raster_map",
    "format_sid",
    "format_vic",
]
