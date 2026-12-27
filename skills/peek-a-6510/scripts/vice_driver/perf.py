"""Cycle measurement results and per-routine breakdown from CPU history."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from .symbols import SymbolTable

IRQ_ROW = "[irq]"
_IRQ_ENTRY_CYCLES = 7
_TXS = 0x9A
# Stack pointer change per opcode: BRK PHP JSR PLP RTI PHA RTS PLA
_SP_DELTA = {0x00: -3, 0x08: -1, 0x20: -2, 0x28: 1, 0x40: 3, 0x48: -1, 0x60: 2, 0x68: 1}

HistoryEntry = tuple[dict[str, int], int, bytes]


@dataclass(frozen=True)
class Perf:
    """Cycle counts per run, plus an optional breakdown of the slowest run."""

    label: str
    cycles: tuple[int, ...]
    span: str  # raster position "Lline:cycle->Lline:cycle" of the slowest run
    line_cycles: int
    frame_cycles: int
    rows: dict[str, int] = field(default_factory=dict)  # routine -> cycles, largest first
    top: int = 0

    @property
    def min(self) -> int:
        return min(self.cycles)

    @property
    def max(self) -> int:
        return max(self.cycles)

    @property
    def avg(self) -> float:
        return sum(self.cycles) / len(self.cycles)

    def __repr__(self) -> str:
        worst = self.max
        spread = f"min={self.min} avg={self.avg:.0f} max=" if len(self.cycles) > 1 else ""
        out = [
            f"{self.label} {len(self.cycles)}x {spread}{worst} cyc "
            f"({worst / self.line_cycles:.1f} lines, {worst / self.frame_cycles:.1%} frame) "
            f"{self.span}"
        ]
        if not self.top:
            return out[0]
        items = list(self.rows.items())
        out += [f"{cyc / worst:6.1%} {cyc:7} {name}" for name, cyc in items[: self.top]]
        if rest := sum(cyc for _, cyc in items[self.top :]):
            out.append(f"{rest / worst:6.1%} {rest:7} ({len(items) - self.top} more)")
        if missing := worst - sum(self.rows.values()):
            out.append(f"{missing / worst:6.1%} {missing:7} (not in CPU history: partial table)")
        return "\n".join(out)


def breakdown(
    entries: Sequence[HistoryEntry], start: int, cycles: int, symbols: SymbolTable
) -> dict[str, int]:
    """Attribute the last ``cycles`` cycles of ``entries`` to routines, largest first.

    ``entries`` are oldest to newest and end with the last instruction of the run, which
    began at address ``start``. Interrupts taken during the run are summed as ``[irq]``.
    """
    # A restored snapshot leaves entries of the abandoned timeline: keep the current one.
    run: list[HistoryEntry] = []
    for entry in reversed(entries):
        if run and entry[1] >= run[-1][1]:
            break
        run.append(entry)
    run.reverse()
    if not run:
        return {}
    # The last instruction began within the run, so the run began after last - cycles.
    last = run[-1][1]
    run = [e for e in run if e[1] > last - cycles]
    first = next((i for i, e in enumerate(run) if e[0].get("PC") == start), None)
    # Anything older than the start proves that the history covers the whole run.
    if first is not None and (first > 0 or len(run) < len(entries)):
        run = run[first:]
        end = run[0][1] + cycles
    else:
        end = last

    totals: Counter[str] = Counter()
    levels: list[int] = []  # stack pointer at each interrupt entry still active
    for i, (regs, cycle, instr) in enumerate(run):
        sp = regs.get("SP", 0)
        while levels and sp >= levels[-1]:
            levels.pop()
        name = IRQ_ROW if levels else symbols.routine(regs.get("PC", 0))
        if i + 1 == len(run):
            totals[name] += end - cycle
            break
        next_regs, next_cycle, _ = run[i + 1]
        spent = next_cycle - cycle
        op = instr[0] if instr else 0xEA
        after = regs.get("X", 0) if op == _TXS else (sp + _SP_DELTA.get(op, 0)) & 0xFF
        if next_regs.get("SP", 0) == (after - 3) & 0xFF:
            levels.append(after)
            totals[IRQ_ROW] += _IRQ_ENTRY_CYCLES
            spent -= _IRQ_ENTRY_CYCLES
        totals[name] += spent
    return {name: cyc for name, cyc in totals.most_common() if cyc}
