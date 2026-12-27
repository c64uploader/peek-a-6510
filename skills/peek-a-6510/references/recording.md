# Recording Sound and Video

## Sound (VICE)

```python
v = vd.Vice.launch(warp=False, sound="/tmp/tune.wav")  # headless works; real time only
v.load_prg("/tmp/p.prg", symbols="/tmp/p.lbl", run_at="start"); v.run(20)
v.quit()                                               # completes the file
```

Check the level with `ffmpeg -i /tmp/tune.wav -af volumedetect -f null -`.

## Checking music without listening

Read the SID registers once per frame at a fixed point and compare the notes with the score (runs in warp):

```python
rows = v.collect("vblank_done", lambda v, s: v.mem(0xD400, 25, bank="io"), count=1800, timeout=60)
# voice n: f = r[7*n] | r[7*n+1] << 8; Hz = f * 985248 / 2**24 (PAL); gate = r[7*n+4] & 1
```

This proves pitch and timing only. Ask the user how it sounds.

## Video (C64 Ultimate)

With [c64ctl](https://github.com/c64uploader/go-ultimate). `run` resets the machine, so ask first:

```bash
c64ctl run p.prg && sleep 5 && c64ctl record out.avi --seconds 30   # raw, about 16 MB/s
ffmpeg -i out.avi -vf "scale=iw*3:ih*3:flags=neighbor,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black" \
    -c:v libx264 -preset slow -crf 18 -pix_fmt yuv420p -c:a aac -b:a 256k -movflags +faststart out.mp4
```

Integer scaling with `neighbor` keeps pixels sharp; keep 50 fps for PAL. Look at a few stills before handing it over.
