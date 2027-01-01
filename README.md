# Peek-a-6510

Peek-a-6510 is an agent skill and Python driver for building, running, inspecting, and debugging Commodore 64 software with VICE.

Agents use VICE interactively through [pysess](https://github.com/tsaarni/pysess), which keeps a Python session and its emulator connection alive between commands.

<a href="https://youtu.be/TZWn63wqSs8"><img src="docs/peek-a-border.png" width="384" alt="Watch the Peek-a-Border demo on YouTube"></a>
<a href="https://youtu.be/N2xEalO7dos"><img src="docs/peek-a-sid.png" width="384" alt="Listen to Clockwork SID on YouTube"></a>

The distributable skill is in [`skills/peek-a-6510`](skills/peek-a-6510):

- [`SKILL.md`](skills/peek-a-6510/SKILL.md): the skill and its main workflow.
- [`peek6510`](skills/peek-a-6510/scripts/peek6510/): the Python package, for the skill and for your own programs.
  - `peek6510.vice` runs and debugs programs in VICE.
  - `peek6510.sound` runs `.sid` files and turns SID register writes into sound.
  - `peek6510.music` writes any SID music down as text, as a reference for new tunes, and plays SID scores: music written as short text, also as a C64 program.
  - `peek6510.speech` speaks and sings English text on the SID, also as a C64 program.
  - `peek6510.image` turns images into C64 bitmaps.
- [`references/`](skills/peek-a-6510/references/): guides to the package and the C64 hardware.

If you use [BotDepot](https://github.com/tsaarni/botdepot): [`contrib/botdepot`](contrib/botdepot/) shows a tune, or two versions of it, on a page where you can listen, compare and comment.

[`contrib/speechlab`](contrib/speechlab/) changes how `peek6510.speech` makes each phoneme, and measures if it became clearer.

## Examples

### Demos

Programs in 6510 assembly. You need [cc65](https://cc65.github.io/) to build and [VICE](https://vice-emu.sourceforge.io/) to run them (macOS: `brew install cc65 vice`).

| Example | Shows |
|---|---|
| [`hello`](skills/peek-a-6510/examples/demos/hello/) | Minimal program |
| [`peek-a-border`](skills/peek-a-6510/examples/demos/peek-a-border/) | PAL demo: all borders open, sprites, raster bars, scroller and SID music |
| [`peek-a-sid`](skills/peek-a-6510/examples/demos/peek-a-sid/) | "Clockwork SID", music in four movements: a 200 Hz synth engine with vowel choir, detuned brass, ring-mod bells and audio-rate filter FM. SPACE skips to the next movement. |

```bash
cd skills/peek-a-6510/examples/demos/peek-a-border
cl65 -g -t c64 -C c64-asm.cfg -u __EXEHDR__ -Ln peek_a_border.lbl -o peek_a_border.prg peek_a_border.s
x64sc peek_a_border.prg
```

The `.prg` also runs on real hardware. `hello` and `peek-a-sid` build the same way with their own file names.

### Songs

Scores for `peek6510.music`, in [`examples/songs`](skills/peek-a-6510/examples/songs/):

| Song | Shows |
|---|---|
| [`clockwork`](skills/peek-a-6510/examples/songs/clockwork.tune) | The music of `peek-a-sid` as a score |
| [`northern-water`](skills/peek-a-6510/examples/songs/northern-water.tune), [`slow-waltz`](skills/peek-a-6510/examples/songs/slow-waltz.tune) | Short scores |
| [`ember-relay`](skills/peek-a-6510/examples/songs/ember-relay.tune) | Riffs, a break and a solo |
| [`second-helping`](skills/peek-a-6510/examples/songs/second-helping.tune) | Swing, with four-note chords |
| [`lux-in-alto`](skills/peek-a-6510/examples/songs/lux-in-alto.tune) | A choir that sings vowels |
| [`turn-me-on`](skills/peek-a-6510/examples/songs/turn-me-on.tune) | A song with words, written by `peek6510.speech` |

The skill can also be used to generate pixel art with Google's Nano Banana image model: [examples and how it works](https://peek-a-6510-pixel-art.tsaarni.pages.dev).

## Development

```bash
uv sync --all-extras
uv run --all-extras pytest
uv run ruff check .
```
