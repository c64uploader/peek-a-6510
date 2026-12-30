# BotDepot pages

A script and an HTML template that create interactive pages for [BotDepot](https://github.com/tsaarni/botdepot), a web UI for coding agents. A page shows the notes of a SID tune on a timeline, plays the tune, and lets the user comment on it. The skill works without them.

Features:

- playback, horizontal scrolling, skipping with the arrow keys
- section names above the notes
- mute (**M**), solo (**S**) and a level meter for each voice
- two versions of a tune on one timeline: switch between them during playback, or hold the pointer on a version's button to preview it
- **Compare**: shows both versions together, with equal notes in grey
- comments: drag over notes to select a part of one or more voices, or along the timeline to select all voices, then press Enter. BotDepot shows the comments below the page, and the user adds them to the prompt

| File | Description |
|---|---|
| [`tune_page.py`](tune_page.py) | Creates a page from one or two `.tune` or `.sid` files |
| [`timeline.html`](timeline.html) | Page template. Also usable for other timeline data, such as builds, traces and schedules |

## Requirements

| Program | Purpose |
|---|---|
| BotDepot | Displays the page and the comments |
| [uv](https://docs.astral.sh/uv/) | Runs `tune_page.py` and installs its Python packages |
| [ffmpeg](https://ffmpeg.org/) with MP3 support | Encodes the audio (macOS: `brew install ffmpeg`) |

Python packages: `numpy`, `pyresidfp` (SID emulator) and, for `.sid` files, `py65` (6502 emulator). VICE and cc65 are not required. `timeline.html` requires only BotDepot.

## Pipeline

```text
x.tune -- read as text ------+
                             +--> SID registers --+--> pyresidfp --> ffmpeg --> MP3s --+
x.sid --- runs in py65 ------+                    |                                    +--> page.html
                                                  +--> notes --------------------------+
```

1. The script calculates the SID register writes of the tune. For a `.sid` file it runs the player code in `py65`.
2. `pyresidfp` emulates an 8580 SID and renders four audio tracks: the full mix and each voice separately.
3. `ffmpeg` encodes the tracks as MP3.
4. The script extracts the notes from the register writes and the levels from the voice tracks.
5. The script writes the notes, levels and MP3s into one HTML file.

The page plays the MP3s and does not contain a SID emulator. Create the page again after changing the tune. BotDepot accepts files up to 10 MB, enough for two versions of a two-minute tune.

## Example prompts

> Read `contrib/botdepot/README.md` and show me `my.tune` as a page, so that I can comment on it.

> Show me `my.tune` before and after your change on one page.

## Usage: tunes

From the root of the repository:

```bash
uv run --all-extras contrib/botdepot/tune_page.py page.html my.tune
uv run --all-extras contrib/botdepot/tune_page.py page.html original.sid read.tune --seconds 60 --labels Original Read
```

When comparing two files, give the reference first. Both must be versions of the same tune with the same tempo. The script aligns their start. Submit the page with BotDepot's `submit_file` tool and link it in the reply.

## Usage: other data

The comment at the top of `timeline.html` documents the data format and contains Python code for filling in the template. Do not change anything below the line "END OF WHAT YOU FILL IN".

## Notes

- Create a separate page for each tune.
- Submitting a page with an existing id deletes the comments on the open page. Use a new id, or ask the user first.
- Comment format: `my Original 0:17.7-0:20.4 Voice 2: too high`. Times are relative to the start of the page.
- Selections without a comment are not sent.
- Noise has no pitch and is drawn at the bottom of the lane.
- Compare only checks notes. It ignores pitch differences up to half a semitone, and does not show differences in filter, pulse width or loudness.
