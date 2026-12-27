# Peek-a-6510

Peek-a-6510 is an agent skill and Python driver for building, running, inspecting, and debugging Commodore 64 software with VICE.

[![Peek-a-Border demo running on a C64 Ultimate](https://img.youtube.com/vi/wvd9D-iyfwk/maxresdefault.jpg)](https://www.youtube.com/watch?v=wvd9D-iyfwk)

*[Watch Peek-a-Border](https://www.youtube.com/watch?v=wvd9D-iyfwk), a [demo](#examples) built with this skill, running on a C64 Ultimate.*

The distributable skill is in [`skills/peek-a-6510`](skills/peek-a-6510):

- [`SKILL.md`](skills/peek-a-6510/SKILL.md) contains the activation description and primary workflow.
- [`scripts/vice_driver/`](skills/peek-a-6510/scripts/vice_driver/) provides the VICE binary-monitor client.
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
