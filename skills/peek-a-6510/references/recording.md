# Recording Sound and Video

## Sound (VICE)

```python
v = vd.Vice.launch(warp=False, sound="/tmp/tune.wav")  # headless works; real time only
v.load_symbols("/tmp/p.lbl"); v.autostart("/tmp/p.prg")  # after the boot, unlike load_prg()
v.run(20); v.quit()                                    # quit() completes the file
```

Solo voices, compare SID chips and check the result: [sid.md](./sid.md).

## Video (C64 Ultimate)

With [c64ctl](https://github.com/c64uploader/go-ultimate). `run` resets the machine, so ask first:

```bash
c64ctl run p.prg && sleep 5 && c64ctl record out.avi --seconds 30   # raw, about 16 MB/s
ffmpeg -i out.avi -vf "scale=iw*3:ih*3:flags=neighbor,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black" \
    -c:v libx264 -preset slow -crf 18 -pix_fmt yuv420p -c:a aac -b:a 256k -movflags +faststart out.mp4
```

Integer scaling with `neighbor` keeps pixels sharp; keep 50 fps for PAL. Look at a few stills before handing it over.
