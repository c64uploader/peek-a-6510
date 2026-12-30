# Pages for BotDepot

Extras for people who use the skill in [BotDepot](https://github.com/tsaarni/botdepot), a web UI for coding agents. The skill does not need them, and they are of no use without BotDepot.

A page shows what happens over time in lanes, such as the three voices of a tune. In it you can:

- play, scroll, and skip with the arrow keys
- switch between two versions at the same moment, or hold the pointer on the other version's button to see and hear it for a moment
- mute (**M**) or solo (**S**) a voice as in a tracker, and see how loud each voice is
- see the names of the sections above the notes
- press **Compare** to lay both over each other: what is the same turns grey
- drag over notes, or along the time line for all voices, to select a part, then press Enter to write a comment that goes back to the agent

| File | Use |
|---|---|
| [`tune_page.py`](tune_page.py) | Makes the page of a `.tune` or `.sid` file, or of two versions |
| [`timeline.html`](timeline.html) | The template, for anything else with lanes over time: a build, a trace, a schedule |

## Ask your agent

> Read `contrib/botdepot/README.md` and show me `my.tune` as a page, so that I can comment on it.

> Show me `my.tune` before and after your change on one page.

## For the agent: a tune

You need [ffmpeg](https://ffmpeg.org/). From the root of the repository:

```bash
uv run --all-extras contrib/botdepot/tune_page.py page.html my.tune
uv run --all-extras contrib/botdepot/tune_page.py page.html original.sid read.tune --seconds 60 --labels Original Read
```

With two, put the reference first. They must be versions of the same tune: the script makes them start together, but a changed tempo moves everything after it. Then submit the page with BotDepot's `submit_file` and link it in your reply.

## For the agent: anything else

Read the comment at the top of `timeline.html`. It explains every field and has the few lines of Python that fill in a copy. Everything below its line "END OF WHAT YOU FILL IN" stays as it is.

## Good to know

- Make one page for each subject.
- Submitting a page again under the same id deletes the comments in the open one. Ask first, or use a new id.
- A comment comes back as `my Original 0:17.7-0:20.4 Voice 2: too high`. The times count from the start of the page.
- Marks without a comment are left out. BotDepot shows the comments below the page, and the user adds them to the prompt.
- In a tune, noise has no height, and pitches are the same up to half a semitone. Compare does not show other differences, such as filter, pulse width or loudness: listen for those.
