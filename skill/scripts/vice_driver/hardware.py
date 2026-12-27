"""Pure formatters for C64 VIC-II, SID, and CIA register dumps."""

from __future__ import annotations

_COLOR_NAMES = (
    "black",
    "white",
    "red",
    "cyan",
    "purple",
    "green",
    "blue",
    "yellow",
    "orange",
    "brown",
    "ltred",
    "dkgray",
    "gray",
    "ltgreen",
    "ltblue",
    "ltgray",
)


def _color(val: int) -> str:
    idx = val & 0x0F
    return f"{idx:x}({_COLOR_NAMES[idx]})"


def _irq_bits(val: int) -> str:
    names = ((3, "LP"), (2, "MMC"), (1, "MMB"), (0, "RST"))
    active = [name for bit, name in names if val & (1 << bit)]
    return ",".join(active) if active else "none"


def format_vic(vic_regs: bytes, dd00: int) -> str:
    """Format VIC-II registers ($D000-$D02E) and CIA2 port A ($DD00) banking."""
    if len(vic_regs) < 0x2F:
        raise ValueError(f"Expected at least 47 VIC bytes, got {len(vic_regs)}")
    ctrl1 = vic_regs[0x11]
    ctrl2 = vic_regs[0x16]
    mem_ptr = vic_regs[0x18]
    raster = vic_regs[0x12] | ((ctrl1 & 0x80) << 1)
    den = "on" if ctrl1 & 0x10 else "off"
    bmm = bool(ctrl1 & 0x20)
    ecm = bool(ctrl1 & 0x40)
    mcm = bool(ctrl2 & 0x10)
    if ecm:
        mode = "ECM-text"
    elif bmm:
        mode = "multicolor-bitmap" if mcm else "hires-bitmap"
    else:
        mode = "multicolor-text" if mcm else "text"

    bank_num = 3 - (dd00 & 0x03)
    bank_base = bank_num * 0x4000
    screen_base = bank_base + ((mem_ptr >> 4) & 0x0F) * 0x0400
    char_base = bank_base + ((mem_ptr >> 1) & 0x07) * 0x0800
    border = _color(vic_regs[0x20])
    bg0 = _color(vic_regs[0x21])
    irq_flags = _irq_bits(vic_regs[0x19])
    irq_mask = _irq_bits(vic_regs[0x1A])

    rows = "25row" if ctrl1 & 0x08 else "24row"
    yscroll = ctrl1 & 0x07
    cols = "40col" if ctrl2 & 0x08 else "38col"
    xscroll = ctrl2 & 0x07

    lines = [
        f"VIC-II: mode={mode} den={den} raster=${raster:03x}({raster})",
        f"  geom={rows}/{cols} xscroll={xscroll} yscroll={yscroll}",
        f"  bank={bank_num} (${bank_base:04x}) screen=${screen_base:04x} "
        f"char=${char_base:04x} $d018=${mem_ptr:02x}",
        f"  border={border} bg0={bg0} irq={irq_flags} mask={irq_mask}",
    ]

    enabled = vic_regs[0x15]
    x_msb = vic_regs[0x10]
    mc_mask = vic_regs[0x1C]
    x_exp = vic_regs[0x1D]
    y_exp = vic_regs[0x17]
    if enabled:
        for i in range(8):
            if not (enabled & (1 << i)):
                continue
            x = vic_regs[i * 2] | (((x_msb >> i) & 1) << 8)
            y = vic_regs[i * 2 + 1]
            col = _color(vic_regs[0x27 + i])
            flags = []
            if mc_mask & (1 << i):
                flags.append("mc")
            if x_exp & (1 << i):
                flags.append("2xW")
            if y_exp & (1 << i):
                flags.append("2xH")
            flag_str = f" [{','.join(flags)}]" if flags else ""
            lines.append(f"  spr{i}: x={x:3d} y={y:3d} col={col}{flag_str}")
    else:
        lines.append("  sprites: none enabled")
    return "\n".join(lines)


def format_sid(sid_regs: bytes) -> str:
    """Format SID registers ($D400-$D418)."""
    if len(sid_regs) < 0x19:
        raise ValueError(f"Expected at least 25 SID bytes, got {len(sid_regs)}")
    cutoff = (sid_regs[0x15] & 0x07) | (sid_regs[0x16] << 3)
    res = (sid_regs[0x17] >> 4) & 0x0F
    route = [str(i + 1) for i in range(3) if sid_regs[0x17] & (1 << i)]
    vol = sid_regs[0x18] & 0x0F
    fmode = []
    if sid_regs[0x18] & 0x10:
        fmode.append("LP")
    if sid_regs[0x18] & 0x20:
        fmode.append("BP")
    if sid_regs[0x18] & 0x40:
        fmode.append("HP")
    voices_active = any(sid_regs[:21])
    if not any(sid_regs[:25]) or (vol == 0 and not fmode and not voices_active):
        return "SID: muted (vol=0)"
    lines = [
        f"SID: vol={vol} filter=({'/'.join(fmode) or 'off'}) "
        f"cutoff=${cutoff:03x} res={res} route={','.join(route) or 'none'}"
    ]
    if not voices_active:
        lines.append("  voices: all off")
        return "\n".join(lines)
    for v in range(3):
        base = v * 7
        if not any(sid_regs[base : base + 7]):
            continue
        freq = sid_regs[base] | (sid_regs[base + 1] << 8)
        pw = sid_regs[base + 2] | ((sid_regs[base + 3] & 0x0F) << 8)
        ctrl = sid_regs[base + 4]
        ad = sid_regs[base + 5]
        sr = sid_regs[base + 6]
        waves = [
            name
            for bit, name in ((7, "NOI"), (6, "PUL"), (5, "SAW"), (4, "TRI"))
            if ctrl & (1 << bit)
        ]
        gate = "on" if ctrl & 0x01 else "off"
        lines.append(
            f"  v{v + 1}: freq=${freq:04x} pw=${pw:03x} gate={gate} "
            f"wave={'+'.join(waves) or '-'} "
            f"ADSR={ad >> 4:x}/{ad & 0xF:x}/{sr >> 4:x}/{sr & 0xF:x}"
        )
    return "\n".join(lines)


def _format_one_cia(label: str, regs: bytes) -> str:
    if len(regs) < 0x10:
        raise ValueError(f"Expected 16 bytes for {label}, got {len(regs)}")
    ta = regs[0x04] | (regs[0x05] << 8)
    tb = regs[0x06] | (regs[0x07] << 8)
    tod = f"{regs[0x0B]:02x}:{regs[0x0A]:02x}:{regs[0x09]:02x}.{regs[0x08]:02x}"
    return (
        f"{label}: PA=${regs[0x00]:02x}(ddr=${regs[0x02]:02x}) "
        f"PB=${regs[0x01]:02x}(ddr=${regs[0x03]:02x}) "
        f"TA=${ta:04x} TB=${tb:04x} ICR=${regs[0x0D]:02x} "
        f"CRA=${regs[0x0E]:02x} CRB=${regs[0x0F]:02x} TOD={tod}"
    )


def format_cia(cia1: bytes, cia2: bytes) -> str:
    """Format CIA1 ($DC00-$DC0F) and CIA2 ($DD00-$DD0F) registers."""
    return "\n".join([_format_one_cia("CIA1", cia1), _format_one_cia("CIA2", cia2)])
