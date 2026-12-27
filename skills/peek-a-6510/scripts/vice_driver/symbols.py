"""VICE .lbl/.vs symbol table loader and address resolver."""

from __future__ import annotations

import os
import re
from pathlib import Path

_MEMSPACE_PREFIX = re.compile(r"^[cC89]:|^(?:10|11):")
_ADDR_HEX = re.compile(r"^(?:\$|0[xX])([0-9a-fA-F]+)$")


class SymbolTable:
    """Bidirectional map between 16-bit C64 addresses and symbol names."""

    def __init__(self) -> None:
        self._by_name: dict[str, int] = {}
        self._by_addr: dict[int, str] = {}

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

    def load_lbl(self, path: str | os.PathLike[str]) -> int:
        """Parse a VICE label file (``al`` / ``add_label``) and return the number loaded."""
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
