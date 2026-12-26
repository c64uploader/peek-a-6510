"""Client-side 6502/6510 disassembler matching VICE's asm6502.c opcode table."""

from __future__ import annotations

from .symbols import SymbolTable

_MODE_SIZE: dict[str, int] = {
    "imp": 1,
    "acc": 1,
    "imm": 2,
    "zp": 2,
    "zpx": 2,
    "zpy": 2,
    "abs": 3,
    "abx": 3,
    "aby": 3,
    "ind": 3,
    "inx": 2,
    "iny": 2,
    "rel": 2,
}

# Exact 256-entry table from VICE src/monitor/asm6502.c (including undocumented opcodes).
OPCODES: tuple[tuple[str, str], ...] = (
    # 0x00
    ("BRK", "imp"),
    ("ORA", "inx"),
    ("JAM", "imp"),
    ("SLO", "inx"),
    ("NOOP", "zp"),
    ("ORA", "zp"),
    ("ASL", "zp"),
    ("SLO", "zp"),
    ("PHP", "imp"),
    ("ORA", "imm"),
    ("ASL", "acc"),
    ("ANC", "imm"),
    ("NOOP", "abs"),
    ("ORA", "abs"),
    ("ASL", "abs"),
    ("SLO", "abs"),
    # 0x10
    ("BPL", "rel"),
    ("ORA", "iny"),
    ("JAM", "imp"),
    ("SLO", "iny"),
    ("NOOP", "zpx"),
    ("ORA", "zpx"),
    ("ASL", "zpx"),
    ("SLO", "zpx"),
    ("CLC", "imp"),
    ("ORA", "aby"),
    ("NOOP", "imp"),
    ("SLO", "aby"),
    ("NOOP", "abx"),
    ("ORA", "abx"),
    ("ASL", "abx"),
    ("SLO", "abx"),
    # 0x20
    ("JSR", "abs"),
    ("AND", "inx"),
    ("JAM", "imp"),
    ("RLA", "inx"),
    ("BIT", "zp"),
    ("AND", "zp"),
    ("ROL", "zp"),
    ("RLA", "zp"),
    ("PLP", "imp"),
    ("AND", "imm"),
    ("ROL", "acc"),
    ("ANC", "imm"),
    ("BIT", "abs"),
    ("AND", "abs"),
    ("ROL", "abs"),
    ("RLA", "abs"),
    # 0x30
    ("BMI", "rel"),
    ("AND", "iny"),
    ("JAM", "imp"),
    ("RLA", "iny"),
    ("NOOP", "zpx"),
    ("AND", "zpx"),
    ("ROL", "zpx"),
    ("RLA", "zpx"),
    ("SEC", "imp"),
    ("AND", "aby"),
    ("NOOP", "imp"),
    ("RLA", "aby"),
    ("NOOP", "abx"),
    ("AND", "abx"),
    ("ROL", "abx"),
    ("RLA", "abx"),
    # 0x40
    ("RTI", "imp"),
    ("EOR", "inx"),
    ("JAM", "imp"),
    ("SRE", "inx"),
    ("NOOP", "zp"),
    ("EOR", "zp"),
    ("LSR", "zp"),
    ("SRE", "zp"),
    ("PHA", "imp"),
    ("EOR", "imm"),
    ("LSR", "acc"),
    ("ASR", "imm"),
    ("JMP", "abs"),
    ("EOR", "abs"),
    ("LSR", "abs"),
    ("SRE", "abs"),
    # 0x50
    ("BVC", "rel"),
    ("EOR", "iny"),
    ("JAM", "imp"),
    ("SRE", "iny"),
    ("NOOP", "zpx"),
    ("EOR", "zpx"),
    ("LSR", "zpx"),
    ("SRE", "zpx"),
    ("CLI", "imp"),
    ("EOR", "aby"),
    ("NOOP", "imp"),
    ("SRE", "aby"),
    ("NOOP", "abx"),
    ("EOR", "abx"),
    ("LSR", "abx"),
    ("SRE", "abx"),
    # 0x60
    ("RTS", "imp"),
    ("ADC", "inx"),
    ("JAM", "imp"),
    ("RRA", "inx"),
    ("NOOP", "zp"),
    ("ADC", "zp"),
    ("ROR", "zp"),
    ("RRA", "zp"),
    ("PLA", "imp"),
    ("ADC", "imm"),
    ("ROR", "acc"),
    ("ARR", "imm"),
    ("JMP", "ind"),
    ("ADC", "abs"),
    ("ROR", "abs"),
    ("RRA", "abs"),
    # 0x70
    ("BVS", "rel"),
    ("ADC", "iny"),
    ("JAM", "imp"),
    ("RRA", "iny"),
    ("NOOP", "zpx"),
    ("ADC", "zpx"),
    ("ROR", "zpx"),
    ("RRA", "zpx"),
    ("SEI", "imp"),
    ("ADC", "aby"),
    ("NOOP", "imp"),
    ("RRA", "aby"),
    ("NOOP", "abx"),
    ("ADC", "abx"),
    ("ROR", "abx"),
    ("RRA", "abx"),
    # 0x80
    ("NOOP", "imm"),
    ("STA", "inx"),
    ("NOOP", "imm"),
    ("SAX", "inx"),
    ("STY", "zp"),
    ("STA", "zp"),
    ("STX", "zp"),
    ("SAX", "zp"),
    ("DEY", "imp"),
    ("NOOP", "imm"),
    ("TXA", "imp"),
    ("ANE", "imm"),
    ("STY", "abs"),
    ("STA", "abs"),
    ("STX", "abs"),
    ("SAX", "abs"),
    # 0x90
    ("BCC", "rel"),
    ("STA", "iny"),
    ("JAM", "imp"),
    ("SHA", "iny"),
    ("STY", "zpx"),
    ("STA", "zpx"),
    ("STX", "zpy"),
    ("SAX", "zpy"),
    ("TYA", "imp"),
    ("STA", "aby"),
    ("TXS", "imp"),
    ("SHS", "aby"),
    ("SHY", "abx"),
    ("STA", "abx"),
    ("SHX", "aby"),
    ("SHA", "aby"),
    # 0xA0
    ("LDY", "imm"),
    ("LDA", "inx"),
    ("LDX", "imm"),
    ("LAX", "inx"),
    ("LDY", "zp"),
    ("LDA", "zp"),
    ("LDX", "zp"),
    ("LAX", "zp"),
    ("TAY", "imp"),
    ("LDA", "imm"),
    ("TAX", "imp"),
    ("LXA", "imm"),
    ("LDY", "abs"),
    ("LDA", "abs"),
    ("LDX", "abs"),
    ("LAX", "abs"),
    # 0xB0
    ("BCS", "rel"),
    ("LDA", "iny"),
    ("JAM", "imp"),
    ("LAX", "iny"),
    ("LDY", "zpx"),
    ("LDA", "zpx"),
    ("LDX", "zpy"),
    ("LAX", "zpy"),
    ("CLV", "imp"),
    ("LDA", "aby"),
    ("TSX", "imp"),
    ("LAS", "aby"),
    ("LDY", "abx"),
    ("LDA", "abx"),
    ("LDX", "aby"),
    ("LAX", "aby"),
    # 0xC0
    ("CPY", "imm"),
    ("CMP", "inx"),
    ("NOOP", "imm"),
    ("DCP", "inx"),
    ("CPY", "zp"),
    ("CMP", "zp"),
    ("DEC", "zp"),
    ("DCP", "zp"),
    ("INY", "imp"),
    ("CMP", "imm"),
    ("DEX", "imp"),
    ("SBX", "imm"),
    ("CPY", "abs"),
    ("CMP", "abs"),
    ("DEC", "abs"),
    ("DCP", "abs"),
    # 0xD0
    ("BNE", "rel"),
    ("CMP", "iny"),
    ("JAM", "imp"),
    ("DCP", "iny"),
    ("NOOP", "zpx"),
    ("CMP", "zpx"),
    ("DEC", "zpx"),
    ("DCP", "zpx"),
    ("CLD", "imp"),
    ("CMP", "aby"),
    ("NOOP", "imp"),
    ("DCP", "aby"),
    ("NOOP", "abx"),
    ("CMP", "abx"),
    ("DEC", "abx"),
    ("DCP", "abx"),
    # 0xE0
    ("CPX", "imm"),
    ("SBC", "inx"),
    ("NOOP", "imm"),
    ("ISB", "inx"),
    ("CPX", "zp"),
    ("SBC", "zp"),
    ("INC", "zp"),
    ("ISB", "zp"),
    ("INX", "imp"),
    ("SBC", "imm"),
    ("NOP", "imp"),
    ("USBC", "imm"),
    ("CPX", "abs"),
    ("SBC", "abs"),
    ("INC", "abs"),
    ("ISB", "abs"),
    # 0xF0
    ("BEQ", "rel"),
    ("SBC", "iny"),
    ("JAM", "imp"),
    ("ISB", "iny"),
    ("NOOP", "zpx"),
    ("SBC", "zpx"),
    ("INC", "zpx"),
    ("ISB", "zpx"),
    ("SED", "imp"),
    ("SBC", "aby"),
    ("NOOP", "imp"),
    ("ISB", "aby"),
    ("NOOP", "abx"),
    ("SBC", "abx"),
    ("INC", "abx"),
    ("ISB", "abx"),
)


def disasm_one(
    data: bytes,
    offset: int,
    pc: int,
    symbols: SymbolTable | None = None,
) -> tuple[str, int]:
    """Decode one 6502/6510 instruction at ``data[offset:]`` and return ``(text, size)``."""
    op = data[offset]
    mnem, mode = OPCODES[op]
    size = _MODE_SIZE[mode]
    if offset + size > len(data):
        return f".byte ${op:02x}", 1

    target: int | None = None
    if mode == "imp":
        text = mnem
    elif mode == "acc":
        text = f"{mnem} A"
    elif mode == "imm":
        text = f"{mnem} #${data[offset + 1]:02x}"
    elif mode == "zp":
        target = data[offset + 1]
        text = f"{mnem} ${target:02x}"
    elif mode == "zpx":
        text = f"{mnem} ${data[offset + 1]:02x},X"
    elif mode == "zpy":
        text = f"{mnem} ${data[offset + 1]:02x},Y"
    elif mode == "inx":
        text = f"{mnem} (${data[offset + 1]:02x},X)"
    elif mode == "iny":
        text = f"{mnem} (${data[offset + 1]:02x}),Y"
    elif mode == "rel":
        rel = data[offset + 1]
        if rel >= 0x80:
            rel -= 0x100
        target = (pc + 2 + rel) & 0xFFFF
        text = f"{mnem} ${target:04x}"
    else:
        target = data[offset + 1] | (data[offset + 2] << 8)
        if mode == "abs":
            text = f"{mnem} ${target:04x}"
        elif mode == "abx":
            text = f"{mnem} ${target:04x},X"
        elif mode == "aby":
            text = f"{mnem} ${target:04x},Y"
        else:
            text = f"{mnem} (${target:04x})"

    if symbols is not None and target is not None:
        name = symbols.name_for(target)
        if name is not None:
            text = f"{text} ; {name}"
    return text, size


def disasm_bytes(
    data: bytes,
    start_addr: int,
    count: int,
    symbols: SymbolTable | None = None,
    highlight_pc: int | None = None,
) -> list[str]:
    """Disassemble up to ``count`` instructions starting at ``start_addr``."""
    lines: list[str] = []
    offset = 0
    for _ in range(count):
        if offset >= len(data):
            break
        pc = (start_addr + offset) & 0xFFFF
        if symbols is not None:
            label = symbols.name_for(pc)
            if label is not None:
                lines.append(f"{label}:")
        text, size = disasm_one(data, offset, pc, symbols=symbols)
        raw = " ".join(f"{b:02x}" for b in data[offset : offset + size])
        marker = ">" if highlight_pc is not None and pc == highlight_pc else " "
        lines.append(f"{marker} ${pc:04x}  {raw:<8}  {text}")
        offset += size
    return lines
