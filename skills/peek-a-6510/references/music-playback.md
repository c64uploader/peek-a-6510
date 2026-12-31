# Listen to a Tune, Export It, Show It

In the session where `t` is your tune:

```bash
pysess exec tune -t 30 -c 't.export("/out/new.tune", "/out/new.sid", "/out/new.prg", "/out/new.mp3")'
```

| Ending | Contains |
|---|---|
| `.tune` | the score |
| `.sid` | for SID players. Needs `cl65` (cc65). `title <TITLE>` in the score is its title, at most 31 characters |
| `.prg` | a program for a C64 or VICE. Needs `cl65` |
| `.mp3`, `.wav` | the sound. `.mp3` needs `ffmpeg` |
| `.dump` | each register write with its time |

A tune stops at once at the end of its last bar. With the line `end fade` at the top of the score, the last notes fade with their release.

Ask the user to listen. `pysess kill tune` ends the session.

**With [BotDepot](https://github.com/tsaarni/botdepot),** show a BotDepot review page instead: it plays the tune and lets the user comment on single notes. Read `contrib/botdepot/README.md` in a checkout of [this project](https://github.com/c64uploader/peek-a-6510). Then:

1. Create the page and link it.
2. The user marks notes and writes what is wrong. Times and voices are in the comments.
3. Look at the place of each comment: `p = t.part("0:07.6", "0:07.8", voice=1)`. `p` has the bars and rows, `p.look()` what the notes do there, and `p.ticks()` the same tick by tick. Then change the score, and check the changed bars.
4. Show a page with both versions, before and after, under a new id.
