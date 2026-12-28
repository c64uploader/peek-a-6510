# Images: PNG or JPEG to C64 Bitmap

[peek6510.image](../scripts/peek6510/image.py) makes multicolor bitmaps (160x200, 4 colors per 4x8 cell, one of them shared).

1. **Load** crops to 16:10 and scales.
2. **Tone** exaggerates color and contrast. Most of the look comes from here.
3. **Convert** with a method. The result is always a picture that the hardware can show.
4. **Compare variants by eye** on a sheet, then ask the user which one is best.

## 1. Use

```bash
pysess new -n pic -t 90 <<'EOF'
pysess.import_file("<skill-dir>/scripts/peek6510")
from peek6510 import image
src = image.load("/tmp/face.png", focus=(0.5, 0.25))      # what to keep when cropping
toned = image.tone(src)
image.sheet({"checker": image.convert(toned), "comb": image.convert(toned, image.COMB),
          "vivid": image.convert(image.tone(src, saturation=2.6))}, "/tmp/sheet.png")
EOF
```

```python
pic = image.convert(toned, image.COMB, avoid=[((60, 40, 100, 90), {11, 12, 15})])  # no grays in the face
pic.save("/tmp/face.prg")                  # .prg runs, .koa is for .incbin, .png to look at
v.autostart("/tmp/face.prg")               # takes seconds to load, also in warp
assert pic.diff(v.frame("inner")) == 0
```

| Call | For |
|---|---|
| `load(path, focus)` | 200x160x3 Oklab: brightness 0..1 and two hue axes |
| `tone(image, saturation, contrast, texture, black, gamma)` | the exaggeration; any function from image to image can replace it |
| `convert(image, method, background, avoid, palette)` | a `Picture` |
| `Picture` | `.bitmap`, `.screen`, `.colors`, `.background`, `.pixels`, `.save(path)`, `.diff(frame)` |
| `encode(pixels, background)` | hand-edited `.pixels` back to a `Picture`; `ColorClash.cells` lists what breaks the rules |
| `sheet({label: picture}, path)` | variants side by side |

In your own program: `.incbin "face.koa", 2` gives the bitmap (8000 bytes, copy or place at a multiple of `$2000`), screen (1000), colors for `$D800` (1000) and `$D021` (1).

## 2. Methods

A method is any callable `(image, palette, limits) -> 200x160 color numbers`. Its parameters are its own; the built-in ones are dataclasses, so `dataclasses.replace(image.COMB, teeth=4)` makes a variant.

| Method | Look |
|---|---|
| `Seams()` = `CHECKER` (default) | flat shades that meet in a checkerboard |
| `Seams(row=0.7, teeth=2.5)` = `COMB` | flat shades that meet in horizontal teeth |
| `Blend()` | mixes in quarters, true to the source; looks converted |

`Seams`: `row` 0..1 from checkerboard to teeth, `teeth` length in pixels, `wobble` irregularity, `chroma` weight of hue, `clean` passes against stray pixels.

Your own needs only a cost for every pixel and color. `limits.fit(cost)` tries all 1820 color sets in every cell and returns the usable colors:

```python
def no_dither(picture, palette, limits):
    cost = image.distance(picture, palette)             # 200x160x16
    return image.nearest(cost, limits.fit(cost))

pic = image.convert(toned, no_dither)
```

`limits` also carries `background` and `avoid`. A result that breaks the hardware rules raises `ColorClash`.

## 3. What makes it look drawn

Measured on multicolor pictures by pixel artists:

- **Shades are flat, pattern sits on the seams.** Regular 25% dots, the mark of a converter, cover at most 0.1% of the textured area.
- **Small steps in brightness**, such as brown, light red, yellow, white. Hue is free: purple shadows, green highlights.
- **Large solid black areas** and one big subject with strong light.
- **A smaller error is not a better picture.** The most accurate settings turned a blue turban gray.

`Seams` does not know what it draws: teeth are always horizontal and do not follow a cheek or hair. Fix details with `avoid` or by editing `.pixels`.

## 4. Source images

Conversion rewards simple pictures. For an image generator, ask for a painting, not for "C64 pixel art", which gives a false pixel grid and wrong colors:

> Dramatic close-up portrait, single hard key light, colored rim light, solid black background, flat hard-edged shades, few hues, no fine texture, 16:10.

Make several, convert all, choose on a sheet. Use your own or public-domain pictures as references. Competitions have rules about AI: tell the user to check them.

## 5. Other modes

`peek6510.image` makes only multicolor bitmaps. Hires, FLI, NUFLI and sprite overlays, with what each one gains: [graphics.md](./graphics.md) section 5.
