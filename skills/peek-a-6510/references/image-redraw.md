# Redraw: a Photo With a Sharp Main Subject

A building or a face that is 20 pixels wide turns to mush when it is scaled down, with any dithering. Scene artists redraw it: flat shapes, hard edges, a few well-placed details. The photo gives the shapes, the light and the rest of the scene.

Tools: [contrib/images/image_redraw.py](../contrib/images/image_redraw.py). It uses the steps of [image.md](./image.md) and is not part of the library. The examples draw a tower; all coordinates in them are made up.

| Your decision, by looking | Always the same, by code |
|---|---|
| what the main subject is, and the crop | scaling and color rules |
| corners of its shapes | hard edges, the black line around it |
| which details matter | their place, for any crop |
| colors | a suggestion for each shape |
| rough skyline | new sky, clouds and branches from the photo |

Coordinates are written down in photo pixels, so the same file always gives the same picture.

## 1. Look first

Open the photo and answer: what is the picture about? That goes in the center, large. Leave out what does not help. Aim for a main subject at least 20 of 160 pixels wide and 100 of 200 rows high; if the crop does not allow that, ask the user what may be cut.

```python
pysess.import_file("<skill-dir>/scripts/peek6510")
pysess.import_file("<skill-dir>/contrib/images/image_redraw.py")
pysess.import_file("<skill-dir>/contrib/images/image_looks.py")
from peek6510.image import ramps, sheet
from image_redraw import COOL, WARM, View, draw, glow, grid, preview, stamp, suggest
from image_looks import ink, relight, simplify

view = View("/tmp/photo.jpg", x=400, y=200, width=1200)      # top left corner and width of the crop
```

## 2. Trace the subject

```python
grid("/tmp/photo.jpg", (900, 220, 1100, 720), "/tmp/grid.png")    # enlarged, lines labeled in photo pixels
```

View `/tmp/grid.png`, read the corners and write the shapes down from back to front:

```python
shapes = [
    ("A", [(1000, 500), (1080, 510), (1080, 700), (1000, 700)]),  # wall in the light
    ("8", [(920, 510), (1000, 500), (1000, 700), (920, 700)]),    # wall in the shade
    ("5", [(985, 280), (1015, 280), (1060, 500), (940, 500)]),    # spire
]
preview(view, shapes, "/tmp/preview.png")                         # the outlines on the photo
print([suggest(view, points) for _, points in shapes])            # nearest C64 colors, best first
```

- **5 to 15 shapes are enough.** One for each part, then one for its lit side.
- **Two colors for each material**, light and shade, next to each other in brightness: A and 8, D and 5, C and B. This gives volume without dithering.
- `suggest` compares colors only. Choose the shade that separates the shape from its neighbors.
- Light and dark must also differ from what is behind: a black shape needs a bright moon, not a night sky.

## 3. Add details

Details are pixel drawings: hex colors, `.` is transparent, a space starts a new row. The position is a photo pixel.

```python
clock = "7777 0000 0F00 0F00 0FF0 0000 0000 0000 7777"
details = stamp(view, (945, 540, clock), (1025, 540, clock))
```

- Draw what people recognize the subject by: cross, clocks, windows, ledge. Skip the rest.
- Pixels are twice as wide as high: a square is 4x8.
- Two light dots in dark squares look like eyes, and a line below like a mouth. Check.

## 4. Sky and surroundings

```python
def sky(**options):
    return glow(view, skyline=[(400, 600), (900, 680), (1600, 620)], clear=(700, 1500), **options)

base = simplify(0.35) | relight(white=0.012, share=0.25) | ink(0.8)
subject = draw(view, shapes, fade=(620, 700)) | details
sun = (1000, 450, 60)                                             # photo x and y, radius in rows
blue = ramps("064A71", "06E31", "0B5D1", spread=0.16)             # for warm, cool and green parts
red = ramps("028A71", "06E31", "0B5D1", spread=0.16)
moods = {
    "night": sky(horizon=0.52, hue=COOL) | blue,
    "moon": sky(sun=sun, hue=COOL) | blue,
    "neon": sky(horizon=0.62, sun=sun, disc=(0.86, 0.62), hue=WARM) | blue,
    "fire": sky(horizon=0.6, sun=sun, disc=(0.9, 0.62), hue=WARM) | red,
}
pictures = {name: (base | mood | subject)(view.image) for name, mood in moods.items()}
sheet(pictures, "/tmp/moods.png", columns=2)
pictures["moon"].save("/tmp/moon.prg")
```

- `glow` needs no exact mask. `skyline` is where the sky ends, roughly. `clear` are columns without trees.
- `fade` are the photo rows where branches start to cover the subject and where it ends. Without it the subject ends in a straight line and seems to float.
- Moon or sun behind the subject, not beside it: it makes the outline readable.
- `hue=WARM` uses the first ramp for the sky, `COOL` the second.
- Show the user the `sheet` of all moods and let them choose. After a change of corners or details, run this block again.

## 5. Check

1. View the result at double size. Is the subject recognizable at a glance? Does anything float, or look cut out?
2. Compare with the photo: is a detail missing that people know?
3. A cell has only 4 colors. If the edge of a shape changes color, the background there has too many: simplify the sky behind it.
4. Run it in VICE: `pictures["moon"].diff(v.frame("inner")) == 0`.

## Other tools

- **Pixel editors**, to finish by hand: save a `.png` or `.koa`, edit it, and check it again with `encode`. Multipaint knows the C64 color rules; Aseprite and GIMP do not.
- **Automatic tracers** such as potrace or vtracer work for logos and flat drawings. On a photo they give hundreds of shapes and do not know which ones matter.
