# C64 External Reference Sources

Canonical bibliography of ground-truth hardware docs, test suites, and emulator references. Topic guides cite short keys (e.g. `Bauer §3.8.1`) rather than duplicating URLs.

## VIC-II (Video)

- **`Bauer`** — Christian Bauer, *The MOS 6567/6569 video controller (VIC-II) and its application in the Commodore 64*
  - Primary: <https://www.cebix.net/VIC-Article.txt>
  - Mirror: <https://www.zimmers.net/cbmpics/cbm/c64/vic-ii.txt>
  - Authoritative for: PAL 6569 / NTSC 6567 raster timing, badlines, graphics modes, FLD, border flip-flops, and sprite DMA/display evaluation (§3.8.1).

## SID (Sound)

- **`Triad`** — *A SID player routine*: hard restart and why it needs two frames. <https://df.lth.se/~triad/krad/sidmidi.html>
- **`reSID`** — envelope generator source with the ADSR delay bug explained. <https://sources.debian.org/src/lmms/1.1.3-8.1/plugins/sid/envelope.cc/>
- **`pyresidfp`** — the detailed reSIDfp emulation of libsidplayfp as a Python package (GPL). <https://github.com/pyresidfp/pyresidfp>
- **`cRSID`** — small SID player in C by Hermit (WTFPL). Its `libcRSID/C64/SID*.c` is a short, readable SID emulation: envelope with the ADSR delay bug, sync and ring routing, filter. <https://github.com/mdodkins/cRSID>
- **`NESdev`** — *Arpeggio*: fast arpeggios and why low notes get muddy. <https://nesdev.org/wiki/Arpeggio>

## Emulators & Test Suites

- **`VICE-testprogs`** — Hardware regression test suite (VIC-II, CIA, CPU/6510, SID, IRQ/NMI, memory)
  - <https://github.com/libsidplayfp/VICE-testprogs>
  - Authoritative for: cycle-exact edge cases verified on real C64 hardware (e.g. `VICII/` raster, border, and sprite tests).
- **`VICE`** — VICE emulator project & bug tracker
  - <https://sourceforge.net/p/vice-emu/>
  - Useful for: `x64sc` cycle-exact emulation details and known hardware-vs-emulator discussions (e.g. sprite sideborder fetch timing around X=`356` / `$164`).
