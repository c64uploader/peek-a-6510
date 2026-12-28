# Images: PNG or JPEG to C64 Bitmap

A **look** is a line of steps. It turns an image into a multicolor bitmap (160x200, 4 colors per 4x8 cell, one of them shared) that the hardware can always show.

```python
from peek6510.image import checker, tone
look = tone | checker
look("face.png").save("face.prg")
```

[peek6510.image](../scripts/peek6510/image.py) has the framework and the basic steps. [contrib/images/image_looks.py](../contrib/images/image_looks.py) is not part of the library: it is an example with more steps and six looks, to copy and change.

## 1. Use

```bash
pysess new -n pic -t 90 <<'EOF'
pysess.import_file("<skill-dir>/scripts/peek6510")
pysess.import_file("<skill-dir>/contrib/images/image_looks.py")
from peek6510 import image
src = image.load("/tmp/face.png", focus=(0.5, 0.25))      # what to keep when cropping to 16:10
image.sheet({n: getattr(image_looks, n)(src) for n in ("classic", "comb", "natural", "neon", "fire", "ice")},
            "/tmp/sheet.png")
EOF
```

Look at the sheet, then ask the user which one is best.

| Look in `contrib/images/image_looks.py` | Result |
|---|---|
| `classic`, `comb` | faithful conversion; shades meet in a checkerboard or in horizontal teeth |
| `natural`, `neon`, `fire`, `ice` | repaint: flat shapes, strong light, new colors. A plain background becomes a sunset |

```python
pic = image_looks.neon(src)
pic.save("/tmp/face.prg")                  # .prg runs, .koa is for .incbin, .png to look at
v.autostart("/tmp/face.prg")               # takes seconds to load, also in warp
assert pic.diff(v.frame("inner")) == 0
```

In your own program: `.incbin "face.koa", 2` gives the bitmap (8000 bytes, copy or place at a multiple of `$2000`), screen (1000), colors for `$D800` (1000) and `$D021` (1).

## 2. Make a look

Join steps with `|`. Set options by calling a step. Colors are hex digits, from dark to light or from the top down.

```python
from peek6510.image import checker, ramps, tone
from image_looks import backdrop, ink, outline, poster, relight, simplify, sunset

calm  = tone(saturation=1.5) | checker
night = backdrop | simplify | relight | ink | ramps("064E31") | sunset("0B6", sun="F1") | outline
dawn  = poster | ramps("028A71", cool="064A71") | sunset("64A7") | outline     # a look can start another
calm("/tmp/face.png").save("/tmp/calm.png")
```

Basic steps, in `peek6510.image`:

| Step | Does |
|---|---|
| `tone(saturation, contrast, texture, black, gamma)` | exaggerates color and contrast. Lower `black` and `gamma` keep more in the shadows |
| `checker(row, teeth, wobble, chroma, clean, seed)` | **dithers**: nearest colors |
| `ramps(warm, cool, green, spread, even)` | **dithers**: new colors, brightness picks one from a ramp |

Options of `checker`:

| Option | Default | Is |
|---|---|---|
| `row` | 0.35 | shape of the pattern: 0 = checkerboard, 1 = horizontal teeth |
| `teeth` | 3 | width of the pattern, about in pixels. The change of brightness that makes the pattern stays within 0.015..0.11 |
| `wobble` | 0.7 | how irregular the pattern is, 0..1 |
| `chroma` | 2 | weight of hue against brightness when the nearest color is picked |
| `clean` | 2 | passes that remove stray pixels |
| `seed` | 64 | selects the random variation of `wobble` |

More steps, in `contrib/images/image_looks.py`:

| Step | Does |
|---|---|
| `simplify(amount)` | merges texture into flat planes |
| `relight(punch, share, white)` | stronger light and shadow. Lower `white` if too much turns white |
| `ink(strength)` | thin dark lines in black |
| `backdrop(islands)` | masks a plain background. First in the line, because it needs the original image |
| `sunset(sky, sun, place)` | paints over the mask |
| `outline(color, width)` | line around the subject |

A look needs one step that dithers. Steps before it change the image, steps after it change the pixels.

## 3. Add a step

A step gets the art so far and returns one array. What it returns tells what it is; there is nothing to register.

| Return | Shape | Is |
|---|---|---|
| image | 200x160x3 float | Oklab: brightness 0..1, two hue axes around 0 |
| mask | 200x160 bool | what later steps paint over |
| pixels | 200x160 int | color numbers. They may break the color rules: the nearest legal colors are used at the end |

```python
import numpy as np
from peek6510.image import distance, nearest, step

@step
def darker(art, amount=0.2):                              # changes the image
    return art.image * [1 - amount, 1, 1]

@step
def top(art, rows=80):                                    # makes a mask
    return np.arange(200)[:, None].repeat(160, 1) < rows

@step
def flat(art):                                            # dithers, or rather does not
    return nearest(distance(art.image))

@step
def stripes(art, a=6, b=14):                              # paints
    rows = np.where(np.arange(200) % 8 < 4, a, b)[:, None]
    return np.where(art.mask, rows, art.pixels)

mine = top(rows=60) | tone | darker | flat | stripes(b=3)
mine("/tmp/face.png").save("/tmp/mine.png")
```

- All options need a default. `art` has `.image`, `.mask`, `.has_mask` and `.pixels`; do not change them in place.
- Helpers: `blur`, `smooth`, `stretch`, `pick(colors, place)`, `distance(image)`, `nearest(cost)`, `remove_strays`.
- `look.run(src)` returns the art instead of a picture. A single step has it too: `Image.fromarray(backdrop.run(src).mask)`.
- Keep a background to 2 or 3 colors per 4x8 cell: horizontal stripes work well, vertical detail does not.
- `backdrop` works only on plain backgrounds that touch the top. For a photo, look at the image yourself and write a step that returns a mask, or load a black and white PNG.
- Hand editing: change `pic.pixels` and pass them to `fit` (nearest legal colors) or `encode` (`ColorClash.cells` lists what breaks the rules).

## 4. What makes it look drawn

Measured on multicolor pictures by pixel artists:

- **Flat, or half and half.** Two colors alternate evenly or not at all. Regular 25% dots, the mark of a converter, are almost absent.
- **Light areas stay clean and bright.** White next to yellow models a face; a weave of both over the whole area flattens it.
- **Gray is a step between hues**, such as light red, light gray, yellow. Do not ban it from skin.
- **Small steps in brightness**, such as brown, light red, yellow, white. Hue is free: purple shadows, green highlights.
- **Large solid black areas** and one big subject with strong light.
- **The pattern is a choice.** Checkerboard, rows and columns all occur, and the slope of the shading does not predict which. Neighboring areas usually share one.
- **A smaller error is not a better picture.** Compare by eye.

No step knows what it draws: the pattern does not follow a cheek or hair. Fix details by editing `.pixels`, or redraw the main subject: [image-redraw.md](./image-redraw.md).

## 5. Source images

Conversion rewards simple pictures. For an image generator, ask for a painting, not for "C64 pixel art", which gives a false pixel grid and wrong colors:

> Dramatic close-up portrait, single hard key light, colored rim light, solid black background, flat hard-edged shades, few hues, no fine texture, 16:10.

Make several, convert all, choose on a sheet. Use your own or public-domain pictures as references. Competitions have rules about AI: tell the user to check them.

## 6. Other modes

`peek6510.image` makes only multicolor bitmaps. Hires, FLI, NUFLI and sprite overlays, with what each one gains: [vic.md](./vic.md) section 5.
