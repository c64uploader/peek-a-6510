"""Stdlib-only VICE Binary Monitor v2 client for Commodore 64 debugging.

Usage (in pysess):
    sys.path.insert(0, "<skill-dir>/scripts")
    import vice_driver as vd
    v = vd.Vice("127.0.0.1:6502")
"""

from __future__ import annotations

from .client import Stop, Vice, _Text
from .protocol import ViceError

__all__ = ["Stop", "Vice", "ViceError", "_Text"]
