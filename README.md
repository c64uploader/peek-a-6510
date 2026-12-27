# Peek-a-6510

Peek-a-6510 is an agent skill and Python driver for building, running, inspecting, and debugging Commodore 64 software with VICE.

Agents use VICE interactively through [pysess](https://github.com/tsaarni/pysess), which keeps a Python session and its emulator connection alive between commands.

<table>
<tr>
<td><a href="https://youtu.be/TZWn63wqSs8"><img src="docs/peek-a-border.png" width="384" alt="Peek-a-Border demo running on a C64 Ultimate"></a></td>
<td><a href="https://youtu.be/N2xEalO7dos"><img src="docs/peek-a-sid.png" width="384" alt="Clockwork SID music showcase"></a></td>
</tr>
<tr>
<td><em><a href="skills/peek-a-6510/assets/examples/peek-a-border/">Peek-a-Border</a>, a demo built with this skill. <a href="https://youtu.be/TZWn63wqSs8">Watch on YouTube</a>.</em></td>
<td><em><a href="skills/peek-a-6510/assets/examples/peek-a-sid/">Clockwork SID</a>, a 4-movement SID synth showcase. <a href="https://youtu.be/N2xEalO7dos">Listen on YouTube</a>.</em></td>
</tr>
</table>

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
| [`peek-a-sid`](skills/peek-a-6510/assets/examples/peek-a-sid/) | "Clockwork SID", music in four movements: a 200 Hz synth engine with vowel choir, detuned brass, ring-mod bells and audio-rate filter FM. SPACE skips to the next movement. [Listen on YouTube](https://youtu.be/N2xEalO7dos) |

```bash
cd skills/peek-a-6510/assets/examples/peek-a-border
cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln peek_a_border.lbl -o peek_a_border.prg peek_a_border.s
x64sc peek_a_border.prg
```

The `.prg` also runs on real hardware. `hello` and `peek-a-sid` build the same way with their own file names.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
