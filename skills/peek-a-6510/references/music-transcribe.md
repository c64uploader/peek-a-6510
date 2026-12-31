# Turn SID Songs into References

A reference is a transcript: a song as text, with its sounds and all notes of all voices.

Transcribe several songs in one call, with one line for each:

```bash
pysess new -n tune -t 90 <<'EOF'
pysess.import_file("<skill-dir>/scripts/peek6510")
from peek6510 import music
a = music.transcribe("/music/a.sid").export("/tmp/a.txt")
b = music.transcribe("/music/b.sid").export("/tmp/b.txt")
EOF
```

Each file has 4,000 to 20,000 characters, a few have up to 30,000. Do not print a transcript in the session: pysess cuts long output.

A `.sid` takes about 12 s for 180 s of music, most of it to hear its voices: start several with `pysess.bg`, at most three at a time. A program recorded in VICE takes about 30 s: record several at the same time, also in this one call:

```python
f, g = (pysess.bg(music.transcribe, p) for p in ("/music/a.prg", "/music/b.prg"))
a = f.result().export("/tmp/a.txt")
b = g.result().export("/tmp/b.txt")
```

| Call | For |
|---|---|
| `music.transcribe("a.sid")` | the first 180 s. `music.transcribe("a.sid", 60)`: 60 s. `subtune=2`: another tune of the file |
| `music.transcribe("demo.prg")` | also `.d64` and `.crt`: recorded in VICE |
| `music.transcribe("a.sid", emulator="vsid")` | the SID player of VICE, a whole C64: about 15 s instead of 3 s. Use it if the default, `py65`, says that it cannot play the file |
| `music.transcribe("x.dump")` | your own recording, such as a part of a game without sound effects: [sound.md](./sound.md) |
| `a.export("a.txt", "a.dump", "a.mp3")` | the text to read, the register writes, the sound (`.wav` too) |

`transcribe` needs `tick=`, the cycles between two calls of the player, if it asks for that.

Keep the session for composing. The songs belong to their authors: do not publish the files.
