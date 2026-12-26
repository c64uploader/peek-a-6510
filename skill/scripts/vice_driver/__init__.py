"""Stdlib-only VICE Binary Monitor v2 client for Commodore 64 debugging.

Usage (in pysess):
    sys.path.insert(0, "<skill-dir>/scripts")
    import vice_driver as vd
    v = vd.Vice("127.0.0.1:6502")
"""

from __future__ import annotations

from .client import Stop, Vice, _Text
from .disasm import disasm_bytes, disasm_one
from .protocol import ViceError
from .symbols import SymbolTable

__all__ = ["Stop", "SymbolTable", "Vice", "ViceError", "_Text", "disasm_bytes", "disasm_one"]
