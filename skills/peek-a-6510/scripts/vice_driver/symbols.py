"""VICE .lbl/.vs symbol table loader and address resolver."""

from __future__ import annotations

import bisect
import os
import re
from pathlib import Path

_MEMSPACE_PREFIX = re.compile(r"^[cC89]:|^(?:10|11):")
# Labels inside a routine: ca65 cheap locals, macro .local symbols, cc65 compiler labels
_INNER_LABEL = re.compile(r"^(?:@|LOCAL-MACRO_SYMBOL|L[0-9A-F]{4}$)")
# A symbol never covers code past these addresses (BASIC ROM, $C000 RAM, I/O, KERNAL ROM)
_REGIONS = (0xA000, 0xC000, 0xD000, 0xE000)
_ADDR_HEX = re.compile(r"^(?:\$|0[xX])([0-9a-fA-F]+)$")


class SymbolTable:
    """Bidirectional map between 16-bit C64 addresses and symbol names."""

    def __init__(self) -> None:
        self._by_name: dict[str, int] = {}
        self._by_addr: dict[int, str] = {}
        self._routines: list[tuple[int, str]] | None = None

    def __len__(self) -> int:
        return len(self._by_name)

    def __getitem__(self, name: str) -> int:
        return self.resolve(name)

    def __contains__(self, name: object) -> bool:
        if not isinstance(name, str):
            return False
        return name.strip().lstrip(".") in self._by_name

    def clear(self) -> None:
        self._by_name.clear()
        self._by_addr.clear()
        self._routines = None

    def load_lbl(self, path: str | os.PathLike[str]) -> int:
        """Parse a VICE label file (``al`` / ``add_label``) and return the number loaded."""
        self._routines = None
        loaded = 0
        for raw_line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            parts = line.split()
            if len(parts) < 3 or parts[0] not in ("al", "add_label"):
                continue
            addr_tok = _MEMSPACE_PREFIX.sub("", parts[1]).lstrip("$")
            try:
                addr = int(addr_tok, 16)
            except ValueError:
                continue
            if not 0 <= addr <= 0xFFFF:
                continue
            name = parts[2].lstrip(".")
            if not name:
                continue
            self._by_name[name] = addr
            self._by_addr.setdefault(addr, name)
            loaded += 1
        return loaded

    def resolve(self, loc: int | str) -> int:
        """Resolve an int, ``$xxxx``/``0xxxxx`` hex string, or symbol name to a 16-bit address."""
        if isinstance(loc, int):
            if not 0 <= loc <= 0xFFFF:
                raise ValueError(f"Address out of range: {loc:#x}")
            return loc
        text = loc.strip()
        match = _ADDR_HEX.match(text)
        if match:
            addr = int(match.group(1), 16)
            if not 0 <= addr <= 0xFFFF:
                raise ValueError(f"Address out of range: {text}")
            return addr
        key = text.lstrip(".")
        if key in self._by_name:
            return self._by_name[key]
        raise KeyError(f"Unknown symbol: {loc!r}")

    def name_for(self, addr: int) -> str | None:
        return self._by_addr.get(addr)

    def routine(self, addr: int) -> str:
        """Name the routine containing ``addr``: nearest label at or before it, else ``$eaxx``."""
        if self._routines is None:
            self._routines = sorted(
                (a, n) for n, a in self._by_name.items() if not _INNER_LABEL.match(n)
            )
        i = bisect.bisect_right(self._routines, addr, key=lambda r: r[0]) - 1
        if i >= 0:
            base, name = self._routines[i]
            if bisect.bisect_right(_REGIONS, base) == bisect.bisect_right(_REGIONS, addr):
                return name
        return f"${addr >> 8:02x}xx"
