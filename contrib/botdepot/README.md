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
| [`make_page.py`](make_page.py) | Creates a page from a JSON file |
| [`timeline.html`](timeline.html) | Page template, used by `make_page.py` |

## Requirements

| Program | Purpose |
|---|---|
| BotDepot | Displays the page and the comments |
| [uv](https://docs.astral.sh/uv/) | Runs `make_page.py` and installs its Python packages |
| [ffmpeg](https://ffmpeg.org/) with MP3 support | Encodes the audio (macOS: `brew install ffmpeg`) |

Python packages: `numpy`, `pyresidfp` (SID emulator) and, for `.sid` files, `py65` (6502 emulator). VICE and cc65 are not required. Pages without sound do not need `ffmpeg`.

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

## Usage

1. Write a JSON file, described below. Paths in it are relative to the JSON file.
2. Create the page, from the root of the repository:

   ```bash
   uv run --all-extras contrib/botdepot/make_page.py page.json page.html
   ```

3. Submit `page.html` with BotDepot's `submit_file` tool and link it in the reply.

The script reports unknown and missing fields. Do not edit `page.html` or `timeline.html`.

## JSON examples

One tune:

```json
{
  "name": "Copper Comet",
  "versions": [{ "tune": "copper-comet.tune" }]
}
```

Two versions of a tune, with buttons to switch and compare:

```json
{
  "name": "Copper Comet",
  "versions": [
    { "name": "Before", "tune": "copper-comet.tune" },
    { "name": "After", "tune": "copper-comet-2.tune" }
  ]
}
```

More than two variants of a short part: write them one after another into one `.tune` file, each as its own section, here `V1` to `V3`, and label the sections:

```json
{
  "name": "Copper Comet snare",
  "versions": [{ "tune": "snares.tune" }],
  "labels": { "V1": "1: current", "V2": "2: longer noise", "V3": "3: lower tone" }
}
```

Data other than a tune, without sound:

```json
{
  "name": "CI build",
  "lanes": ["Runner 1", "Runner 2"],
  "unit": "GB",
  "scale": 2,
  "skip": 30,
  "versions": [{
    "events": [
      [[0, 95, 2.1, "compile"], [95, 240, 3.4, "test"]],
      [[10, 60, 0.8, "lint"]]
    ]
  }]
}
```

## JSON format

All times are in seconds from the start of the timeline.

| Field | Required | Value |
|---|---|---|
| `name` | yes | Title of the page. Each comment starts with it, so keep it short |
| `versions` | yes | One or two versions, see below. The first of two is the reference. Both use the same timeline |
| `labels` | no | Names above the lanes. For a tune: `{"section": "text"}` renames sections, which must start before `seconds`. Default: the section names, if there are at least two. For any data: a list of `[start, length, "text"]` |
| `seconds` | no | Length of the page. Default: the whole tune, 60 for a `.sid` file, or the end of the last event or sound |
| `lanes` | without a tune | Lane names from top to bottom, 1 to 6. Default for a tune: `Voice 1` to `Voice 3` |
| `bars` | no | Times of vertical lines. Default for a `.tune` file: its bars |
| `skip` | no | Seconds moved by the skip buttons and arrow keys. Default: 2 |
| `scale` | no | Pixels per second. Default: 90. Choose it so that seconds × scale is 1,000 to 12,000 |
| `unit` | no | Unit of the event values, shown in tooltips |
| `oneScale` | no | `true`: the same value has the same height in all lanes. Default: each lane is scaled to its own values |
| `clockFrom` | no | Time of day at the start, in seconds after midnight. The timeline then shows the time of day |
| `same` | no | Limits below which Compare treats events as equal. Default: `{"value": 0.5, "time": 0.02}` |

Fields of a version that is a tune:

| Field | Required | Value |
|---|---|---|
| `name` | with two versions | Text of the button, one short word |
| `tune` | yes | Path of a `.tune` or `.sid` file. The script creates notes, sound, voices and levels from it |

Fields of any other version:

| Field | Required | Value |
|---|---|---|
| `name` | with two versions | Text of the button, one short word |
| `events` | yes | One list per lane with `[start, length, value]` or `[start, length, value, "name"]`, or the path of a JSON file with these lists. `value` sets the height; `null` draws a small mark at the bottom of the lane. A name is written on the event |
| `audio` | no | Path of a sound file that ffmpeg can read |
| `parts` | no | One sound file per lane, in the order of the lanes. Adds mute, solo and levels. Requires `audio` |

Generate long event lists with a script and refer to the file in `events`.

## Notes

- Create a separate page for each tune.
- Two versions of a tune need the same tempo. The script aligns their start.
- Submitting a page with an existing id deletes the comments on the open page. Use a new id, or ask the user first.
- Comment format: `my Original 0:17.7-0:20.4 Voice 2: too high`. Times are relative to the start of the page.
- Selections without a comment are not sent.
- Noise has no pitch and is drawn at the bottom of the lane.
- In a tune, Compare only checks notes. It ignores pitch differences up to half a semitone, and does not show differences in filter, pulse width or loudness.
