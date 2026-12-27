# Peek-a-6510

Peek-a-6510 is an agent skill and Python driver for building, running, inspecting, and debugging Commodore 64 software with VICE.

Agents use VICE interactively through [pysess](https://github.com/tsaarni/pysess), which keeps a Python session and its emulator connection alive between commands.

<a href="https://youtu.be/TZWn63wqSs8"><img src="docs/peek-a-border.png" width="384" alt="Peek-a-Border demo running on a C64 Ultimate"></a>

*[Peek-a-Border](skills/peek-a-6510/assets/examples/peek-a-border/), a demo built with this skill. [Watch on YouTube](https://youtu.be/TZWn63wqSs8).*

The distributable skill is in [`skills/peek-a-6510`](skills/peek-a-6510):

- [`SKILL.md`](skills/peek-a-6510/SKILL.md) contains the activation description and primary workflow.
- [`scripts/vice_driver/`](skills/peek-a-6510/scripts/vice_driver/) provides the VICE binary-monitor client.
- [`scripts/sid_offline.py`](skills/peek-a-6510/scripts/sid_offline.py) turns recorded SID register writes into sound, for fast sound analysis.
- [`references/`](skills/peek-a-6510/references/) contains focused C64 hardware guidance.
- [`assets/examples/`](skills/peek-a-6510/assets/examples/) contains buildable 6502 assembly examples.
- [`tests/`](tests/) contains unit and integration tests.
- [`pyproject.toml`](pyproject.toml) configures Python development tooling.

## Examples

You need [cc65](https://cc65.github.io/) to build and [VICE](https://vice-emu.sourceforge.io/) to run them (macOS: `brew install cc65 vice`).

| Example | Shows |
|---|---|
| [`hello`](skills/peek-a-6510/assets/examples/hello/) | Minimal program |
| [`peek-a-border`](skills/peek-a-6510/assets/examples/peek-a-border/) | PAL demo: all borders open, sprites, raster bars, scroller and SID music |
| [`peek-a-sid`](skills/peek-a-6510/assets/examples/peek-a-sid/) | "Clockwork SID", music in four movements for the 8580: a 200 Hz synth engine with vowel choir, detuned brass, ring-mod bells and audio-rate filter FM. SPACE skips to the next movement |

```bash
cd skills/peek-a-6510/assets/examples/peek-a-border
cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln peek_a_border.lbl -o peek_a_border.prg peek_a_border.s
x64sc peek_a_border.prg
```

The `.prg` also runs on real hardware. `hello` builds the same way with its own file names.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
