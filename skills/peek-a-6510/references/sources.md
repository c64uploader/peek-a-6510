# C64 External Reference Sources

Topic guides cite these short keys, e.g. `Bauer §3.8.1`.

## VIC-II (Video)

- **`Bauer`** — Christian Bauer, *The MOS 6567/6569 video controller (VIC-II) and its application in the Commodore 64*
  - Primary: <https://www.cebix.net/VIC-Article.txt>
  - Mirror: <https://www.zimmers.net/cbmpics/cbm/c64/vic-ii.txt>
  - Authoritative for: PAL 6569 / NTSC 6567 raster timing, badlines, graphics modes, FLD, border flip-flops, and sprite DMA/display evaluation (§3.8.1).

- **`NUFLIX`** — Patai Gergely, how NUFLI and NUFLIX pictures work: FLI, sprite underlays, cycle budget. <https://cobbpg.github.io/articles/nuflix.html>
- **`pagetable`** — *C64 colors*: brightness levels and which colors blend well. <https://www.pagetable.com/c64ref/colors/>

## SID (Sound)

- **`Triad`** — *A SID player routine*: hard restart and why it needs two frames. <https://df.lth.se/~triad/krad/sidmidi.html>
- **`reSID`** — envelope generator source with the ADSR delay bug explained. <https://sources.debian.org/src/lmms/1.1.3-8.1/plugins/sid/envelope.cc/>
- **`py65`** — 6502 CPU emulator in Python (BSD), runs the players of `.sid` files. <https://github.com/mnaberez/py65>
- **`pyresidfp`** — the detailed reSIDfp emulation of libsidplayfp as a Python package (GPL). <https://github.com/pyresidfp/pyresidfp>
- **`cRSID`** — small SID player in C by Hermit (WTFPL). Its `libcRSID/C64/SID*.c` is a short, readable SID emulation: envelope with the ADSR delay bug, sync and ring routing, filter. <https://github.com/mdodkins/cRSID>
- **`GoatTracker`** — manual of a SID tracker: ticks, tempo, hard restart, multispeed. <https://sources.debian.org/src/goattracker/2.70-1/readme.txt>
- **`SID-Wizard`** — *Creating Chiptunes with SID-Wizard*: instruments, tied notes, multispeed, tempo to BPM. <https://files.commodore.software/reference-material/manuals/commodore-64-manuals/software-manuals/creating-chiptunes-with-sid-wizard-second-edition.pdf>
- **`CMUdict`** — the CMU Pronouncing Dictionary: English words as phonemes (BSD). `peek6510.speech` downloads it on first use. <https://github.com/cmusphinx/cmudict>
- **`NESdev`** — *Arpeggio*: fast arpeggios and why low notes get muddy. <https://nesdev.org/wiki/Arpeggio>

## Emulators & Test Suites

- **`VICE-testprogs`** — Hardware regression test suite (VIC-II, CIA, CPU/6510, SID, IRQ/NMI, memory)
  - <https://github.com/libsidplayfp/VICE-testprogs>
  - Authoritative for: cycle-exact edge cases verified on real C64 hardware (e.g. `VICII/` raster, border, and sprite tests).
- **`VICE`** — VICE emulator project & bug tracker
  - <https://sourceforge.net/p/vice-emu/>
  - Useful for: `x64sc` cycle-exact emulation details and known hardware-vs-emulator discussions (e.g. sprite sideborder fetch timing around X=`356` / `$164`).
