# Recording Sound and Video

## Sound (VICE)

```python
v = vice.Vice.launch(warp=False, sound="/tmp/tune.wav")  # headless works; real time only
v.load_symbols("/tmp/p.lbl"); v.autostart("/tmp/p.prg")  # after the boot, unlike load_prg()
v.run(20); v.quit()                                    # quit() completes the file
```

Faster than real time, for many variants: [sound.md](./sound.md). Solo voices, compare SID chips and check the result: [sid.md](./sid.md).

## Video (C64 Ultimate)

With [c64ctl](https://github.com/c64uploader/go-ultimate). `run` resets the machine, so ask first:

```bash
c64ctl run p.prg && sleep 5 && c64ctl record out.avi --seconds 30   # raw, about 16 MB/s
ffmpeg -i out.avi -vf "scale=iw*8:ih*8:flags=neighbor,crop=iw:ih-16" \
    -af "asetrate=47864,aresample=48000" \
    -c:v libx264 -preset slow -crf 18 -pix_fmt yuv420p -c:a aac -b:a 256k -movflags +faststart out.mp4
```

This gives 3072x2160: integer scaling with `neighbor` keeps pixels sharp in 4K and 1080p. Never pad to 16:9: YouTube adds its own bars, so padding puts a black frame around the picture. Keep 50 fps for PAL. The AVI header says 50 fps and 48000 Hz, but a PAL machine sends 50.12 and about 47983: without `asetrate` the picture falls behind the sound by 0.17 s per minute. Look at a few stills before handing it over.
